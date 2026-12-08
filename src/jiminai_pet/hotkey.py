"""Windows 原生全局快捷键管理（Win32 RegisterHotKey + Qt QAbstractNativeEventFilter，零第三方钩子）。"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal
from PySide6.QtWidgets import QApplication

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_SPECIAL_VK: dict[str, int] = {
    "SPACE": 0x20,
    "RETURN": 0x0D,
    "ENTER": 0x0D,
    "TAB": 0x09,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "INSERT": 0x2D,
    "INS": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PAGEUP": 0x21,
    "PGDOWN": 0x22,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "PRINTSCREEN": 0x2C,
    "PRTSC": 0x2C,
    "`": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
}
for _i in range(1, 13):
    _SPECIAL_VK[f"F{_i}"] = 0x6F + _i


def parse_hotkey_string(seq: str) -> tuple[int, int] | None:
    """将 Qt 快捷键字符串（如 'Ctrl+Shift+A' / 'Alt+F1'）解析为 Win32 (modifiers, vk)。"""
    raw = (seq or "").strip()
    if not raw:
        return None
    # QKeySequenceEdit 有时会输出多段，仅取第一段
    first = raw.split(",")[0].strip()
    parts = [p.strip() for p in first.split("+") if p.strip()]
    if not parts:
        return None

    mods = 0
    key_token: str | None = None
    for part in parts:
        up = part.upper()
        if up in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif up == "SHIFT":
            mods |= MOD_SHIFT
        elif up == "ALT":
            mods |= MOD_ALT
        elif up in ("META", "WIN", "SUPER"):
            mods |= MOD_WIN
        else:
            key_token = up

    if not key_token:
        return None

    if len(key_token) == 1 and ("A" <= key_token <= "Z" or "0" <= key_token <= "9"):
        vk = ord(key_token)
    elif key_token in _SPECIAL_VK:
        vk = _SPECIAL_VK[key_token]
    else:
        return None

    # 非功能键要求至少带一个修饰键，避免劫持正常打字
    if mods == 0 and not (0x70 <= vk <= 0x7B or vk == 0x2C):
        return None

    return mods, vk


class _WinHotkeyEventFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, callback) -> None:
        super().__init__()
        self._hotkey_id = hotkey_id
        self._callback = callback

    def nativeEventFilter(self, event_type, message):
        if sys.platform == "win32" and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and int(msg.wParam) == self._hotkey_id:
                    self._callback()
                    return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager(QObject):
    """管理单个可动态换绑的 Windows 全局快捷键。"""

    triggered = Signal()

    def __init__(self, qt_app: QApplication, hotkey_id: int = 0x4A4D) -> None:
        super().__init__(qt_app)
        self._app = qt_app
        self._hotkey_id = hotkey_id
        self._registered = False
        self._current_seq = ""
        self._filter = _WinHotkeyEventFilter(hotkey_id, self._on_hotkey)
        self._app.installNativeEventFilter(self._filter)

    def _on_hotkey(self) -> None:
        self.triggered.emit()

    @property
    def current_sequence(self) -> str:
        return self._current_seq

    def unregister(self) -> None:
        if sys.platform == "win32" and self._registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, self._hotkey_id)
            except Exception:
                pass
        self._registered = False
        self._current_seq = ""

    def register(self, seq: str, enabled: bool = True) -> tuple[bool, str]:
        self.unregister()
        if not enabled:
            return True, "全局截图快捷键已关闭"
        parsed = parse_hotkey_string(seq)
        if parsed is None:
            return False, f"无效快捷键「{seq}」，请使用如 Ctrl+Shift+A、Alt+Q 或 F2 等组合"
        if sys.platform != "win32":
            self._current_seq = seq
            return True, f"已记录快捷键 {seq}"

        mods, vk = parsed
        ok = bool(ctypes.windll.user32.RegisterHotKey(None, self._hotkey_id, mods | MOD_NOREPEAT, vk))
        if ok:
            self._registered = True
            self._current_seq = seq
            return True, f"已绑定全局快捷键：{seq}"
        return False, f"快捷键 {seq} 已被其他软件占用，请换一个组合键（例如 Ctrl+Shift+Q 或 Alt+S）"

    def shutdown(self) -> None:
        self.unregister()
        try:
            self._app.removeNativeEventFilter(self._filter)
        except Exception:
            pass
