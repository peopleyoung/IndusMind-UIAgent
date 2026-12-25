import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time

import pytest
from websockets.sync.client import connect as ws_connect

from indusmind.engine.comm import TcpCommServer
from indusmind.core.config import load_config
from indusmind.engine.importer import load_project
from indusmind.engine.kernel import Runtime
from indusmind.agent.layout_agent import generate_layout_intent, normalize_intent
from indusmind.agent.llm_client import OpenAIClient
from indusmind.server import BackendApp


FAKE_INTENT = {
    "title": "只看外圆面与合格率",
    "widgets": [
        {"type": "flowControls", "flows": ["外圆面", "不存在的流程"], "showTcp": True},
        {"type": "image", "flow": "外圆面", "node": "区域显示1号", "title": "外圆面叠加图"},
        {"type": "image", "flow": "外圆面", "node": "二值化1号", "title": "外圆面二值化中间产物"},
        {"type": "okNg", "flow": "外圆面", "node": "不存在的节点", "label": "应被剔除"},
        {"type": "metric", "source": "global", "name": "ProductRate", "label": "合格率", "unit": "%", "decimals": 2},
        {"type": "trend", "metric": "ProductRate", "title": "合格率走势", "unit": "%"},
        {"type": "paramPanel", "flow": "外圆面", "node": "二值化1号", "params": ["method", "offset"]},
    ],
}


class _FakeOpenAIHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        self.server.last_request = {"path": self.path, "auth": self.headers.get("Authorization"), "body": body}
        reply = {
            "id": "chatcmpl-test", "object": "chat.completion", "created": 1, "model": body.get("model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "```json\n" + json.dumps(FAKE_INTENT, ensure_ascii=False) + "\n```"}, "finish_reason": "stop"}],
        }
        data = json.dumps(reply, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_generate_and_normalize_intent_offline():
    cfg = load_config()
    project = load_project(cfg["_resolved_project_file"])

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeOpenAIHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = "http://127.0.0.1:%d/v1" % srv.server_address[1]
        client = OpenAIClient(base_url=base, api_key="sk-local-test", model="local-llm")
        intent = generate_layout_intent("只看外圆面的原图和二值化，加上合格率趋势", project, client)
        assert intent["title"] == "只看外圆面与合格率"
        types = [w["type"] for w in intent["widgets"]]
        # bogus okNg node removed, bogus flow filtered out
        assert "okNg" not in types
        assert types.count("image") == 2
        assert intent["widgets"][0]["flows"] == ["外圆面"]

        comp = normalize_intent(FAKE_INTENT, project)
        from indusmind.a2ui.compiler import IntentCompiler
        rt = Runtime(project, path_mappings=cfg["_resolved_mappings"])
        try:
            compiled = IntentCompiler(project, rt).compile(comp)
            op_types = {c["component"] for c in compiled["components"]}
            assert {"VisionImageView", "MetricCard", "TrendChart", "TextField", "Button"} <= op_types
        finally:
            rt.close()

        req = srv.last_request
        assert req["path"] == "/v1/chat/completions"
        assert req["auth"] == "Bearer sk-local-test"
        assert req["body"]["model"] == "local-llm"
    finally:
        srv.shutdown()
        srv.server_close()


def test_chat_layout_roundtrip_via_websocket():
    cfg = load_config()
    project = load_project(cfg["_resolved_project_file"])
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeOpenAIHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    rt = Runtime(project, path_mappings=cfg["_resolved_mappings"], auto_queue_trigger=False)
    app = BackendApp(project, rt, http_port=0, ws_port=0)
    ports = app.start()
    base = "http://127.0.0.1:%d/v1" % srv.server_address[1]

    def chat_handler(text, hub):
        client = OpenAIClient(base_url=base, api_key="sk-test", model="mock-model")
        intent = generate_layout_intent(text, hub.project, client, current_intent=hub.intent)
        hub.apply_intent(intent)
        return "OK layout applied: " + intent["title"]

    app.hub.chat_handler = chat_handler
    try:
        ws = ws_connect("ws://127.0.0.1:%d" % ports["wsPort"], open_timeout=5)
        try:
            # drain initial batch
            while True:
                try:
                    ws.recv(timeout=0.3)
                except TimeoutError:
                    break

            ws.send(json.dumps({"type": "chat", "text": "帮我画一个只看外圆面二值化图和合格率的界面"}))
            deadline = time.time() + 10.0
            saw_create, saw_reply, saw_img_title = False, False, False
            while time.time() < deadline and not (saw_create and saw_reply):
                msg = json.loads(ws.recv(timeout=10))
                if msg.get("type") == "chat_reply":
                    assert "OK layout applied" in msg["text"]
                    saw_reply = True
                if msg.get("type") == "a2ui":
                    for m in msg["messages"]:
                        if "createSurface" in m:
                            saw_create = True
                        uc = m.get("updateComponents")
                        if uc:
                            for c in uc["components"]:
                                if c.get("component") == "VisionImageView" and c.get("title") == "外圆面二值化中间产物":
                                    saw_img_title = True
            assert saw_create and saw_reply and saw_img_title
            assert app.hub.intent["title"] == "只看外圆面与合格率"
        finally:
            ws.close()
    finally:
        app.stop()
        rt.close()
        srv.shutdown()
        srv.server_close()
