"""插话、回声保护及任务交接只使用内存中的模拟音频和任务。"""

import asyncio
import threading
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest
from pydantic import ValidationError

from backend import assistant
from backend.assistant import Assistant
from backend.audio.echo import EchoFilter, resembles_echo
from backend.audio.speech import Playback, Utterance, phrases
from backend.audio.voice import Voice
from backend.config import TEMPLATE, Settings
from backend.storage import Store


@pytest.mark.parametrize(
    ("name", "value"),
    [("TTS_SPEAKER", 58), ("TTS_SPEED", 0.69), ("TTS_THREADS", 0), ("VOICE_MIN_SPEECH_SECONDS", 2)],
)
def test_settings(tmp_path, name, value):
    path = tmp_path / ".env"
    path.write_text(f"{name}={value}\n")
    with pytest.raises(ValidationError):
        Settings.load(path)


def test_question_and_echo():
    assert list(phrases("好呀！想听谁的歌呢？")) == ["好呀！", "想听谁的歌呢？"]
    assert resembles_echo("你想打开哪个热点", "你想打开哪个热点？热点 A、热点 B。")
    assert not resembles_echo("热点A", "你想打开哪个热点？热点 A、热点 B。")
    assert not resembles_echo("打开微信", "已经打开音乐。")


def test_echo_delay_and_overlap():
    echo = EchoFilter()
    rng = np.random.default_rng(30)
    ref = rng.normal(0, 0.15, 512 * 30).astype("float32")
    delayed = np.pad(ref, (1025, 0))
    for i in range(0, len(ref), 512):
        echo.record(ref[i : i + 512], 16000)
        user = (
            rng.normal(0, 0.16, 512).astype("float32")
            if i >= 512 * 25
            else np.zeros(512, dtype="float32")
        )
        frame = user + delayed[i : i + 512] * 0.42
        cleaned = echo.clean(frame)
        if i >= 1025:
            assert np.mean((user - cleaned) ** 2) < 1e-5


def test_echo_with_reflections_and_clock_drift():
    # 用变调的谐波模拟有声段。回录叠加反射、底噪和 0.05% 的设备采样偏差。
    t = np.arange(512 * 48) / 16000
    phase = 2 * np.pi * (165 * t + 32 * t**2)
    ref = (0.12 * sum(np.sin(k * phase) / k for k in range(1, 24))).astype("float32")
    drifted = np.interp(t * 1.0005, t, ref)
    mic = np.random.default_rng(30).normal(0, 0.0003, len(t) + 3200).astype("float32")
    for lag, gain in ((2192, 0.65), (2237, -0.32), (2319, 0.38), (2545, -0.25), (2762, 0.18)):
        mic[lag : lag + len(t)] += drifted * gain
    echo = EchoFilter()
    cleaned = []
    for i in range(0, len(t), 512):
        echo.record(ref[i : i + 512], 16000)
        cleaned.append(echo.clean(mic[i : i + 512]))
    # 留出回声到达和四帧对齐的时间，稳定后残余能量应小于原始回录的 1%。
    assert np.linalg.norm(cleaned[8:]) < 0.1 * np.linalg.norm(mic[4096 : len(t)])


def test_cancel_during_synthesis(monkeypatch):
    playback = Playback(Settings.load(TEMPLATE))
    started = threading.Event()
    resume = threading.Event()
    done = threading.Event()
    played = []

    def render(text):
        if text == "旧消息":
            started.set()
            resume.wait(3)
        yield np.zeros(100), 16000

    def play(request, first, rest):
        played.append(request.text)
        done.set()

    monkeypatch.setattr(playback.narrator, "render", render)
    monkeypatch.setattr(playback, "_play", play)
    playback.start("旧消息")
    assert started.wait(2)
    old = playback.current
    playback.start("新消息")
    playback.stop(old)
    assert old.stopped.is_set() and playback.current.text == "新消息"
    resume.set()
    assert done.wait(3)
    assert played == ["新消息"]


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(Voice, "enable", Mock())
    monkeypatch.setattr(Voice, "speak", Mock())
    s = Store(tmp_path)
    s.save_settings({"listen": True})
    yield s
    s.close()


def test_interrupt_only_one_command(store, monkeypatch):
    task = AsyncMock(return_value="完成")
    monkeypatch.setattr(assistant, "run_agent", task)

    async def test():
        bot = Assistant(store)
        bot.heard("打开应用")
        assert bot.job is None
        current = bot.voice.playback.current = Utterance("正在播报")
        assert bot.snapshot()["speaking"]
        bot.heard("停一下", True)
        assert current.stopped.is_set() and bot.job is None
        bot.heard("小鹏小鹏", True)
        assert bot.snapshot()["awake"]
        bot.heard("打开音乐")
        await bot.job
        generation = bot.voice.generation
        bot.heard("打开微信", True, generation)
        await bot.job
        bot.heard("重复指令", True, generation)
        bot.heard("未唤醒")
        assert [call.args[0] for call in task.await_args_list] == ["打开音乐", "打开微信"]

    asyncio.run(test())


@pytest.mark.parametrize("change", ["打开微信", "小鹏小鹏帮我看看天气"])
def test_replace_question_after_task_cleanup(store, monkeypatch, change):
    events = []

    async def task(text, store, ask, progress):
        events.append(text)
        if text == "选网络":
            try:
                await ask("选哪个？", ["热点A", "热点B"])
            finally:
                await asyncio.sleep(0)
                events.append("旧任务已退出")
        return "完成"

    monkeypatch.setattr(assistant, "run_agent", task)

    async def test():
        bot = Assistant(store)
        bot.submit("选网络")
        await asyncio.sleep(0)
        bot.heard(change, True)
        async with asyncio.timeout(2):
            while len(events) < 3 or bot.job:
                await asyncio.sleep(0.001)
        assert events == ["选网络", "旧任务已退出", change.removeprefix("小鹏小鹏")]

    asyncio.run(test())


def test_followup_and_confirmation(store, monkeypatch):
    async def task(text, store, ask, progress):
        answer = await ask("哪个热点？", ["热点A", "热点B"])
        assert answer == "打开热点A"
        await ask("确认发送？", ["确认执行"], True)
        return "完成"

    monkeypatch.setattr(assistant, "run_agent", task)

    async def test():
        bot = Assistant(store)
        bot.submit("选网络")
        await asyncio.sleep(0)
        bot.heard("打开热点A", True)
        async with asyncio.timeout(2):
            while not bot.question or not bot.question["confirm"]:
                await asyncio.sleep(0.001)
        bot.heard("确认执行", True)
        bot.heard("小鹏小鹏确认", True)
        assert not bot.follow.done()
        assert not bot.submit("确认执行", approval="旧编号")
        assert bot.submit("确认执行", approval=bot.question["id"])
        await bot.job
        assert bot.messages[-1]["text"] == "完成"

    asyncio.run(test())


def test_cancel_and_disable_speech(store):
    async def test():
        bot = Assistant(store)
        for action in (bot.cancel, lambda: bot.update({"speak": False})):
            request = bot.voice.playback.current = Utterance("旧回复")
            generation = bot.voice.generation
            action()
            assert not bot.snapshot()["speaking"] and request.stopped.is_set()
            bot.heard("不能执行", True, generation)
            assert bot.job is None

    asyncio.run(test())
