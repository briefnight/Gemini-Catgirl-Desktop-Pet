"""本地桌面音乐软件后台监听引擎（Windows 原生 SMTC 优先 + 经典播放器窗口兜底，严格过滤浏览器媒体）。"""
from __future__ import annotations

import ctypes
import json
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass

import psutil

# 严格排除浏览器与非音乐类通讯/视频应用
_BROWSER_DENY_KEYWORDS: tuple[str, ...] = (
    "chrome",
    "msedge",
    "edge",
    "firefox",
    "brave",
    "opera",
    "vivaldi",
    "360se",
    "qqbrowser",
    "quark",
    "sogou",
    "yandex",
    "chromium",
    "webview",
    "arc.exe",
    "waterfox",
    "bilibili",
    "douyin",
    "wechat",
    "discord",
    "potplayer",
    "vlc",
    "mpv",
)

# 明确支持的本地桌面音乐软件标识（同时用于 SMTC AppId 与进程名匹配）
_LOCAL_MUSIC_APP_KEYWORDS: tuple[str, ...] = (
    "cloudmusic",      # 网易云音乐
    "netease",
    "qqmusic",         # QQ音乐
    "kugou",           # 酷狗音乐
    "kwmusic",         # 酷我音乐
    "kuwo",
    "soda",            # 汽水音乐 (SodaMusic)
    "qishui",          # 汽水音乐
    "spotify",         # Spotify
    "applemusic",      # Apple Music
    "appleinc.applemusic",
    "itunes",          # iTunes
    "foobar2000",      # foobar2000
    "musicbee",        # MusicBee
    "aimp",            # AIMP
    "lx-music",        # 洛雪音乐
    "lxmusic",
    "yesplaymusic",    # YesPlayMusic
    "cider",           # Cider
    "tidal",           # TIDAL
    "deezer",          # Deezer
    "qobuz",           # Qobuz
    "amazonmusic",     # Amazon Music
    "zunemusic",       # Windows 媒体播放器 / Groove
    "mediaplayer",     # Windows 11 Media Player
    "wmplayer",        # Windows Media Player
    "listen1",         # Listen1
    "musicfree",       # MusicFree
    "moekoe",          # MoeKoe Music
    "alger",           # AlgerMusicPlayer
    "saltplayer",
    "audirvana",
    "roon",
)

# 窗口标题兜底时允许的音乐进程名（仅当 SMTC 未报告该应用时使用）
_WINDOW_FALLBACK_PROCS: set[str] = {
    "cloudmusic.exe",
    "qqmusic.exe",
    "kugou.exe",
    "kwmusic.exe",
    "sodamusic.exe",
    "qishuimusic.exe",
    "spotify.exe",
    "foobar2000.exe",
    "musicbee.exe",
    "lx-music-desktop.exe",
    "yesplaymusic.exe",
    "aimp.exe",
}

# 常驻隐藏 PowerShell WinRT SMTC 脚本：单进程常驻，每次从 stdin 读一行 POLL 立即输出 JSON，零进程启动开销
_PS_SMTC_RESIDENT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSession, Windows.Media.Control, ContentType=WindowsRuntime]
$null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await-WinRT($op, $resultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($resultType).Invoke($null, @($op))
    $netTask.Wait(1500) | Out-Null
    return $netTask.Result
}

