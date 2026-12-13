"""用本地标准输入输出连接 Cua Driver，只向模型公开限定的窗口操作。"""

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import win32api
import win32gui
import win32process

from .config import LOG, ROOT
from .windows import run


class TaskError(Exception):
    pass


class Driver:
    def __init__(self):
        self.process = None
        self.sequence = 0

    async def request(self, method, params):
        self.sequence += 1
        data = {"jsonrpc": "2.0", "id": self.sequence, "method": method, "params": params}
        self.process.stdin.write(json.dumps(data).encode() + b"\n")
        await self.process.stdin.drain()
        while True:
            line = await asyncio.wait_for(self.process.stdout.readline(), 20)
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


# 只按名称匹配开始菜单，不把模型生成的路径或参数交给系统执行。
APPS = r"""
$needle=[Console]::In.ReadToEnd()
$folder=(New-Object -ComObject Shell.Application).Namespace('shell:AppsFolder')
$apps=@($folder.Items() | Where-Object {$_.Name -eq $needle})
if ($apps.Count -eq 1) {
    $apps[0].InvokeVerb('open')
    Write-Output "ok"
} else {
    $folder.Items() | Where-Object {$_.Name.IndexOf($needle,[StringComparison]::OrdinalIgnoreCase) -ge 0} |
      Select-Object -First 6 | ForEach-Object {$_.Name}
}
"""
BLOCK = r"(?i)cmd|powershell|pwsh|terminal|regedit|终端|命令提示符|脚本|注册表|运行$|控制台|wscript|cscript|管理工具|^小鹏$|xiaopeng|^electron$|^python"
ALIASES = {
    "微信": "weixin|wechat",
    "网易云音乐": "cloudmusic",
    "记事本": "notepad",
    "计算器": "calculator",
}


