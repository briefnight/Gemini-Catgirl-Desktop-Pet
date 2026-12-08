"""本地 SQLite 数据层：管理对话历史、长期记忆与纯本地 Token 用量统计。"""
from __future__ import annotations

from contextlib import contextmanager
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterator

from .paths import data_dir


@dataclass
class TokenSummary:
    today_input: int = 0
    today_output: int = 0
    today_cache: int = 0
    total_input: int = 0
    total_output: int = 0
    total_cache: int = 0
    ag_today_input: int = 0
    ag_today_output: int = 0
    ag_today_cache: int = 0
    ag_total_input: int = 0
    ag_total_output: int = 0
    ag_total_cache: int = 0
    by_source_today: dict[str, int] = None
    by_source_total: dict[str, int] = None

    def __post_init__(self) -> None:
        if self.by_source_today is None:
            self.by_source_today = {}
        if self.by_source_total is None:
            self.by_source_total = {}

    @property
    def today_total(self) -> int:
        return self.today_input + self.today_output

    @property
    def all_total(self) -> int:
        return self.total_input + self.total_output

    @property
    def ag_today_total(self) -> int:
        return self.ag_today_input + self.ag_today_output

    @property
    def ag_all_total(self) -> int:
        return self.ag_total_input + self.ag_total_output


class LocalStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or (data_dir() / "jiminai.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '通用',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS token_events (
                    event_key TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    model TEXT NOT NULL DEFAULT '',
                    day_key TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_tokens INTEGER NOT NULL DEFAULT 0,
                    recorded_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_token_day ON token_events(day_key);
                CREATE INDEX IF NOT EXISTS idx_token_source ON token_events(source);
                """
            )

    # ---------- 对话管理 ----------
    def create_session(self, title: str = "新对话") -> str:
        sid = f"chat-{int(time.time() * 1000)}"
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions(id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (sid, title, now, now),
            )
        return sid

    def list_sessions(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, created_at, updated_at FROM sessions ORDER BY updated_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def rename_session(self, session_id: str, title: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?", (title, time.time(), session_id))

    def delete_session(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def add_message(self, session_id: str, role: str, content: str) -> int:
        now = time.time()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO messages(session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (session_id, role, content, now),
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))
            return int(cur.lastrowid)

    def get_messages(self, session_id: str, limit: int = 200) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, session_id, role, content, created_at FROM messages WHERE session_id = ? ORDER BY id ASC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def search_messages(self, keyword: str) -> list[dict]:
        like = f"%{keyword}%"
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.id, m.session_id, s.title AS session_title, m.role, m.content, m.created_at
                FROM messages m
                JOIN sessions s ON s.id = m.session_id
                WHERE m.content LIKE ? OR s.title LIKE ?
                ORDER BY m.created_at DESC LIMIT 100
                """,
                (like, like),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------- 长期记忆管理 ----------
    def list_memories(self, keyword: str = "") -> list[dict]:
        with self._connect() as conn:
            if keyword.strip():
                like = f"%{keyword.strip()}%"
                rows = conn.execute(
                    "SELECT * FROM memories WHERE content LIKE ? OR category LIKE ? ORDER BY pinned DESC, updated_at DESC",
                    (like, like),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memories ORDER BY pinned DESC, updated_at DESC"
                ).fetchall()
        return [dict(r) for r in rows]

    def add_memory(self, content: str, category: str = "通用", pinned: bool = False) -> int:
        now = time.time()
        text = content.strip()
        with self._connect() as conn:
            # 避免完全重复的记忆
            exists = conn.execute("SELECT id FROM memories WHERE content = ?", (text,)).fetchone()
            if exists:
                return int(exists["id"])
            cur = conn.execute(
                "INSERT INTO memories(content, category, pinned, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (text, category.strip() or "通用", 1 if pinned else 0, now, now),
            )
            return int(cur.lastrowid)

    def update_memory(self, memory_id: int, content: str, category: str, pinned: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE memories SET content = ?, category = ?, pinned = ?, updated_at = ? WHERE id = ?",
                (content.strip(), category.strip() or "通用", 1 if pinned else 0, time.time(), memory_id),
            )

    def delete_memory(self, memory_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))

    # ---------- 本地 Token 用量统计 ----------
    def record_token_event(
        self,
        event_key: str,
        source: str,
        session_id: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_tokens: int = 0,
        day_key: str | None = None,
    ) -> bool:
        if input_tokens <= 0 and output_tokens <= 0 and cache_tokens <= 0:
            return False
        day = day_key or datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO token_events
                (event_key, source, session_id, model, day_key, input_tokens, output_tokens, cache_tokens, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_key,
                    source,
                    session_id,
                    model,
                    day,
                    int(input_tokens),
                    int(output_tokens),
                    int(cache_tokens),
                    time.time(),
                ),
            )
            return cur.rowcount > 0

    def get_token_summary(self, day_key: str | None = None) -> TokenSummary:
        day = day_key or datetime.now().strftime("%Y-%m-%d")
        summary = TokenSummary()
        with self._connect() as conn:
            rows_today = conn.execute(
                """
                SELECT source,
                       COALESCE(SUM(input_tokens), 0) AS inp,
                       COALESCE(SUM(output_tokens), 0) AS outp,
                       COALESCE(SUM(cache_tokens), 0) AS cache
                FROM token_events
                WHERE day_key = ?
                GROUP BY source
                """,
                (day,),
            ).fetchall()
            for r in rows_today:
                src = str(r["source"])
                inp, outp, cache = int(r["inp"]), int(r["outp"]), int(r["cache"])
                summary.today_input += inp
                summary.today_output += outp
                summary.today_cache += cache
                summary.by_source_today[src] = inp + outp
                if src == "Antigravity":
                    summary.ag_today_input += inp
                    summary.ag_today_output += outp
                    summary.ag_today_cache += cache

            rows_all = conn.execute(
                """
                SELECT source,
                       COALESCE(SUM(input_tokens), 0) AS inp,
                       COALESCE(SUM(output_tokens), 0) AS outp,
                       COALESCE(SUM(cache_tokens), 0) AS cache
                FROM token_events
                GROUP BY source
                """
            ).fetchall()
            for r in rows_all:
                src = str(r["source"])
                inp, outp, cache = int(r["inp"]), int(r["outp"]), int(r["cache"])
                summary.total_input += inp
                summary.total_output += outp
                summary.total_cache += cache
                summary.by_source_total[src] = inp + outp
                if src == "Antigravity":
                    summary.ag_total_input += inp
                    summary.ag_total_output += outp
                    summary.ag_total_cache += cache
        return summary
