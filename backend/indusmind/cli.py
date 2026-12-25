"""Command-line entry point and dependency composition root for IndusMind backend."""

import argparse
import logging
import os
import sys
import time

from .agent.chat_service import create_chat_handler
from .core.config import load_config
from .core.paths import chat_history_file as default_chat_history_file
from .engine.comm import TcpCommServer
from .engine.importer import load_project
from .engine.kernel import Runtime
from .server import BackendApp

logger = logging.getLogger("indusmind")


def build_parser():
    parser = argparse.ArgumentParser(description="IndusMind 视觉检测平台后端服务")
    parser.add_argument("--config", default=None, help="配置文件路径（默认 config/config.json）")
    parser.add_argument("--http-host", default="0.0.0.0")
    parser.add_argument("--http-port", type=int, default=8080)
    parser.add_argument("--ws-host", default="0.0.0.0")
    parser.add_argument("--ws-port", type=int, default=8765)
    parser.add_argument("--tcp-host", default=None)
    parser.add_argument("--tcp-port", type=int, default=None)
    parser.add_argument("--demo-interval", type=float, default=0.0, help="连续自动运行间隔秒数（0=关闭）")
    parser.add_argument("--no-autorun", action="store_true")
    parser.add_argument("--dist-dir", default=None, help="前端构建产物目录（默认 frontend/dist）")
    parser.add_argument("--chat-history-file", default=None, help="对话记录持久化文件路径（默认 data/chat_history.json）")
    return parser


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", stream=sys.stdout)
    args = build_parser().parse_args(argv)

    cfg = load_config(args.config)
    project = load_project(cfg["_resolved_project_file"])
    runtime = Runtime(project, path_mappings=cfg["_resolved_mappings"], auto_queue_trigger=True)

    tcp_cfg = cfg.get("tcp", {})
    tcp_host = args.tcp_host or tcp_cfg.get("host", "127.0.0.1")
    tcp_port = args.tcp_port if args.tcp_port is not None else int(tcp_cfg.get("port", 5000))
    comm = TcpCommServer(project, runtime, host=tcp_host, port=tcp_port)
    try:
        comm.start()
    except OSError:
        logger.warning("TCP 端口 %s 被占用，改用随机可用端口", tcp_port)
        comm = TcpCommServer(project, runtime, host=tcp_host, port=0)
        comm.start()
    logger.info("TCP comm server listening on %s:%d", tcp_host, comm.port)

    app = BackendApp(
        project, runtime,
        http_host=args.http_host, http_port=args.http_port,
        ws_host=args.ws_host, ws_port=args.ws_port,
        comm_server=comm, dist_dir=args.dist_dir,
        chat_history_file=args.chat_history_file or default_chat_history_file(),
    )
    app.hub.chat_handler = create_chat_handler(args.config)
    ports = app.start()
    logger.info("HTTP serving http://127.0.0.1:%d  (REST API + built frontend)", ports["httpPort"])
    logger.info("A2UI WebSocket listening on ws://127.0.0.1:%d", ports["wsPort"])

    try:
        if not args.no_autorun:
            for fname in project.non_queue_triggered_flow_names():
                runtime.run_flow(fname, reason="startup-autorun")
            if "三工位_结果汇总输出" in project.flow_by_name:
                runtime.trigger_flow_async("三工位_结果汇总输出", reason="startup-autorun")
            runtime.wait_idle(8.0)

        if args.demo_interval > 0:
            app.hub.set_demo(True, args.demo_interval)

        logger.info("IndusMind backend ready (Ctrl+C to stop)")
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        logger.info("Shutting down...")
    finally:
        app.stop()
        comm.stop()
        runtime.close()


if __name__ == "__main__":
    main()