def windows(query):
    rows = {}

    def callback(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        try:
            handle = win32api.OpenProcess(0x1000, False, pid)
            name = Path(win32process.GetModuleFileNameEx(handle, 0)).stem
            handle.Close()
        except Exception:
            return
        if re.search(BLOCK, name) or re.search(BLOCK, title):
            return
        keys = [query.lower(), *ALIASES.get(query, query).split("|")]
        if any(k.lower() in (name + " " + title).lower() for k in keys):
            rows[hwnd] = (pid, name, title[:96])

    win32gui.EnumWindows(callback, None)
    return rows


def dangerous(tool, a, goal, label=""):
    risk = re.search(
        r"发送|发消息|付款|支付|购买|下单|转账|删除|提交|发布|上传|卸载|清空|分享|确认|send\b|delete\b",
        a.get("reason", "") + label,
        re.I,
    )
    message = re.search(r"发|告诉|回复|转达|通知|联系|私信|聊天|说一|message|send", goal, re.I)
    return bool(
        a.get("sensitive")
        or a.get("foreground")
        or risk
        or (
            message
            and (
                tool == "click"
                or (
                    tool == "press_key"
                    and a.get("key", "").lower()
                    in {"return", "enter", "space", "ctrl+enter", "ctrl+return"}
                )
            )
        )
    )


class Desktop:
    def __init__(self, goal, ask, screenshots):
        self.driver = Driver()
        self.goal = goal
        self.ask = ask
        self.screenshots = screenshots
        self.targets = {}
        self.last = None
        self.last_text = ""
        self.capture = None

    async def execute(self, tool, a):
        if tool in {"open_app", "windows"}:
            name = a["app"].strip()
            if not name or len(name) > 64 or re.search(BLOCK, name):
                return "不能操作此应用。"
            if tool == "open_app":
                result = (await asyncio.to_thread(run, APPS, name)).decode().strip()
                if result != "ok":
                    return "请核对开始菜单名称。类似名称：" + (result or "无")
                await asyncio.sleep(1)
            found = await asyncio.to_thread(windows, name)
            self.targets.update(found)
            return ("系统已接受启动请求。" if tool == "open_app" else "") + (
                "\n".join(f"窗口 {h} {v[1]} {v[2]}" for h, v in found.items())
                or "没有匹配的可见窗口，请稍后再次查询。"
            )
        hwnd = int(a["window"])
        if hwnd not in self.targets or not win32gui.IsWindow(hwnd):
            return "先用 windows 获取当前窗口编号。"
        pid, name, title = self.targets[hwnd]
        if win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
            return "窗口已变化，重新获取。"
        args = {"pid": pid, "window_id": hwnd}
        if tool == "observe":
            image = bool(a.get("image"))
            if image and not self.screenshots:
                return "截图权限未开启。使用控件树，确实需要时提示用户在设置中打开截图辅助。"
            result = await self.driver.call(
                "get_window_state",
                **args,
                include_accessibility_tree=True,
                include_screenshot=image,
                max_elements=160,
                max_depth=18,
                max_image_dimension=1280,
            )
            self.last = None if result.get("isError") else hwnd
            contents = []
            self.last_text = ""
            for block in result.get("content", []):
                if block["type"] == "text":
                    t = block["text"][:9500]
                    self.last_text += t
                    contents.append({"type": "text", "text": t})
                elif image and block["type"] == "image":
                    contents.append(
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": block["mimeType"],
                                "data": block["data"],
                            },
                        }
                    )
            info = result.get("structuredContent") or {}
            self.capture = info.get("capture_id") or (info.get("screenshot") or {}).get(
                "capture_id"
            )
            self.snapshot = info.get("snapshot_id")
            if not self.snapshot:
                m = re.search(r"\bs[0-9a-f]{8,}\b", self.last_text)
                self.snapshot = m[0] if m else None
            if self.snapshot:
                contents.insert(
                    0, {"type": "text", "text": f"快照 {self.snapshot}，操作时使用 [N] 的数字。"}
                )
            return contents or "没有可读取的内容。"
        if self.last != hwnd:
            return "请先 observe 获取新快照。"
        if tool not in {"click", "type_text", "press_key"}:
            return "操作不允许"
        label = ""
        if tool != "press_key" and a.get("index") is not None:
            index = int(a["index"])
            if not self.snapshot:
                return "无快照编号，请重新读取。"
            args["element_token"] = f"{self.snapshot}:{index}"
            label = next(
                (line[:150] for line in self.last_text.splitlines() if f"[{index}]" in line), ""
            )
        if tool == "click":
            if "element_token" not in args:
                if not self.capture:
                    return "需要新的窗口截图或控件编号。"
                args.update(x=int(a["x"]), y=int(a["y"]), capture_id=self.capture)
            args["count"] = 2 if a.get("double") else 1
        if tool == "type_text":
            value = a["text"]
            if len(value) > 1000 or any(ord(ch) < 32 for ch in value):
                return "只能输入单行文字。"
            args["text"] = value
        if tool == "press_key":
            key = a["key"].lower().replace("enter", "return")
            if key not in {
                "return",
                "tab",
                "escape",
                "up",
                "down",
                "left",
                "right",
                "space",
                "ctrl+f",
                "ctrl+a",
                "ctrl+return",
            }:
                return "不允许这个快捷键。"
            if "+" in key:
                args["keys"] = key.split("+")
            else:
                args["key"] = key
        if (
            dangerous(tool, a, self.goal, label)
            or name.casefold() in {"weixin", "wechat", "qq"}
            and (tool == "click" and not label or tool == "press_key" and "return" in key)
        ):
            msg = f"请核对「{title}」的操作：{a.get('reason') or tool}"
            msg += "\n原始指令：" + self.goal[:300]
            if label:
                msg += "\n" + label
            if tool == "type_text":
                msg += "\n" + args["text"]
            if a.get("foreground"):
                msg += "\n这一步会切换到前台。"
            await self.ask(msg, ["确认执行"], True)
            if not win32gui.IsWindow(hwnd) or win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                raise TaskError("目标窗口已变化，已停止。")
        args["delivery_mode"] = "foreground" if a.get("foreground") else "background"
        self.last = None
        result = await self.driver.call("hotkey" if "keys" in args else tool, **args)
        LOG.info("desktop.result tool=%s error=%s", tool, bool(result.get("isError")))
        await asyncio.sleep(0.45)
        return (
            "\n".join(b["text"][:900] for b in result.get("content", []) if b["type"] == "text")
            or "请检查操作结果。"
        )
