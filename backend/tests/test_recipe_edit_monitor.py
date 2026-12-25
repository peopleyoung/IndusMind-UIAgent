import json
import threading
import time
import urllib.parse
import urllib.request

from websockets.sync.client import connect as ws_connect

from indusmind.engine.comm import TcpCommServer
from indusmind.core.config import load_config
from indusmind.engine.importer import load_project
from indusmind.engine.kernel import Runtime
from indusmind.server import BackendApp


def _drain(ws, seconds=0.4):
    out = []
    end = time.time() + seconds
    while time.time() < end:
        try:
            out.append(json.loads(ws.recv(timeout=max(0.05, end - time.time()))))
        except TimeoutError:
            break
    return out


def test_upload_hot_swap_params_and_monitor_mode(tmpdir):
    cfg = load_config()
    project = load_project(cfg["_resolved_project_file"])
    rt = Runtime(project, path_mappings=cfg["_resolved_mappings"])
    comm = TcpCommServer(project, rt, host="127.0.0.1", port=0)
    comm.start()
    app = BackendApp(project, rt, http_port=0, ws_port=0, comm_server=comm, upload_dir=str(tmpdir))
    ports = app.start()
    comm_server_holder = comm

    try:
        ws = ws_connect("ws://127.0.0.1:%d" % ports["wsPort"], open_timeout=5)
        try:
            init_msgs = _drain(ws, 0.5)
            assert any(m.get("type") == "project_info" for m in init_msgs)

            # 1. batch params set + reset
            bin_node = next(n for n in project.flows[0]["nodes"] if project.operator_id(n) == "indusmind.binarization")
            orig_offset = rt.node_params[bin_node["id"]]["offset"]
            ws.send(json.dumps({"type": "set_params", "nodeId": bin_node["id"], "values": {"offset": 9, "invert": True}}))
            _drain(ws, 0.3)
            assert rt.node_params[bin_node["id"]]["offset"] == 9
            assert rt.node_params[bin_node["id"]]["invert"] is True

            ws.send(json.dumps({"type": "reset_params", "nodeId": bin_node["id"]}))
            _drain(ws, 0.3)
            assert rt.node_params[bin_node["id"]]["offset"] == orig_offset
            assert rt.node_params[bin_node["id"]]["invert"] is False

            # 2. freeform canvas: box updates do NOT recompile components
            comp_ids_before = id(app.hub.compiled["components"])
            comp_count_before = len(app.hub.compiled["components"])
            ws.send(json.dumps({
                "type": "set_widget_boxes",
                "boxes": [
                    {"index": 0, "x": 120, "y": 140, "w": 800, "h": 300, "z": 50},
                    {"index": 1, "x": 40, "y": 460, "w": 360, "h": 380, "z": 2},
                ],
            }))
            msgs = _drain(ws, 0.3)
            assert id(app.hub.compiled["components"]) == comp_ids_before
            assert len(app.hub.compiled["components"]) == comp_count_before
            b0 = app.hub.compiler.data["boardItems"][0]
            assert (b0["x"], b0["y"], b0["w"], b0["h"], b0["z"]) == (120, 140, 800, 300, 50)
            assert app.hub.intent["widgets"][0]["box"] == {"x": 120, "y": 140, "w": 800, "h": 300}
            assert any(
                m.get("type") == "a2ui" and
                any((mm.get("updateDataModel") or {}).get("path") == "/boardItems" for mm in m["messages"])
                for m in msgs
            ), "expected incremental /boardItems dataModel push"

            # duplicate is structural (recompiles) and offsets new box
            before_len = len(app.hub.intent["widgets"])
            ws.send(json.dumps({"type": "edit_widget", "action": "duplicate", "index": 0}))
            _drain(ws, 0.4)
            assert len(app.hub.intent["widgets"]) == before_len + 1
            assert app.hub.intent["widgets"][1]["box"] == {"x": 152, "y": 172, "w": 800, "h": 300}

            # bring_front raises z without recompiling
            comp_ids_before = id(app.hub.compiled["components"])
            ws.send(json.dumps({"type": "edit_widget", "action": "bring_front", "index": 1}))
            _drain(ws, 0.3)
            assert id(app.hub.compiled["components"]) == comp_ids_before
            z1 = app.hub.intent["widgets"][1]["z"]
            assert z1 > app.hub.intent["widgets"][0]["z"]

            # auto_pack assigns non-overlapping default boxes within board bounds
            ws.send(json.dumps({"type": "edit_widget", "action": "auto_pack"}))
            _drain(ws, 0.3)
            boxes = [w["box"] for w in app.hub.intent["widgets"]]
            for bx in boxes:
                assert bx["x"] >= 0 and bx["y"] >= 0
                assert bx["x"] + bx["w"] <= 1600 and bx["y"] + bx["h"] <= 900
            overlap = 0
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    a, b = boxes[i], boxes[j]
                    if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and \
                            a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]:
                        overlap += 1
            assert overlap == 0, "auto_pack produced overlapping boxes"

            # remove
            before_len = len(app.hub.intent["widgets"])
            ws.send(json.dumps({"type": "edit_widget", "action": "remove", "index": 1}))
            _drain(ws, 0.3)
            assert len(app.hub.intent["widgets"]) == before_len - 1

            # remove_many removes multiple selected widgets in one recompile
            before_len = len(app.hub.intent["widgets"])
            ws.send(json.dumps({"type": "edit_widget", "action": "remove_many", "indices": [0, 2, -1, 999]}))
            _drain(ws, 0.4)
            assert len(app.hub.intent["widgets"]) == before_len - 2
            comps = app.hub.compiled["components"]
            id_set = {c["id"] for c in comps}
            assert any(c.get("component") == "VisionHeader" for c in comps)
            for c in comps:
                for ch in c.get("children", []):
                    assert ch in id_set

            # 3. publish monitor mode -> editMode false in data model and broadcast
            ws.send(json.dumps({"type": "publish_monitor", "enabled": True}))
            msgs = _drain(ws, 0.6)
            assert any(m.get("type") == "monitor_state" and m.get("enabled") is True for m in msgs)
            assert app.hub.monitoring is True and app.hub.compiler.edit_mode is False
            assert app.hub.compiler.data["editMode"] is False

            # 4. HTTP upload same recipe bytes -> hot swap runtime while TCP server keeps listening
            raw = open(cfg["_resolved_project_file"], "rb").read()
            url = "http://127.0.0.1:%d/api/upload?filename=%s" % (
                ports["httpPort"], urllib.parse.quote("test_copy.improject"))
            req = urllib.request.Request(url, data=raw, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            assert body["ok"] is True and body["flowCount"] == 4
            new_rt = app.runtime
            assert new_rt is not rt and app.hub.runtime is new_rt
            assert comm_server_holder.runtime is new_rt and comm_server_holder.project is app.project
            assert new_rt.tcp_sender == comm.send_to_device
            assert app.hub.monitoring is False

            # TCP inject on swapped runtime triggers flow asynchronously without error
            comm.inject_text("weld_surface,trigger")
            deadline = time.time() + 10.0
            while time.time() < deadline and not new_rt.flow_running.values():
                time.sleep(0.05)
            new_rt.wait_idle(10.0)
        finally:
            ws.close()
    finally:
        app.stop()
        comm.stop()
        rt.close()
        if app.runtime is not rt:
            app.runtime.close()
