"""对照声卡实际输出的短时波形，抑制扬声器回录。"""

import re
from collections import deque
from difflib import SequenceMatcher
from time import monotonic

import numpy as np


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
        if pos is None or pos < 0 or pos + n > ref.size:
            return frame
        echo = ref[pos : pos + n] * self._gain
        residual = frame - echo
        # 双讲时保留近端语音。预测偏差过大时直接保留原帧，防止引入不存在的声音。
        noise = float(residual @ residual)
        if noise < 0.18 * float(echo @ echo):
            return np.zeros_like(frame)
        return residual if noise < float(frame @ frame) else frame


def resample(samples: np.ndarray, source: int, target: int) -> np.ndarray:
    if source == target:
        return samples
    return np.interp(
        np.arange(0, len(samples), source / target), np.arange(len(samples)), samples
    ).astype("float32")
