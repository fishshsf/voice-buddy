"""离线语音分段与识别，在本地一次识别包含唤醒词的完整句子。"""

import queue
import re
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np

from ..config import LOG, MODELS, Settings
from .echo import resembles_echo
from .speech import Playback, Utterance

PENG = r"[小晓筱笑肖消校]\s*[鹏朋彭澎蓬棚捧碰]"
FILLERS = " \t\n，。？、,.!！?：:"


def wake_command(text: str, wake: str) -> str | None:
    # 只删除唤醒前缀，保留同一段里的完整命令和英文空格。
    if wake == "小鹏小鹏":
        pattern = PENG + r"[\s，,。!！]*" + PENG
    else:
        pattern = r"[\s，,。!！]*".join(map(re.escape, wake))
    match = re.search(pattern, text, re.I)
    return text[match.end() :].strip(FILLERS) if match else None


class Decoder:
    def __init__(self, config: Settings, path: Path = MODELS) -> None:
        import sherpa_onnx as so

        for f in ("tokens.txt", "model.int8.onnx", "silero_vad.onnx"):
            if not (path / f).is_file():
                raise FileNotFoundError(f)
        self.model = so.OfflineRecognizer.from_paraformer(
            paraformer=str(path / "model.int8.onnx"),
            tokens=str(path / "tokens.txt"),
            num_threads=config.voice_threads,
        )
        cfg = so.VadModelConfig()
        cfg.silero_vad.model = str(path / "silero_vad.onnx")
        cfg.silero_vad.min_silence_duration = config.voice_silence_seconds
        cfg.silero_vad.min_speech_duration = config.voice_min_speech_seconds
        cfg.silero_vad.max_speech_duration = config.voice_max_seconds
        cfg.sample_rate = 16000
        self.vad = so.VoiceActivityDetector(cfg, buffer_size_in_seconds=45)

    def reset(self) -> None:
        self.vad.reset()

    def feed(self, frame: np.ndarray) -> Iterator[str]:

        self.vad.accept_waveform(frame)
        while not self.vad.empty():
            sound = np.asarray(self.vad.front.samples, dtype=np.float32)
            self.vad.pop()
            stream = self.model.create_stream()
            stream.accept_waveform(16000, sound)
            self.model.decode_stream(stream)
            text = stream.result.text.strip()
            if text:
                yield text


class ConversationInput:
    """以开始说话的时刻判断是否插话，直到整句识别完成才交付。"""

    def __init__(self, decoder: Decoder, playback: Playback, config: Settings) -> None:
        self.decoder = decoder
        self.playback = playback
        self.lookback = round(config.voice_min_speech_seconds / 0.032) + 1
        self.recent: Utterance | None = None
        self.remaining = 0
        self.interruption: Utterance | None = None

    def reset(self) -> None:
        self.decoder.reset()
        self.recent = self.interruption = None
        self.remaining = 0

    def feed(self, frame: np.ndarray) -> Iterator[tuple[str, bool]]:
        playing = self.playback.current
        if playing:
            self.recent = playing
            self.remaining = self.lookback
        elif self.remaining:
            self.remaining -= 1
        else:
            self.recent = None
        texts = list(self.decoder.feed(self.playback.echo.clean(frame)))
        detected = self.decoder.vad.is_speech_detected()
        if detected and self.recent and not self.interruption:
            self.interruption = self.recent
            self.playback.stop(self.interruption)
            LOG.info("speech.interrupted")
        for text in texts:
            if self.interruption and resembles_echo(text, self.interruption.text):
                LOG.info("voice.echo_ignored")
                continue
            yield text, self.interruption is not None
        if not detected:
            self.interruption = None


class Voice:
    def __init__(
        self,
        callback: Callable[[str, bool, int], None],
        status: Callable[[str], None],
        config: Settings,
    ) -> None:
        self.config = config
        self.callback = callback
        self.status = status
        self.playback = Playback(config)
        self.generation = 0
        self.stop = threading.Event()
        self.thread = None
        self.busy = False
        self.tts = True

    def enable(self, on: bool) -> None:
        if not on:
            self.stop.set()
            self.status("off")
        elif not self.thread or not self.thread.is_alive() or self.stop.is_set():
            self.stop = threading.Event()
            self.status("loading")
            self.thread = threading.Thread(target=self.listen, args=(self.stop,), daemon=True)
            self.thread.start()

    def listen(self, stop: threading.Event) -> None:
        try:
            import sounddevice as sd

            decoder = ConversationInput(Decoder(self.config), self.playback, self.config)
            if self.tts:
                self.playback.warmup()
        except Exception as exc:
            LOG.error("voice.model_failed %s", type(exc).__name__)
            self.status("model_error")
            return
        while not stop.is_set():
            frames = queue.Queue(128)

            def capture(indata, count, timestamp, state, frames=frames):
                if not frames.full():
                    frames.put_nowait((self.generation, None if self.busy else indata[:, 0].copy()))

            try:
                # 设备不支持 16 kHz 时，按麦克风原生采样率录入再重采样。
                rate = 16000
                try:
                    sd.check_input_settings(channels=1, samplerate=rate, dtype="float32")
                except sd.PortAudioError:
                    rate = int(sd.query_devices(kind="input")["default_samplerate"])
                size = round(rate * 512 / 16000)
                with sd.InputStream(
                    samplerate=rate,
                    channels=1,
                    dtype="float32",
                    latency="low",
                    blocksize=size,
                    callback=capture,
                ) as device:
                    if stop.is_set():
                        return
                    self.status("ready")
                    LOG.info("voice.ready rate=%s", rate)
                    generation = self.generation
                    paused = False
                    while not stop.is_set():
                        try:
                            captured, frame = frames.get(timeout=1)
                        except queue.Empty:
                            if not device.active:
                                raise RuntimeError() from None
                            continue
                        if generation != self.generation:
                            generation = self.generation
                            decoder.reset()
                        if frame is None or captured != generation or self.busy:
                            if not paused:
                                decoder.reset()
                            paused = True
                            continue
                        paused = False
                        if size != 512:
                            frame = np.interp(
                                np.arange(512) * size / 512, np.arange(size), frame
                            ).astype("float32")
                        for text, interrupted in decoder.feed(frame):
                            if not stop.is_set() and generation == self.generation:
                                self.callback(text, interrupted, generation)
            except Exception as exc:
                if stop.is_set():
                    return
                LOG.warning("voice.input_failed %s", type(exc).__name__)
                self.status("mic_error")
                decoder.reset()
                stop.wait(6)

    def interrupt(self) -> None:
        # 手动停止或换任务后，已在排队识别的上一轮录音也随之失效。
        self.generation += 1
        self.playback.stop()

    def speak(self, text: str) -> None:
        if self.tts and text.strip():
            self.playback.start(text)
