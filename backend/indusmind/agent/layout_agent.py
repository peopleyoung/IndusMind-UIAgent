"""Natural-language layout agent: OpenAI-compatible LLM -> validated Widget Intent -> A2UI.

We deliberately ask the LLM for our compact visualization intent (domain widgets
referencing flow/node labels) instead of raw A2UI component trees. The intent is
deterministically validated and compiled into A2UI v1.0 components by IntentCompiler.
"""

from ..a2ui.compiler import _node_by_id
from .llm_client import OpenAIError, parse_json_text, strip_think

WIDGET_SPEC_TEXT = """可用的 widget 类型（intent JSON: {"title": "看板标题", "widgets": [...]}）：

1. {"type": "flowControls", "flows": ["焊接面", ...], "showTcp": true}
   顶部运行控制栏：按流程名触发运行按钮 + TCP 模拟指令输入。
2. {"type": "stationCard", "flow": "焊接面", "title": "焊接面", "queue": "焊接面结果队列"}
   工位综合卡片：区域显示叠加图 + OK/NG 徽标 + 结果队列最新记录表。
3. {"type": "image", "flow": "焊接面", "node": "区域显示1号", "title": "标题（可选）", "badgeNode": "条件判断2号（可选，用于右上角OK/NG灯）"}
   单独显示某节点的图像输出。node 填节点中文显示名（label）、customName 或节点 id；若想看原始二值化图/灰度图，填对应节点的 node 名（例如 "二值化1号"、"转灰度"）。
4. {"type": "okNg", "flow": "焊接面", "node": "条件判断2号", "label": "焊接面判定（可选）"}
   大号 OK/NG 状态徽标。node 也可指 connected-components 输出的 ok_ng 之外布尔节点；默认读 ok_ng 或 result 端口。
5. {"type": "metric", "source": "global", "name": "ProductRate", "label": "总合格率", "unit": "%", "decimals": 2}
   指标卡。读全局变量时 source="global", name 只能是 ProductTotal / ProductOK / ProductNG / ProductRate（以及条件判断输出等全局值）。
   读节点数值输出时：{"type": "metric", "flow": "焊接面", "node": "区域显示1号", "port": "region_count", "label": "焊接面缺陷数", "unit": "个", "decimals": 0}
6. {"type": "trend", "metric": "ProductRate", "title": "总合格率趋势", "unit": "%"}
   趋势折线图。metric 默认 "ProductRate"；若要看某工位缺陷数趋势用 {"type": "trend", "metric": "regionCount", "flow": "焊接面", "node": "区域显示1号", "title": "焊接面缺陷数趋势", "unit": "个"}。
7. {"type": "queueTable", "queue": "焊接面结果队列", "title": "标题（可选）", "limit": 8}
   队列记录表。queue 必须是实际队列名。
8. {"type": "paramPanel", "flow": "焊接面", "node": "二值化1号", "params": ["method", "offset", "threshold"]}
   节点参数在线调节面板（TextField + 应用按钮，本地 functionCall 生效）。params 填该节点实际参数名子集，省略则取前4个参数。
9. {"type": "commLog", "title": "通信日志"}
   TCP 收发日志控制台。
"""


def build_manifest_digest(project):
    lines = []
    lines.append("项目中的流程（flow 名称）：")
    for f in project.flows:
        lines.append("- %s (%d 节点)" % (f["name"], len(f["nodes"])))
    lines.append("\n关键节点（label 可直接填进 widget.node）：")
    for f in project.flows:
        lines.append("[%s]" % f["name"])
        for n in f["nodes"]:
            op_id = project.operator_id(n)
            lbl = project.node_label(n, f)
            params = n.get("parameters", {})
            if op_id in ("indusmind.send-data", "indusmind.receive-data"):
                extra = params.get("output_type", {}).get("value", params.get("source", {}).get("value", ""))
                lines.append("  %s | %s | %s" % (lbl, op_id, extra))
            elif op_id in ("indusmind.region-display", "indusmind.binarization", "indusmind.to-gray",
                           "indusmind.condition-check", "indusmind.connected-components",
                           "indusmind.select-shape", "indusmind.image-load"):
                out_hint = {
                    "indusmind.region-display": "image, region_count",
                    "indusmind.binarization": "image (二值图)",
                    "indusmind.to-gray": "image (灰度图)",
                    "indusmind.condition-check": "ok_ng (bool)",
                    "indusmind.connected-components": "image, region_count",
                    "indusmind.select-shape": "selected_regions",
                    "indusmind.image-load": "image (原图)",
                }.get(op_id, "")
                pnames = ",".join(k for k in params.keys() if k not in
                                  ("font_size", "opacity", "text_x", "text_y", "result_text", "ng_color", "ok_color"))[:120]
                lines.append("  %s | %s | 输出: %s | 参数: %s" % (lbl, op_id, out_hint, pnames))
    lines.append("\n数据队列 (queue 名称)：" + "、".join(q["name"] for q in project.data_queues))
    lines.append("全局变量 (name)：ProductTotal(int), ProductOK(int), ProductNG(int), ProductRate(float,合格率%)")
    lines.append("常用 TCP 指令示例：weld_surface,trigger（焊接面）、crown_surface,trigger（皇冠面）、outer_surface,trigger（外圆面）、all,trigger（全部）")
    return "\n".join(lines)


