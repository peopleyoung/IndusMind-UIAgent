import json
import time

from websockets.sync.client import connect as ws_connect

from indusmind.core.config import load_config
from indusmind.engine.importer import load_project
from indusmind.engine.kernel import Runtime
from indusmind.server import BackendApp


def _wait_for(pred, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return False


def _recv_type(ws, mtype, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        msg = json.loads(ws.recv(timeout=max(0.05, deadline - time.time())))
        if msg.get("type") == mtype:
            return msg
    raise AssertionError("message type %s not received" % mtype)


def test_chat_history_persistence_and_clear(tmpdir):
    cfg = load_config()
    project = load_project(cfg["_resolved_project_file"])
    hist_path = str(tmpdir.join("chat_history.json"))

    rt = Runtime(project, path_mappings=cfg["_resolved_mappings"], auto_queue_trigger=False)
    app = BackendApp(project, rt, http_port=0, ws_port=0, chat_history_file=hist_path)
    ports = app.start()
    try:
        def echo_handler(text, hub, emit):
            emit("回复:" + text)
            return "回复:" + text

        app.hub.chat_handler = echo_handler

        ws = ws_connect("ws://127.0.0.1:%d" % ports["wsPort"], open_timeout=5)
        try:
            first_init = _recv_type(ws, "chat_history")
            assert first_init["messages"] == []

            ws.send(json.dumps({"type": "chat", "text": "持久化第一条", "chatId": "h-1"}))
            done = _recv_type(ws, "chat_done")
            assert done["text"] == "回复:持久化第一条"
            assert _wait_for(lambda: len(app.hub.get_chat_history()) == 2)
        finally:
            ws.close()

        # New WS connection (page refresh) receives recorded user + bot history
        ws2 = ws_connect("ws://127.0.0.1:%d" % ports["wsPort"], open_timeout=5)
        try:
            snap = _recv_type(ws2, "chat_history")["messages"]
            assert [m["role"] for m in snap] == ["user", "bot"]
            assert snap[0]["text"] == "持久化第一条"
            assert snap[1]["text"] == "回复:持久化第一条"
        finally:
            ws2.close()
    finally:
        app.stop()
        rt.close()

    # Simulate backend restart: fresh Runtime/App with same history file restores from disk
    with open(hist_path, encoding="utf-8") as f:
        disk_data = json.load(f)
    assert disk_data["version"] == 1 and len(disk_data["messages"]) == 2

    rt2 = Runtime(project, path_mappings=cfg["_resolved_mappings"], auto_queue_trigger=False)
    app2 = BackendApp(project, rt2, http_port=0, ws_port=0, chat_history_file=hist_path)
    ports2 = app2.start()
    try:
        assert len(app2.hub.get_chat_history()) == 2
        ws3 = ws_connect("ws://127.0.0.1:%d" % ports2["wsPort"], open_timeout=5)
        try:
            snap3 = _recv_type(ws3, "chat_history")["messages"]
            assert snap3[0]["text"] == "持久化第一条"
            ws3.send(json.dumps({"type": "clear_chat"}))
            cleared = _recv_type(ws3, "chat_history")["messages"]
            assert cleared == []
            assert app2.hub.get_chat_history() == []
        finally:
            ws3.close()
    finally:
        app2.stop()
        rt2.close()

    rt3 = Runtime(project, path_mappings=cfg["_resolved_mappings"], auto_queue_trigger=False)
    app3 = BackendApp(project, rt3, http_port=0, ws_port=0, chat_history_file=hist_path)
    try:
        assert app3.hub.get_chat_history() == []
    finally:
        app3.stop()
        rt3.close()
