"""Compile visualization intents into A2UI v1.0 messages and data models.

Intent contract (shared by default layout, backend bridge, and the LLM agent):
  {surfaceId?, title?, widgets: [...]}
Widget types:
  flowControls, stationCard, image, okNg, metric, trend, queueTable, paramPanel, commLog
Compiled component props bind into the surface data model via {"@path": ...};
runtime updates only push updateDataModel without touching component layout.
"""

import os
import time

CATALOG_ID = "https://example.com/catalogs/indusmind-vision/v1.json"
SURFACE_ID = "vision-main"


def _node_by_id(project, flow_name, node_ref):
    if not node_ref:
        return None
    flow = project.resolve_flow(flow_name) if flow_name else None
    candidates = flow["nodes"] if flow else [n for f in project.flows for n in f["nodes"]]
    for n in candidates:
        if n["id"] == node_ref or project.node_label(n, flow) == node_ref or n.get("customName") == node_ref:
            return n
    for n in candidates:
        lbl = project.node_label(n, flow)
        if node_ref in lbl:
            return n
    return None


DEFAULT_SPANS = {
    "flowControls": 12, "stationCard": 4, "image": 4, "okNg": 3,
    "metric": 3, "trend": 6, "queueTable": 4, "paramPanel": 4, "commLog": 6,
}

BOARD_W = 1600
BOARD_H = 900
BOX_MARGIN_X = 24
BOX_TOP = 16
BOX_GAP = 14
BOX_MAX_BOTTOM = 884

# type -> (default height, min height)
BOX_HEIGHT_SPECS = {
    "flowControls": (136, 108), "stationCard": (430, 280), "image": (390, 200),
    "okNg": (120, 76), "metric": (112, 80), "trend": (250, 150),
    "queueTable": (250, 140), "paramPanel": (340, 200), "commLog": (250, 140),
}


def _widget_span(w):
    try:
        span = int(w.get("span")) if w.get("span") is not None else DEFAULT_SPANS.get(w.get("type"), 4)
    except (TypeError, ValueError):
        span = DEFAULT_SPANS.get(w.get("type"), 4)
    return max(2, min(12, span))


def default_box_size(w):
    span = _widget_span(w)
    inner_w = BOARD_W - 2 * BOX_MARGIN_X
    col_unit = (inner_w - 11 * BOX_GAP) / 12.0
    wpx = max(240.0, min(float(inner_w), span * col_unit + (span - 1) * BOX_GAP))
    dh, minh = BOX_HEIGHT_SPECS.get(w.get("type"), (240, 140))
    if w.get("type") == "image" and span < 6:
        dh = 360
    return wpx, dh, minh


def compute_default_boxes(widgets):
    """Shelf-pack widgets on the 1600x900 canvas; compress row heights if needed so all fit."""
    inner_right = BOARD_W - BOX_MARGIN_X
    shelves = []
    cur_shelf = []
    cur_x = float(BOX_MARGIN_X)
    for idx, w in enumerate(widgets):
        wpx, hpx, _ = default_box_size(w)
        if cur_shelf and cur_x + wpx > inner_right + 0.5:
            shelves.append(cur_shelf)
            cur_shelf = []
            cur_x = float(BOX_MARGIN_X)
        cur_shelf.append((idx, cur_x, wpx, hpx))
        cur_x += wpx + BOX_GAP
    if cur_shelf:
        shelves.append(cur_shelf)
    if not shelves:
        return []

    n_gaps = len(shelves) - 1
    avail_rows_h = max(100.0, float(BOX_MAX_BOTTOM - BOX_TOP - n_gaps * BOX_GAP))
    sum_max_h = sum(max(it[3] for it in sh) for sh in shelves)
    scale_h = min(1.0, avail_rows_h / sum_max_h) if sum_max_h > 0 else 1.0

    for floor in (70, 56, 44):
        out = [None] * len(widgets)
        cur_y = BOX_TOP
        for sh in shelves:
            sh_scaled = [max(floor, int(round(it[3] * scale_h))) for it in sh]
            row_h = max(sh_scaled)
            full_row = sh[-1][1] + sh[-1][2] >= inner_right - 24
            for pos, (idx, cx, wpx, _) in enumerate(sh):
                left = int(round(cx))
                right = inner_right if (full_row and pos == len(sh) - 1) else int(round(min(cx + wpx, inner_right)))
                out[idx] = {"x": left, "y": int(cur_y), "w": max(100, right - left), "h": int(row_h)}
            cur_y += row_h + BOX_GAP
        if cur_y - BOX_GAP <= BOARD_H - 8:
            return out
    return out


