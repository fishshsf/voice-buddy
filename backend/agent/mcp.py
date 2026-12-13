"""用本地标准输入输出连接 Cua Driver，只向模型公开限定的窗口操作。"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from ..config import ROOT


class TaskError(Exception):
    pass


class Driver:
    def __init__(self, timeout: float):
        self.timeout = timeout
        self.process = None
        self.sequence = 0

    async def request(self, method, params):
        self.sequence += 1
        data = {"jsonrpc": "2.0", "id": self.sequence, "method": method, "params": params}
        self.process.stdin.write(json.dumps(data).encode() + b"\n")
        await self.process.stdin.drain()
        while True:
            line = await asyncio.wait_for(self.process.stdout.readline(), self.timeout)
            if not line:
                raise TaskError("桌面服务已断开，请重新执行。")
            msg = json.loads(line)
            if msg.get("id") == self.sequence:
                if "error" in msg:
                    return {
                        "isError": True,
                        "content": [
                            {"type": "text", "text": str(msg["error"].get("message"))[:350]}
                        ],
                    }
                return msg["result"]

    async def call(self, tool, **args):
        if not self.process:
            if getattr(sys, "frozen", False):
                directory = ROOT / "driver"
            else:
                import importlib.util

                directory = Path(importlib.util.find_spec("cua_driver").origin).parent / "bin"
            env = {
                k: v for k, v in os.environ.items() if k not in {"DEEPSEEK_API_KEY", "BUDDY_TOKEN"}
            }
            env["DO_NOT_TRACK"] = "1"
            self.process = await asyncio.create_subprocess_exec(
                str(directory / "cua-driver.exe"),
                "mcp",
                "--direct",
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=16 * 1024 * 1024,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            await self.request(
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "xiaopeng", "version": "1.0"},
                },
            )
            self.process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        return await self.request("tools/call", {"name": tool, "arguments": args})

    async def close(self):
        if self.process and self.process.returncode is None:
            self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), 1.2)
            except TimeoutError:
                self.process.kill()
                await self.process.wait()
