import copy
from collections import OrderedDict, deque
import threading
import time
import cv2
import numpy as np

from .operators import run_operator
from .queues import DataQueue


def to_plain(v):
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.floating):
        return float(v)
    return v


class OperatorContext(object):
    def __init__(self, runtime, node, flow):
        self.runtime = runtime
        self.node = node
        self.flow = flow
        self.node_id = node["id"]
        self.state = runtime.node_state.setdefault(node["id"], {})

    @property
    def project(self):
        return self.runtime.project

    def map_path(self, p):
        return self.runtime.map_path(p)

    def globals_get(self, name):
        return self.runtime.globals_get(name)

    def globals_set(self, name, value):
        self.runtime.globals_set(name, value)

    def get_queue(self, name):
        return self.runtime.get_queue(name)

    def tcp_send(self, device_id, text):
        self.runtime.tcp_send(device_id, text)


class Runtime(object):
    def __init__(self, project, path_mappings=None, auto_queue_trigger=True,
                 trigger_debounce_ms=150, max_frame_cache=200):
        self.project = project
        self.path_mappings = path_mappings or {}
        self.auto_queue_trigger = auto_queue_trigger
        self.trigger_debounce_ms = trigger_debounce_ms
        self.max_frame_cache = max_frame_cache

        self._lock = threading.RLock()
        self._global_types = {gv.get("name"): gv.get("type") for gv in project.global_variables}
        self.globals = {}
        for gv in project.global_variables:
            name, gtype, init = gv.get("name"), gv.get("type"), gv.get("initialValue")
            self.globals[name] = self._cast_global(init, gtype)

        self.queues = {}
        self.queues_by_id = {}
        for qspec in project.data_queues:
            q = DataQueue(qspec)
            q.add_callback(self._on_queue_push)
            self.queues[q.name] = q
            self.queues_by_id[q.id] = q

        self.node_params = {}
        self.node_default_params = {}
        self.node_outputs = {}
        self.node_inputs = {}
        self.node_state = {}
        self.node_traces = {}
        self.node_to_flow = {}
        self.flow_plans = {}
        self.flow_exec_locks = {}
        self.flow_async_guards = {}
        self.flow_running = {}
        self.flow_pending = {}

        for f in project.flows:
            fid = f["id"]
            self.flow_exec_locks[fid] = threading.RLock()
            self.flow_async_guards[fid] = threading.Lock()
            self.flow_running[fid] = False
            self.flow_pending[fid] = False
            plan = self._compile_flow(f)
            self.flow_plans[fid] = plan
            for n in f["nodes"]:
                nid = n["id"]
                self.node_params[nid] = {k: copy.deepcopy(v.get("value")) for k, v in n.get("parameters", {}).items()}
                self.node_default_params[nid] = copy.deepcopy(self.node_params[nid])
                self.node_traces[nid] = deque(maxlen=100)
                self.node_to_flow[nid] = fid

        self.tap_listeners = []
        self.trace_seq = 0
        self.run_count_by_flow = {}
        self.traces = deque(maxlen=2000)
        self._frame_cache = OrderedDict()  # frame_id -> (jpeg_bytes, node_id, meta)

        self.tcp_sender = None  # callable(device_id, text) -> None
        self.comm_log = deque(maxlen=500)
        self._debounce_timer = None
        self._closed = False

    @staticmethod
    def _cast_global(val, gtype):
        if gtype in ("int", "integer"):
            try:
                return int(float(val or 0))
            except (TypeError, ValueError):
                return 0
        if gtype in ("float", "double"):
            try:
                return float(val or 0)
            except (TypeError, ValueError):
                return 0.0
        return val

    def map_path(self, p):
        norm = str(p or "").replace("\\", "/").rstrip("/")
        low = norm.lower()
        for src, dst in self.path_mappings.items():
            s_norm = src.replace("\\", "/").rstrip("/")
            if low == s_norm.lower() or low.startswith(s_norm.lower() + "/"):
                return dst + norm[len(s_norm):]
        return str(p or "")

    def _compile_flow(self, flow):
        nodes = flow["nodes"]
        nids = [n["id"] for n in nodes]
        nid_set = set(nids)
        edges = set()
        for c in flow.get("executionConnections", []):
            s, t = c["sourceNodeId"], c["targetNodeId"]
            if s in nid_set and t in nid_set and s != t:
                edges.add((s, t))
        for s in flow.get("inputSubscriptions", []):
            s_id, t_id = s["sourceNodeId"], s["targetNodeId"]
            if s_id in nid_set and t_id in nid_set and s_id != t_id:
                edges.add((s_id, t_id))

        indeg = {nid: 0 for nid in nids}
        adj = {nid: [] for nid in nids}
        for s, t in sorted(edges):
            if t not in adj[s]:
                adj[s].append(t)
                indeg[t] += 1

        queue = [nid for nid in nids if indeg[nid] == 0]
        order = []
        head = 0
        while head < len(queue):
            cur = queue[head]
            head += 1
            order.append(cur)
            for nxt in adj[cur]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    queue.append(nxt)
        if len(order) != len(nids):
            raise ValueError("Flow '%s' contains a cycle when combining exec and data edges" % flow.get("name"))

        wires = {}
        for s in flow.get("inputSubscriptions", []):
            wires.setdefault(s["targetNodeId"], []).append(
                (s["targetPortId"], s["sourceNodeId"], s["sourcePortId"])
            )
        node_map = {n["id"]: n for n in nodes}
        return {"order": order, "wires": wires, "nodes": node_map}

    # ---------------- Globals & queues ----------------

    def globals_get(self, name):
        with self._lock:
            return self.globals.get(name)

    def globals_set(self, name, value):
        gtype = self._global_types.get(name)
        if gtype:
            value = self._cast_global(value, gtype)
        else:
            value = to_plain(value)
        with self._lock:
            self.globals[name] = value
        self._emit({"type": "global_changed", "name": name, "value": value})

    def get_queue(self, name_or_id):
        if name_or_id in self.queues:
            return self.queues[name_or_id]
        return self.queues_by_id.get(name_or_id)

    def _on_queue_push(self, queue, record):
        self._emit({
            "type": "queue_pushed",
            "queueId": queue.id,
            "queueName": queue.name,
            "seq": record["seq"],
            "row": record["row"],
        })
        if self.auto_queue_trigger and queue.async_trigger and queue.trigger_flow_ids and not self._closed:
            with self._lock:
                if self._debounce_timer is not None:
                    self._debounce_timer.cancel()
                self._debounce_timer = threading.Timer(
                    self.trigger_debounce_ms / 1000.0,
                    self._fire_queue_triggers,
                    args=(list(queue.trigger_flow_ids),),
                )
                self._debounce_timer.daemon = True
                self._debounce_timer.start()

    def _fire_queue_triggers(self, flow_ids):
        if self._closed:
            return
        for fid in flow_ids:
            self.trigger_flow_async(fid, reason="queue-trigger")

    # ---------------- Parameters ----------------

    def set_parameter(self, node_id, key, value):
        if node_id not in self.node_params:
            raise KeyError("Unknown node id: %s" % node_id)
        self.node_params[node_id][key] = value
        self._emit({"type": "param_changed", "nodeId": node_id, "key": key, "value": value})

    # ---------------- Execution ----------------

    def run_flow(self, flow_ref, reason="manual"):
        flow = self.project.resolve_flow(flow_ref)
        fid = flow["id"]
        with self.flow_exec_locks[fid]:
            return self._run_flow_locked(flow, reason)

    def _run_flow_locked(self, flow, reason):
        fid = flow["id"]
        plan = self.flow_plans[fid]
        start_ts = time.time()
        self.run_count_by_flow[fid] = self.run_count_by_flow.get(fid, 0) + 1
        run_index = self.run_count_by_flow[fid]
        self._emit({"type": "flow_started", "flowId": fid, "flowName": flow["name"], "reason": reason})

        errors = []
        executed = 0
        for nid in plan["order"]:
            node = plan["nodes"][nid]
            if not node.get("enabled", True):
                continue
            t0 = time.time()
            inputs = {}
            for tport, src_nid, sport in plan["wires"].get(nid, []):
                upstream_out = self.node_outputs.get(src_nid, {})
                inputs[tport] = upstream_out.get(sport)
            params = self.node_params[nid]
            ctx = OperatorContext(self, node, flow)
            self.trace_seq += 1
            seq = self.trace_seq
            try:
                outputs = run_operator(self.project.operator_id(node), inputs, params, ctx)
                duration_ms = (time.time() - t0) * 1000.0
                self.node_outputs[nid] = outputs
                self.node_inputs[nid] = inputs
                executed += 1
                rec = self._build_trace_record(flow, node, inputs, outputs, params, duration_ms, seq, run_index)
                rec["ok"] = True
            except Exception as exc:
                duration_ms = (time.time() - t0) * 1000.0
                rec = {
                    "seq": seq, "runIndex": run_index, "flowId": fid, "flowName": flow["name"],
                    "nodeId": nid, "nodeLabel": self.project.node_label(node, flow),
                    "timestamp": time.time(), "durationMs": round(duration_ms, 2),
                    "ok": False, "error": "%s: %s" % (type(exc).__name__, exc),
                }
                self.traces.append(rec)
                self.node_traces[nid].append(rec)
                self._emit({"type": "node_finished", "trace": self.public_trace(rec)})
                errors.append(rec)
                break  # halt downstream execution on node failure for this pass
            self.traces.append(rec)
            self.node_traces[nid].append(rec)
            self._emit({"type": "node_finished", "trace": self.public_trace(rec)})

        summary = {
            "flowId": fid,
            "flowName": flow["name"],
            "reason": reason,
            "runIndex": run_index,
            "ok": len(errors) == 0,
            "executedNodes": executed,
            "durationMs": round((time.time() - start_ts) * 1000.0, 2),
            "error": errors[0]["error"] if errors else None,
        }
        self._emit({"type": "flow_finished", "summary": summary})
        return summary

    def trigger_flow_async(self, flow_ref, reason="trigger"):
        flow = self.project.resolve_flow(flow_ref)
        fid = flow["id"]
        guard = self.flow_async_guards[fid]
        with guard:
            if self.flow_running[fid]:
                self.flow_pending[fid] = True
                return None
            self.flow_running[fid] = True

        def worker():
            try:
                while True:
                    self.run_flow(fid, reason=reason)
                    with guard:
                        if self.flow_pending[fid] and not self._closed:
                            self.flow_pending[fid] = False
                            continue
                        self.flow_running[fid] = False
                        break
            except Exception:
                with guard:
                    self.flow_running[fid] = False

        t = threading.Thread(target=worker, name="flow-%s" % flow["name"], daemon=True)
        t.start()
        return t

    def wait_idle(self, timeout=10.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self.flow_async_guards_lock():
                busy = any(self.flow_running.values())
            if not busy and not (self._debounce_timer and self._debounce_timer.is_alive()):
                return True
            time.sleep(0.02)
        return False

    def flow_async_guards_lock(self):
        return self._lock

    # ---------------- Trace summarization & frame cache ----------------

    def _store_frame(self, arr, node_id, extra):
        self._frame_seq = getattr(self, "_frame_seq", 0) + 1
        fid = "f%d_%d" % (int(time.time() * 1000), self._frame_seq)
        ok, buf = cv2.imencode(".jpg", arr, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        if not ok:
            return None
        jpg = buf.tobytes()
        with self._lock:
            self._frame_cache[fid] = (jpg, node_id, extra)
            while len(self._frame_cache) > self.max_frame_cache:
                self._frame_cache.popitem(last=False)
        return fid

    def summarize_value(self, v, node_id=""):
        if isinstance(v, np.ndarray):
            fid = self._store_frame(v, node_id, {"shape": list(v.shape)})
            return {"__type__": "image", "frameId": fid, "url": "/api/frames/%s.jpg" % fid if fid else None,
                    "width": int(v.shape[1]), "height": int(v.shape[0])}
        if isinstance(v, list):
            return {"__type__": "list", "count": len(v), "items": [self._safe_json_item(x) for x in v[:100]]}
        return to_plain(v)

    def _safe_json_item(self, x):
        if isinstance(x, dict):
            out = {}
            for k, v in x.items():
                if k == "contour" and isinstance(v, list):
                    out["contourPoints"] = len(v)
                else:
                    out[k] = to_plain(v)
            return out
        return to_plain(x)

    def _build_trace_record(self, flow, node, inputs, outputs, params, duration_ms, seq, run_index):
        nid = node["id"]
        return {
            "seq": seq,
            "runIndex": run_index,
            "flowId": flow["id"],
            "flowName": flow["name"],
            "nodeId": nid,
            "nodeLabel": self.project.node_label(node, flow),
            "operator": self.project.operator_id(node),
            "timestamp": time.time(),
            "durationMs": round(duration_ms, 2),
            "inputs": {k: self.summarize_value(v, nid) for k, v in inputs.items()},
            "outputs": {k: self.summarize_value(v, nid) for k, v in outputs.items()},
            "params": {k: to_plain(v) for k, v in params.items()
                       if k not in ("font_size", "opacity", "text_x", "text_y", "result_text")},
        }

    def public_trace(self, rec):
        return rec

    def get_frame_jpeg(self, frame_id):
        with self._lock:
            entry = self._frame_cache.get(frame_id)
            return entry[0] if entry else None

    # ---------------- TCP bridge & tap ----------------

    def tcp_send(self, device_id, text):
        self.comm_log.append({"dir": "tx", "deviceId": device_id, "text": text, "timestamp": time.time()})
        if self.tcp_sender is not None:
            self.tcp_sender(device_id, text)
        self._emit({"type": "comm_tx", "deviceId": device_id, "text": text})

    def add_tap(self, fn):
        self.tap_listeners.append(fn)

    def remove_tap(self, fn):
        if fn in self.tap_listeners:
            self.tap_listeners.remove(fn)

    def _emit(self, event):
        for fn in list(self.tap_listeners):
            try:
                fn(event)
            except Exception:
                pass

    def snapshot_globals(self):
        with self._lock:
            return dict(self.globals)

    def close(self):
        self._closed = True
        with self._lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
