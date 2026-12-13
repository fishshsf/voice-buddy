"""本机中文女声合成和可中断的流式播放。"""

import io
import re
import threading
import wave
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from ..config import LOG, MODELS, Settings
from ..integrations.windows import synthesize
from .echo import EchoFilter, resample

if TYPE_CHECKING:
    from sherpa_onnx import OfflineTts

KOKORO = MODELS / "kokoro-int8-multi-lang-v1_1"


def load_model(config: Settings, path: Path = KOKORO) -> "OfflineTts":
    import sherpa_onnx as so

    def file(name: str) -> str:
        item = path / name
        if not item.is_file():
            raise FileNotFoundError(name)
        return str(item)

    kokoro = so.OfflineTtsKokoroModelConfig(
        model=file("model.int8.onnx"),
        voices=file("voices.bin"),
        tokens=file("tokens.txt"),
        lexicon=",".join(map(file, ("lexicon-zh.txt", "lexicon-us-en.txt"))),
    )
    settings = so.OfflineTtsConfig(
        model=so.OfflineTtsModelConfig(kokoro=kokoro, num_threads=config.tts_threads),
        rule_fsts=",".join(map(file, ("phone-zh.fst", "date-zh.fst", "number-zh.fst"))),
        silence_scale=0.65,
    )
    if not settings.validate():
        raise ValueError("女声模型配置无效")
    return so.OfflineTts(settings)


def phrases(text: str) -> Iterator[str]:
    # 在自然停顿处切分长段，缩短首句等待和取消后剩余的推理时间。
    for sentence in re.split(r"(?<=[。！？!?\n])", text):
        while len(sentence) > 22:
            pause = re.search(r"[，,、：:；;]", sentence[5:22])
            end = 5 + pause.end() if pause else 22
            yield sentence[:end]
            sentence = sentence[end:]
        if sentence.strip():
            yield sentence.strip()


class Narrator:
    def __init__(self, config: Settings) -> None:
        self.config = config
        self.model = None

    def prepare(self) -> None:
        if self.model is None:
            self.model = load_model(self.config)
            LOG.info("speech.model_ready speaker=%s", self.config.tts_speaker)

    def render(self, text: str) -> Iterator[tuple[np.ndarray, int]]:
        # 保留疑问和感叹语调。长回复按标点拆分，首句就绪后即可播放。
        for part in phrases(text):
            try:
                self.prepare()
                audio = self.model.generate(
                    part.strip(), sid=self.config.tts_speaker, speed=self.config.tts_speed
                )
                samples = np.asarray(audio.samples, dtype=np.float32)
                if not samples.size:
                    raise ValueError("合成音频为空")
                yield samples, audio.sample_rate
            except Exception as exc:
                LOG.warning("speech.system_fallback %s", type(exc).__name__)
                with wave.open(io.BytesIO(synthesize(part))) as wav:
                    pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
                    yield pcm.astype("float32") / 32768, wav.getframerate()


@dataclass(eq=False)
class Utterance:
    text: str
    stopped: threading.Event = field(default_factory=threading.Event)


class Playback:
    def __init__(self, config: Settings) -> None:
        self.narrator = Narrator(config)
        self.echo = EchoFilter()
        self.current: Utterance | None = None
        self._lock = threading.Lock()
        self._output = threading.Lock()

    def warmup(self) -> None:
        def prepare() -> None:
            with self._output:
                try:
                    self.narrator.prepare()
                except Exception as exc:
                    LOG.warning("speech.warmup_failed %s", type(exc).__name__)

        threading.Thread(target=prepare, daemon=True).start()

    def stop(self, expected: Utterance | None = None) -> None:
        with self._lock:
            if self.current and (expected is None or expected is self.current):
                self.current.stopped.set()
                self.current = None

    def start(self, text: str) -> None:
        request = Utterance(text[:200])
        with self._lock:
            if self.current:
                self.current.stopped.set()
            self.current = request
        threading.Thread(target=self._worker, args=(request,), daemon=True).start()

    def _worker(self, request: Utterance) -> None:
        # 同一个推理引擎和声卡只由一个线程使用，失效的请求不得补播。
        with self._output:
            try:
                if request.stopped.is_set():
                    return
                parts = self.narrator.render(request.text)
                first = next(parts)
                if not request.stopped.is_set():
                    self._play(request, first, parts)
                    if not request.stopped.is_set():
                        LOG.info("speech.played")
            except Exception as exc:
                LOG.warning("speech.output_failed %s", type(exc).__name__)
            finally:
                self.stop(request)

    def _play(self, request: Utterance, first: tuple, parts: Iterator) -> None:
        import sounddevice as sd

        rate = int(sd.query_devices(kind="output")["default_samplerate"])
        chunks = deque([resample(*first, rate)])
        offset = 0
        complete = threading.Event()
        drained = threading.Event()

        def output(buffer, count, timing, status):
            nonlocal offset
            buffer.fill(0)
            if request.stopped.is_set():
                raise sd.CallbackAbort
            if complete.is_set() and not chunks:
                raise sd.CallbackStop
            if chunks:
                block = chunks[0][offset : offset + count]
                buffer[: len(block), 0] = block
                offset += len(block)
                if offset >= len(chunks[0]):
                    chunks.popleft()
                    offset = 0
            self.echo.record(buffer[:, 0].copy(), rate)

        with sd.OutputStream(
            samplerate=rate,
            channels=1,
            dtype="float32",
            latency="low",
            blocksize=round(rate * 0.02),
            callback=output,
            finished_callback=drained.set,
        ) as stream:
            while not request.stopped.is_set():
                part = next(parts, None)
                if part is None:
                    break
                chunks.append(resample(*part, rate))
            complete.set()
            while not drained.wait(0.02):
                if request.stopped.is_set():
                    stream.abort()
                    break
                if not stream.active:
                    break
