import ast
import math
import os
import re
import numpy as np
import cv2


OP_META = {
    "indusmind.image-load": {"inputs": [], "outputs": ["image", "file_path", "file_name"]},
    "indusmind.to-gray": {"inputs": ["image"], "outputs": ["image"]},
    "indusmind.binarization": {"inputs": ["image"], "outputs": ["image"]},
    "indusmind.connected-components": {"inputs": ["image"], "outputs": ["image", "regions", "region_count"]},
    "indusmind.select-shape": {"inputs": ["regions"], "outputs": ["selected_regions"]},
    "indusmind.region-display": {"inputs": ["image", "regions"], "outputs": ["image", "region_count", "overlays"]},
    "indusmind.condition-check": {"inputs": ["integer1"], "outputs": ["ok_ng", "result"]},
    "indusmind.format-text": {"inputs": ["text1", "integer1", "integer2", "integer3", "float1"], "outputs": ["text", "result"]},
    "indusmind.send-data": {"inputs": ["SendData1"], "outputs": ["text", "sent"]},
    "indusmind.receive-data": {"inputs": [], "outputs": ["out0", "out1"]},
    "indusmind.string-compare": {"inputs": ["input1"], "outputs": ["result", "ok_ng"]},
    "indusmind.logic-operation": {"inputs": ["operand1", "operand2", "operand3"], "outputs": ["result", "ok_ng"]},
    "indusmind.value-convert": {"inputs": ["in_bool", "in_int", "in_text"], "outputs": ["out_int", "out_float", "out_string"]},
    "indusmind.variable-calculation": {"inputs": ["integer1", "integer2"], "outputs": ["out_int", "out_float", "out_string"]},
}


def to_bool_text(v):
    if isinstance(v, (bool, np.bool_)):
        return "true" if v else "false"
    if isinstance(v, (int, float, np.number)):
        if float(v).is_integer():
            return str(int(v))
        return str(float(v))
    return str(v)


def to_plain(v):
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return float(v)
    return v


# ---------- Safe expression evaluation (supports Excel-style if(cond, a, b)) ----------

def _eval_ast(node, env):
    if isinstance(node, ast.Num):  # py3.7 numbers (also matches Constant in newer py)
        return node.n
    constant_cls = getattr(ast, "Constant", None)
    if constant_cls is not None and isinstance(node, constant_cls) and isinstance(node.value, (int, float, bool)):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise ValueError("Unknown variable in expression: %s" % node.id)
    if isinstance(node, ast.BinOp):
        l = _eval_ast(node.left, env)
        r = _eval_ast(node.right, env)
        op = node.op
        if isinstance(op, ast.Add):
            return l + r
        if isinstance(op, ast.Sub):
            return l - r
        if isinstance(op, ast.Mult):
            return l * r
        if isinstance(op, ast.Div):
            return l / r
        if isinstance(op, ast.FloorDiv):
            return l // r
        if isinstance(op, ast.Mod):
            return l % r
        if isinstance(op, ast.Pow):
            return l ** r
        raise ValueError("Operator not allowed")
    if isinstance(node, ast.UnaryOp):
        v = _eval_ast(node.operand, env)
        if isinstance(node.op, ast.UAdd):
            return +v
        if isinstance(node.op, ast.USub):
            return -v
        raise ValueError("Unary op not allowed")
    if isinstance(node, ast.Compare):
        if len(node.ops) != 1:
            raise ValueError("Chained comparison not supported")
        l = _eval_ast(node.left, env)
        r = _eval_ast(node.comparators[0], env)
        op = node.ops[0]
        if isinstance(op, ast.Gt):
            return l > r
        if isinstance(op, ast.GtE):
            return l >= r
        if isinstance(op, ast.Lt):
            return l < r
        if isinstance(op, ast.LtE):
            return l <= r
        if isinstance(op, ast.Eq):
            return l == r
        if isinstance(op, ast.NotEq):
            return l != r
        raise ValueError("Comparison op not allowed")
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("Only named functions are allowed")
        fn_name = node.func.id
        if fn_name == "IF" and len(node.args) == 3:
            cond = _eval_ast(node.args[0], env)
            return _eval_ast(node.args[1] if cond else node.args[2], env)
        funcs = {"abs": abs, "min": min, "max": max, "round": round, "int": int, "float": float, "sqrt": math.sqrt}
        if fn_name not in funcs:
            raise ValueError("Function not allowed: %s" % fn_name)
        args = [_eval_ast(a, env) for a in node.args]
        return funcs[fn_name](*args)
    raise ValueError("Expression element not allowed: %s" % type(node).__name__)


