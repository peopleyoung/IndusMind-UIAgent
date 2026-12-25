"""Backend application composition: REST/HTTP server, WebSocket server, recipe lifecycle."""

import os
import re
import threading
import time
import traceback

from websockets.sync.server import serve as ws_serve

from ..core.paths import dist_dir as default_dist_dir, upload_dir as default_upload_dir
from ..engine.importer import load_project
from ..engine.kernel import Runtime
from .http import create_http_server
from .hub import A2uiHub


class BackendApp(object):
    def __init__(self, project, runtime, intent=None,
                 http_host="0.0.0.0", http_port=8080,
                 ws_host="0.0.0.0", ws_port=8765,
                 comm_server=None, dist_dir=None, upload_dir=None, chat_history_file=None):
        self.project = project
        self.runtime = runtime
        self.hub = A2uiHub(project, runtime, intent=intent, comm_server=comm_server,
                           chat_history_file=chat_history_file)
        self.http_host = http_host
        self.http_port = http_port
        self.ws_host = ws_host
        self.ws_port = ws_port
        self.dist_dir = os.path.abspath(dist_dir or default_dist_dir())
        self.upload_dir = os.path.abspath(upload_dir or default_upload_dir())
        self._httpd = None
        self._http_thread = None
        self._ws_server = None
        self._ws_thread = None

    def import_recipe(self, data_bytes, filename):
        filename = os.path.basename(str(filename or "recipe.improject"))
        if not filename.lower().endswith(".improject"):
            raise ValueError("请上传 .improject 格式的方案文件")
        if not os.path.isdir(self.upload_dir):
            os.makedirs(self.upload_dir)
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", filename)
        save_path = os.path.join(self.upload_dir, time.strftime("%Y%m%d_%H%M%S_") + safe)
        with open(save_path, "wb") as f:
            f.write(data_bytes)
        try:
            new_project = load_project(save_path)
        except Exception as exc:
            raise ValueError("方案文件解析失败: %s" % exc)

        new_rt = Runtime(new_project, path_mappings=self.runtime.path_mappings, auto_queue_trigger=True)
        self.hub.replace_project(new_project, new_rt, filename)
        self.project = new_project
        self.runtime = new_rt

        def warmup():
            try:
                time.sleep(0.2)
                for fname in new_project.non_queue_triggered_flow_names()[:4]:
                    new_rt.run_flow(fname, reason="import-warmup")
                summary_flows = [f["name"] for f in new_project.flows
                                 if f["name"] not in new_project.non_queue_triggered_flow_names()]
                for sname in summary_flows[:1]:
                    new_rt.trigger_flow_async(sname, reason="import-warmup")
                new_rt.wait_idle(10.0)
            except Exception:
                traceback.print_exc()

        threading.Thread(target=warmup, name="recipe-warmup", daemon=True).start()
        node_count = sum(len(f["nodes"]) for f in new_project.flows)
        self.hub.broadcast_json({"type": "toast",
                                 "text": "方案《%s》导入成功：%d 条流程、%d 个节点，正在预热运行" % (filename, len(new_project.flows), node_count)})
        return {"name": filename, "flows": [f["name"] for f in new_project.flows],
                "flowCount": len(new_project.flows), "nodeCount": node_count, "path": save_path}

    def start(self):
        self._ws_server = ws_serve(self.hub.handle_ws, self.ws_host, self.ws_port)
        self.ws_port = self._ws_server.socket.getsockname()[1]
        self._ws_thread = threading.Thread(target=self._ws_server.serve_forever, name="ws-a2ui", daemon=True)
        self._ws_thread.start()

        self._httpd = create_http_server(self, self.http_host, self.http_port)
        self.http_port = self._httpd.server_address[1]
        self._http_thread = threading.Thread(target=self._httpd.serve_forever, name="http-api", daemon=True)
        self._http_thread.start()
        return {"httpPort": self.http_port, "wsPort": self.ws_port}

    def stop(self):
        self.hub.stop()
        if self._ws_server is not None:
            try:
                self._ws_server.shutdown()
            except Exception:
                pass
            try:
                self._ws_server.close()
            except Exception:
                pass
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
