import json
import os


OP_LABELS_ZH = {
    "indusmind.image-load": "图像源",
    "indusmind.to-gray": "转灰度",
    "indusmind.binarization": "二值化",
    "indusmind.connected-components": "连通域分析",
    "indusmind.select-shape": "特征筛选",
    "indusmind.region-display": "区域显示",
    "indusmind.condition-check": "条件判断",
    "indusmind.format-text": "文本格式化",
    "indusmind.send-data": "发送数据",
    "indusmind.receive-data": "接收数据",
    "indusmind.string-compare": "字符串比较",
    "indusmind.logic-operation": "逻辑运算",
    "indusmind.value-convert": "数值转换",
    "indusmind.variable-calculation": "变量计算",
}


class Project(object):
    def __init__(self, raw, source_path=None):
        self.raw = raw
        self.source_path = source_path
        self.schema_version = raw.get("schemaVersion")
        self.project = raw["project"]
        self.id = self.project.get("id")
        self.flows = self.project.get("flows", [])
        self.cameras = self.project.get("cameras", [])
        self.devices = self.project.get("communicationDevices", [])
        self.receive_events = self.project.get("communicationReceiveEvents", [])
        self.send_events = self.project.get("communicationSendEvents", [])
        self.triggers = self.project.get("communicationTriggers", [])
        self.data_queues = self.project.get("dataQueues", [])
        self.global_variables = self.project.get("globalVariables", [])

        self.flow_by_id = {f["id"]: f for f in self.flows}
        self.flow_by_name = {f["name"]: f for f in self.flows}
        self.queue_by_id = {q["id"]: q for q in self.data_queues}
        self.queue_by_name = {q["name"]: q for q in self.data_queues}
        self.device_by_id = {d["id"]: d for d in self.devices}
        self.receive_event_by_id = {e["id"]: e for e in self.receive_events}
        self.send_event_by_id = {e["id"]: e for e in self.send_events}

    def resolve_flow(self, ref):
        if ref in self.flow_by_id:
            return self.flow_by_id[ref]
        if ref in self.flow_by_name:
            return self.flow_by_name[ref]
        raise KeyError("Flow not found by id or name: %s" % ref)

    def resolve_queue_name(self, name_or_id):
        if name_or_id in self.queue_by_name:
            return self.queue_by_name[name_or_id]["name"]
        if name_or_id in self.queue_by_id:
            return self.queue_by_id[name_or_id]["name"]
        raise KeyError("Queue not found: %s" % name_or_id)

    @staticmethod
    def operator_id(node):
        op = node.get("operator", {})
        return op.get("id") if isinstance(op, dict) else str(op)

    def node_label(self, node, flow=None):
        custom = node.get("customName")
        if custom:
            return custom
        op_id = self.operator_id(node)
        base = OP_LABELS_ZH.get(op_id, op_id.split(".")[-1])
        inst = node.get("instanceNumber")
        return "%s%d号" % (base, inst) if inst else base

    def non_queue_triggered_flow_names(self):
        queue_triggered_ids = set()
        for q in self.data_queues:
            queue_triggered_ids.update(q.get("triggerFlowIds", []))
        return [f["name"] for f in self.flows if f["id"] not in queue_triggered_ids]

    def manifest(self):
        flows_out = []
        for f in self.flows:
            nmap = {n["id"]: n for n in f["nodes"]}
            in_wires = {}
            for s in f.get("inputSubscriptions", []):
                in_wires.setdefault(s["targetNodeId"], []).append(s)
            nodes_out = []
            for n in f["nodes"]:
                op_id = self.operator_id(n)
                nid = n["id"]
                subs = in_wires.get(nid, [])
                inputs_desc = []
                used_ports = set()
                for s in subs:
                    src = nmap.get(s["sourceNodeId"])
                    used_ports.add(s["targetPortId"])
                    inputs_desc.append({
                        "port": s["targetPortId"],
                        "sourceNodeId": s["sourceNodeId"],
                        "sourcePort": s["sourcePortId"],
                        "sourceLabel": (self.node_label(src, f) if src else "外部输入"),
                    })
                from .operators import OP_META
                meta = OP_META.get(op_id, {})
                out_ports = list(meta.get("outputs", []))
                params = {k: v.get("value") for k, v in n.get("parameters", {}).items()
                          if k not in ("font_size", "opacity", "text_x", "text_y", "result_text")}
                nodes_out.append({
                    "id": nid,
                    "label": self.node_label(n, f),
                    "operator": op_id,
                    "operatorLabel": OP_LABELS_ZH.get(op_id, op_id),
                    "instanceNumber": n.get("instanceNumber"),
                    "enabled": n.get("enabled", True),
                    "inputs": inputs_desc,
                    "inputPorts": [p for p in meta.get("inputs", [])],
                    "outputPorts": out_ports,
                    "parameters": params,
                })
            flows_out.append({
                "id": f["id"],
                "name": f["name"],
                "nodeCount": len(f["nodes"]),
                "nodes": nodes_out,
            })
        return {
            "projectId": self.id,
            "schemaVersion": self.schema_version,
            "flows": flows_out,
            "dataQueues": [
                {
                    "id": q["id"], "name": q["name"], "columns": q.get("columns", []),
                    "cacheRows": q.get("cacheRows"), "asyncTrigger": q.get("asyncTrigger"),
                    "triggerFlows": [self.flow_by_id[tid]["name"] for tid in q.get("triggerFlowIds", []) if tid in self.flow_by_id],
                } for q in self.data_queues
            ],
            "globalVariables": self.global_variables,
            "communication": {
                "devices": [{"id": d["id"], "name": d.get("name"), "type": d.get("type"), "port": d.get("port")} for d in self.devices],
                "receiveRules": [{"name": e.get("name"), "rules": e.get("rules"), "separator": e.get("separator")} for e in self.receive_events],
            },
        }


def load_project(path):
    with open(path, "rb") as f:
        raw_bytes = f.read()
    try:
        raw = json.loads(raw_bytes.decode("utf-8-sig"))
    except UnicodeDecodeError:
        raw = json.loads(raw_bytes.decode("gbk"))
    return Project(raw, source_path=os.path.abspath(path))
