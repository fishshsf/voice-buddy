"""离线语音分段与识别，在本地一次识别包含唤醒词的完整句子。"""

import queue
import re
import threading
import time

from ..config import LOG, MODELS, Settings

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
    def __init__(self, config: Settings, path=MODELS):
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
        cfg.silero_vad.min_speech_duration = 0.18
        cfg.silero_vad.max_speech_duration = config.voice_max_seconds
        cfg.sample_rate = 16000
        self.vad = so.VoiceActivityDetector(cfg, buffer_size_in_seconds=45)

    def reset(self):
        self.vad.reset()

    def feed(self, frame):
        import numpy as np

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


class Voice:
    def __init__(self, callback, status, config: Settings):
        self.config = config
        self.callback = callback
        self.status = status
        self.mute = threading.Event()
        self.stop = threading.Event()
        self.thread = None
        self.busy = False
        self.tts = True
        self.speech_lock = threading.Lock()

    def enable(self, on):
        if not on:
            self.stop.set()
            self.status("off")
        elif not self.thread or not self.thread.is_alive() or self.stop.is_set():
            self.stop = threading.Event()
            self.status("loading")
            self.thread = threading.Thread(target=self.listen, args=(self.stop,), daemon=True)
            self.thread.start()

    def listen(self, stop):
        try:
            import numpy as np
            import sounddevice as sd

            decoder = Decoder(self.config)
        except Exception as exc:
            LOG.error("voice.model_failed %s", type(exc).__name__)
            self.status("model_error")
            return
        while not stop.is_set():
            frames = queue.Queue(128)

            def capture(indata, count, timestamp, state, frames=frames):
                if not frames.full():
                    frames.put_nowait(
                        None if self.mute.is_set() or self.busy else indata[:, 0].copy()
                    )

            try:
                # 设备不支持 16 kHz 时，按麦克风原生采样率录入再重采样。
                rate = 16000
                try:
                    sd.check_input_settings(channels=1, samplerate=rate, dtype="float32")
                except sd.PortAudioError:
                    rate = int(sd.query_devices(kind="input")["default_samplerate"])
                size = round(rate * 512 / 16000)
                with sd.InputStream(
                    samplerate=rate, channels=1, dtype="float32", blocksize=size, callback=capture
                ) as device:
                    if stop.is_set():
                        return
                    self.status("ready")
                    LOG.info("voice.ready rate=%s", rate)
                    paused = False
                    while not stop.is_set():
                        try:
                            frame = frames.get(timeout=1)
                        except queue.Empty:
                            if not device.active:
                                raise RuntimeError() from None
                            continue
                        if frame is None or self.mute.is_set() or self.busy:
                            if not paused:
                                decoder.reset()
                            paused = True
                            continue
                        paused = False
                        if size != 512:
                            frame = np.interp(
                                np.arange(512) * size / 512, np.arange(size), frame
                            ).astype("float32")
                        for text in decoder.feed(frame):
                            if not stop.is_set():
                                self.callback(text)
            except Exception as exc:
                if stop.is_set():
                    return
                LOG.warning("voice.input_failed %s", type(exc).__name__)
                self.status("mic_error")
                decoder.reset()
                stop.wait(6)

    def speak(self, text):
        if not self.tts:
            return

        def worker():
            import winsound

            from ..integrations.windows import synthesize

            with self.speech_lock:
                self.mute.set()
                try:
                    audio = synthesize(text[:200])
                    winsound.PlaySound(audio, winsound.SND_MEMORY)
                    LOG.info("speech.played")
                except Exception as exc:
                    LOG.warning("speech.output_failed %s", type(exc).__name__)
                finally:
                    time.sleep(0.24)
                    self.mute.clear()

        threading.Thread(target=worker, daemon=True).start()
