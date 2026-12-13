"""用系统语音在内存合成测试样本，不调用麦克风。"""

import io
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.audio.voice import Decoder, wake_command
from backend.config import Settings
from backend.integrations.windows import synthesize


def sample(text):
    with wave.open(io.BytesIO(synthesize(text))) as f:
        samples = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").astype("float32") / 32768
        return np.interp(
            np.arange(0, len(samples), f.getframerate() / 16000), np.arange(len(samples)), samples
        ).astype("float32")


def decode(dec, audio):
    dec.reset()
    audio = np.pad(audio, (8000, 24000))
    return "".join(t for n in range(0, len(audio) - 511, 512) for t in dec.feed(audio[n : n + 512]))


if __name__ == "__main__":
    d = Decoder(Settings.load())
    for original in (
        "小鹏小鹏帮我打开热点",
        "小鹏小鹏",
        "打开热点A",
        "小鹏小鹏帮我打开微信",
        "小鹏小鹏帮我打开网易云音乐",
        "小鹏小鹏播放林俊杰的歌",
    ):
        text = decode(d, sample(original))
        print(original, "=>", text, "=>", wake_command(text, "小鹏小鹏"), flush=True)
