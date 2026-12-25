import json
import os
import socket
import time

import pytest

from indusmind.engine.comm import TcpCommServer
from indusmind.core.config import load_config
from indusmind.engine.importer import load_project
from indusmind.engine.kernel import Runtime
from indusmind.agent.llm_client import OpenAIClient
from indusmind.engine.operators import eval_expression


@pytest.fixture(scope="module")
def project_and_cfg():
    cfg = load_config()
    project = load_project(cfg["_resolved_project_file"])
    return project, cfg


def make_runtime(project, cfg, auto_trigger=False, debounce_ms=120):
    return Runtime(
        project,
        path_mappings=cfg["_resolved_mappings"],
        auto_queue_trigger=auto_trigger,
        trigger_debounce_ms=debounce_ms,
    )


def preset_next_image(rt, project, flow_name, prefix):
    flow = project.resolve_flow(flow_name)
    img_node = next(n for n in flow["nodes"] if project.operator_id(n) == "indusmind.image-load")
    raw = img_node["parameters"]["source_path"]["value"]
    local = rt.map_path(raw)
    files = sorted(f for f in os.listdir(local) if f.lower().endswith(".png"))
    matches = [i for i, f in enumerate(files) if f.startswith(prefix)]
    assert matches, "No image starting with %s in %s" % (prefix, local)
    st = rt.node_state.setdefault(img_node["id"], {})
    st["dir"] = local
    st["files"] = [os.path.join(local, f) for f in files]
    st["cursor"] = matches[0]


def find_node_output(rt, project, flow_name, op_id, port):
    flow = project.resolve_flow(flow_name)
    for n in flow["nodes"]:
        if project.operator_id(n) == op_id and port in rt.node_outputs.get(n["id"], {}):
            return rt.node_outputs[n["id"]][port]
    raise AssertionError("Output %s of %s not found in %s" % (port, op_id, flow_name))


def test_importer_manifest(project_and_cfg):
    project, _ = project_and_cfg
    assert len(project.flows) == 4
    assert sum(len(f["nodes"]) for f in project.flows) == 51
    ops = {project.operator_id(n) for f in project.flows for n in f["nodes"]}
    assert len(ops) == 14
    assert len(project.data_queues) == 3
    assert set(project.non_queue_triggered_flow_names()) == {"焊接面", "皇冠面", "外圆面"}

    m = project.manifest()
    assert m["projectId"] == project.id
    assert len(m["flows"]) == 4
    weld = next(f for f in m["flows"] if f["name"] == "焊接面")
    labels = [n["label"] for n in weld["nodes"]]
    assert any("图像源" in l for l in labels)
    img_node = next(n for n in weld["nodes"] if n["operator"] == "indusmind.image-load")
    assert "image" in img_node["outputPorts"]
    json.dumps(m, ensure_ascii=False)  # must be JSON serializable for LLM / UI


def test_expression_evaluator_lazy_if():
    assert eval_expression("if(<integer1> > 0, <integer2> * 100 / <integer1>, 0)", {"integer1": 0, "integer2": 5}) == 0
    assert eval_expression("if(<integer1> > 0, <integer2> * 100 / <integer1>, 0)", {"integer1": 4, "integer2": 3}) == 75.0
    assert eval_expression("<integer1> + 1", {"integer1": "ignored"}) == 1.0
    with pytest.raises(ValueError):
        eval_expression("__import__('os').system('echo bad')", {})