PLACEHOLDER_RE = re.compile(r"<([A-Za-z_][A-Za-z0-9_]*)(?:\(([^)]+)\))?>")


def eval_expression(expr, inputs):
    env = {}
    for k, v in inputs.items():
        if isinstance(v, (int, float, np.number, bool)):
            env[k] = float(v) if not isinstance(v, (bool, np.bool_)) else int(v)

    def repl(m):
        name = m.group(1)
        return repr(env.get(name, 0.0))

    py_expr = PLACEHOLDER_RE.sub(repl, expr)
    py_expr = re.sub(r"\bif\s*\(", "IF(", py_expr, flags=re.IGNORECASE)
    tree = ast.parse(py_expr, mode="eval")
    return _eval_ast(tree.body, env)


# ---------- Image / region helpers ----------

def _ensure_gray(img):
    if img is None:
        return None
    if len(img.shape) == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return img


def _ensure_u8(img):
    img = _ensure_gray(img)
    if img.dtype != np.uint8:
        img = np.clip(img, 0, 255).astype(np.uint8)
    return img


def _to_bgr(img):
    if len(img.shape) == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    return img.copy()


def _parse_rgb_color(text, default=(0, 255, 0)):
    try:
        parts = [int(float(x.strip())) for x in str(text).split(",")]
        if len(parts) >= 3:
            r, g, b = parts[0], parts[1], parts[2]
            return (int(b), int(g), int(r))  # OpenCV BGR
    except Exception:
        pass
    return (default[2], default[1], default[0])


def _color_hex_from_bgr(bgr):
    b, g, r = bgr
    return "#%02x%02x%02x" % (int(r), int(g), int(b))


def extract_regions_from_binary(binary):
    bw = (binary > 0).astype(np.uint8)
    n, labels, stats, cents = cv2.connectedComponentsWithStats(bw, connectivity=8)
    regions = []
    for label in range(1, n):
        x, y, w, h, area = [int(v) for v in stats[label]]
        mask = (labels == label).astype(np.uint8)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contour = []
        rot_pts = []
        if contours:
            cnt = max(contours, key=cv2.contourArea)
            eps = max(1.0, 0.01 * cv2.arcLength(cnt, True))
            approx = cv2.approxPolyDP(cnt, eps, True)
            contour = [[int(p[0][0]), int(p[0][1])] for p in approx[:200]]
            rect = cv2.minAreaRect(cnt)
            box = cv2.boxPoints(rect)
            rot_pts = [[int(round(px)), int(round(py))] for px, py in box]
        regions.append({
            "id": label,
            "area": area,
            "cx": float(cents[label][0]),
            "cy": float(cents[label][1]),
            "bbox": [x, y, w, h],
            "rotated_rect": rot_pts,
            "contour": contour,
        })
    return regions


def _normalize_fmt(fmt):
    fmt = fmt.strip()
    if not fmt.startswith("%"):
        fmt = "%" + fmt
    return fmt


# ---------- Operator implementations ----------