$mgr = Await-WinRT ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
Write-Output '{"ready":true}'
[Console]::Out.Flush()

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line -or $line -eq 'QUIT') { break }
    $items = @()
    try {
        if ($null -eq $mgr) {
            $mgr = Await-WinRT ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
        }
        $sessions = $mgr.GetSessions()
        if ($null -ne $sessions) {
            foreach ($s in $sessions) {
                try {
                    $appId = [string]$s.SourceAppUserModelId
                    $pb = $s.GetPlaybackInfo()
                    $status = if ($null -ne $pb) { [string]$pb.PlaybackStatus } else { '' }
                    $title = ''
                    $artist = ''
                    if ($status -eq 'Playing' -or $status -eq 'Paused') {
                        $props = Await-WinRT ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
                        if ($null -ne $props) {
                            $title = [string]$props.Title
                            $artist = [string]$props.Artist
                        }
                    }
                    $items += @{
                        app = $appId
                        status = $status
                        title = $title
                        artist = $artist
                    }
                } catch {}
            }
        }
    } catch {}
    $json = ConvertTo-Json -Compress -Depth 3 -InputObject @{ sessions = $items }
    Write-Output $json
    [Console]::Out.Flush()
}
"""


def is_allowed_local_music_app(app_id: str) -> bool:
    """判断来源标识是否属于允许的本地音乐软件（严格排除浏览器与视频/聊天应用）。"""
    low = (app_id or "").strip().lower()
    if not low:
        return False
    if any(b in low for b in _BROWSER_DENY_KEYWORDS):
        return False
    return any(k in low for k in _LOCAL_MUSIC_APP_KEYWORDS)


def format_now_playing(title: str, artist: str) -> str:
    """按要求格式化底部播放文案：「正在播放: xxx  作者名」。"""
    t = (title or "").strip()
    a = (artist or "").strip()
    if not t:
        return ""
    if a and a.lower() != t.lower():
        return f"正在播放: {t}  {a}"
    return f"正在播放: {t}"


def parse_track_from_window_title(window_title: str) -> tuple[str, str]:
    """从经典本地音乐客户端窗口标题解析 (歌名, 作者名)，例如 '晴天 - 周杰伦 - 网易云音乐'。"""
    raw = (window_title or "").strip()
    if not raw or " - " not in raw:
        return "", ""
    # 去掉常见客户端后缀
    for suffix in (" - 网易云音乐", " - QQ音乐", " - 酷狗音乐", " - 酷我音乐", " - 汽水音乐", " - Spotify", " - MusicBee", " - foobar2000"):
        if raw.endswith(suffix):
            raw = raw[: -len(suffix)].strip()
    if " - " not in raw:
        return "", ""
    parts = [p.strip() for p in raw.split(" - ") if p.strip()]
    if len(parts) < 2:
        return "", ""
    return parts[0], parts[1]


@dataclass
class MusicSnapshot:
    is_playing: bool = False
    title: str = ""
    artist: str = ""
    source_app: str = ""

    @property
    def display_text(self) -> str:
        return format_now_playing(self.title, self.artist) if self.is_playing else ""


class LocalMusicMonitor:
    """非阻塞本地音乐监听服务：后台独立线程常驻 SMTC 查询，主线程 O(1) 读取最新快照。"""

    def __init__(self, enabled: bool = True, poll_interval_sec: float = 1.2, pause_debounce_sec: float = 1.5) -> None:
        self.enabled = enabled
        self.poll_interval_sec = max(0.5, float(poll_interval_sec))
        self.pause_debounce_sec = max(0.0, float(pause_debounce_sec))

        self._lock = threading.Lock()
        self._latest = MusicSnapshot()
        self._last_playing_snap: MusicSnapshot | None = None
        self._last_playing_ts: float = 0.0

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="JiminaiMusicMonitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._close_ps()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            with self._lock:
                self._latest = MusicSnapshot()
                self._last_playing_snap = None

    def get_snapshot(self) -> MusicSnapshot:
        if not self.enabled:
            return MusicSnapshot()
        with self._lock:
            return MusicSnapshot(
                is_playing=self._latest.is_playing,
                title=self._latest.title,
                artist=self._latest.artist,
                source_app=self._latest.source_app,
            )

    def _spawn_ps(self) -> subprocess.Popen | None:
        if sys.platform != "win32":
            return None
        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _PS_SMTC_RESIDENT],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
            # 等待 ready 行
            if proc.stdout is not None:
                ready = proc.stdout.readline()
                if "ready" in ready:
                    return proc
            proc.terminate()
        except Exception:
            pass
        return None

    def _close_ps(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.write("QUIT\n")
                proc.stdin.flush()
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=1.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _query_smtc(self) -> list[dict] | None:
        if sys.platform != "win32":
            return []
        if self._proc is None or self._proc.poll() is not None:
            self._close_ps()
            self._proc = self._spawn_ps()
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            return None
        try:
            self._proc.stdin.write("POLL\n")
            self._proc.stdin.flush()
            line = self._proc.stdout.readline()
            if not line:
                self._close_ps()
                return None
            data = json.loads(line)
            sessions = data.get("sessions")
            if isinstance(sessions, dict):
                return [sessions]
            if isinstance(sessions, list):
                return [s for s in sessions if isinstance(s, dict)]
            return []
        except Exception:
            self._close_ps()
            return None

    @staticmethod
    def _query_window_fallback(smtc_seen_apps: set[str]) -> MusicSnapshot | None:
        """当老版桌面音乐软件未接入 SMTC 时，通过进程名与窗口标题尝试读取当前曲目。"""
        if sys.platform != "win32":
            return None
        music_pids: dict[int, str] = {}
        try:
            for proc in psutil.process_iter(["pid", "name"]):
                name = (proc.info.get("name") or "").lower()
                if name in _WINDOW_FALLBACK_PROCS:
                    # 若 SMTC 已明确报告过该应用（如已暂停），不要用静态窗口标题覆盖
                    stem = name.replace(".exe", "")
                    if any(stem in seen for seen in smtc_seen_apps):
                        continue
                    music_pids[int(proc.info["pid"])] = name
        except Exception:
            return None

        if not music_pids:
            return None

        found: list[MusicSnapshot] = []
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _enum_cb(hwnd, _lparam):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pname = music_pids.get(int(pid.value))
            if not pname:
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0 or length > 260:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title, artist = parse_track_from_window_title(buf.value)
            if title:
                found.append(MusicSnapshot(is_playing=True, title=title, artist=artist, source_app=pname))
                return False
            return True

        try:
            user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        except Exception:
            return None
        return found[0] if found else None

    def evaluate_sessions(self, sessions: list[dict], allow_window_fallback: bool = True) -> MusicSnapshot:
        """从 SMTC 会话列表中选出正在播放的本地音乐软件，并应用切歌/暂停防抖。"""
        now = time.monotonic()
        smtc_seen_apps: set[str] = set()
        active: MusicSnapshot | None = None

        for s in sessions:
            app_id = str(s.get("app") or "").strip()
            status = str(s.get("status") or "").strip().lower()
            title = str(s.get("title") or "").strip()
            artist = str(s.get("artist") or "").strip()
            if app_id:
                smtc_seen_apps.add(app_id.lower())
            if not is_allowed_local_music_app(app_id):
                continue
            if status == "playing" and title:
                active = MusicSnapshot(is_playing=True, title=title, artist=artist, source_app=app_id)
                break

        if active is None and allow_window_fallback:
            active = self._query_window_fallback(smtc_seen_apps)

        if active is not None and active.is_playing:
            self._last_playing_snap = active
            self._last_playing_ts = now
            return active

        # 切歌/短暂停顿防抖：在 pause_debounce_sec 内保持上一首状态，避免音箱闪烁
        if self._last_playing_snap is not None and (now - self._last_playing_ts) < self.pause_debounce_sec:
            return self._last_playing_snap

        self._last_playing_snap = None
        return MusicSnapshot()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            if self.enabled:
                sessions = self._query_smtc()
                snap = self.evaluate_sessions(sessions or [], allow_window_fallback=(sessions is not None))
                with self._lock:
                    self._latest = snap
            self._stop_event.wait(self.poll_interval_sec)
        self._close_ps()