def build_system_prompt(project):
    return (
        "你是工业视觉检测平台的 UI 布局编排助手。用户用自然语言描述想看的节点输入、输出、中间产物、统计指标或交互面板，"
        "你需要输出一个 JSON 对象（不要输出多余解释），结构为 "
        "{\"reply\": \"给用户看的1~2句简短自然的中文说明，说明你理解的需求与布局思路，不要出现JSON字段名\", \"title\": \"...\", \"widgets\": [...]}。"
        "reply 字段必须放在 JSON 的第一个键，widgets 中元素从下述类型中组合。\n\n"
        + WIDGET_SPEC_TEXT
        + "\n\n当前配方信息如下：\n"
        + build_manifest_digest(project)
        + "\n\n规则：\n"
        "- 严格使用上述 widget type 和字段名；node 必须填上面列出的真实节点 label（如 区域显示1号、二值化1号），不要编造。\n"
        "- flow 必须填流程名（焊接面 / 皇冠面 / 外圆面 / 三工位_结果汇总输出）。\n"
        "- 默认布局之外用户要求“重新设计/只看XX”时，只保留符合用户意图的 widget；用户要求“在原有基础上加...”时保留合理原有内容并追加。\n"
        "- 画布逻辑尺寸为 1600×900（左上角 0,0）。默认只需给可选 span（3=四分之一，4=三分之一，6=半行，8=三分之二，12=整行），系统会自动整齐排版。\n"
        "- 若用户明确描述位置关系（如“左边大图右边上下两个小图”、“把指标放最上面一排”），请为每个 widget 直接给出可选 box：{\"x\":x,\"y\":y,\"w\":宽,\"h\":高}（逻辑像素），所有组件都要给 box、互不重叠、四周留约 24px 边距、卡片间距约 16px；参考尺寸：整行控制栏 1552×120，大图 760~1000×460~560，普通图像 460~500×340~420，指标卡 240~360×110~130，趋势/日志 450~750×230~300，工位卡 490×400。\n"
        "- 同一个 widget 里需要图像+徽标时优先 stationCard 或 image(badgeNode)。widgets 总数建议 1~20 个。\n"
        "- 若用户只是打招呼、提问能力或闲聊而不需要修改布局（如“你好”“你能做什么”），正常在 reply 中友好回答，并返回 \"widgets\": []。\n"
        "- 只输出 JSON，第一个键必须是 reply。"
    )