def op_image_load(inputs, params, ctx):
    mode = params.get("source_mode", "image_folder")
    raw_path = params.get("source_path", "")
    local_path = ctx.map_path(raw_path)
    loop = bool(params.get("source_loop", True))
    st = ctx.state

    if mode == "image_folder" or os.path.isdir(local_path):
        if st.get("dir") != local_path or "files" not in st:
            files = sorted(f for f in os.listdir(local_path)
                           if f.lower().endswith((".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"))) if os.path.isdir(local_path) else []
            st["dir"] = local_path
            st["files"] = [os.path.join(local_path, f) for f in files]
            st["cursor"] = 0
        files = st["files"]
        if not files:
            raise FileNotFoundError("No images found in mapped image folder: %s (from %s)" % (local_path, raw_path))
        cur = st.get("cursor", 0)
        if cur >= len(files):
            if loop:
                cur = 0
            else:
                cur = len(files) - 1
        file_path = files[cur]
        st["cursor"] = cur + 1
    else:
        file_path = local_path

    data = np.fromfile(file_path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Failed to decode image: %s" % file_path)
    return {"image": img, "file_path": file_path, "file_name": os.path.basename(file_path)}


def op_to_gray(inputs, params, ctx):
    return {"image": _ensure_gray(inputs.get("image"))}


def op_binarization(inputs, params, ctx):
    img = _ensure_u8(inputs.get("image"))
    method = str(params.get("method", "otsu")).lower()
    invert = bool(params.get("invert", False))
    thresh_type = cv2.THRESH_BINARY_INV if invert else cv2.THRESH_BINARY
    offset = float(params.get("offset", 0) or 0)

    if method == "otsu":
        t, _ = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        t_final = max(0.0, min(255.0, t + offset))
        _, bw = cv2.threshold(img, t_final, 255, thresh_type)
        threshold_used = t_final
    elif method in ("adaptive", "adaptive_gaussian", "adaptive_threshold"):
        block = int(float(params.get("block_size", 11) or 11))
        if block < 3:
            block = 3
        if block % 2 == 0:
            block += 1
        bw = cv2.adaptiveThreshold(img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, thresh_type, block, int(offset))
        threshold_used = offset
    else:
        t_raw = float(params.get("threshold", 128) or 128)
        if t_raw > 255:
            t_raw = t_raw / 257.0  # tolerate 16-bit style 32767 defaults on 8-bit images
        t_final = max(0.0, min(255.0, t_raw + offset))
        _, bw = cv2.threshold(img, t_final, 255, thresh_type)
        threshold_used = t_final

    return {"image": bw, "threshold_used": threshold_used}


def op_connected_components(inputs, params, ctx):
    src = inputs.get("image")
    bw = (src > 0).astype(np.uint8)
    conn = int(float(params.get("connectivity", 8) or 8))
    min_area = float(params.get("min_area", 0) or 0)
    max_area = float(params.get("max_area", 4294967295) or 4294967295)

    n, labels, stats, cents = cv2.connectedComponentsWithStats(bw, connectivity=conn)
    clean = np.zeros_like(bw)
    kept_labels = []
    for label in range(1, n):
        area = float(stats[label, cv2.CC_STAT_AREA])
        if min_area <= area <= max_area:
            kept_labels.append(label)
    for label in kept_labels:
        clean[labels == label] = 255

    regions = extract_regions_from_binary(clean)
    return {"image": clean, "regions": regions, "region_count": len(regions)}


def op_select_shape(inputs, params, ctx):
    reg_in = inputs.get("regions")
    if isinstance(reg_in, np.ndarray):
        regions = extract_regions_from_binary(reg_in)
    elif isinstance(reg_in, list):
        regions = reg_in
    else:
        regions = []
    feature = str(params.get("feature", "area"))
    lo = float(params.get("min", 0) or 0)
    hi = float(params.get("max", 1e15) if params.get("max") is not None else 1e15)
    selected = [r for r in regions if lo <= float(r.get(feature, r.get("area", 0))) <= hi]
    return {"selected_regions": selected, "region_count": len(selected)}


def op_region_display(inputs, params, ctx):
    src_img = inputs.get("image")
    canvas = _to_bgr(src_img) if src_img is not None else None
    regions = inputs.get("regions") or []
    color = _parse_rgb_color(params.get("text_color", "0,255,0"))
    hex_color = _color_hex_from_bgr(color)
    overlays = []

    for r in regions:
        overlays.append({
            "type": "region",
            "area": r.get("area"),
            "bbox": r.get("bbox"),
            "rotatedRect": r.get("rotated_rect"),
            "centroid": [r.get("cx"), r.get("cy")],
            "contour": r.get("contour") if params.get("draw_contour") else None,
            "color": hex_color,
        })
        if canvas is None:
            continue
        if params.get("draw_rotated_rect") and r.get("rotated_rect"):
            pts = np.array(r["rotated_rect"], dtype=np.int32)
            cv2.polylines(canvas, [pts], True, color, 3)
        if params.get("draw_bounding_rect") and r.get("bbox"):
            x, y, w, h = [int(v) for v in r["bbox"]]
            cv2.rectangle(canvas, (x, y), (x + w, y + h), color, 2)
        if params.get("draw_centroid") and r.get("cx") is not None:
            cx, cy = int(round(r["cx"])), int(round(r["cy"]))
            cv2.drawMarker(canvas, (cx, cy), color, cv2.MARKER_CROSS, 24, 2)
        if params.get("draw_contour") and r.get("contour"):
            pts = np.array(r["contour"], dtype=np.int32)
            cv2.polylines(canvas, [pts], True, color, 2)
        feat = params.get("feature", "area")
        val_txt = "%s:%s" % (feat, int(r.get(feat, r.get("area", 0))) if feat == "area" else r.get(feat, ""))
        tx, ty = int(r.get("cx", 0)), int(r.get("cy", 0))
        cv2.putText(canvas, val_txt, (tx - 40, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, 2, cv2.LINE_AA)

    return {"image": canvas, "region_count": len(regions), "overlays": overlays}


def _check_single_condition(value, a, b):
    try:
        fa = float(a)
        fb = float(b)
        # Three numeric tokens in this format express an inclusive [min, max] window.
        return fa <= float(value) <= fb
    except (TypeError, ValueError):
        pass
    # Operator form: (op_name, target_value)
    op = str(a).strip().lower()
    v1, v2 = value, b
    try:
        v1, v2 = float(value), float(b)
    except (TypeError, ValueError):
        v1, v2 = str(value).strip(), str(b).strip()
    if op in ("==", "eq", "equal", "="):
        return v1 == v2
    if op in ("!=", "ne", "not-equal"):
        return v1 != v2
    if op in (">", "gt"):
        return v1 > v2
    if op in (">=", "gte"):
        return v1 >= v2
    if op in ("<", "lt"):
        return v1 < v2
    if op in ("<=", "lte"):
        return v1 <= v2
    return str(value) == str(a)


def op_condition_check(inputs, params, ctx):
    cond_text = str(params.get("conditions", "") or "")
    mode = str(params.get("mode", "all")).lower()
    results = []
    for line in cond_text.replace(";", "\n").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        port = parts[0]
        val = inputs.get(port)
        if val is None and inputs:
            val = next(iter(inputs.values()))
        if len(parts) >= 3:
            results.append(_check_single_condition(val, parts[1], parts[2]))
        elif len(parts) == 2:
            results.append(bool(val) == (parts[1].lower() in ("1", "true")))
        else:
            results.append(bool(val))
    ok = all(results) if mode != "any" else any(results)
    if not results:
        ok = False
    return {"ok_ng": ok, "result": ok}


def _format_value(v, fmt=None, elem_sep=","):
    if isinstance(v, list):
        return str(elem_sep).join(to_bool_text(x) for x in v)
    if fmt:
        try:
            f = _normalize_fmt(fmt)
            if f.endswith("d") or f.endswith("i"):
                return f % int(float(v))
            return f % float(v)
        except Exception:
            return str(to_bool_text(v))
    return to_bool_text(v)


def op_format_text(inputs, params, ctx):
    template = str(params.get("items", "") or "")
    # Unescape literal \r \n \t sequences stored in recipe JSON strings
    template = template.replace("\\r\\n", "\r\n").replace("\\n", "\n").replace("\\r", "\r").replace("\\t", "\t")
    sep = params.get("element_separator", ",")

    def repl(m):
        name, fmt = m.group(1), m.group(2)
        val = inputs.get(name, "")
        return _format_value(val, fmt, sep)

    out = PLACEHOLDER_RE.sub(repl, template)
    return {"text": out, "result": out}


def op_string_compare(inputs, params, ctx):
    src = str(inputs.get("input1", "") or "").strip()
    exp = str(params.get("expected", "") or "").strip()
    if params.get("ignore_case", True):
        src_cmp, exp_cmp = src.lower(), exp.lower()
    else:
        src_cmp, exp_cmp = src, exp
    mode = str(params.get("mode", "all-equal")).lower()

    if mode in ("all-equal", "equal-items", "all"):
        # Compare expected comma-separated items against corresponding input items.
        exp_items = [s.strip() for s in exp_cmp.split(",") if s.strip() != ""]
        in_items = [s.strip() for s in src_cmp.split(",")]
        ok = len(in_items) >= len(exp_items) and all(in_items[i] == exp_items[i] for i in range(len(exp_items)))
        if not exp_items:
            ok = src_cmp == exp_cmp
    elif mode in ("contains", "include"):
        ok = exp_cmp in src_cmp
    else:
        ok = src_cmp == exp_cmp
    return {"result": ok, "ok_ng": ok}


def op_logic_operation(inputs, params, ctx):
    op = str(params.get("operation", "and")).lower()
    keys = sorted(inputs.keys())
    vals = [bool(inputs[k]) for k in keys if inputs[k] is not None]
    if not vals:
        res = False
    elif op == "and":
        res = all(vals)
    elif op == "or":
        res = any(vals)
    elif op == "not":
        res = not vals[0]
    elif op == "xor":
        res = sum(1 for v in vals if v) % 2 == 1
    else:
        res = all(vals)
    return {"result": res, "ok_ng": res}


def op_value_convert(inputs, params, ctx):
    target = str(params.get("target_type", "int")).lower()
    raw = None
    for k in ("in_int", "in_float", "in_text", "in_bool"):
        if k in inputs and inputs[k] is not None:
            raw = inputs[k]
            break
    if raw is None:
        raw = 0
    if isinstance(raw, (bool, np.bool_)):
        num = 1 if raw else 0
    elif isinstance(raw, (int, float, np.number)):
        num = float(raw)
    else:
        s = str(raw).strip()
        try:
            num = float(s)
        except ValueError:
            m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
            num = float(m.group(0)) if m else 0.0

    decimals = int(float(params.get("decimals", 6) or 6))
    if target in ("string", "str", "text"):
        if num.is_integer() and target == "string" and decimals == 0:
            val_str = str(int(num))
        elif num.is_integer():
            val_str = str(int(num))
        else:
            val_str = ("%.*f" % (decimals, num)).rstrip("0").rstrip(".")
        return {"out_string": val_str, "out_int": int(num), "out_float": float(num)}
    if target in ("float", "double"):
        fval = round(float(num), decimals)
        return {"out_float": fval, "out_int": int(round(fval)), "out_string": str(fval)}
    ival = int(num)
    sval = ("0x%x" % ival) if params.get("hex_prefix") else str(ival)
    return {"out_int": ival, "out_float": float(ival), "out_string": sval}


def op_variable_calculation(inputs, params, ctx):
    expr = str(params.get("expression", "0"))
    val = eval_expression(expr, inputs)
    out_type = str(params.get("output_type", "int")).lower()
    if out_type == "float":
        cast_val = float(val)
        out_float = cast_val
        out_int = int(cast_val)
    elif out_type in ("int", "integer"):
        cast_val = int(val)
        out_float = float(cast_val)
        out_int = cast_val
    else:
        cast_val = val
        out_float = float(val) if isinstance(val, (int, float)) else 0.0
        out_int = int(val) if isinstance(val, (int, float)) else 0

    name = params.get("name", "")
    if name:
        ctx.globals_set(name, cast_val)
    return {"out_int": out_int, "out_float": out_float, "out_string": to_bool_text(cast_val), "result": cast_val}


def op_receive_data(inputs, params, ctx):
    source = str(params.get("source", "data-queue")).lower()
    row_num = int(float(params.get("row_num", 1) or 1))
    outputs_spec = str(params.get("outputs", "") or "")
    result = {}

    pairs = []
    for item in re.split(r"[;]", outputs_spec):
        item = item.strip()
        if not item:
            continue
        if "#" in item:
            p, ref = item.split("#", 1)
            pairs.append((p.strip(), ref.strip()))
        else:
            pairs.append((item, "0"))

    if source == "global-variable":
        for port, ref in pairs:
            result[port] = ctx.globals_get(ref)
    elif source == "data-queue":
        qname = ctx.project.resolve_queue_name(params.get("data_queue", ""))
        queue = ctx.get_queue(qname)
        row_rec = queue.read_row(row_num) if queue is not None else None
        row_vals = list(row_rec["row"].values()) if row_rec else []
        row_dict = row_rec["row"] if row_rec else {}
        for port, ref in pairs:
            if ref.isdigit():
                idx = int(ref)
                result[port] = row_vals[idx] if idx < len(row_vals) else ""
            else:
                result[port] = row_dict.get(ref, "")
    else:
        for port, _ in pairs:
            result[port] = ""

    return result


def op_send_data(inputs, params, ctx):
    val = inputs.get("SendData1")
    if val is None and inputs:
        val = next(iter(inputs.values()))
    out_type = str(params.get("output_type", "communication-device")).lower()

    if out_type == "data-queue":
        qname = ctx.project.resolve_queue_name(params.get("data_queue", ""))
        queue = ctx.get_queue(qname)
        mapping = str(params.get("mapping", "") or "")
        row = {name: "" for name in queue.col_names} if queue is not None else {}
        mapped = False
        for item in re.split(r"[;]", mapping):
            item = item.strip()
            if "#" in item:
                col, port = item.split("#", 1)
                if col.strip() in row:
                    row[col.strip()] = to_bool_text(inputs.get(port.strip(), val))
                    mapped = True
        if not mapped and row:
            row[next(iter(row.keys()))] = to_bool_text(val)
        if queue is not None:
            queue.push(row)
        txt = to_bool_text(val)
        return {"text": txt, "sent": True, "row": row}

    if out_type == "global-variable":
        gname = params.get("global_variable", "")
        if gname:
            ctx.globals_set(gname, val)
        return {"text": to_bool_text(val), "sent": True}

    # communication-device
    txt = to_bool_text(val)
    if params.get("end_enable", False):
        end_str = str(params.get("end_info", "") or "").replace("\\r\\n", "\r\n").replace("\\n", "\n").replace("\\r", "\r")
        txt = txt + end_str
    dev_id = params.get("communication_device", "")
    ctx.tcp_send(dev_id, txt)
    return {"text": txt, "sent": True}


OPERATOR_FUNCS = {
    "indusmind.image-load": op_image_load,
    "indusmind.to-gray": op_to_gray,
    "indusmind.binarization": op_binarization,
    "indusmind.connected-components": op_connected_components,
    "indusmind.select-shape": op_select_shape,
    "indusmind.region-display": op_region_display,
    "indusmind.condition-check": op_condition_check,
    "indusmind.format-text": op_format_text,
    "indusmind.send-data": op_send_data,
    "indusmind.receive-data": op_receive_data,
    "indusmind.string-compare": op_string_compare,
    "indusmind.logic-operation": op_logic_operation,
    "indusmind.value-convert": op_value_convert,
    "indusmind.variable-calculation": op_variable_calculation,
}


def run_operator(op_id, inputs, params, ctx):
    fn = OPERATOR_FUNCS.get(op_id)
    if fn is None:
        raise NotImplementedError("Operator not implemented: %s" % op_id)
    return fn(inputs, params, ctx)
