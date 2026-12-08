"""Codex 五小时用额上限剩余百分比与每周剩余额度百分比只读读取器。

数据来源（双通道）：
1. 主通道：后台调用本机安装的 `codex app-server` 标准 stdio JSON-RPC 只读接口 `account/rateLimits/read`；
2. 兜底通道：从 Codex 本地会话 JSONL 日志的 `rate_limits` 事件提取最近快照。
未知额度一律显示为 None（前端展示 `--`），绝不伪造为 0%。
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__


@dataclass
class CodexQuotaWindow:
    label: str
    window_minutes: int
    remaining_percent: float | None
    resets_at: float | None = None  # Unix timestamp (seconds)

    def reset_countdown_text(self, now: float | None = None) -> str:
        if not self.resets_at:
            return ""
        ts = time.time() if now is None else now
        diff = int(self.resets_at - ts)
        if diff <= 0:
            return "即将重置"
        days = diff // 86400
        hours = (diff % 86400) // 3600
        mins = (diff % 3600) // 60
        if days > 0:
            return f"{days}天{hours}小时后重置"
        if hours > 0:
            return f"{hours}小时{mins}分后重置"
        return f"{max(1, mins)}分钟后重置"


@dataclass
class CodexQuotaSnapshot:
    five_hour: CodexQuotaWindow | None = None
    weekly: CodexQuotaWindow | None = None
    plan: str = ""
    source: str = "none"  # "cli" | "session_log" | "none"
    updated_at: float = 0.0
    error: str = ""

    @property
    def has_data(self) -> bool:
        return (
            (self.five_hour is not None and self.five_hour.remaining_percent is not None)
            or (self.weekly is not None and self.weekly.remaining_percent is not None)
        )


def _normalize_timestamp(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        # 兼容毫秒时间戳
        return num / 1000.0 if num > 1e12 else num
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            pass
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except Exception:
            return None
    return None


def _parse_window(raw: dict[str, Any] | None, default_minutes: int, default_label: str) -> CodexQuotaWindow | None:
    if not isinstance(raw, dict):
        return None
    used = raw.get("usedPercent")
    if used is None:
        used = raw.get("used_percent")
    remaining: float | None = None
    if used is not None:
        try:
            remaining = max(0.0, min(100.0, 100.0 - float(used)))
        except (TypeError, ValueError):
            remaining = None
    else:
        rem_direct = raw.get("remainingPercent")
        if rem_direct is None:
            rem_direct = raw.get("remaining_percent")
        if rem_direct is not None:
            try:
                remaining = max(0.0, min(100.0, float(rem_direct)))
            except (TypeError, ValueError):
                remaining = None

    mins_raw = raw.get("windowDurationMins")
    if mins_raw is None:
        mins_raw = raw.get("window_minutes")
    try:
        mins = int(mins_raw) if mins_raw is not None else default_minutes
    except (TypeError, ValueError):
        mins = default_minutes

    resets_at = _normalize_timestamp(raw.get("resetsAt") if "resetsAt" in raw else raw.get("resets_at"))
    label = "5小时上限" if mins == 300 else ("每周额度" if mins == 10080 else default_label)
    return CodexQuotaWindow(label=label, window_minutes=mins, remaining_percent=remaining, resets_at=resets_at)


def parse_rate_limits_payload(data: dict[str, Any], source: str = "cli") -> CodexQuotaSnapshot:
    """兼容解析 Codex JSON-RPC (`account/rateLimits/read`) 与本地日志 (`rate_limits`) 两种结构。"""
    if not isinstance(data, dict):
        return CodexQuotaSnapshot(error="无效的额度数据格式")

    buckets = data.get("rateLimitsByLimitId") or data.get("rate_limits_by_limit_id")
    bucket: dict[str, Any] | None = None
    if isinstance(buckets, dict):
        bucket = buckets.get("codex") or next((v for v in buckets.values() if isinstance(v, dict)), None)
    if bucket is None:
        cand = data.get("rateLimits") or data.get("rate_limits")
        if isinstance(cand, dict):
            bucket = cand
        elif "primary" in data or "secondary" in data:
            bucket = data

    if not isinstance(bucket, dict):
        return CodexQuotaSnapshot(error="未返回 Codex 额度窗口")

    primary = _parse_window(bucket.get("primary"), 300, "5小时上限")
    secondary = _parse_window(bucket.get("secondary"), 10080, "每周额度")

    # 按窗口时长自动归类 5 小时窗口和每周窗口，防止字段顺序变化
    five_hour: CodexQuotaWindow | None = None
    weekly: CodexQuotaWindow | None = None
    for win in (primary, secondary):
        if win is None:
            continue
        if win.window_minutes <= 600:
            five_hour = win
        else:
            weekly = win
    if five_hour is None and primary is not None and primary is not weekly:
        five_hour = primary
    if weekly is None and secondary is not None and secondary is not five_hour:
        weekly = secondary

    plan = str(bucket.get("planType") or bucket.get("plan_type") or "").strip()
    return CodexQuotaSnapshot(
        five_hour=five_hour,
        weekly=weekly,
        plan=plan,
        source=source,
        updated_at=time.time(),
        error="",
    )


def find_codex_executable(custom_path: str = "") -> str | None:
    """自动发现本机 Codex CLI 可执行文件。"""
    if custom_path and Path(custom_path).is_file():
        return str(Path(custom_path))

    for name in ("codex", "codex.exe", "codex.cmd"):
        found = shutil.which(name)
        if found:
            return found

    if sys.platform == "win32":
        candidates = []
        appdata = os.environ.get("APPDATA")
        localapp = os.environ.get("LOCALAPPDATA")
        userprof = os.environ.get("USERPROFILE")
        if appdata:
            candidates.extend(
                [
                    Path(appdata) / "npm" / "codex.cmd",
                    Path(appdata) / "npm" / "codex.exe",
                ]
            )
        if localapp:
            candidates.extend(
                [
                    Path(localapp) / "Programs" / "Codex" / "resources" / "codex.exe",
                    Path(localapp) / "Programs" / "OpenAI Codex" / "resources" / "codex.exe",
                    Path(localapp) / "Microsoft" / "WinGet" / "Links" / "codex.exe",
                ]
            )
        if userprof:
            candidates.append(Path(userprof) / ".cargo" / "bin" / "codex.exe")
        for c in candidates:
            if c.is_file():
                return str(c)
    return None


def _build_command(executable: str) -> list[str]:
    if sys.platform == "win32" and executable.lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/c", executable, "app-server"]
    return [executable, "app-server"]


def _close_process(proc: subprocess.Popen) -> None:
    try:
        if proc.stdin:
            proc.stdin.close()
    except OSError:
        pass
    if proc.poll() is None:
        try:
            proc.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=0.8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=0.5)
    try:
        if proc.stdout:
            proc.stdout.close()
    except OSError:
        pass


def fetch_codex_quota_via_cli(custom_path: str = "", timeout: float = 15.0) -> CodexQuotaSnapshot:
    """通过 Codex CLI `app-server` 只读接口拉取实时 5 小时与每周剩余额度百分比。"""
    exe = find_codex_executable(custom_path)
    if not exe:
        return CodexQuotaSnapshot(error="未检测到本机 Codex CLI，请在设定中心指定路径或安装 Codex")

    cmd = _build_command(exe)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
    except OSError as exc:
        return CodexQuotaSnapshot(error=f"启动 Codex CLI 失败: {exc}")

    msg_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def _reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    msg_queue.put(obj)
            except ValueError:
                continue
        msg_queue.put(None)

    threading.Thread(target=_reader, daemon=True).start()
    deadline = time.monotonic() + max(3.0, timeout)

    def _send(obj: dict[str, Any]) -> None:
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def _wait_response(req_id: int) -> dict[str, Any]:
        while time.monotonic() < deadline:
            left = max(0.02, min(0.15, deadline - time.monotonic()))
            try:
                msg = msg_queue.get(timeout=left)
            except queue.Empty:
                continue
            if msg is None:
                raise RuntimeError("Codex CLI 连接意外关闭，请确认已在本机登录 Codex")
            if msg.get("id") == req_id:
                if "error" in msg:
                    err = msg["error"]
                    text = err.get("message", "额度查询失败") if isinstance(err, dict) else str(err)
                    raise RuntimeError(text)
                res = msg.get("result")
                if isinstance(res, dict):
                    return res
                raise RuntimeError("Codex 返回了非预期的额度响应")
        raise TimeoutError("Codex 额度查询超时，请检查网络或代理")

    try:
        _send(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "clientInfo": {
                        "name": "jiminai_pet",
                        "title": "基米奈桌宠",
                        "version": __version__,
                    }
                },
            }
        )
        _wait_response(1)
        _send({"method": "initialized"})
        _send({"id": 2, "method": "account/rateLimits/read"})
        result = _wait_response(2)
        return parse_rate_limits_payload(result, source="cli")
    except Exception as exc:
        low = str(exc).lower()
        if any(k in low for k in ("unauthorized", "401", "not logged", "sign in", "token expired", "auth")):
            return CodexQuotaSnapshot(error="Codex 登录已失效，请重新登录 Codex")
        return CodexQuotaSnapshot(error=str(exc))
    finally:
        _close_process(proc)
