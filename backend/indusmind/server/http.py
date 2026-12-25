"""REST API endpoints and production static file hosting."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
import traceback
from urllib.parse import parse_qs, urlparse

from .. import __version__
from .params import build_params_schema

_MIME_OVERRIDES = {
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".html": "text/html; charset=utf-8",
}


class _ApiHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, handler_cls, app):
        self.app = app
        super(_ApiHttpServer, self).__init__(server_address, handler_cls)


class ApiHttpHandler(BaseHTTPRequestHandler):
    server_version = "IndusMindHTTP/%s" % __version__

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, content_type, body, extra_headers=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, "application/json; charset=utf-8",
                   json.dumps(obj, ensure_ascii=False).encode("utf-8"), {"Cache-Control": "no-store"})

    def _file(self, path, cache_control=None):
        ext = os.path.splitext(path)[1].lower()
        ctype = _MIME_OVERRIDES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            data = f.read()
        headers = {"Cache-Control": cache_control} if cache_control else None
        self._send(200, ctype, data, headers)

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/api/upload":
            self._json({"ok": False, "error": "unknown endpoint"}, 404)
            return
        try:
            qs = parse_qs(urlparse(self.path).query)
            filename = (qs.get("filename") or ["recipe.improject"])[0]
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0 or length > 256 * 1024 * 1024:
                raise ValueError("文件为空或超过 256MB 限制")
            body = self.rfile.read(length)
            info = self.server.app.import_recipe(body, filename)
            self._json(dict({"ok": True}, **info))
        except Exception as exc:
            traceback.print_exc()
            self._json({"ok": False, "error": str(exc)}, 400)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        app = self.server.app
        path = urlparse(self.path).path

        if path == "/api/health":
            self._json({"ok": True, "flows": len(app.project.flows),
                        "surfaceId": app.hub.compiled["surfaceId"], "version": __version__})
            return
        if path == "/api/config":
            self._json({"wsPort": app.ws_port, "version": __version__})
            return
        if path.startswith("/api/frames/") and path.endswith(".jpg"):
            fid = path[len("/api/frames/"):-4]
            jpg = app.runtime.get_frame_jpeg(fid)
            if jpg is None:
                self._json({"error": "frame not found"}, 404)
            else:
                self._send(200, "image/jpeg", jpg, {"Cache-Control": "no-store"})
            return
        if path == "/api/manifest":
            self._json(app.project.manifest())
            return
        if path == "/api/params":
            self._json(build_params_schema(app.project, app.runtime))
            return
        if path == "/api/project_info":
            self._json({"name": app.hub.source_name, "monitoring": app.hub.monitoring,
                        "flows": [f["name"] for f in app.project.flows]})
            return
        if path.startswith("/api/"):
            self._json({"error": "not found", "path": path}, 404)
            return

        self._serve_static(app.dist_dir, path)

    def _serve_static(self, dist_dir, req_path):
        dist_dir = os.path.abspath(dist_dir)
        rel = "index.html" if req_path in ("/", "") else req_path.lstrip("/")
        full = os.path.abspath(os.path.normpath(os.path.join(dist_dir, rel)))
        inside = full == dist_dir or full.startswith(dist_dir + os.sep)
        if inside and os.path.isfile(full):
            is_html = full.lower().endswith(".html")
            self._file(full, cache_control="no-cache" if is_html else None)
            return
        idx = os.path.join(dist_dir, "index.html")
        if os.path.isfile(idx):
            self._file(idx, cache_control="no-cache")
        else:
            self._json({"error": "frontend build not found; run `npm run build` in frontend/"}, 404)


def create_http_server(app, host, port):
    return _ApiHttpServer((host, port), ApiHttpHandler, app)
