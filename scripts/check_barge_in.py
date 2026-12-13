"""把离线女声回放与另一段合成语音混合，验证打断时序和指令交接。"""

import asyncio
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.assistant import Assistant
from backend.audio.echo import resample
from backend.audio.speech import Playback, Utterance, load_model
from backend.audio.voice import ConversationInput, Decoder, Voice
from backend.config import Settings
from backend.storage import Store
from scripts.check_voice import sample

REPLY = "微信已经打开啦，还想让我做些什么呢？"


def simulate(
    config: Settings, decoder: Decoder, speech: np.ndarray, user: np.ndarray, volume: float
) -> list[tuple[str, bool]]:
    decoder.reset()
    player = Playback(config)
    request = Utterance(REPLY)
    player.current = request
    listener = ConversationInput(decoder, player, config)
    # 扬声器回录比参考信号晚 137 毫秒，加上反射音和背景噪声。
    start = 14400
    delay = 2192
    output = np.zeros(len(speech) + len(user) + 32000, dtype=np.float32)
    mic = np.random.default_rng(10).normal(0, 0.0003, len(output)).astype("float32")
    mic[start : start + len(user)] += user
    results = []
    stopped = None
    for i in range(0, len(output) - 511, 512):
        if not request.stopped.is_set() and i < len(speech):
            block = speech[i : i + 512]
            player.echo.record(block, 16000)
            output[i : i + len(block)] = block
            for lag, gain in ((delay, volume), (delay + 120, volume * 0.23)):
                mic[i + lag : i + lag + len(block)] += block * gain
        elif i >= len(speech):
            player.stop(request)
        results.extend(listener.feed(mic[i : i + 512]))
        if stopped is None and request.stopped.is_set():
            stopped = i + 512
    if user.size:
        onset = start + int(np.flatnonzero(np.abs(user) > 0.015)[0])
        assert stopped is not None
        print(f"回录倍率 {volume}，检测延迟 {(stopped - onset) / 16:.0f} 毫秒，识别 {results}")
        assert 0 < stopped - onset < 16000 and stopped < len(speech)
    else:
        print("仅回声", results)
        assert stopped is not None and stopped >= len(speech) and not results
    return results


async def check(store: Store) -> None:
    config = store.config
    decoder = Decoder(config)
    model = load_model(config)
    audio = model.generate(REPLY, sid=config.tts_speaker, speed=config.tts_speed)
    speech = resample(np.asarray(audio.samples, dtype=np.float32), audio.sample_rate, 16000)
    simulate(config, decoder, speech, np.empty(0), 0.65)
    command = sample("帮我打开网易云音乐")
    for volume in (0, 0.35, 0.65):
        result = simulate(config, decoder, speech, command, volume)
        assert len(result) == 1 and result[0][1] and "打开网易云音乐" in result[0][0]
    with (
        patch.object(Voice, "enable"),
        patch.object(Voice, "speak"),
        patch("backend.assistant.run_agent", return_value="完成") as agent,
    ):
        bot = Assistant(store)
        bot.update({"listen": True})
        bot.heard(*result[0])
        await asyncio.wait_for(bot.job, 2)
        agent.assert_awaited_once()
        assert agent.await_args.args[0] == result[0][0]
    print("新任务仅提交一次，未操作真实应用。")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, closing(Store(Path(tmp))) as store:
        asyncio.run(check(store))
