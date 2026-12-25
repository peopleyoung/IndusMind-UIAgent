import socket
import socketserver
import threading
import time


def _decode_bytes(b):
    for enc in ("utf-8", "gbk"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", errors="replace")


def _check_rule(val, rule):
    op = str(rule.get("op", "equal")).lower()
    target = str(rule.get("value", ""))
    sval = "" if val is None else str(val)
    if op in ("equal", "eq", "=="):
        return sval == target
    if op in ("not-equal", "ne", "!="):
        return sval != target
    if op in ("contains", "include"):
        return target in sval
    if op in ("starts-with", "startswith"):
        return sval.startswith(target)
    return False


class _TcpHandler(socketserver.BaseRequestHandler):
    def handle(self):
        srv = self.server.owner
        srv._register_client(self.request)
        buf = b""
        try:
            self.request.settimeout(1.0)
            while not srv._stopped:
                try:
                    chunk = self.request.recv(4096)
                except socket.timeout:
                    # flush buffered text that had no trailing newline
                    if buf:
                        text = _decode_bytes(buf).strip()
                        buf = b""
                        if text:
                            srv._on_text(text, self.client_address)
                    continue
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = _decode_bytes(line).strip()
                    if text:
                        srv._on_text(text, self.client_address)
                # also process small complete chunks without newline promptly
                if buf and len(buf) < 256 and (b"," in buf or b";" in buf):
                    text = _decode_bytes(buf).strip()
                    buf = b""
                    if text:
                        srv._on_text(text, self.client_address)
        finally:
            srv._unregister_client(self.request)


class _ThreadingTcpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class TcpCommServer(object):
    def __init__(self, project, runtime, host="127.0.0.1", port=5000):
        self.project = project
        self.runtime = runtime
        self.host = host
        self.port = port
        self._server = None
        self._thread = None
        self._clients = []
        self._lock = threading.Lock()
        self._stopped = False

    def start(self):
        self._stopped = False
        self._server = _ThreadingTcpServer((self.host, self.port), _TcpHandler)
        self._server.owner = self
        self.port = self._server.server_address[1]
        runtime_sender = self.send_to_device
        self.runtime.tcp_sender = runtime_sender
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.2},
                                        name="tcp-server", daemon=True)
        self._thread.start()
        return self.port

    def stop(self):
        self._stopped = True
        with self._lock:
            clients = list(self._clients)
            self._clients = []
        for s in clients:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                s.close()
            except Exception:
                pass
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def _register_client(self, sock):
        with self._lock:
            self._clients.append(sock)

    def _unregister_client(self, sock):
        with self._lock:
            if sock in self._clients:
                self._clients.remove(sock)

    def send_to_device(self, device_id, text):
        data = text.encode("utf-8")
        with self._lock:
            clients = list(self._clients)
        sent = 0
        for s in clients:
            try:
                s.sendall(data)
                sent += 1
            except Exception:
                pass
        return sent

    def inject_text(self, text, addr=("local-ui", 0)):
        """Inject simulated RX text through the same rule/trigger pipeline as real TCP RX."""
        self._on_text(str(text).strip(), addr)

    def _on_text(self, text, addr):
        self.runtime.comm_log.append({"dir": "rx", "text": text, "addr": addr, "timestamp": time.time()})
        self.runtime._emit({"type": "comm_rx", "text": text, "addr": str(addr)})

        for ev in self.project.receive_events:
            if not self._match_event(ev, text):
                continue
            for tr in self.project.triggers:
                if tr.get("eventId") == ev["id"] or (not tr.get("eventId") and tr.get("kind") == "event"):
                    self._execute_trigger(tr, text)

    def _match_event(self, ev, text):
        mode = ev.get("mode", "text-assembly")
        sep = ev.get("separator", ",") or ","
        parts = text.split(sep)
        fields = {}
        for idx, f in enumerate(ev.get("fields", [])):
            name = f.get("name") or ("in%d" % (idx + 1))
            start = int(f.get("start", 0) or 0)
            length = int(f.get("length", 0) or 0)
            if start > 0 or length > 0:
                fields[name] = text[start:start + length] if length > 0 else text[start:]
            else:
                fields[name] = parts[idx] if idx < len(parts) else ""

        rules = ev.get("rules", [])
        if rules:
            return all(_check_rule(fields.get(r.get("field")), r) for r in rules)
        return True

    def _execute_trigger(self, tr, source_text):
        cmd = tr.get("command", "")
        if cmd == "run-flow" or not cmd:
            target = tr.get("targetId", "")
            if target:
                self.runtime.trigger_flow_async(target, reason="tcp-trigger:" + source_text)
            else:
                for fname in self.project.non_queue_triggered_flow_names():
                    self.runtime.trigger_flow_async(fname, reason="tcp-trigger-all:" + source_text)