def ensure_boxes(widgets):
    defaults = compute_default_boxes(widgets)
    for idx, w in enumerate(widgets):
        b = w.get("box")
        ok = isinstance(b, dict) and all(isinstance(b.get(k), (int, float)) for k in ("x", "y", "w", "h")) and b["w"] >= 100 and b["h"] >= 60
        if not ok:
            w["box"] = defaults[idx]
        else:
            w["box"] = clamp_box(b["x"], b["y"], b["w"], b["h"])
        try:
            w["z"] = int(w.get("z")) if w.get("z") is not None else idx + 1
        except (TypeError, ValueError):
            w["z"] = idx + 1


def clamp_box(x, y, w, h, fallback=None):
    try:
        x, y, w, h = float(x), float(y), float(w), float(h)
    except (TypeError, ValueError):
        if fallback is not None:
            return dict(fallback)
        x, y, w, h = 40.0, 40.0, 400.0, 300.0
    w = max(160.0, min(float(BOARD_W), w))
    h = max(80.0, min(float(BOARD_H), h))
    x = max(0.0, min(float(BOARD_W) - w, x))
    y = max(0.0, min(float(BOARD_H) - h, y))
    return {"x": int(round(x)), "y": int(round(y)), "w": int(round(w)), "h": int(round(h))}


def widget_title(w):
    t = w.get("title") or w.get("label")
    if t:
        return t
    wt = w.get("type")
    return {
        "flowControls": "运行控制", "stationCard": w.get("flow") or "工位概览",
        "image": "节点图像", "okNg": "OK/NG 判定", "metric": w.get("name") or "指标",
        "trend": "指标趋势", "queueTable": w.get("queue") or "数据队列",
        "paramPanel": "参数调节", "commLog": "通信与运行日志",
    }.get(wt, str(wt or "组件"))


def default_intent(project):
    station_flows = list(project.non_queue_triggered_flow_names())[:3]
    if not station_flows:
        station_flows = [f["name"] for f in project.flows][:3]
    widgets = [{"type": "flowControls", "flows": station_flows, "showTcp": True}]
    for fname in station_flows:
        flow = project.resolve_flow(fname)
        disp = next((n for n in flow["nodes"] if project.operator_id(n) == "indusmind.region-display"), None)
        cond = next((n for n in flow["nodes"] if project.operator_id(n) == "indusmind.condition-check"), None)
        qname = next(
            (q["name"] for q in project.data_queues if q["name"].startswith(fname[:2]) or fname[:2] in q["name"]),
            project.data_queues[0]["name"] if project.data_queues else None,
        )
        widgets.append({
            "type": "stationCard",
            "flow": fname,
            "title": fname,
            "imageNode": project.node_label(disp, flow) if disp else None,
            "badgeNode": project.node_label(cond, flow) if cond else None,
            "queue": qname,
        })
    gnames = set(g.get("name") for g in project.global_variables)
    metric_defs = [
        ("ProductTotal", "累计产品总数", "件", 0),
        ("ProductOK", "累计 OK", "件", 0),
        ("ProductNG", "累计 NG", "件", 0),
        ("ProductRate", "总合格率", "%", 2),
    ]
    for mname, mlabel, munit, mdec in metric_defs:
        if not gnames or mname in gnames:
            widgets.append({"type": "metric", "source": "global", "name": mname, "label": mlabel, "unit": munit, "decimals": mdec})
    if not gnames and station_flows:
        widgets.append({"type": "metric", "flow": station_flows[0], "port": "region_count", "label": "缺陷数", "unit": "个", "decimals": 0})
    widgets.append({"type": "trend", "metric": "ProductRate", "title": "合格率趋势 (%)", "unit": "%"})
    widgets.append({"type": "commLog", "title": "通信与运行事件"})
    stem = os.path.splitext(os.path.basename(getattr(project, "source_path", "") or ""))[0]
    title = (stem + " · 实时看板") if stem else "视觉检测 · 实时看板"
    return {"surfaceId": SURFACE_ID, "title": title, "widgets": widgets}


