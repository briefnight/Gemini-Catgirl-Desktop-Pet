"""Antigravity 与 Codex 双源本地进度监控及 Token 增量解析器。"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .codex_quota import CodexQuotaSnapshot, parse_rate_limits_payload
from .storage import LocalStore


@dataclass
class TaskStatus:
    source: str  # "antigravity" | "codex"
    source_label: str
    session_id: str
    state: str  # "idle" | "working" | "complete"
    activity: str  # "thinking" | "code" | "read" | "debug" | "reply" | "idle"
    summary: str
    updated_at: float
    turn_id: str = ""


@dataclass
class MonitorSnapshot:
    tasks: list[TaskStatus] = field(default_factory=list)
    newly_completed: list[TaskStatus] = field(default_factory=list)
    active_count: int = 0
    primary_activity: str = "idle"
    codex_quota_from_log: CodexQuotaSnapshot | None = None

    @property
    def is_working(self) -> bool:
        return self.active_count > 0


def _iso_to_day(ts_str: str | None) -> str:
    if not ts_str:
        return datetime.now().strftime("%Y-%m-%d")
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d")


def _classify_tool_name(name: str) -> tuple[str, str]:
    low = (name or "").lower()
    if any(k in low for k in ("edit", "write", "patch", "apply")):
        return "code", "正在编写修改文件"
    if any(k in low for k in ("run_command", "shell", "exec", "terminal", "bash")):
        return "code", "正在执行终端命令"
    if any(k in low for k in ("read", "search", "grep", "find", "list", "web", "fetch")):
        return "read", "正在检索阅读资料"
    if any(k in low for k in ("test", "debug", "verify", "check")):
        return "debug", "正在测试与排查问题"
    return "code", "正在用电脑处理任务"


class _JsonlTailer:
    """按文件偏移增量读取 JSONL，避免重复扫描全量磁盘。"""

    def __init__(self) -> None:
        self._offsets: dict[Path, int] = {}
        self._inodes: dict[Path, int] = {}

    def read_new_lines(self, path: Path, max_initial_bytes: int = 512 * 1024) -> list[dict[str, Any]]:
        try:
            st = path.stat()
        except OSError:
            return []

        key = path.resolve()
        size = st.st_size
        old_offset = self._offsets.get(key)
        if old_offset is None:
            # 首次发现文件时：如果文件不大就从头扫描（便于统计历史 Token），过大则从末尾回退一定范围
            offset = 0 if size <= max_initial_bytes else max(0, size - max_initial_bytes)
        elif size < old_offset:
            offset = 0
        else:
            offset = old_offset

        if offset >= size:
            self._offsets[key] = size
            return []

        records: list[dict[str, Any]] = []
        try:
            with path.open("rb") as fh:
                fh.seek(offset)
                raw = fh.read()
                new_offset = offset + len(raw)
        except OSError:
            return []

        # 只解析完整以换行结尾的行，半行留待下次读取
        if not raw.endswith(b"\n"):
            last_nl = raw.rfind(b"\n")
            if last_nl == -1:
                return []
            new_offset = offset + last_nl + 1
            raw = raw[: last_nl + 1]

        self._offsets[key] = new_offset
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line.decode("utf-8", errors="ignore"))
                if isinstance(obj, dict):
                    records.append(obj)
            except Exception:
                continue
        return records


class DualActivityMonitor:
    """同时监听 Antigravity 与 Codex 本地会话日志，驱动桌宠工作动画与完成提醒。"""

    def __init__(
        self,
        store: LocalStore,
        antigravity_dir: Path | None = None,
        codex_dir: Path | None = None,
        enable_antigravity: bool = True,
        enable_codex: bool = True,
    ) -> None:
        self.store = store
        self.antigravity_dir = antigravity_dir
        self.codex_dir = codex_dir
        self.enable_antigravity = enable_antigravity
        self.enable_codex = enable_codex
        self._tailer = _JsonlTailer()
        self._sessions: dict[str, TaskStatus] = {}
        self._seen_completed: set[str] = set()
        self._bootstrapped = False
        self._last_scan = 0.0
        self._ag_files: list[Path] = []
        self._codex_files: list[Path] = []
        self._latest_log_quota: CodexQuotaSnapshot | None = None
        self._latest_log_quota_mtime: float = 0.0

    def configure(
        self,
        antigravity_dir: Path | None,
        codex_dir: Path | None,
        enable_antigravity: bool,
        enable_codex: bool,
    ) -> None:
        self.antigravity_dir = antigravity_dir
        self.codex_dir = codex_dir
        self.enable_antigravity = enable_antigravity
        self.enable_codex = enable_codex
        self._last_scan = 0.0

    def _refresh_file_lists(self, now: float) -> None:
        if now - self._last_scan < 2.5 and self._bootstrapped:
            return
        self._last_scan = now

        if self.enable_antigravity and self.antigravity_dir and self.antigravity_dir.is_dir():
            found: list[tuple[float, Path]] = []
            try:
                for entry in os.scandir(self.antigravity_dir):
                    if not entry.is_dir():
                        continue
                    candidate = Path(entry.path) / ".system_generated" / "logs" / "transcript.jsonl"
                    if candidate.is_file():
                        try:
                            found.append((candidate.stat().st_mtime, candidate))
                        except OSError:
                            pass
            except OSError:
                pass
            found.sort(key=lambda x: x[0], reverse=True)
            # 首次启动扫描全部 Antigravity 会话以确保累计 Token 精准无遗漏，之后高频轮询盯紧最近 20 个活跃会话
            self._ag_files = [p for _, p in (found if not self._bootstrapped else found[:20])]
        else:
            self._ag_files = []

        if self.enable_codex and self.codex_dir and self.codex_dir.is_dir():
            found_c: list[tuple[float, Path]] = []
            try:
                for root, _, files in os.walk(self.codex_dir):
                    for fname in files:
                        if fname.endswith(".jsonl"):
                            p = Path(root) / fname
                            try:
                                found_c.append((p.stat().st_mtime, p))
                            except OSError:
                                pass
            except OSError:
                pass
            found_c.sort(key=lambda x: x[0], reverse=True)
            self._codex_files = [p for _, p in found_c[:12]]
        else:
            self._codex_files = []

    def poll(self, now: float | None = None) -> MonitorSnapshot:
        ts = time.time() if now is None else now
        self._refresh_file_lists(ts)
        newly_completed: list[TaskStatus] = []

        for path in self._ag_files:
            self._process_antigravity_file(path, ts, newly_completed)

        for path in self._codex_files:
            self._process_codex_file(path, ts, newly_completed)

        # 超过 120 秒未再产生新日志的会话自动回到空闲，避免进程异常退出后卡在工作态
        active_tasks: list[TaskStatus] = []
        for task in self._sessions.values():
            if task.state == "working" and ts - task.updated_at > 120:
                task.state = "idle"
                task.activity = "idle"
                task.summary = "待机中"
            if task.state == "working":
                active_tasks.append(task)

        active_tasks.sort(key=lambda t: t.updated_at, reverse=True)
        # 首次启动时的历史完成不弹出补提醒，只累计历史 Token
        if not self._bootstrapped:
            newly_completed.clear()
            self._bootstrapped = True

        primary_activity = active_tasks[0].activity if active_tasks else "idle"
        return MonitorSnapshot(
            tasks=active_tasks[:4],
            newly_completed=newly_completed,
            active_count=len(active_tasks),
            primary_activity=primary_activity,
            codex_quota_from_log=self._latest_log_quota,
        )

    def _process_antigravity_file(self, path: Path, now: float, newly_completed: list[TaskStatus]) -> None:
        records = self._tailer.read_new_lines(path)
        if not records:
            return
        # brain/<conv_id>/.system_generated/logs/transcript.jsonl
        conv_id = path.parents[2].name
        session_key = f"ag:{conv_id}"
        try:
            file_mtime = path.stat().st_mtime
        except OSError:
            file_mtime = now

        task = self._sessions.get(session_key) or TaskStatus(
            source="antigravity",
            source_label="Antigravity",
            session_id=conv_id,
            state="idle",
            activity="idle",
            summary="待机中",
            updated_at=file_mtime,
        )

        for rec in records:
            step_idx = rec.get("step_index", "")
            rec_type = str(rec.get("type", ""))
            source = str(rec.get("source", ""))
            status = str(rec.get("status", ""))
            created_at = rec.get("created_at")
            day_key = _iso_to_day(created_at)

            # 1) 记录真实本地 Token
            inp = int(rec.get("input_tokens") or 0)
            outp = int(rec.get("output_tokens") or 0)
            cache = int(rec.get("cache_read_tokens") or 0)
            if inp or outp or cache:
                self.store.record_token_event(
                    event_key=f"ag:{conv_id}:{step_idx}",
                    source="Antigravity",
                    session_id=conv_id,
                    model=str(rec.get("model") or ""),
                    input_tokens=inp,
                    output_tokens=outp,
                    cache_tokens=cache,
                    day_key=day_key,
                )

            # 2) 状态机判定
            if rec_type == "USER_INPUT" and source == "USER_EXPLICIT":
                task.state = "working"
                task.activity = "thinking"
                task.summary = "收到新任务，开始思考"
                task.turn_id = str(step_idx)
                task.updated_at = now if self._bootstrapped else file_mtime
            elif rec_type == "PLANNER_RESPONSE":
                tool_calls = rec.get("tool_calls") or []
                if tool_calls:
                    first_name = str(tool_calls[0].get("name", "")) if isinstance(tool_calls[0], dict) else ""
                    act, desc = _classify_tool_name(first_name)
                    task.state = "working"
                    task.activity = act
                    task.summary = desc
                    task.updated_at = now if self._bootstrapped else file_mtime
                elif status == "DONE":
                    was_working = task.state == "working"
                    done_key = f"ag:{conv_id}:{step_idx}"
                    task.state = "complete"
                    task.activity = "idle"
                    task.summary = "任务已完成"
                    task.updated_at = now if self._bootstrapped else file_mtime
                    if was_working and done_key not in self._seen_completed:
                        self._seen_completed.add(done_key)
                        newly_completed.append(TaskStatus(**task.__dict__))
                else:
                    task.state = "working"
                    task.activity = "reply"
                    task.summary = "正在组织回复"
                    task.updated_at = now if self._bootstrapped else file_mtime
            elif rec_type == "GENERIC" and task.state == "working":
                task.updated_at = now if self._bootstrapped else file_mtime

        self._sessions[session_key] = task

    def _process_codex_file(self, path: Path, now: float, newly_completed: list[TaskStatus]) -> None:
        records = self._tailer.read_new_lines(path)
        if not records:
            return
        sid = path.stem
        session_key = f"codex:{sid}"
        try:
            file_mtime = path.stat().st_mtime
        except OSError:
            file_mtime = now

        task = self._sessions.get(session_key) or TaskStatus(
            source="codex",
            source_label="Codex",
            session_id=sid,
            state="idle",
            activity="idle",
            summary="待机中",
            updated_at=file_mtime,
        )

        for idx, rec in enumerate(records):
            rec_type = str(rec.get("type", "")).lower()
            payload = rec.get("payload") if isinstance(rec.get("payload"), dict) else rec
            ptype = str(payload.get("type", "")).lower() if isinstance(payload, dict) else ""
            ts_str = rec.get("timestamp") or (payload.get("timestamp") if isinstance(payload, dict) else None)
            day_key = _iso_to_day(ts_str)

            # 1) Token 与本地日志 rate_limits 额度提取
            rate_limits_raw = None
            if isinstance(payload, dict):
                if isinstance(payload.get("rate_limits"), dict):
                    rate_limits_raw = payload["rate_limits"]
                elif isinstance(payload.get("rateLimits"), dict):
                    rate_limits_raw = payload["rateLimits"]
                elif isinstance(payload.get("info"), dict) and isinstance(payload["info"].get("rate_limits"), dict):
                    rate_limits_raw = payload["info"]["rate_limits"]
            if rate_limits_raw and file_mtime >= self._latest_log_quota_mtime:
                parsed_q = parse_rate_limits_payload(rate_limits_raw, source="session_log")
                if parsed_q.has_data:
                    parsed_q.updated_at = file_mtime
                    self._latest_log_quota = parsed_q
                    self._latest_log_quota_mtime = file_mtime

            usage = None
            if ptype == "token_count" and isinstance(payload.get("info"), dict):
                usage = payload["info"].get("last_token_usage") or payload["info"].get("total_token_usage")
            elif isinstance(payload, dict) and isinstance(payload.get("usage"), dict):
                usage = payload.get("usage")
            if isinstance(usage, dict):
                inp = int(usage.get("input_tokens") or 0)
                outp = int(usage.get("output_tokens") or 0)
                cache = int(usage.get("cached_input_tokens") or usage.get("cache_read_tokens") or 0)
                if inp or outp or cache:
                    ev_id = str(rec.get("id") or ts_str or f"{file_mtime}:{idx}")
                    self.store.record_token_event(
                        event_key=f"codex:{sid}:{ev_id}",
                        source="Codex",
                        session_id=sid,
                        model=str(payload.get("model") or ""),
                        input_tokens=inp,
                        output_tokens=outp,
                        cache_tokens=cache,
                        day_key=day_key,
                    )

            # 2) 任务状态判定
            if ptype in ("user_message", "task_started", "turn_started") or (
                rec_type == "response_item" and payload.get("role") == "user"
            ):
                task.state = "working"
                task.activity = "thinking"
                task.summary = "Codex 收到任务，思考中"
                task.turn_id = str(payload.get("turn_id") or ts_str or idx)
                task.updated_at = now if self._bootstrapped else file_mtime
            elif ptype in ("function_call", "custom_tool_call", "exec_command_begin", "patch_apply_begin"):
                tool_name = str(payload.get("name") or ptype)
                act, desc = _classify_tool_name(tool_name)
                task.state = "working"
                task.activity = act
                task.summary = f"Codex {desc}"
                task.updated_at = now if self._bootstrapped else file_mtime
            elif ptype in ("agent_reasoning", "reasoning"):
                task.state = "working"
                task.activity = "thinking"
                task.summary = "Codex 深度思考中"
                task.updated_at = now if self._bootstrapped else file_mtime
            elif ptype in ("task_complete", "turn_complete", "turn_aborted") or (
                rec_type == "event_msg" and ptype in ("agent_message", "task_complete")
            ):
                was_working = task.state == "working"
                done_key = f"codex:{sid}:{payload.get('turn_id') or ts_str or idx}"
                task.state = "complete"
                task.activity = "idle"
                task.summary = "Codex 任务已完成"
                task.updated_at = now if self._bootstrapped else file_mtime
                if was_working and done_key not in self._seen_completed:
                    self._seen_completed.add(done_key)
                    newly_completed.append(TaskStatus(**task.__dict__))

        self._sessions[session_key] = task
