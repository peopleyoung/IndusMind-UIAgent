import json
import time
import urllib.request

import pytest
from websockets.sync.client import connect as ws_connect

from indusmind.a2ui.compiler import CATALOG_ID, IntentCompiler, default_intent
from indusmind.engine.comm import TcpCommServer
from indusmind.core.config import load_config
from indusmind.engine.importer import load_project
from indusmind.engine.kernel import Runtime
from indusmind.server import BackendApp


def test_a2ui_bridge_and_ws_server():
    cfg = load_config()
    project = load_project(cfg["_resolved_project_file"])
    rt = Runtime(project, path_mappings=cfg["_resolved_mappings"], auto_queue_trigger=True)
    comm = TcpCommServer(project, rt, host="127.0.0.1", port=0)
    comm.start()
    app = BackendApp(project, rt, http_port=0, ws_port=0, comm_server=comm)
    ports = app.start()

    try:
        # unit check on compiler output integrity
        comp = app.hub.compiled
        assert comp["catalogId"] == CATALOG_ID
        ids = [c["id"] for c in comp["components"]]
        assert len(ids) == len(set(ids)), "component ids must be unique"
        assert "root" in ids
        id_set = set(ids)
        for c in comp["components"]:
            for ch in c.get("children", []):
                assert ch in id_set, "missing child %s of %s" % (ch, c["id"])
            if "child" in c:
                assert c["child"] in id_set
        json.dumps(comp, ensure_ascii=False)

        # HTTP endpoints
        manifest = json.loads(urllib.request.urlopen(
            "http://127.0.0.1:%d/api/manifest" % ports["httpPort"], timeout=5).read().decode("utf-8"))
        assert len(manifest["flows"]) == 4

        # WS client receives initial createSurface/updateComponents/updateDataModel
        ws = ws_connect("ws://127.0.0.1:%d" % ports["wsPort"], open_timeout=5)
        try:
            initial_msgs = []
            for _ in range(6):
                raw = json.loads(ws.recv(timeout=5))
                if raw.get("type") == "a2ui":
                    initial_msgs.extend(raw["messages"])
                seen = {k for m in initial_msgs for k in ("createSurface", "updateComponents", "updateDataModel") if k in m}
                if {"createSurface", "updateComponents", "updateDataModel"} <= seen:
                    break
            flat_types = set()
            for m in initial_msgs:
                for k in ("createSurface", "updateComponents", "updateDataModel", "deleteSurface"):
                    if k in m:
                        flat_types.add(k)
            assert {"createSurface", "updateComponents", "updateDataModel"} <= flat_types

            # trigger flow via WS command and wait for image URL in data model update
            ws.send(json.dumps({"type": "run_flow", "flowRef": "焊接面"}))
            found_img_url = None
            for _ in range(30):
                raw = json.loads(ws.recv(timeout=10))
                if raw.get("type") != "a2ui":
                    continue
                for m in raw["messages"]:
                    udm = m.get("updateDataModel")
                    if not udm:
                        continue
                    for k, v in (udm.get("value", {}).get("images") or {}).items():
                        if v.get("src"):
                            found_img_url = v["src"]
                if found_img_url:
                    break
            assert found_img_url and found_img_url.startswith("/api/frames/"), found_img_url
            jpg = urllib.request.urlopen("http://127.0.0.1:%d%s" % (ports["httpPort"], found_img_url), timeout=5).read()
            assert jpg[:2] == b"\xff\xd8"

            # TCP simulation + parameter update over WS
            ws.send(json.dumps({"type": "tcp_trigger", "text": "crown_surface,trigger"}))
            crown_q = rt.queues["皇冠面结果队列"]
            deadline = time.time() + 10.0
            while time.time() < deadline and len(crown_q) < 1:
                time.sleep(0.05)
            assert rt.wait_idle(10.0)
            assert len(crown_q) >= 1

            node_id = next(n["id"] for n in project.resolve_flow("焊接面")["nodes"]
                           if project.operator_id(n) == "indusmind.binarization")
            orig_offset = rt.node_params[node_id].get("offset")
            ws.send(json.dumps({"type": "set_param", "nodeId": node_id, "key": "offset", "value": "3.5"}))
            time.sleep(0.3)
            assert rt.node_params[node_id]["offset"] == 3.5
        finally:
            ws.close()
    finally:
        app.stop()
        comm.stop()
        rt.close()