class IntentCompiler(object):
    def __init__(self, project, runtime):
        self.project = project
        self.runtime = runtime
        self.history = {}
        self._trend_seen = {}
        self.comps = []
        self.data = {}
        self.bindings = {}
        self.surface_id = SURFACE_ID
        self.edit_mode = True
        self._counter = 0

    # ---------------- Compilation ----------------

    def compile(self, intent):
        self.surface_id = intent.get("surfaceId") or SURFACE_ID
        self.comps = []
        self.bindings = {}
        self.data = {
            "title": intent.get("title") or "视觉检测看板",
            "statusText": "引擎就绪 · 等待触发",
            "images": {}, "badges": {}, "cards": {}, "trends": {}, "tables": {},
            "logs": [], "controls": {"tcpCommand": "weld_surface,trigger", "params": {}},
        }

        self.data["editMode"] = self.edit_mode
        body_ids = []
        board_items = []
        widgets = intent.get("widgets", [])
        ensure_boxes(widgets)
        for idx, w in enumerate(widgets):
            cid = self.compile_widget(w)
            box = w["box"]
            span = _widget_span(w)
            body_ids.append(cid)
            board_items.append({
                "id": cid, "index": idx, "type": w.get("type"), "span": span,
                "x": box["x"], "y": box["y"], "w": box["w"], "h": box["h"],
                "z": w.get("z", idx + 1), "title": widget_title(w),
            })
        self.data["boardItems"] = board_items

        board_id = self._uid("board")
        header_id = self._uid("hdr")
        comps = [{"id": "root", "component": "Column", "children": [header_id, board_id], "align": "stretch"}]
        comps.extend([
            {"id": header_id, "component": "VisionHeader",
             "title": {"@path": "/title"},
             "statusText": {"@path": "/statusText"},
             "editMode": {"@path": "/editMode"}},
            {"id": board_id, "component": "VisionBoard", "children": body_ids,
             "boardItems": {"@path": "/boardItems"}, "editMode": {"@path": "/editMode"}},
        ])
        comps.extend(self.comps)
        return {
            "surfaceId": self.surface_id,
            "catalogId": CATALOG_ID,
            "components": comps,
            "dataModel": self.data,
        }

    def compile_widget(self, w):
        t = w.get("type")
        if t == "flowControls":
            return self._w_flow_controls(w)
        if t == "stationCard":
            return self._w_station_card(w)
        if t == "image":
            return self._w_image(w)
        if t == "okNg":
            return self._w_badge(w)
        if t == "metric":
            return self._w_metric(w)
        if t == "trend":
            return self._w_trend(w)
        if t == "queueTable":
            return self._w_queue_table(w)
        if t == "paramPanel":
            return self._w_param_panel(w)
        if t == "commLog":
            return self._w_comm_log(w)
        cid = self._uid("unknown")
        self.comps.append({"id": cid, "component": "Text", "text": "未知可视化组件: %s" % t, "variant": "caption"})
        return cid

    def _uid(self, prefix):
        self._counter += 1
        return "%s_%d" % (prefix, self._counter)

    def _row(self, children):
        rid = self._uid("row")
        self.comps.append({"id": rid, "component": "Row", "children": children, "align": "stretch"})
        return rid

    def _card_col(self, children, prefix="card", grow_ids=None):
        cid = self._uid(prefix)
        self.comps.append({"id": cid, "component": "VisionPanel", "children": children, "growIds": list(grow_ids or [])})
        return cid

    def _button(self, label, fn_name, args, variant=None):
        bid = self._uid("btn")
        tid = bid + "_t"
        self.comps.append({"id": tid, "component": "Text", "text": label})
        btn = {"id": bid, "component": "Button", "child": tid,
               "action": {"functionCall": {"@call": fn_name, "args": args}}}
        if variant:
            btn["variant"] = variant
        self.comps.append(btn)
        return bid

    def _w_flow_controls(self, w):
        flows = w.get("flows") or [f["name"] for f in self.project.flows]
        btns = [self._button("运行 " + fn, "runFlow", {"flowRef": fn}, "primary") for fn in flows]
        if "三工位_结果汇总输出" in self.project.flow_by_name and "三工位_结果汇总输出" not in flows:
            btns.append(self._button("运行结果汇总", "runFlow", {"flowRef": "三工位_结果汇总输出"}, None))
        children = [self._row(btns)]
        if w.get("showTcp", True):
            tf_id = self._uid("tctf")
            self.comps.append({"id": tf_id, "component": "TextField", "label": "TCP 模拟指令",
                               "value": {"@path": "/controls/tcpCommand"}, "variant": "shortText"})
            tcp_btn = self._button("发送 TCP 指令", "tcpTrigger", {"text": {"@path": "/controls/tcpCommand"}}, None)
            children.append(self._row([tf_id, tcp_btn]))
        return self._card_col(children, "ctrl")

    def _w_station_card(self, w):
        flow_name = w["flow"]
        flow = self.project.resolve_flow(flow_name)
        img_node = _node_by_id(self.project, flow_name, w.get("imageNode"))
        if img_node is None:
            img_node = next((n for n in flow["nodes"] if self.project.operator_id(n) == "indusmind.region-display"), None)
        badge_node = _node_by_id(self.project, flow_name, w.get("badgeNode"))
        if badge_node is None:
            badge_node = next((n for n in flow["nodes"] if self.project.operator_id(n) == "indusmind.condition-check"), None)

        items = []
        key = self._uid("img")
        self.data["images"][key] = {"src": "", "overlays": [], "okNg": True, "statusLabel": "等待运行"}
        icid = self._uid("imv")
        self.comps.append({
            "id": icid, "component": "VisionImageView", "title": w.get("title", flow_name),
            "src": {"@path": "/images/%s/src" % key},
            "overlays": {"@path": "/images/%s/overlays" % key},
            "okNg": {"@path": "/images/%s/okNg" % key},
            "statusLabel": {"@path": "/images/%s/statusLabel" % key},
        })
        self.bindings[key] = {"kind": "image", "node": img_node["id"] if img_node else None,
                              "badgeNode": badge_node["id"] if badge_node else None,
                              "countNode": self._count_node_id(flow_name), "flow": flow_name}
        items.append(icid)

        if badge_node is not None:
            bkey = self._uid("b")
            self.data["badges"][bkey] = {"ok": True, "label": flow_name}
            bcid = self._uid("bcomp")
            self.comps.append({"id": bcid, "component": "OkNgBadge",
                               "label": {"@path": "/badges/%s/label" % bkey},
                               "ok": {"@path": "/badges/%s/ok" % bkey}})
            self.bindings[bkey] = {"kind": "badge", "node": badge_node["id"], "port": "ok_ng"}
            items.append(bcid)

        qname = w.get("queue")
        if qname:
            qkey = self._uid("q")
            self.data["tables"][qkey] = {"columns": ["序号", "结果"], "rows": []}
            qcid = self._uid("qcomp")
            self.comps.append({"id": qcid, "component": "QueueTable", "title": qname,
                               "columns": {"@path": "/tables/%s/columns" % qkey},
                               "rows": {"@path": "/tables/%s/rows" % qkey}})
            self.bindings[qkey] = {"kind": "queue", "queue": qname, "limit": 3}
            items.append(qcid)
        grow_ids = [cid for cid in (icid, items[-1] if qname else None) if cid]
        return self._card_col(items, "st", grow_ids=grow_ids)

    def _w_image(self, w):
        flow_name = w.get("flow")
        n = _node_by_id(self.project, flow_name, w.get("node"))
        if flow_name and n is None:
            fl = self.project.resolve_flow(flow_name)
            n = next((x for x in fl["nodes"] if self.project.operator_id(x) == "indusmind.region-display"), None)
        badge_node = _node_by_id(self.project, flow_name, w.get("badgeNode")) if w.get("badgeNode") else None
        if badge_node is None and flow_name:
            fl = self.project.resolve_flow(flow_name)
            badge_node = next((x for x in fl["nodes"] if self.project.operator_id(x) == "indusmind.condition-check"), None)
        key = self._uid("im")
        self.data["images"][key] = {"src": "", "overlays": [], "okNg": True, "statusLabel": "等待运行"}
        cid = self._uid("imv")
        self.comps.append({
            "id": cid, "component": "VisionImageView", "title": w.get("title") or (self.project.node_label(n) if n else "图像"),
            "src": {"@path": "/images/%s/src" % key},
            "overlays": {"@path": "/images/%s/overlays" % key},
            "okNg": {"@path": "/images/%s/okNg" % key},
            "statusLabel": {"@path": "/images/%s/statusLabel" % key},
        })
        self.bindings[key] = {"kind": "image", "node": n["id"] if n else None,
                              "badgeNode": badge_node["id"] if badge_node else None,
                              "countNode": self._count_node_id(flow_name), "flow": flow_name}
        return cid

    def _count_node_id(self, flow_name):
        if not flow_name:
            return None
        try:
            flow = self.project.resolve_flow(flow_name)
        except Exception:
            return None
        for op_id in ("indusmind.region-display", "indusmind.select-shape", "indusmind.connected-components"):
            for n in flow["nodes"]:
                if self.project.operator_id(n) == op_id:
                    return n["id"]
        return None

    def _w_badge(self, w):
        n = _node_by_id(self.project, w.get("flow"), w.get("node"))
        port = w.get("port", "ok_ng")
        key = self._uid("b")
        self.data["badges"][key] = {"ok": True, "label": w.get("label") or (self.project.node_label(n) if n else "判定")}
        cid = self._uid("bcomp")
        self.comps.append({"id": cid, "component": "OkNgBadge",
                           "label": {"@path": "/badges/%s/label" % key},
                           "ok": {"@path": "/badges/%s/ok" % key}})
        self.bindings[key] = {"kind": "badge", "node": n["id"] if n else None, "port": port}
        return cid

    def _w_metric(self, w):
        key = self._uid("m")
        label = w.get("label") or w.get("name") or w.get("port") or "指标"
        decimals = w.get("decimals")
        if decimals is None:
            decimals = 2 if ("Rate" in str(w.get("name", "")) or w.get("port") == "ProductRate") else 0
        self.data["cards"][key] = {"value": 0, "unit": w.get("unit", ""), "sub": ""}
        self.comps.append({
            "id": key, "component": "MetricCard", "title": label,
            "value": {"@path": "/cards/%s/value" % key},
            "unit": w.get("unit", ""),
            "decimals": int(decimals),
            "sub": {"@path": "/cards/%s/sub" % key},
        })
        self.bindings[key] = {"kind": "metric", **w}
        return key

    def _w_trend(self, w):
        key = self._uid("tr")
        self.data["trends"][key] = {"points": self.history.get(key, [])[-50:]}
        cid = self._uid("trc")
        self.comps.append({"id": cid, "component": "TrendChart", "title": w.get("title", "趋势"),
                           "points": {"@path": "/trends/%s/points" % key}, "unit": w.get("unit", "")})
        self.bindings[key] = {"kind": "trend", **w}
        return cid

    def _w_queue_table(self, w):
        qname = w.get("queue") or (self.project.data_queues[0]["name"] if self.project.data_queues else "")
        key = self._uid("qt")
        self.data["tables"][key] = {"columns": ["序号", "结果"], "rows": []}
        cid = self._uid("qtc")
        self.comps.append({"id": cid, "component": "QueueTable", "title": w.get("title", qname),
                           "columns": {"@path": "/tables/%s/columns" % key},
                           "rows": {"@path": "/tables/%s/rows" % key}})
        self.bindings[key] = {"kind": "queue", "queue": qname, "limit": int(w.get("limit", 8))}
        return cid

    def _w_param_panel(self, w):
        n = _node_by_id(self.project, w.get("flow"), w.get("node"))
        if n is None:
            cid = self._uid("ptxt")
            self.comps.append({"id": cid, "component": "Text", "text": "未找到参数节点: %s" % w.get("node")})
            return cid
        params_map = self.runtime.node_params.get(n["id"], {})
        keys = w.get("params") or list(params_map.keys())[:4]
        rows = []
        for k in keys:
            pk = "%s__%s" % (n["id"], k)
            self.data["controls"]["params"][pk] = str(params_map.get(k, ""))
            tf_id = self._uid("ptf")
            self.comps.append({"id": tf_id, "component": "TextField", "label": k,
                               "value": {"@path": "/controls/params/%s" % pk}, "variant": "shortText"})
            btn = self._button("应用", "setParam", {"nodeId": n["id"], "key": k, "value": {"@path": "/controls/params/%s" % pk}})
            rows.append(self._row([tf_id, btn]))
        title_id = self._uid("ptitle")
        self.comps.append({"id": title_id, "component": "Text",
                           "text": "参数调节 · " + self.project.node_label(n, self.project.resolve_flow(w.get("flow")) if w.get("flow") else None)})
        return self._card_col([title_id] + rows, "pp")

    def _w_comm_log(self, w):
        cid = self._uid("log")
        self.comps.append({"id": cid, "component": "CommLogView",
                           "title": w.get("title", "通信日志"), "logs": {"@path": "/logs"}})
        return cid

    # ---------------- Data model population ----------------

    def _latest_ok_trace(self, node_id):
        if not node_id:
            return None
        dq = self.runtime.node_traces.get(node_id)
        if not dq:
            return None
        for rec in reversed(dq):
            if rec.get("ok"):
                return rec
        return None

    def build_data(self, status_text=None):
        from datetime import datetime

        d = self.data
        if status_text:
            d["statusText"] = status_text
        running = [self.runtime.project.flow_by_id[fid]["name"] for fid, v in self.runtime.flow_running.items() if v]
        if running and not status_text:
            d["statusText"] = "运行中: " + ", ".join(running)

        for key, b in self.bindings.items():
            kind = b["kind"]
            if kind == "image":
                rec = self._latest_ok_trace(b.get("node"))
                img_entry = d["images"][key]
                if rec:
                    img_out = rec["outputs"].get("image") or {}
                    src = img_out.get("url") if isinstance(img_out, dict) else None
                    if src:
                        img_entry["src"] = src
                    crec = self._latest_ok_trace(b.get("countNode"))
                    if "region_count" in rec["outputs"]:
                        rc = rec["outputs"].get("region_count") or 0
                    elif crec and "region_count" in crec["outputs"]:
                        rc = crec["outputs"].get("region_count") or 0
                    else:
                        rc = 0
                    ok = self._image_ok_for(b, rec, rc)
                    img_entry["okNg"] = ok
                    img_entry["overlays"] = self._overlays_for(b, img_out)
                    ts_src = crec["timestamp"] if (crec and "region_count" not in rec["outputs"]) else rec["timestamp"]
                    ts = datetime.fromtimestamp(ts_src).strftime("%H:%M:%S")
                    img_entry["statusLabel"] = "缺陷数 %s · %s" % (rc, ts)
            elif kind == "badge":
                rec = self._latest_ok_trace(b.get("node"))
                if rec:
                    val = rec["outputs"].get(b.get("port", "ok_ng"), rec["outputs"].get("result", True))
                    d["badges"][key]["ok"] = bool(val)
            elif kind == "metric":
                val = 0
                if b.get("source", "global") == "global" and b.get("name"):
                    val = self.runtime.globals_get(b["name"]) or 0
                else:
                    rec = self._latest_ok_trace(b.get("node"))
                    if rec:
                        v = rec["outputs"].get(b.get("port"))
                        if isinstance(v, (int, float)):
                            val = v
                        elif isinstance(v, bool):
                            val = int(v)
                d["cards"][key]["value"] = val
            elif kind == "trend":
                pts, seq = self._trend_points(key, b)
                if seq is not None and self._trend_seen.get(key) != seq:
                    self._trend_seen[key] = seq
                    if pts is not None:
                        self.history.setdefault(key, []).append(float(pts))
                        self.history[key] = self.history[key][-50:]
                d["trends"][key]["points"] = list(self.history.get(key, [])[-50:])
            elif kind == "queue":
                q = self.runtime.get_queue(b.get("queue"))
                rows = []
                if q is not None:
                    for r in q.snapshot(int(b.get("limit", 8))):
                        ts = datetime.fromtimestamp(r["timestamp"]).strftime("%H:%M:%S")
                        row_dict = r["row"]
                        val_txt = ", ".join("%s" % v for v in row_dict.values())
                        rows.append(["%s #%d" % (ts, r["seq"]), val_txt])
                d["tables"][key]["rows"] = rows

        logs = []
        for entry in list(self.runtime.comm_log)[-40:]:
            ts = datetime.fromtimestamp(entry["timestamp"]).strftime("%H:%M:%S")
            if entry["dir"] == "tx":
                logs.append("[%s] TX -> %s" % (ts, str(entry.get("text", "")).replace("\r", "\\r").replace("\n", "\\n")))
            else:
                logs.append("[%s] RX <- %s" % (ts, str(entry.get("text", ""))))
        d["logs"] = logs[-40:]
        d["editMode"] = self.edit_mode
        return d

    def _image_ok_for(self, b, rec, rc):
        for cand in (b.get("badgeNode"), None):
            brec = self._latest_ok_trace(cand) if cand else None
            if brec is None and cand is None and b.get("flow"):
                try:
                    flow = self.project.resolve_flow(b["flow"])
                    cond = next((x for x in flow["nodes"] if self.project.operator_id(x) == "indusmind.condition-check"), None)
                    brec = self._latest_ok_trace(cond["id"]) if cond else None
                except Exception:
                    brec = None
            if not brec:
                continue
            outs = brec.get("outputs", {})
            if "ok_ng" in outs:
                return bool(outs["ok_ng"])
            if isinstance(outs.get("result"), bool):
                return bool(outs["result"])
        return rc == 0

    def _overlays_for(self, b, img_out):
        rec = self._latest_ok_trace(b.get("node"))
        if not rec:
            return []
        node_id = b.get("node")
        raw_overlays = self.runtime.node_outputs.get(node_id, {}).get("overlays") or []
        if not raw_overlays and b.get("countNode"):
            raw_overlays = self.runtime.node_outputs.get(b["countNode"], {}).get("overlays") or []
        out = []
        for ov in raw_overlays[:80]:
            out.append({
                "bbox": ov.get("bbox"), "rotatedRect": ov.get("rotatedRect"),
                "centroid": ov.get("centroid"), "color": ov.get("color") or "#00ff00",
            })
        return out

    def _trend_points(self, key, b):
        if b.get("metric") == "regionCount" or b.get("port") == "region_count":
            rec = self._latest_ok_trace(b.get("node"))
            if rec:
                return rec["outputs"].get("region_count", 0), rec["seq"]
            return None, None
        name = b.get("metric") or b.get("name", "ProductRate")
        val = self.runtime.globals_get(name)
        summary_f = self.project.flow_by_name.get("三工位_结果汇总输出")
        seq = self.runtime.run_count_by_flow.get(summary_f["id"], 0) if summary_f else int(time.time())
        if isinstance(val, (int, float)):
            return float(val), seq
        return None, None

    # ---------------- Top-level A2UI message builders ----------------

    def create_surface_messages(self, compiled):
        return [
            {"version": "1.0", "createSurface": {"surfaceId": compiled["surfaceId"], "catalogId": compiled["catalogId"]}},
            {"version": "1.0", "updateComponents": {"surfaceId": compiled["surfaceId"], "components": compiled["components"]}},
            {"version": "1.0", "updateDataModel": {"surfaceId": compiled["surfaceId"], "path": "/", "value": compiled["dataModel"]}},
        ]

    def data_update_message(self, surface_id, data):
        return {"version": "1.0", "updateDataModel": {"surfaceId": surface_id, "path": "/", "value": data}}
