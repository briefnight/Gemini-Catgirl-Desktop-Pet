"""音频与语音槽位管理器（支持后期随时往 assets/audio/ 填充 .wav / .mp3 立即生效，内置真实音量调节）。"""
from __future__ import annotations

import io
import json
import sys
import wave
from pathlib import Path

import numpy as np

from .paths import assets_dir, data_dir

AUDIO_SLOTS: dict[str, str] = {
    "click_meow": "点击猫娘喵喵叫音效/语音",
    "click_pet": "摸头贴贴回应语音",
    "secret_hiss": "隐藏小猫哈气音效/语音",
    "drag_scruff": "拎起后脖颈小声抗议/撒娇",
    "landing": "松手落地轻音",
    "task_start": "收到新任务提示音",
    "task_complete": "任务完成提醒音效/语音",
    "greeting": "启动问候语音",
}


class AudioManager:
    def __init__(self, enabled: bool = True, volume: float = 0.7) -> None:
        self.enabled = enabled
        self.volume = max(0.0, min(1.0, float(volume)))
        self.custom_map: dict[str, str] = self._load_map()
        self._last_wav_bytes: bytes | None = None

    def set_volume(self, volume: float) -> None:
        self.volume = max(0.0, min(1.0, float(volume)))
        if hasattr(self, "_audio_out"):
            try:
                self._audio_out.setVolume(self.volume)
            except Exception:
                pass

    def stop(self) -> None:
        if sys.platform == "win32":
            try:
                import winsound

                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
        if hasattr(self, "_player"):
            try:
                self._player.stop()
            except Exception:
                pass

    @staticmethod
    def _scale_wav_pcm(target: Path, volume: float) -> bytes | None:
        """读取标准 PCM WAV 并按感知曲线缩放音量，输出内存 WAV 字节供 winsound 零延迟播放。"""
        try:
            with wave.open(str(target), "rb") as wf:
                if wf.getcomptype() != "NONE":
                    return None
                n_ch = wf.getnchannels()
                sw = wf.getsampwidth()
                sr = wf.getframerate()
                frames = wf.readframes(wf.getnframes())
        except Exception:
            return None

        gain = max(0.0, min(1.0, float(volume))) ** 1.35
        if abs(gain - 1.0) > 1e-3:
            if sw == 2:
                arr = np.frombuffer(frames, dtype=np.int16).astype(np.float32) * gain
                frames = np.clip(arr, -32768, 32767).astype(np.int16).tobytes()
            elif sw == 1:
                arr = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) * gain + 128.0
                frames = np.clip(arr, 0, 255).astype(np.uint8).tobytes()
            elif sw == 4:
                arr = np.frombuffer(frames, dtype=np.int32).astype(np.float64) * gain
                frames = np.clip(arr, -2147483648, 2147483647).astype(np.int32).tobytes()
            else:
                return None

        buf = io.BytesIO()
        with wave.open(buf, "wb") as out_wf:
            out_wf.setnchannels(n_ch)
            out_wf.setsampwidth(sw)
            out_wf.setframerate(sr)
            out_wf.writeframes(frames)
        return buf.getvalue()

    @staticmethod
    def _map_path() -> Path:
        return data_dir() / "audio_slots.json"

    def _load_map(self) -> dict[str, str]:
        p = self._map_path()
        if not p.is_file():
            return {}
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def save_map(self) -> None:
        self._map_path().write_text(json.dumps(self.custom_map, ensure_ascii=False, indent=2), encoding="utf-8")

    def bind_slot(self, slot: str, file_path: str) -> None:
        if file_path:
            self.custom_map[slot] = file_path
        else:
            self.custom_map.pop(slot, None)
        self.save_map()

    def resolve_slot(self, slot: str) -> Path | None:
        custom = self.custom_map.get(slot)
        if custom and Path(custom).is_file():
            return Path(custom)
        audio_root = assets_dir() / "audio"
        for ext in (".wav", ".mp3", ".ogg"):
            cand = audio_root / f"{slot}{ext}"
            if cand.is_file():
                return cand
        return None

    def play(self, slot: str) -> bool:
        if not self.enabled or self.volume <= 0.01:
            return False
        target = self.resolve_slot(slot)
        if target is None:
            return False
        if sys.platform == "win32" and target.suffix.lower() == ".wav":
            scaled = self._scale_wav_pcm(target, self.volume)
            if scaled is not None:
                try:
                    import winsound

                    # 保留内存缓冲引用，防止异步播放期间被 GC 回收
                    self._last_wav_bytes = scaled
                    winsound.PlaySound(scaled, winsound.SND_MEMORY | winsound.SND_ASYNC)
                    return True
                except Exception:
                    pass
        # 其余格式使用 Qt 媒体播放（若可用）
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

            if not hasattr(self, "_player"):
                self._audio_out = QAudioOutput()
                self._player = QMediaPlayer()
                self._player.setAudioOutput(self._audio_out)
            self._audio_out.setVolume(max(0.0, min(1.0, self.volume)))
            self._player.setSource(QUrl.fromLocalFile(str(target)))
            self._player.play()
            return True
        except Exception:
            return False
