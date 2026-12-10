# -*- coding: utf-8 -*-
"""Handify Studio 启动入口（支持本地浏览器模式与原生桌面窗口模式）。"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser

import uvicorn

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(ROOT_DIR, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from handify.web import app  # noqa: E402


def find_free_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def wait_for_server(host: str, port: int, timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.25)
            if s.connect_ex((host, port)) == 0:
                return True
        time.sleep(0.1)
    return False


def main():
    parser = argparse.ArgumentParser(description="启动 Handify Studio 本地可视化工作台")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1，局域网共享可填 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8765, help="首选端口（默认 8765，占用时自动顺延）")
    parser.add_argument(
        "--mode",
        choices=["browser", "desktop"],
        default="browser",
        help="启动形态：browser(自动打开浏览器，推荐) / desktop(独立桌面窗口，基于 pywebview)",
    )
    parser.add_argument("--no-open", action="store_true", help="仅启动服务，不自动打开窗口或浏览器")
    args = parser.parse_args()

    port = find_free_port(args.host, args.port)
    open_host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
    url = f"http://{open_host}:{port}"

    print(f"[Handify Studio] 服务已准备启动: {url}")

    if args.mode == "desktop" and not args.no_open:
        try:
            import webview  # type: ignore
        except ImportError:
            print("[提示] 未安装 pywebview，自动回退为浏览器模式。可运行 pip install pywebview 启用独立桌面窗口。")
            args.mode = "browser"
        else:
            config = uvicorn.Config(app, host=args.host, port=port, log_level="warning")
            server = uvicorn.Server(config)
            th = threading.Thread(target=server.run, daemon=True)
            th.start()
            wait_for_server(open_host, port)
            webview.create_window(
                "Handify Studio · 手写体作业工作台",
                url,
                width=1440,
                height=900,
                min_size=(1060, 680),
            )
            webview.start()
            server.should_exit = True
            return

    if not args.no_open:
        def _open_browser():
            if wait_for_server(open_host, port):
                webbrowser.open(url)

        threading.Thread(target=_open_browser, daemon=True).start()

    uvicorn.run(app, host=args.host, port=port, log_level="info")


if __name__ == "__main__":
    main()
