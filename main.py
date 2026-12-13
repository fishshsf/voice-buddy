"""小鹏的本地 FastAPI 入口。桌面端通过匿名管道接收随机端口。"""

import asyncio
import os
import secrets
import socket
import sys
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.assistant import Assistant
from backend.config import LOG, Store, setup_log


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listen: bool | None = None
    speak: bool | None = None
    screenshots: bool | None = None
    wake: str | None = Field(
        None, min_length=2, max_length=12, pattern=r"^[\u4e00-\u9fffA-Za-z0-9]{2,12}$"
    )
    apiKey: str | None = Field(None, max_length=250)
    clearMemory: bool = False


class Command(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    approval: str | None = None


def create_app(token, store_factory=Store):
    @asynccontextmanager
    async def lifespan(app):
        bot = Assistant(store_factory())
        app.state.bot = bot
        LOG.info("app.ready")
        yield
        bot.voice.enable(False)
        if bot.job:
            bot.cancel()
            await asyncio.gather(bot.job, return_exceptions=True)
        bot.store.db.close()
        LOG.info("app.stop")

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def auth(request: Request, call_next):
        if not secrets.compare_digest(
            request.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
        ):
            return JSONResponse({}, status_code=403)
        return await call_next(request)

    @app.get("/state")
    async def state():
        return app.state.bot.snapshot()

    @app.post("/submit")
    async def submit(request: Command):
        if not app.state.bot.submit(request.text, approval=request.approval):
            raise HTTPException(409, "任务正在执行或确认已过期")
        return await state()

    @app.post("/settings")
    async def settings(request: Options):
        bot = app.state.bot
        if request.apiKey is not None:
            try:
                bot.store.save_key(request.apiKey)
                bot.configured = bool(bot.store.key())
            except ValueError:
                raise HTTPException(400, "密钥格式不正确") from None
        if request.clearMemory:
            bot.store.put("hotspot", "")
            bot.store.put("wifi", "")
            LOG.info("memory.cleared")
        bot.update(request.model_dump(exclude_none=True, exclude={"apiKey", "clearMemory"}))
        return await state()

    @app.post("/cancel")
    async def cancel():
        app.state.bot.cancel()
        return {"ok": True}

    @app.post("/clear")
    async def clear():
        if not app.state.bot.job:
            app.state.bot.messages.clear()
        return await state()

    return app


if __name__ == "__main__":
    setup_log()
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