def normalize_intent(raw, project):
    if not isinstance(raw, dict):
        raise ValueError("LLM 返回不是 JSON 对象")
    widgets_in = raw.get("widgets")
    if not isinstance(widgets_in, list) or not widgets_in:
        raise ValueError("LLM 返回缺少非空 widgets 数组")

    allowed_types = {"flowControls", "stationCard", "image", "okNg", "metric", "trend", "queueTable", "paramPanel", "commLog"}
    flow_names = [f["name"] for f in project.flows]
    queue_names = [q["name"] for q in project.data_queues]
    clean_widgets = []

    for w in widgets_in[:24]:
        if not isinstance(w, dict) or w.get("type") not in allowed_types:
            continue
        cw = {"type": w["type"]}
        t = cw["type"]
        if t == "flowControls":
            flows = [f for f in (w.get("flows") or []) if f in flow_names] or flow_names[:3]
            cw["flows"] = flows[:4]
            cw["showTcp"] = bool(w.get("showTcp", True))
        elif t == "stationCard":
            fname = w.get("flow") if w.get("flow") in flow_names else flow_names[0]
            cw["flow"] = fname
            cw["title"] = str(w.get("title") or fname)[:40]
            q = w.get("queue")
            cw["queue"] = q if q in queue_names else (queue_names[0] if queue_names else None)
        elif t == "image":
            fname = w.get("flow") if w.get("flow") in flow_names else flow_names[0]
            cw["flow"] = fname
            n = _node_by_id(project, fname, w.get("node")) if w.get("node") else None
            if n is None:
                fl = project.resolve_flow(fname)
                n = next((x for x in fl["nodes"] if project.operator_id(x) == "indusmind.region-display"), None)
            if n is None:
                continue
            cw["node"] = n["id"]
            cw["title"] = str(w.get("title") or project.node_label(n, project.resolve_flow(fname)))[:40]
            bn = _node_by_id(project, fname, w.get("badgeNode")) if w.get("badgeNode") else None
            if bn is not None:
                cw["badgeNode"] = bn["id"]
        elif t == "okNg":
            fname = w.get("flow") if w.get("flow") in flow_names else flow_names[0]
            cw["flow"] = fname
            n = _node_by_id(project, fname, w.get("node"))
            if n is None:
                continue
            cw["node"] = n["id"]
            cw["port"] = str(w.get("port") or "ok_ng")
            cw["label"] = str(w.get("label") or project.node_label(n))[:30]
        elif t == "metric":
            cw["label"] = str(w.get("label") or w.get("name") or w.get("port") or "指标")[:30]
            cw["unit"] = str(w.get("unit") or "")[:10]
            try:
                cw["decimals"] = max(0, min(4, int(w.get("decimals", 0 if "Rate" not in str(w.get("name", "")) else 2))))
            except (TypeError, ValueError):
                cw["decimals"] = 0
            if w.get("source") == "global" or w.get("name") in ("ProductTotal", "ProductOK", "ProductNG", "ProductRate"):
                cw["source"] = "global"
                cw["name"] = w.get("name") if w.get("name") in ("ProductTotal", "ProductOK", "ProductNG", "ProductRate") else "ProductRate"
            else:
                fname = w.get("flow") if w.get("flow") in flow_names else flow_names[0]
                n = _node_by_id(project, fname, w.get("node"))
                if n is None:
                    continue
                cw["flow"] = fname
                cw["node"] = n["id"]
                cw["port"] = str(w.get("port") or "region_count")
        elif t == "trend":
            if w.get("metric") == "regionCount":
                fname = w.get("flow") if w.get("flow") in flow_names else flow_names[0]
                n = _node_by_id(project, fname, w.get("node"))
                if n is not None:
                    cw["metric"] = "regionCount"
                    cw["flow"] = fname
                    cw["node"] = n["id"]
                else:
                    cw["metric"] = "ProductRate"
            else:
                cw["metric"] = "ProductRate"
            cw["title"] = str(w.get("title") or "趋势")[:40]
            cw["unit"] = str(w.get("unit") or "%")[:10]
        elif t == "queueTable":
            q = w.get("queue")
            if q not in queue_names:
                if not queue_names:
                    continue
                q = queue_names[0]
            cw["queue"] = q
            cw["title"] = str(w.get("title") or q)[:40]
            try:
                cw["limit"] = max(3, min(30, int(w.get("limit", 8))))
            except (TypeError, ValueError):
                cw["limit"] = 8
        elif t == "paramPanel":
            n = _node_by_id(project, w.get("flow") if w.get("flow") in flow_names else None, w.get("node"))
            if n is None:
                continue
            cw["node"] = n["id"]
            if w.get("flow") in flow_names:
                cw["flow"] = w.get("flow")
            if isinstance(w.get("params"), list):
                cw["params"] = [str(k) for k in w["params"][:8]]
        elif t == "commLog":
            cw["title"] = str(w.get("title") or "通信日志")[:40]
        if w.get("span") is not None:
            try:
                cw["span"] = max(2, min(12, int(w.get("span"))))
            except (TypeError, ValueError):
                pass
        b = w.get("box")
        if isinstance(b, dict):
            try:
                bw = max(160.0, min(1600.0, float(b.get("w"))))
                bh = max(80.0, min(900.0, float(b.get("h"))))
                bx = max(0.0, min(1600.0 - bw, float(b.get("x"))))
                by = max(0.0, min(900.0 - bh, float(b.get("y"))))
                cw["box"] = {"x": int(round(bx)), "y": int(round(by)), "w": int(round(bw)), "h": int(round(bh))}
            except (TypeError, ValueError):
                pass
        clean_widgets.append(cw)

    if not clean_widgets:
        raise ValueError("LLM 生成的 widgets 均未通过配方校验（可能是节点名/流程名不匹配）")
    title = str(raw.get("title") or "自定义视觉看板")[:60]
    return {"surfaceId": "vision-main", "title": title, "widgets": clean_widgets}


def describe_intent(intent):
    type_zh = {
        "flowControls": "运行控制栏", "stationCard": "工位综合卡", "image": "节点图像",
        "okNg": "OK/NG 徽标", "metric": "指标卡", "trend": "趋势图",
        "queueTable": "队列记录表", "paramPanel": "参数面板", "commLog": "通信日志",
    }
    from collections import Counter
    c = Counter(w["type"] for w in intent.get("widgets", []))
    parts = ["%s×%d" % (type_zh.get(k, k), v) for k, v in c.items()]
    return "《%s》共 %d 个组件（%s）" % (intent["title"], len(intent["widgets"]), "、".join(parts))


