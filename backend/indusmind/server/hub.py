"""A2UI state hub: owns current intent/compiler, broadcasts updates over WebSocket."""

from collections import deque
import copy
import inspect
import json
import os
import threading
import time
import traceback

from ..a2ui.compiler import IntentCompiler, clamp_box, compute_default_boxes, default_intent
from ..agent.layout_agent import normalize_intent
from .params import coerce_param_value


class A2uiHub(object):
    MAX_CHAT_HISTORY = 100

    def __init__(self, project, runtime, intent=None, comm_server=None, chat_history_file=None):
        self.project = project
        self.runtime = runtime
        self.comm_server = comm_server
        self.compiler = IntentCompiler(project, runtime)
        self.intent = intent or default_intent(project)
        self.compiled = self.compiler.compile(self.intent)
        self.clients = set()
        self.clients_lock = threading.RLock()
        self._dirty = False
        self._status_override = None
        self._stop = threading.Event()
        self._events = deque(maxlen=200)
        self.chat_handler = None
        self.demo_enabled = False
        self._demo_thread = None
        self._demo_stop = threading.Event()
        self.layout_history = []
        self.monitoring = False
        self.source_name = os.path.basename(getattr(project, "source_path", "") or "") or "当前方案"
        self.chat_history_file = os.path.abspath(chat_history_file) if chat_history_file else None
        self._chat_lock = threading.RLock()
        self.chat_messages = self._load_chat_history()

        self.runtime.add_tap(self._on_tap)
        self._flush_thread = threading.Thread(target=self._flush_loop, name="a2ui-flush", daemon=True)
        self._flush_thread.start()

    # ---------------- Lifecycle ----------------

    def start_flush(self):
        pass

    def set_demo(self, enabled, interval=3.0):
        prev_thread = self._demo_thread
        self.demo_enabled = bool(enabled)
        if prev_thread is not None and (not self.demo_enabled or prev_thread is not threading.current_thread()):
            self._demo_stop.set()
            if prev_thread is not threading.current_thread():
                prev_thread.join(timeout=2.0)
            self._demo_thread = None
        if self.demo_enabled and self._demo_thread is None:
            self._demo_stop.clear()

            def loop():
                while not self._demo_stop.is_set() and self.demo_enabled:
                    for fname in self.project.non_queue_triggered_flow_names():
                        if not self.demo_enabled or self._demo_stop.is_set():
                            return
                        self.runtime.trigger_flow_async(fname, reason="demo-loop")
                        self._demo_stop.wait(0.8)
                    self._demo_stop.wait(max(0.5, interval - 2.4))

            self._demo_thread = threading.Thread(target=loop, name="demo-loop", daemon=True)
            self._demo_thread.start()
        elif not self.demo_enabled:
            self._demo_stop.set()

    def stop(self):
        self._stop.set()
        self.demo_enabled = False
        self._demo_stop.set()
        self.runtime.remove_tap(self._on_tap)
        with self.clients_lock:
            for ws in list(self.clients):
                try:
                    ws.close()
                except Exception:
                    pass

    def _on_tap(self, event):
        self._dirty = True
        if event.get("type") == "flow_finished":
            s = event.get("summary", {})
            self._status_override = "流程 %s 完成 (%d 节点, %.1f ms)" % (
                s.get("flowName"), s.get("executedNodes", 0), s.get("durationMs", 0)
            )

    def _flush_loop(self):
        while not self._stop.is_set():
            if self._dirty:
                time.sleep(0.12)
                self._push_now()
            self._stop.wait(0.05)

    def _push_now(self):
        self._dirty = False
        status = self._status_override
        self._status_override = None
        data = self.compiler.build_data(status_text=status)
        msg = self.compiler.data_update_message(self.compiled["surfaceId"], data)
        self.broadcast_a2ui([msg])

    def broadcast_project_meta(self):
        flows = [f["name"] for f in self.project.flows]
        self.broadcast_json({"type": "project_info", "name": self.source_name, "flows": flows})
        self.broadcast_json({"type": "monitor_state", "enabled": self.monitoring})

    def set_monitoring(self, enabled):
        self.monitoring = bool(enabled)
        self.compiler.edit_mode = not self.monitoring
        self._push_now()
        self.broadcast_json({"type": "monitor_state", "enabled": self.monitoring})

    def _push_board_items_only(self):
        board_items = self.compiler.data.get("boardItems", [])
        msg = {
            "version": "1.0",
            "updateDataModel": {
                "surfaceId": self.compiled["surfaceId"],
                "path": "/boardItems",
                "value": board_items,
            },
        }
        self.broadcast_a2ui([msg])

    def set_widget_boxes(self, msg):
        widgets = self.intent.get("widgets", [])
        incoming = msg.get("boxes")
        if not isinstance(incoming, list):
            return
        by_index = {}
        for b in incoming:
            if isinstance(b, dict):
                try:
                    by_index[int(b.get("index"))] = b
                except (TypeError, ValueError):
                    continue
        board_items = self.compiler.data.get("boardItems", [])
        changed = False
        for it in board_items:
            idx = it.get("index")
            b = by_index.get(idx)
            if b is None or not isinstance(idx, int) or not (0 <= idx < len(widgets)):
                continue
            box = clamp_box(b.get("x"), b.get("y"), b.get("w"), b.get("h"), widgets[idx].get("box"))
            try:
                z_val = int(b.get("z")) if b.get("z") is not None else it.get("z", idx + 1)
            except (TypeError, ValueError):
                z_val = idx + 1
            it.update(box)
            it["z"] = z_val
            widgets[idx]["box"] = dict(box)
            widgets[idx]["z"] = z_val
            changed = True
        if changed:
            self.compiler.data["boardItems"] = board_items
            self._push_board_items_only()

    def edit_widget(self, msg):
        action = msg.get("action")
        widgets = self.intent.get("widgets", [])
        changed = False
        structural = True
        if action == "move":
            fi, ti = int(msg.get("fromIndex", -1)), int(msg.get("toIndex", -1))
            if 0 <= fi < len(widgets) and 0 <= ti < len(widgets) and fi != ti:
                w = widgets.pop(fi)
                widgets.insert(ti, w)
                changed = True
        elif action == "resize":
            idx = int(msg.get("index", -1))
            span = max(2, min(12, int(msg.get("span", 4))))
            if 0 <= idx < len(widgets):
                widgets[idx]["span"] = span
                changed = True
        elif action == "remove":
            idx = int(msg.get("index", -1))
            if 0 <= idx < len(widgets):
                removed = widgets.pop(idx)
                self._status_override = "已移除组件: %s" % removed.get("type")
                changed = True
        elif action == "remove_many":
            idxs = set()
            for raw in (msg.get("indices") or []):
                try:
                    idxs.add(int(raw))
                except (TypeError, ValueError):
                    continue
            valid = sorted((i for i in idxs if 0 <= i < len(widgets)), reverse=True)
            for i in valid:
                widgets.pop(i)
            if valid:
                self._status_override = "已移除 %d 个组件" % len(valid)
                changed = True
        elif action == "duplicate":
            idx = int(msg.get("index", -1))
            if 0 <= idx < len(widgets) and len(widgets) < 40:
                dup = copy.deepcopy(widgets[idx])
                old_box = dup.get("box") or {"x": 40, "y": 40, "w": 420, "h": 300}
                nb = clamp_box(old_box["x"] + 32, old_box["y"] + 32, old_box["w"], old_box["h"])
                dup["box"] = nb
                max_z = max([int(w.get("z", i + 1)) for i, w in enumerate(widgets)] or [0])
                dup["z"] = max_z + 1
                widgets.insert(idx + 1, dup)
                changed = True
        elif action == "bring_front":
            idx = int(msg.get("index", -1))
            if 0 <= idx < len(widgets):
                max_z = max([int(w.get("z", i + 1)) for i, w in enumerate(widgets)] or [0])
                widgets[idx]["z"] = max_z + 1
                for it in self.compiler.data.get("boardItems", []):
                    if it.get("index") == idx:
                        it["z"] = max_z + 1
                self._push_board_items_only()
        elif action == "auto_pack":
            boxes = compute_default_boxes(widgets)
            for i, w in enumerate(widgets):
                w["box"] = dict(boxes[i])
            for it in self.compiler.data.get("boardItems", []):
                idx = it.get("index")
                if isinstance(idx, int) and 0 <= idx < len(boxes):
                    it.update(boxes[idx])
            self._status_override = "已自动整理画布布局"
            self._push_board_items_only()
            self._dirty = True
        if changed and structural:
            self.apply_intent(self.intent)

    def batch_set_params(self, node_id, values):
        if not isinstance(values, dict) or not values:
            return 0
        params_map = self.runtime.node_params.get(node_id)
        if params_map is None:
            raise ValueError("未知节点: %s" % node_id)
        n = 0
        for key, val in values.items():
            if key not in params_map:
                continue
            coerced = coerce_param_value(params_map.get(key), val)
            self.runtime.set_parameter(node_id, key, coerced)
            pkey = "%s__%s" % (node_id, key)
            self.compiler.data["controls"]["params"][pkey] = str(coerced)
            n += 1
        self._status_override = "已更新 %d 个节点参数" % n
        self._dirty = True
        self._push_now()
        return n

    def reset_node_params(self, node_id):
        defaults = self.runtime.node_default_params.get(node_id)
        if defaults is None:
            raise ValueError("未知节点: %s" % node_id)
        values = copy.deepcopy(defaults)
        return self.batch_set_params(node_id, values)

    def replace_project(self, project, runtime, source_name):
        old_rt = self.runtime
        self.set_demo(False)
        self._demo_thread = None
        try:
            old_rt.remove_tap(self._on_tap)
        except Exception:
            pass
        self.project = project
        self.runtime = runtime
        self.source_name = source_name
        self.monitoring = False
        self.intent = default_intent(project)
        self.compiler = IntentCompiler(project, runtime)
        self.compiler.edit_mode = True
        self.compiled = self.compiler.compile(self.intent)
        self._status_override = "已导入方案: %s" % source_name
        runtime.add_tap(self._on_tap)
        if self.comm_server is not None:
            self.comm_server.project = project
            self.comm_server.runtime = runtime
            runtime.tcp_sender = self.comm_server.send_to_device
        msgs = [{"version": "1.0", "deleteSurface": {"surfaceId": self.compiled["surfaceId"]}}] + \
            self.compiler.create_surface_messages(self.compiled)
        self.broadcast_a2ui(msgs)
        self.broadcast_project_meta()
        self._push_now()
        try:
            old_rt.close()
        except Exception:
            pass

    # ---------------- Transport ----------------

    def broadcast_json(self, payload):
        raw = json.dumps(payload, ensure_ascii=False)
        with self.clients_lock:
            targets = list(self.clients)
        dead = []
        for ws in targets:
            try:
                ws.send(raw)
            except Exception:
                dead.append(ws)
        if dead:
            with self.clients_lock:
                for ws in dead:
                    self.clients.discard(ws)

    def broadcast_a2ui(self, messages):
        self.broadcast_json({"type": "a2ui", "messages": messages})

    def send_to(self, ws, payload):
        ws.send(json.dumps(payload, ensure_ascii=False))

    def get_chat_history(self):
        with self._chat_lock:
            return [dict(m) for m in self.chat_messages]

    def _load_chat_history(self):
        if not self.chat_history_file or not os.path.isfile(self.chat_history_file):
            return []
        try:
            with open(self.chat_history_file, encoding="utf-8") as f:
                raw = json.load(f)
            items = raw.get("messages") if isinstance(raw, dict) else raw
            if not isinstance(items, list):
                return []
            out = []
            for it in items[-self.MAX_CHAT_HISTORY:]:
                if isinstance(it, dict) and isinstance(it.get("text"), str) and it["text"]:
                    role = it.get("role")
                    if role not in ("user", "bot", "error"):
                        role = "bot"
                    entry = {"role": role, "text": it["text"], "ts": it.get("ts") or time.time()}
                    if it.get("chatId"):
                        entry["chatId"] = str(it["chatId"])
                    out.append(entry)
            return out
        except Exception:
            return []

    def _save_chat_history_locked(self):
        if not self.chat_history_file:
            return
        try:
            folder = os.path.dirname(self.chat_history_file)
            if folder and not os.path.isdir(folder):
                os.makedirs(folder)
            tmp = self.chat_history_file + ".tmp"
            payload = {"version": 1, "messages": self.chat_messages[-self.MAX_CHAT_HISTORY:]}
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.chat_history_file)
        except Exception:
            pass

    def append_chat_message(self, role, text, chat_id=None):
        if not text:
            return
        if role not in ("user", "bot", "error"):
            role = "bot"
        entry = {"role": role, "text": str(text), "ts": time.time()}
        if chat_id:
            entry["chatId"] = str(chat_id)
        with self._chat_lock:
            self.chat_messages.append(entry)
            if len(self.chat_messages) > self.MAX_CHAT_HISTORY:
                self.chat_messages = self.chat_messages[-self.MAX_CHAT_HISTORY:]
            self._save_chat_history_locked()

    def clear_chat_history(self):
        with self._chat_lock:
            self.chat_messages = []
            self._save_chat_history_locked()
        self.broadcast_json({"type": "chat_history", "messages": []})

    def send_initial_state(self, ws):
        from ..a2ui.compiler import CATALOG_ID
        msgs = [
            {"version": "1.0", "deleteSurface": {"surfaceId": self.compiled["surfaceId"]}},
        ] + self.compiler.create_surface_messages(self.compiled)
        self.send_to(ws, {"type": "a2ui", "messages": msgs})
        self.send_to(ws, {"type": "catalog", "catalogId": CATALOG_ID})
        self.send_to(ws, {"type": "project_info", "name": self.source_name, "flows": [f["name"] for f in self.project.flows]})
        self.send_to(ws, {"type": "monitor_state", "enabled": self.monitoring})
        self.send_to(ws, {"type": "chat_history", "messages": self.get_chat_history()})

    # ---------------- Client message handling ----------------

    def handle_ws(self, ws):
        with self.clients_lock:
            self.clients.add(ws)
        try:
            self.send_initial_state(ws)
            for raw in ws:
                if self._stop.is_set():
                    break
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                try:
                    self.handle_client_message(ws, msg)
                except Exception as exc:
                    traceback.print_exc()
                    try:
                        self.send_to(ws, {"type": "toast", "text": "操作失败: %s" % exc})
                    except Exception:
                        pass
        except Exception:
            pass
        finally:
            with self.clients_lock:
                self.clients.discard(ws)

    def handle_client_message(self, ws, msg):
        mtype = msg.get("type")
        if mtype == "ping":
            self.send_to(ws, {"type": "pong", "ts": time.time()})
        elif mtype == "run_flow":
            flow_ref = msg.get("flowRef") or msg.get("flow")
            self.runtime.trigger_flow_async(flow_ref, reason="ui-action")
            self._status_override = "已触发流程: %s" % flow_ref
            self._dirty = True
        elif mtype == "set_param":
            nid, key, val = msg.get("nodeId"), msg.get("key"), msg.get("value")
            cur = self.runtime.node_params.get(nid, {}).get(key)
            coerced = coerce_param_value(cur, val)
            self.runtime.set_parameter(nid, key, coerced)
            pkey = "%s__%s" % (nid, key)
            self.compiler.data["controls"]["params"][pkey] = str(coerced)
            self._status_override = "参数已更新: %s = %s" % (key, coerced)
            self._dirty = True
        elif mtype == "tcp_trigger":
            text = str(msg.get("text") or "weld_surface,trigger")
            if self.comm_server is not None:
                self.comm_server.inject_text(text)
            else:
                self.runtime.trigger_flow_async(text.split(",")[0], reason="tcp-sim")
            self._status_override = "已注入 TCP 指令: " + text
            self._dirty = True
        elif mtype in ("set_demo", "set_auto_run"):
            en = bool(msg.get("enabled"))
            self.set_demo(en, float(msg.get("interval", 3.0)))
            self._status_override = "已进入连续自动运行" if en else "已停止自动运行"
            self._dirty = True
            self._push_now()
        elif mtype == "set_intent":
            intent = msg.get("intent")
            if isinstance(intent, dict) and isinstance(intent.get("widgets"), list):
                self.apply_intent(normalize_intent(intent, self.project))
            else:
                self.send_to(ws, {"type": "error", "message": "intent 必须包含 widgets 数组"})
        elif mtype == "set_widget_boxes":
            self.set_widget_boxes(msg)
        elif mtype == "edit_widget":
            self.edit_widget(msg)
        elif mtype == "publish_monitor":
            self.set_monitoring(bool(msg.get("enabled")))
        elif mtype == "set_params":
            n = self.batch_set_params(str(msg.get("nodeId")), msg.get("values") or {})
            self.send_to(ws, {"type": "params_changed", "nodeId": msg.get("nodeId")})
            self.send_to(ws, {"type": "toast", "text": "已应用 %d 个参数修改，立即对后续运行生效" % n})
        elif mtype == "reset_params":
            n = self.reset_node_params(str(msg.get("nodeId")))
            self.send_to(ws, {"type": "params_changed", "nodeId": msg.get("nodeId")})
            self.send_to(ws, {"type": "toast", "text": "已恢复该节点默认参数（%d 项）" % n})
        elif mtype == "reset_layout":
            self.apply_intent(default_intent(self.project))
        elif mtype == "chat":
            text = str(msg.get("text") or "")
            chat_id = str(msg.get("chatId") or "")
            if text.strip():
                self.append_chat_message("user", text.strip())
            if self.chat_handler is not None:
                threading.Thread(target=self._run_chat, args=(text, chat_id), daemon=True).start()
            else:
                self.broadcast_json({"type": "chat_reply", "text": "对话编排服务未启用。当前可通过顶部按钮、右侧参数面板或 TCP 指令控制看板。"})
        elif mtype == "clear_chat":
            self.clear_chat_history()
        elif mtype == "action":
            action = msg.get("action") or {}
            ev = action.get("event") or {}
            name = ev.get("name", "")
            ctx = ev.get("context") or {}
            if name == "run_flow" and ctx.get("flowRef"):
                self.runtime.trigger_flow_async(ctx["flowRef"], reason="ui-event")
            elif name == "set_param":
                self.handle_client_message(ws, {"type": "set_param", **ctx})

    def _run_chat(self, text, chat_id=None):
        chat_id = chat_id or ("srv%d" % int(time.time() * 1000))
        try:
            params = inspect.signature(self.chat_handler).parameters
            streaming = len(params) >= 3
        except (TypeError, ValueError):
            streaming = False

        if streaming:
            def push_delta(delta):
                if delta:
                    self.broadcast_json({"type": "chat_delta", "chatId": chat_id, "delta": delta})
            try:
                reply = self.chat_handler(text, self, push_delta)
                final_text = reply or ""
                self.append_chat_message("bot", final_text, chat_id=chat_id)
                self.broadcast_json({"type": "chat_done", "chatId": chat_id, "text": final_text})
            except Exception as exc:
                err_text = "处理失败: %s: %s" % (type(exc).__name__, exc)
                self.append_chat_message("error", err_text, chat_id=chat_id)
                self.broadcast_json({
                    "type": "chat_done", "chatId": chat_id,
                    "text": err_text, "error": True,
                })
            return

        try:
            reply = self.chat_handler(text, self)
            if reply:
                self.append_chat_message("bot", reply, chat_id=chat_id)
                self.broadcast_json({"type": "chat_reply", "text": reply})
        except Exception as exc:
            err_text = "处理失败: %s: %s" % (type(exc).__name__, exc)
            self.append_chat_message("error", err_text, chat_id=chat_id)
            self.broadcast_json({"type": "chat_reply", "text": err_text})

    def apply_intent(self, intent):
        old_surface = self.compiled["surfaceId"]
        self.intent = intent
        self.compiler.data = {}
        fresh = IntentCompiler(self.project, self.runtime)
        fresh.history = self.compiler.history
        fresh.edit_mode = self.compiler.edit_mode
        self.compiler = fresh
        self.compiled = fresh.compile(intent)
        self.layout_history.append(intent)
        msgs = [
            {"version": "1.0", "deleteSurface": {"surfaceId": old_surface}},
        ] + self.compiler.create_surface_messages(self.compiled)
        self.broadcast_a2ui(msgs)
        self._dirty = True
