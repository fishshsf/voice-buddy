"""桌面端子进程入口。"""

import os
import socket
import sys

import uvicorn

from backend.api import create_app
from backend.config import Settings, setup_log

if __name__ == "__main__":
    setup_log(Settings.load())
    token = os.environ.pop("BUDDY_TOKEN", None)
    if not token:
        sys.exit("请从小鹏桌面端启动本地服务")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        conf = uvicorn.Config(
            create_app(token),
            log_config=None,
            access_log=False,
            ws="none",
            loop="asyncio",
            http="h11",
        )
        server = uvicorn.Server(conf)
        print(f"PORT={sock.getsockname()[1]}", flush=True)
        # 主进程退出时关闭服务，避免残留的后台监听。
        import threading

        def watch_parent():
            # 定时检查管道，阻塞读取标准输入会干扰 Windows 动态库初始化。
            import time

            import win32api
            import win32pipe

            try:
                handle = win32api.GetStdHandle(-10)
                while not server.should_exit:
                    win32pipe.PeekNamedPipe(handle, 0)
                    time.sleep(0.4)
            except win32api.error:
                pass
            finally:
                server.should_exit = True

        threading.Thread(target=watch_parent, daemon=True).start()
        server.run(sockets=[sock])
