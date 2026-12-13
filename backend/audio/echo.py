"""用声卡输出的波形和频谱抑制麦克风中的扬声器回声。"""

import re
from collections import deque
from difflib import SequenceMatcher
from time import monotonic

import numpy as np

_WINDOW = np.hanning(512).astype("float32")
_HOPS = 4  # 每帧 32 毫秒，按 8 毫秒搜索播放延迟。


def _peaks(spectra: np.ndarray) -> np.ndarray:
    # 在约 100 Hz 到 6 kHz 内分频段比较谱峰，减小设备频响和音量差异的影响。
    bands = (np.abs(spectra[:, 3:195]) ** 0.65).reshape(len(spectra), 6, 32)
    bands -= bands.mean(axis=2, keepdims=True)
    bands /= np.linalg.norm(bands, axis=2, keepdims=True) + 0.12
    peaks = bands.reshape(len(bands), -1)
    return peaks / np.maximum(np.linalg.norm(peaks, axis=1, keepdims=True), 0.01)


def _suppress_reverb(ref: np.ndarray, frames: np.ndarray) -> np.ndarray:
    n = len(_WINDOW)
    if frames.shape[1] != n or ref.size < frames.size:
        return frames[-1]

    # 多帧须在相同延迟下相似，且当前帧仍像播报，避免吞掉刚开始的插话。
    windows = np.lib.stride_tricks.sliding_window_view(ref, n)[:: n // _HOPS]
    played = np.fft.rfft(windows * _WINDOW)
    heard = np.fft.rfft(frames * _WINDOW)
    scores = _peaks(heard) @ _peaks(played).T
    offset = _HOPS * (len(frames) - 1)
    count = len(windows) - offset
    aligned = [row[i * _HOPS : i * _HOPS + count] for i, row in enumerate(scores)]
    mean = np.mean(aligned, axis=0)
    best = int(mean.argmax())
    current = best + offset
    if mean[best] < 0.40 or scores[-1, current] < 0.28:
        return frames[-1]

    # 覆盖前 40 毫秒内的反射和一小步对齐误差。只扣除回声能解释的频率分量。
    echo = np.abs(played[max(0, current - 5) : current + 2]).max(axis=0)
    mic = heard[-1]
    level = np.linalg.norm(mic)
    gain = level / (np.linalg.norm(echo) + 1e-6)
    # 留出频响波动的余量。残余幅度不及原信号的 15% 时不再送入人声检测。
    residual = mic * np.maximum(0, 1 - (1.8 * gain * echo + 0.005) / (np.abs(mic) + 1e-6))
    if np.linalg.norm(residual) < 0.15 * level:
        return np.zeros_like(frames[-1])
    return np.fft.irfft(residual) * 2  # 补偿汉宁窗的平均幅度衰减。


def resembles_echo(text: str, reply: str) -> bool:
    def normalize(value: str) -> str:
        return re.sub(r"[\W_]", "", value).lower()

    heard, spoken = normalize(text), normalize(reply)
    if not heard or not spoken:
        return False
    if heard == spoken:
        return True
    # 选项名称等短答案可能本来就在问题里。
    if len(heard) < 5:
        return False
    match = SequenceMatcher(None, heard, spoken, autojunk=False).find_longest_match()
    return match.size >= len(heard) * 0.85


class EchoFilter:
    def __init__(self) -> None:
        self._blocks = deque(maxlen=40)
        self._reference = np.empty(0, dtype=np.float32)
        self._last = 0.0
        self._history = deque(maxlen=4)
        self._position: int | None = None
        self._gain = 0.0

    def record(self, samples: np.ndarray, rate: int) -> None:
        # 声卡回调只入队，不在实时线程做信号处理。
        self._blocks.append((monotonic(), samples, rate))

    def clean(self, frame: np.ndarray) -> np.ndarray:
        pending = []
        while self._blocks:
            self._last, samples, rate = self._blocks.popleft()
            pending.append(resample(samples, rate, 16000))
        if monotonic() - self._last > 0.65:
            if self._reference.size:
                self._reference = np.empty(0, dtype=np.float32)
                self._history.clear()
                self._position = None
            return frame
        n = len(frame)
        discarded = 0
        if pending:
            # 补足播放前的静音，让首个回声帧也能对齐跨越起点的分析窗口。
            if not self._reference.size:
                self._reference = np.zeros(n * self._history.maxlen, dtype=np.float32)
            combined = np.concatenate([self._reference, *pending])
            self._reference = combined[-12800:]
            discarded = len(combined) - len(self._reference)
        ref = self._reference
        self._history.append(frame)
        if self._position is not None:
            self._position += n - discarded
        if ref.size < n or len(self._history) < 2:
            return frame

        # 用多帧估计声卡延迟。只比较单个元音时，两位说话人的音高接近也会误匹配。
        window = np.concatenate(self._history)
        if ref.size >= window.size and (power := float(window @ window)) > 1e-6:
            corr = np.correlate(ref, window, mode="valid")
            energy = np.cumsum(np.r_[0.0, ref * ref], dtype=np.float64)
            energy = energy[window.size :] - energy[: -window.size]
            score = corr**2 / (power * np.maximum(energy, 1e-6))
            i = int(score.argmax())
            if score[i] > 0.64**2:
                self._position = i + window.size - n
                self._gain = float(corr[i] / energy[i])

        pos = self._position
        if pos is not None and 0 <= pos <= ref.size - n:
            echo = ref[pos : pos + n] * self._gain
            residual = frame - echo
            # 双讲时保留近端语音。预测偏差过大时直接保留原帧，防止引入不存在的声音。
            noise = float(residual @ residual)
            if noise < 0.02 * float(echo @ echo):
                return np.zeros_like(frame)
            if noise < float(frame @ frame):
                frame = residual
        # 混响和采样时钟偏差会破坏逐点波形匹配，在人声检测前再核对频谱。
        history = window.reshape(-1, n)
        history[-1] = frame
        return _suppress_reverb(ref, history)


def resample(samples: np.ndarray, source: int, target: int) -> np.ndarray:
    if source == target:
        return samples
    return np.interp(
        np.arange(0, len(samples), source / target), np.arange(len(samples)), samples
    ).astype("float32")