def test_station_flow_ok_and_ng(project_and_cfg):
    project, cfg = project_and_cfg
    rt = make_runtime(project, cfg)
    tx = []
    rt.tcp_sender = lambda dev, text: tx.append((dev, text))
    try:
        preset_next_image(rt, project, "焊接面", "OK_")
        summary = rt.run_flow("焊接面")
        assert summary["ok"] is True and summary["executedNodes"] == 10
        assert find_node_output(rt, project, "焊接面", "indusmind.region-display", "region_count") == 0
        assert find_node_output(rt, project, "焊接面", "indusmind.condition-check", "ok_ng") is True
        fmt = find_node_output(rt, project, "焊接面", "indusmind.format-text", "text")
        assert fmt == "焊接面结果:true,缺陷区域个数:0\r\n"
        assert "\\r\\n" not in fmt

        q = rt.queues["焊接面结果队列"]
        assert len(q) == 1
        assert q.read_row(1)["row"]["结果"] == fmt

        assert tx, "TCP sender should be invoked"
        assert tx[-1][1].startswith("焊接面结果:true,缺陷区域个数:0")
        assert tx[-1][1].endswith("\r\n")

        preset_next_image(rt, project, "焊接面", "NG_")
        summary = rt.run_flow("焊接面")
        assert summary["ok"] is True
        cnt = find_node_output(rt, project, "焊接面", "indusmind.region-display", "region_count")
        assert cnt >= 1
        assert find_node_output(rt, project, "焊接面", "indusmind.condition-check", "ok_ng") is False
        assert len(q) == 2
        assert "焊接面结果:false" in q.read_row(1)["row"]["结果"]
        assert find_node_output(rt, project, "焊接面", "indusmind.region-display", "image").shape[2] == 3

        # frame caching for HTTP serving
        rec = list(rt.node_traces[[n["id"] for n in project.resolve_flow("焊接面")["nodes"] if project.operator_id(n) == "indusmind.region-display"][0]])[-1]
        img_info = rec["outputs"]["image"]
        assert img_info["__type__"] == "image" and img_info["frameId"]
        jpg = rt.get_frame_jpeg(img_info["frameId"])
        assert jpg and jpg[:2] == b"\xff\xd8"  # JPEG SOI marker
    finally:
        rt.close()


def test_summary_flow_counters_and_rate(project_and_cfg):
    project, cfg = project_and_cfg
    rt = make_runtime(project, cfg)
    tx = []
    rt.tcp_sender = lambda dev, text: tx.append(text)
    try:
        for fname in ("焊接面", "皇冠面", "外圆面"):
            preset_next_image(rt, project, fname, "OK_")
            rt.run_flow(fname)

        s = rt.run_flow("三工位_结果汇总输出")
        assert s["ok"] is True and s["executedNodes"] == 21
        g = rt.snapshot_globals()
        assert g["ProductTotal"] == 1
        assert g["ProductOK"] == 1
        assert g["ProductNG"] == 0
        assert abs(g["ProductRate"] - 100.0) < 1e-6
        assert any("产品总计:总数=1,NG=0,OK=1,总合格率=100.00%" in t for t in tx)

        # One NG in weld station -> total 2, OK 1, NG 1, rate 50%
        preset_next_image(rt, project, "焊接面", "NG_")
        rt.run_flow("焊接面")
        rt.run_flow("三工位_结果汇总输出")
        g = rt.snapshot_globals()
        assert g["ProductTotal"] == 2
        assert g["ProductOK"] == 1
        assert g["ProductNG"] == 1
        assert abs(g["ProductRate"] - 50.0) < 1e-6
        assert any("产品总计:总数=2,NG=1,OK=1,总合格率=50.00%" in t for t in tx)
    finally:
        rt.close()


def test_queue_async_trigger_debounced(project_and_cfg):
    project, cfg = project_and_cfg
    rt = make_runtime(project, cfg, auto_trigger=True, debounce_ms=100)
    try:
        for fname in ("焊接面", "皇冠面", "外圆面"):
            preset_next_image(rt, project, fname, "OK_")
            rt.run_flow(fname)
        assert rt.wait_idle(timeout=8.0) is True
        summary_fid = project.resolve_flow("三工位_结果汇总输出")["id"]
        assert rt.run_count_by_flow.get(summary_fid, 0) >= 1
        assert rt.globals_get("ProductTotal") >= 1
    finally:
        rt.close()


def _recv_until(sock, predicate, timeout=8.0):
    deadline = time.time() + timeout
    buf = b""
    sock.settimeout(0.5)
    while time.time() < deadline:
        if b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            text = line.decode("utf-8", errors="replace").strip()
            if predicate(text):
                return text
            continue
        try:
            chunk = sock.recv(4096)
        except socket.timeout:
            continue
        if not chunk:
            break
        buf += chunk
    raise AssertionError("Timed out waiting for matching TCP line; leftover=%r" % buf)