def build_layout_messages(project, user_text, current_intent=None):
    messages = [{"role": "system", "content": build_system_prompt(project)}]
    if current_intent:
        # compact summary of current widgets so follow-up "add/remove X" works
        compact = {
            "title": current_intent.get("title"),
            "widgets": [{k: v for k, v in w.items() if k not in ("box", "z")} for w in current_intent.get("widgets", [])[:20]],
        }
        import json
        messages.append({"role": "system", "content": "当前看板布局 intent 如下（供增量修改参考）：\n" + json.dumps(compact, ensure_ascii=False)})
    messages.append({"role": "user", "content": user_text})
    return messages


def generate_layout_intent(user_text, project, client, current_intent=None):
    messages = build_layout_messages(project, user_text, current_intent)
    raw = client.chat_json(messages, temperature=0.2)
    return normalize_intent(raw, project)


def _safe_text(s):
    return s.encode("utf-8", errors="ignore").decode("utf-8")


def extract_reply_prefix(text):
    import re
    s = strip_think(text)
    s = re.sub(r"^\s*```(?:json)?\s*", "", s)
    m = re.search(r'"reply"\s*:\s*"', s)
    if not m:
        return ""
    i = m.end()
    n = len(s)
    out = []
    escapes = {'"': '"', '\\': '\\', '/': '/', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t'}
    while i < n:
        ch = s[i]
        if ch == '"':
            return _safe_text("".join(out))
        if ch == "\\":
            if i + 1 >= n:
                break
            esc = s[i + 1]
            if esc == "u":
                if i + 6 > n:
                    break
                hexs = s[i + 2:i + 6]
                try:
                    code = int(hexs, 16)
                except ValueError:
                    i += 6
                    continue
                if 0xD800 <= code <= 0xDBFF:
                    if i + 12 > n:
                        break
                    if s[i + 6:i + 8] == "\\u":
                        try:
                            lo = int(s[i + 8:i + 12], 16)
                        except ValueError:
                            lo = 0
                        if 0xDC00 <= lo <= 0xDFFF:
                            out.append(chr(0x10000 + ((code - 0xD800) << 10) + (lo - 0xDC00)))
                            i += 12
                            continue
                    break
                out.append(chr(code))
                i += 6
                continue
            out.append(escapes.get(esc, esc))
            i += 2
            continue
        out.append(ch)
        i += 1
    return _safe_text("".join(out))


def generate_layout_intent_stream(user_text, project, client, current_intent=None, on_reply_delta=None):
    messages = build_layout_messages(project, user_text, current_intent)
    buf = []
    last_emitted = [""]

    def on_delta(piece):
        buf.append(piece)
        if on_reply_delta is not None:
            cur = extract_reply_prefix("".join(buf))
            if len(cur) > len(last_emitted[0]) and cur.startswith(last_emitted[0]):
                delta = cur[len(last_emitted[0]):]
                last_emitted[0] = cur
                on_reply_delta(delta)

    full = client.chat_stream(messages, on_delta=on_delta, temperature=0.2)
    text = "".join(buf) or full or ""

    try:
        raw = parse_json_text(text)
    except OpenAIError:
        prose = strip_think(text)
        if not prose:
            raise OpenAIError("模型未返回有效内容，请重试")
        if on_reply_delta is not None and prose.startswith(last_emitted[0]) and len(prose) > len(last_emitted[0]):
            on_reply_delta(prose[len(last_emitted[0]):])
        return None, prose

    reply_text = str(raw.get("reply") or "").strip() if isinstance(raw, dict) else ""
    if isinstance(raw, dict) and isinstance(raw.get("widgets"), list) and raw["widgets"]:
        try:
            intent = normalize_intent(raw, project)
        except ValueError:
            intent = None
        if intent is not None:
            final_reply = reply_text or "已为你重新生成看板布局。"
            if on_reply_delta is not None and final_reply.startswith(last_emitted[0]) and len(final_reply) > len(last_emitted[0]):
                on_reply_delta(final_reply[len(last_emitted[0]):])
            return intent, final_reply

    final_reply = reply_text or "我理解了你的描述，但这次没有匹配到可用的节点组件，请尝试指定具体的流程或节点名称。"
    if on_reply_delta is not None and final_reply.startswith(last_emitted[0]) and len(final_reply) > len(last_emitted[0]):
        on_reply_delta(final_reply[len(last_emitted[0]):])
    return None, final_reply
