"""Windows WASAPI 音频回环实时 FFT 频谱分析器（24 段对数频带 + 自动增益 + 无设备优雅兜底）。"""
from __future__ import annotations

import math
import sys
import threading
import time

import numpy as np


class AudioSpectrumAnalyzer:
    """捕获系统默认输出设备的 WASAPI Loopback 音频流，实时输出 24 段平滑频谱高度 [0.0..1.0]。"""

    def __init__(self, num_bars: int = 24) -> None:
        self.num_bars = max(8, int(num_bars))
        self._lock = threading.Lock()
        self._bars = np.zeros(self.num_bars, dtype=np.float32)
        self._has_live_signal = False
        self._last_signal_ts = 0.0

        self._active = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

    def set_active(self, active: bool) -> None:
        want = bool(active)
        if want == self._active:
            return
        self._active = want
        if want:
            if self._thread is None or not self._thread.is_alive():
                self._stop_event.clear()
                self._thread = threading.Thread(target=self._run_loop, name="JiminaiSpectrumFFT", daemon=True)
                self._thread.start()
            self._wake_event.set()
        else:
            self._wake_event.set()
            with self._lock:
                self._bars[:] = 0.0
                self._has_live_signal = False

    def stop(self) -> None:
        self._active = False
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def get_bars(self, now: float | None = None) -> list[float]:
        """返回 24 段当前平滑高度 [0.0..1.0]；若无回环信号则优雅输出自然节拍律动。"""
        t = time.perf_counter() if now is None else now
        with self._lock:
            live = self._has_live_signal and (t - self._last_signal_ts) < 0.8
            if live:
                return self._bars.tolist()

        # 兜底：若系统静音/离屏测试/音频设备切换中，提供柔和动感节拍律动
        out: list[float] = []
        n = self.num_bars
        for i in range(n):
            u = i / max(1, n - 1)
            center_env = math.exp(-((u - 0.38) ** 2) / 0.18)
            w1 = 0.5 + 0.5 * math.sin(t * 5.8 - i * 0.42)
            w2 = 0.5 + 0.5 * math.sin(t * 9.3 + i * 0.77)
            val = (0.14 + 0.58 * center_env) * (0.45 * w1 + 0.55 * w2)
            out.append(max(0.06, min(0.92, val)))
        return out

    def _compute_log_bands(self, mono: np.ndarray, sample_rate: int, edges: np.ndarray) -> np.ndarray:
        n = len(mono)
        if n < 64:
            return np.zeros(self.num_bars, dtype=np.float32)
        windowed = mono * np.hanning(n).astype(np.float32)
        spec = np.abs(np.fft.rfft(windowed)) / max(1.0, n * 0.25)
        freqs = np.fft.rfftfreq(n, d=1.0 / max(8000, sample_rate))

        bars = np.zeros(self.num_bars, dtype=np.float32)
        for i in range(self.num_bars):
            f0, f1 = edges[i], edges[i + 1]
            mask = (freqs >= f0) & (freqs < f1)
            if np.any(mask):
                # 取该频带前 70% 分位能量，兼顾鼓点冲击力与平滑度
                mag = float(np.percentile(spec[mask], 80))
            else:
                idx = int(np.argmin(np.abs(freqs - (f0 + f1) * 0.5)))
                mag = float(spec[idx])
            # 对数分贝压缩 + 高频轻微补偿，让高低音视觉均衡
            tilt = 1.0 + 0.75 * (i / max(1, self.num_bars - 1))
            db_val = math.log1p(mag * 18.0 * tilt) / math.log1p(12.0)
            bars[i] = max(0.0, min(1.0, db_val))
        return bars

    def _run_loop(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import pyaudiowpatch as pyaudio
        except Exception:
            return

        edges = np.geomspace(55.0, 14000.0, self.num_bars + 1)

        while not self._stop_event.is_set():
            if not self._active:
                self._wake_event.wait(0.5)
                self._wake_event.clear()
                continue

            pa = None
            stream = None
            try:
                pa = pyaudio.PyAudio()
                loopback = pa.get_default_wasapi_loopback()
                sr = int(loopback.get("defaultSampleRate", 48000))
                ch = max(1, int(loopback.get("maxInputChannels", 2)))
                chunk = 1024 if sr <= 48000 else 2048
                stream = pa.open(
                    format=pyaudio.paFloat32,
                    channels=ch,
                    rate=sr,
                    input=True,
                    input_device_index=int(loopback["index"]),
                    frames_per_buffer=chunk,
                )
                smooth = np.zeros(self.num_bars, dtype=np.float32)
                agc_peak = 0.35

                while self._active and not self._stop_event.is_set():
                    try:
                        raw = stream.read(chunk, exception_on_overflow=False)
                    except Exception:
                        break
                    arr = np.frombuffer(raw, dtype=np.float32)
                    if arr.size < ch * 64:
                        continue
                    mono = arr.reshape(-1, ch).mean(axis=1)
                    rms = float(np.sqrt(np.mean(mono * mono)))
                    if rms < 1e-5:
                        # 极安静时快速平滑归零
                        smooth *= 0.76
                        with self._lock:
                            self._bars[:] = smooth
                        continue

                    raw_bars = self._compute_log_bands(mono, sr, edges)
                    cur_max = float(raw_bars.max())
                    # 自适应动态增益：小音量音乐也能跳动好看，大音量不过曝贴顶
                    agc_peak = max(0.22, agc_peak * 0.985, cur_max * 0.95)
                    norm_bars = np.clip(raw_bars / max(0.20, agc_peak), 0.0, 1.0)

                    # 快起慢落包络：鼓点瞬间弹起，回落丝滑有弹性
                    rising = norm_bars > smooth
                    smooth = np.where(rising, smooth * 0.35 + norm_bars * 0.65, smooth * 0.78 + norm_bars * 0.22)
                    now = time.perf_counter()
                    with self._lock:
                        self._bars[:] = smooth
                        self._has_live_signal = True
                        self._last_signal_ts = now
            except Exception:
                # 音频设备切换或热插拔失败时稍等重试
                self._stop_event.wait(1.0)
            finally:
                if stream is not None:
                    try:
                        stream.stop_stream()
                        stream.close()
                    except Exception:
                        pass
                if pa is not None:
                    try:
                        pa.terminate()
                    except Exception:
                        pass
