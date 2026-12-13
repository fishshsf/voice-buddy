"""只用测试数据，禁止单测操作实际网络、麦克风或聊天窗口。"""

import asyncio
import json
from time import monotonic
from unittest.mock import Mock

import httpx
import pytest

from backend import assistant
from backend.agent import runtime as agent
from backend.agent.desktop import dangerous
from backend.api import create_app
from backend.assistant import Assistant
from backend.audio.voice import wake_command
from backend.integrations import wifi, windows
from backend.storage import Store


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


@pytest.mark.parametrize(
    "text",
    [
        "把电脑关了",
        "关电脑",
        "关机",
        "请帮我关闭电脑。",
        "把电脑关掉吧",
        "锁屏",
        "锁定电脑",
        "电脑锁一下",
    ],
)
def test_lock_command(text):
    assert agent.is_lock_command(text)


@pytest.mark.parametrize(
    "text",
    [
        "不要关电脑",
        "怎么关电脑",
        "关机？",
        "给小明发消息说关电脑",
        "关闭电脑上的微信",
        "十分钟后关机",
    ],
)
def test_ignore_lock_mentions(text):
    assert not agent.is_lock_command(text)


def test_local_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(assistant.Voice, "enable", lambda *args: None)
    lock = Mock(side_effect=[1, 0])
    monkeypatch.setattr(windows.ctypes.windll.user32, "LockWorkStation", lock)

    async def test():
        store = Store(tmp_path)
        bot = Assistant(store)
        bot.update({"listen": True, "speak": False})
        bot.heard("小鹏小鹏，帮我把电脑关了")
        await bot.job
        lock.assert_called_once_with()
        assert bot.messages[-1]["role"] == "assistant"
        assert "锁屏" in bot.messages[-1]["text"]
        assert bot.submit("关电脑")
        await bot.job
        assert lock.call_count == 2
        assert bot.messages[-1]["role"] == "error"
        assert "锁屏请求失败" in bot.messages[-1]["text"]
        store.close()

    asyncio.run(test())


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
        s.close()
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
        s.close()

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
        bot.store.close()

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
    assert s.key() == key and key.encode() not in s.env_file.read_bytes()
    s.close()


def test_model_loop(tmp_path, monkeypatch):
    calls = []

    async def message(client, key, history, config):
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
    s.close()


def test_privacy_and_actions():
    assert not wifi.intent("给小明发消息说帮我打开热点")
    assert wifi.intent("帮我打开热点")
    assert wifi.intent("连接 Wi-Fi A")
    assert dangerous("press_key", {"key": "ctrl+return"}, "微信发消息")
    assert dangerous("click", {}, "打开应用", "发送")
    assert not dangerous("click", {}, "播放一首歌", "播放")


def test_config_roundtrip(tmp_path):
    store = Store(tmp_path)
    store.save_settings({"wake": "小助小助", "listen": False})
    store.change({"deepseek_model": "custom-model", "voice_threads": 3})
    store.close()
    reopened = Store(tmp_path)
    assert reopened.config.voice_wake_word == "小助小助"
    assert reopened.config.voice_threads == 3
    assert reopened.config.deepseek_model == "custom-model"
    assert reopened.config.endpoint == "https://api.deepseek.com/anthropic/v1/messages"
    assert not reopened.get("wake")
    reopened.close()


def test_config_rejects_invalid_patch(tmp_path):
    store = Store(tmp_path)
    old = store.env_file.read_bytes()
    with pytest.raises(ValueError):
        store.change({"voice_threads": 0})
    assert store.env_file.read_bytes() == old
    store.close()
