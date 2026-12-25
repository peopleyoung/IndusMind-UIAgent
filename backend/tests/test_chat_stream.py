import json
import time

from websockets.sync.client import connect as ws_connect

from indusmind.core.config import load_config
from indusmind.engine.importer import load_project
from indusmind.engine.kernel import Runtime
from indusmind.agent.layout_agent import extract_reply_prefix, generate_layout_intent_stream
from indusmind.agent.llm_client import OpenAIClient
from indusmind.server import BackendApp


def test_openai_client_chat_stream_sse():
    sse_lines = [
        b"data: {\"choices\":[{\"delta\":{\"role\":\"assistant\"}}]}\n",
        b"\n",
        b": keep-alive\n",
        b"data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"thinking...\"}}]}\n",
        'data: {"choices":[{"delta":{"content":"你好"}}]}\n'.encode("utf-8"),
        'data: {"choices":[{"delta":{"content":"，世界"}}]}\n'.encode("utf-8"),
        b"data: [DONE]\n",
        'data: {"choices":[{"delta":{"content":"ignored"}}]}\n'.encode("utf-8"),
    ]
    captured = {}

    def fake_stream_transport(url, headers, payload, timeout):
        captured["payload"] = payload
        captured["url"] = url
        return iter(sse_lines)

    deltas, reasoning = [], []
    client = OpenAIClient(base_url="http://fake/v1", api_key="k", model="m",
                          stream_transport=fake_stream_transport)
    full = client.chat_stream([{"role": "user", "content": "hi"}],
                              on_delta=deltas.append, on_reasoning=reasoning.append)
    assert full == "你好，世界"
    assert deltas == ["你好", "，世界"]
    assert reasoning == ["thinking..."]
    assert captured["payload"]["stream"] is True
    assert captured["url"] == "http://fake/v1/chat/completions"


def test_extract_reply_prefix_incremental():
    assert extract_reply_prefix("") == ""
    assert extract_reply_prefix("<think>思考中") == ""
    assert extract_reply_prefix('<think>想</think>{"reply": "好的，') == "好的，"
    assert extract_reply_prefix('{"reply": "左边大图\\n右边') == "左边大图\n右边"
    assert extract_reply_prefix('{"reply": "第一行", "title": "x"}') == "第一行"

    raw = json.dumps({"reply": "左边大图，右边放\"二值化\"图"}, ensure_ascii=True)
    acc = ""
    last = ""
    for i in range(1, len(raw) + 1):
        cur = extract_reply_prefix(raw[:i])
        assert cur.startswith(last)
        assert "\ud800" not in cur and "\udfff" not in cur or all(
            not (0xD800 <= ord(c) <= 0xDFFF) for c in cur
        )
        acc = cur
        last = cur
    assert acc == "左边大图，右边放\"二值化\"图"


def test_generate_layout_intent_stream_and_conversation():
    cfg = load_config()
    project = load_project(cfg["_resolved_project_file"])
    f = project.flow_by_name["外圆面"]
    bin_node = next(n for n in f["nodes"] if project.operator_id(n) == "indusmind.binarization")
    node_label = project.node_label(bin_node, f)

    obj = {
        "reply": "只看外圆面的二值化图，我把二值化节点放在画布上。",
        "title": "外圆面二值化",
        "widgets": [{"type": "image", "flow": "外圆面", "node": node_label}],
    }
    payload = json.dumps(obj, ensure_ascii=False)
    pieces = [payload[i:i + 9] for i in range(0, len(payload), 9)]

    class FakeClient(object):
        def chat_stream(self, messages, on_delta=None, temperature=0.2):
            out = []
            for p in pieces:
                on_delta(p)
                out.append(p)
            return "".join(out)

    deltas = []
    intent, reply_text = generate_layout_intent_stream(
        "只看二值化", project, FakeClient(), on_reply_delta=deltas.append
    )
    assert intent is not None and intent["title"] == "外圆面二值化"
    assert reply_text == obj["reply"]
    assert "".join(deltas) == reply_text

    chat_payload = json.dumps({"reply": "你好！我可以帮你编排视觉看板。", "title": "", "widgets": []}, ensure_ascii=False)
    cpieces = [chat_payload[i:i + 5] for i in range(0, len(chat_payload), 5)]

    class FakeChatClient(object):
        def chat_stream(self, messages, on_delta=None, temperature=0.2):
            for p in cpieces:
                on_delta(p)
            return chat_payload

    cdeltas = []
    c_intent, c_reply = generate_layout_intent_stream("你好", project, FakeChatClient(), on_reply_delta=cdeltas.append)
    assert c_intent is None
    assert c_reply == "你好！我可以帮你编排视觉看板。"
    assert "".join(cdeltas) == c_reply


def test_ws_chat_stream_messages():
    cfg = load_config()
    project = load_project(cfg["_resolved_project_file"])
    rt = Runtime(project, path_mappings=cfg["_resolved_mappings"], auto_queue_trigger=False)
    app = BackendApp(project, rt, http_port=0, ws_port=0)
    ports = app.start()

    def streaming_handler(text, hub, emit):
        emit("正在分析")
        time.sleep(0.05)
        emit("并生成布局")
        return "正在分析并生成布局\n已应用布局：《测试》共 1 个组件"

    app.hub.chat_handler = streaming_handler
    try:
        ws = ws_connect("ws://127.0.0.1:%d" % ports["wsPort"], open_timeout=5)
        try:
            while True:
                try:
                    ws.recv(timeout=0.2)
                except TimeoutError:
                    break
            ws.send(json.dumps({"type": "chat", "text": "测试流式", "chatId": "c-test-1"}))
            deltas, done_text = [], None
            deadline = time.time() + 5
            while time.time() < deadline and done_text is None:
                msg = json.loads(ws.recv(timeout=5))
                if msg.get("type") == "chat_delta" and msg.get("chatId") == "c-test-1":
                    deltas.append(msg["delta"])
                elif msg.get("type") == "chat_done" and msg.get("chatId") == "c-test-1":
                    done_text = msg["text"]
            assert deltas == ["正在分析", "并生成布局"]
            assert done_text and done_text.startswith("正在分析并生成布局")

            def failing_handler(text, hub, emit):
                emit("半截")
                raise ValueError("boom")

            app.hub.chat_handler = failing_handler
            ws.send(json.dumps({"type": "chat", "text": "触发错误", "chatId": "c-err"}))
            err_done = None
            deadline = time.time() + 5
            while time.time() < deadline and err_done is None:
                msg = json.loads(ws.recv(timeout=5))
                if msg.get("type") == "chat_done" and msg.get("chatId") == "c-err":
                    err_done = msg
            assert err_done is not None and err_done.get("error") is True and "boom" in err_done["text"]
        finally:
            ws.close()
    finally:
        app.stop()
        rt.close()
