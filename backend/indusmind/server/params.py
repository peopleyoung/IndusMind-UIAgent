"""Parameter schema serialization and value coercion helpers."""

_STYLE_PARAM_KEYS = ("font_size", "opacity", "text_x", "text_y", "result_text", "ng_color", "ok_color",
                     "array_separator", "element_separator", "font_name", "draw_contour", "draw_rotated_rect")


def build_params_schema(project, runtime):
    flows = []
    for f in project.flows:
        nodes = []
        for n in f["nodes"]:
            nid = n["id"]
            pm = runtime.node_params.get(nid, {})
            raw_defs = n.get("parameters", {})
            plist = []
            for k, v in pm.items():
                ptype = raw_defs.get(k, {}).get("type", "string")
                plist.append({"key": k, "type": ptype, "value": v, "common": k not in _STYLE_PARAM_KEYS})
            nodes.append({
                "id": nid, "label": project.node_label(n, f),
                "op": str(project.operator_id(n)).split(".")[-1], "params": plist,
            })
        flows.append({"name": f["name"], "nodes": nodes})
    return {"flows": flows}


def coerce_param_value(current, incoming):
    if isinstance(current, bool):
        if isinstance(incoming, str):
            return incoming.strip().lower() in ("1", "true", "yes")
        return bool(incoming)
    if isinstance(current, int) and not isinstance(incoming, bool):
        try:
            fv = float(incoming)
            return int(fv) if fv.is_integer() else fv
        except (TypeError, ValueError):
            return current
    if isinstance(current, float):
        try:
            return float(incoming)
        except (TypeError, ValueError):
            return current
    return incoming