def test_tcp_end_to_end_trigger_and_response(project_and_cfg):
    project, cfg = project_and_cfg
    rt = make_runtime(project, cfg, auto_trigger=True, debounce_ms=80)
    srv = TcpCommServer(project, rt, host="127.0.0.1", port=0)
    port = srv.start()
    try:
        assert port > 0
        with socket.create_connection(("127.0.0.1", port), timeout=3.0) as client:
            time.sleep(0.1)  # allow server handler registration
            client.sendall("weld_surface,trigger\r\n".encode("utf-8"))
            line = _recv_until(client, lambda t: "焊接面结果:" in t)
            assert line.startswith("焊接面结果:")
            q = rt.queues["焊接面结果队列"]
            assert len(q) == 1

            # all,trigger -> 3 stations + summary flow output
            client.sendall("all,trigger\r\n".encode("utf-8"))
            summary_line = _recv_until(client, lambda t: "产品总计:" in t, timeout=15.0)
            assert "总数=" in summary_line and "总合格率=" in summary_line

            # unrelated text must not crash server
            client.sendall("unknown,command\r\n".encode("utf-8"))
            assert srv._server is not None
    finally:
        srv.stop()
        rt.close()


def test_openai_compatible_client_mock():
    calls = []

    def fake_transport(url, headers, payload, timeout):
        calls.append((url, headers, payload))
        return {"choices": [{"message": {"role": "assistant", "content": "```json\n{\"layout\": \"grid\"}\n```"}}]}

    client = OpenAIClient(
        base_url="http://localhost:11434/v1/",
        api_key="sk-test",
        model="qwen-test",
        transport=fake_transport,
    )
    out = client.chat_json([{"role": "user", "content": "hello"}])
    assert out == {"layout": "grid"}
    url, headers, payload = calls[0]
    assert url == "http://localhost:11434/v1/chat/completions"
    assert headers["Authorization"] == "Bearer sk-test"
    assert payload["model"] == "qwen-test"
    assert payload["messages"][0]["content"] == "hello"


def test_image_widget_defect_count_uses_flow_stats(project_and_cfg):
    from indusmind.a2ui.compiler import IntentCompiler

    project, cfg = project_and_cfg
    rt = make_runtime(project, cfg)
    rt.tcp_sender = lambda dev, text: None
    try:
        preset_next_image(rt, project, "焊接面", "OK_")
        rt.run_flow("焊接面")
        widgets = [
            {"type": "image", "flow": "焊接面", "node": "图像源1号", "title": "原图"},
            {"type": "image", "flow": "焊接面", "node": "二值化1号", "badgeNode": "区域显示1号", "title": "二值化"},
        ]
        ic = IntentCompiler(project, rt)
        ic.compile({"title": "t", "widgets": widgets})
        d = ic.build_data()
        for v in d["images"].values():
            assert v["statusLabel"].startswith("缺陷数 0 · ")
            assert v["okNg"] is True

        preset_next_image(rt, project, "焊接面", "NG_")
        rt.run_flow("焊接面")
        expected_cnt = find_node_output(rt, project, "焊接面", "indusmind.region-display", "region_count")
        assert expected_cnt >= 1
        d2 = ic.build_data()
        for v in d2["images"].values():
            assert v["statusLabel"].startswith("缺陷数 %s · " % expected_cnt)
            assert v["okNg"] is False
            assert len(v["overlays"]) > 0
    finally:
        rt.close()


def test_compute_default_boxes_symmetric_horizontal_margins():
    from indusmind.a2ui.compiler import BOARD_W, BOX_MARGIN_X, compute_default_boxes

    widgets = (
        [{"type": "flowControls"}]
        + [{"type": "metric"} for _ in range(4)]
        + [{"type": "image"} for _ in range(3)]
        + [{"type": "trend"}, {"type": "commLog"}]
    )
    boxes = compute_default_boxes(widgets)
    rows = {}
    for b in boxes:
        rows.setdefault(b["y"], []).append(b)
    for row in rows.values():
        row.sort(key=lambda b: b["x"])
        assert row[0]["x"] == BOX_MARGIN_X
        assert BOARD_W - (row[-1]["x"] + row[-1]["w"]) == BOX_MARGIN_X
