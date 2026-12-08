"""Windows 系统集成：开机自启注册表管理、全屏游戏/视频窗口检测。"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from . import APP_NAME

RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_autostart(enabled: bool) -> tuple[bool, str]:
    """设置或取消 Windows 当前用户开机自启（无需管理员权限）。"""
    if sys.platform != "win32":
        return False, "仅支持 Windows 系统"
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE)
    except OSError as exc:
        return False, f"打开注册表失败: {exc}"

    try:
        if enabled:
            if getattr(sys, "frozen", False):
                cmd = f'"{sys.executable}"'
            else:
                from .paths import project_root

                entry = project_root() / "run_pet.py"
                pyw = sys.executable.replace("python.exe", "pythonw.exe")
                exe = pyw if pyw.lower().endswith("pythonw.exe") else sys.executable
                cmd = f'"{exe}" "{entry}"'
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
            return True, "已开启开机自启"
        else:
            try:
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
            return True, "已关闭开机自启"
    except OSError as exc:
        return False, f"写入注册表失败: {exc}"
    finally:
        winreg.CloseKey(key)


def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_READ)
        try:
            winreg.QueryValueEx(key, APP_NAME)
            return True
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)
    except OSError:
        return False


def is_foreground_fullscreen(ignore_pids: set[int] | None = None) -> tuple[bool, str]:
    """检测当前前台窗口是否全屏（游戏或全屏视频），排除桌面壳层与自身进程。"""
    if sys.platform != "win32":
        return False, ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False, ""

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if ignore_pids and pid.value in ignore_pids:
            return False, ""

        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        cls_name = cls_buf.value
        if cls_name in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return False, ""

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False, ""

        # 获取该窗口所在显示器尺寸
        MONITOR_DEFAULTTONEAREST = 2
        monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if not monitor:
            return False, ""

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
            return False, ""

        mon = mi.rcMonitor
        covers = (
            rect.left <= mon.left + 2
            and rect.top <= mon.top + 2
            and rect.right >= mon.right - 2
            and rect.bottom >= mon.bottom - 2
        )
        if not covers:
            return False, ""

        title_buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title_buf, 256)
        return True, title_buf.value
    except Exception:
        return False, ""
