"""只用测试数据，禁止单测操作实际网络、麦克风或聊天窗口。"""

import asyncio
import json
from time import monotonic

import httpx
import pytest

from backend import agent, assistant, wifi
from backend.assistant import Assistant
from backend.config import Store
from backend.driver import dangerous
from backend.voice import wake_command
from main import create_app


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("小鹏小鹏帮我打开热点", "帮我打开热点"),
        ("小鹏小鹏", ""),
        ("小彭 小朋，播放陈奕迅的歌", "播放陈奕迅的歌"),
        ("你好小鹏小鹏帮我连接 WiFi A", "帮我连接 WiFi A"),
        ("帮我打开热点", None),
        ("小鹏", None),
        ("小朋友去散步", None),
    ],
)
def test_wake(heard, expected):
    assert wake_command(heard, "小鹏小鹏") == expected


def test_custom():
    assert wake_command("你好小布打开微信", "你好小布") == "打开微信"
    assert wake_command("小鹏小鹏打开微信", "你好小布") is None


@pytest.mark.parametrize(
    ("reply", "answer"),
    [
        ("打开热点 a", "热点A"),
        ("第一个", "热点A"),
        ("第二个", "热点B"),
        ("本机", wifi.LOCAL),
        ("打开热点D", None),
    ],
)
def test_resolve(reply, answer):
    assert wifi.resolve(reply, ["热点A", "热点B", wifi.LOCAL]) == answer


def test_hotspot_conversation(tmp_path, monkeypatch):
    monkeypatch.setattr(assistant.Voice, "enable", lambda *args: None)
    devices = [wifi.Network(n, n) for n in ("热点A", "热点B", "热点C")]
    seen = []
    monkeypatch.setattr(wifi, "scan", lambda: devices)

    def connect(n):
        seen.append(n.name)
        return n.name == "热点A"

    monkeypatch.setattr(wifi, "connect", connect)

    async def test():
        s = Store(tmp_path)
        bot = Assistant(s)
        bot.update({"listen": True, "speak": False})
        bot.heard("请连接热点A")
        assert bot.job is None
        bot.heard("小鹏小鹏帮我打开热点")
        for _ in range(100):
            if bot.question:
                break
            await asyncio.sleep(0.01)
        assert bot.question["options"] == ["热点A", "热点B", "热点C", wifi.LOCAL]
        assert not seen
        bot.heard("打开热点 a")
        await bot.job
        assert seen == ["热点A"]
        s.db.close()
        # 再次启动后仍使用成功连接过且当前可见的热点。
        s = Store(tmp_path)
        bot = Assistant(s)
        bot.heard("小鹏小鹏")
        assert bot.listening_until > monotonic()
        bot.heard("帮我打开热点")
        await asyncio.wait_for(bot.job, 2)
        assert seen == ["热点A", "热点A"] and bot.question is None
        bot.heard("小鹏小鹏打开热点B")
        await asyncio.wait_for(bot.job, 2)
        assert seen[-1] == "热点B"
        assert s.get("hotspot") == "热点A"
        devices.pop(0)
        bot.heard("小鹏小鹏打开热点")
        await asyncio.sleep(0.1)
        assert bot.question and "热点A" not in bot.question["options"]
        bot.listening_until = monotonic() - 1
        bot.heard("第二个")
        assert not bot.follow.done()
        bot.cancel()
        await bot.job
        assert not bot.job and not bot.question and not bot.voice.busy
        s.db.close()

    asyncio.run(test())


def test_confirm(tmp_path, monkeypatch):
    async def task(text, store, ask, progress):
        await ask("确认发送？", ["确认执行"], True)
        return "成功"

    monkeypatch.setattr(assistant, "run_agent", task)
    monkeypatch.setattr(assistant.Voice, "enable", lambda *args: None)

    async def test():
        bot = Assistant(Store(tmp_path))
        bot.update({"speak": False, "listen": True})
        bot.submit("发消息")
        await asyncio.sleep(0)
        bot.heard("小鹏小鹏确认执行")
        assert not bot.submit("确认执行") and not bot.submit("确认执行", approval="过期")
        assert not bot.follow.done()
        assert bot.submit("确认执行", approval=bot.question["id"])
        await bot.job
        assert bot.messages[-1]["text"] == "成功"
        bot.store.db.close()

    asyncio.run(test())


def test_api(tmp_path):
    async def test():
        app = create_app("local-secret", lambda: Store(tmp_path))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                assert (await client.get("/state")).status_code == 403
                client.headers["Authorization"] = "Bearer local-secret"
                res = await client.post("/settings", json={"wake": "你好小鹏", "speak": False})
                assert res.json()["wake"] == "你好小鹏" and "apiKey" not in res.json()
                assert (await client.post("/settings", json={"wake": " "})).status_code == 422
                assert (await client.get("/docs")).status_code == 404

    asyncio.run(test())


def test_dpapi(tmp_path):
    s = Store(tmp_path)
    key = "unit-test-" + "0" * 24
    s.save_key(key)
    assert s.key() == key and key.encode() not in s.secret.read_bytes()
    s.db.close()


def test_model_loop(tmp_path, monkeypatch):
    calls = []

    async def message(client, key, history):
        calls.append(json.loads(json.dumps(history)))
        if len(calls) == 1:
            return [
                {
                    "type": "tool_use",
                    "id": "one",
                    "name": "ask",
                    "input": {"question": "要打开哪个应用？"},
                }
            ]
        return [{"type": "text", "text": "已收到"}]

    async def ask(q, options):
        return "计算器"

    monkeypatch.setattr(agent, "message", message)
    s = Store(tmp_path)
    monkeypatch.setattr(s, "key", lambda: "test")
    reply = asyncio.run(agent.run_agent("帮我打开", s, ask, lambda _: None))
    assert reply == "已收到"
    assert calls[-1][-1]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "one",
        "content": "计算器",
    }
    s.db.close()


def test_privacy_and_actions():
    assert not wifi.intent("给小明发消息说帮我打开热点")
    assert wifi.intent("帮我打开热点")
    assert wifi.intent("连接 Wi-Fi A")
    assert dangerous("press_key", {"key": "ctrl+return"}, "微信发消息")
    assert dangerous("click", {}, "打开应用", "发送")
    assert not dangerous("click", {}, "播放一首歌", "播放")
