from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from .models import TaskSession, utc_now_iso


class TaskSessionStore:
    def __init__(self, db_path: str | os.PathLike[str] | None = None):
        if db_path is None:
            db_path = os.environ.get("SEED_AGENT_TASK_DB") or ".seed-agent-runtime/task_sessions.db"
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_sessions (
                  session_id TEXT PRIMARY KEY,
                  payload TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS task_decisions (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  session_id TEXT NOT NULL,
                  ts TEXT NOT NULL,
                  event TEXT NOT NULL,
                  payload TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save_session(self, session: TaskSession) -> TaskSession:
        now = utc_now_iso()
        if not session.created_at:
            session.created_at = now
        session.updated_at = now
        payload = json.dumps(session.model_dump(), ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO task_sessions (session_id, payload, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                  payload = excluded.payload,
                  updated_at = excluded.updated_at
                """,
                (session.session_id, payload, session.created_at, session.updated_at),
            )
            conn.commit()
        return session

    def get_session(self, session_id: str) -> TaskSession | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload FROM task_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        payload = json.loads(str(row["payload"]))
        return TaskSession.model_validate(payload)

    def append_decision(self, session_id: str, event: str, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO task_decisions (session_id, ts, event, payload)
                VALUES (?, ?, ?, ?)
                """,
                (session_id, utc_now_iso(), event, json.dumps(payload, ensure_ascii=False)),
            )
            conn.commit()

    def list_decisions(self, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT ts, event, payload
                FROM task_decisions
                WHERE session_id = ?
                ORDER BY id ASC
                LIMIT ?
                """,
                (session_id, int(limit)),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            payload: Any
            try:
                payload = json.loads(str(row["payload"]))
            except Exception:
                payload = {"raw": str(row["payload"])}
            out.append({"ts": str(row["ts"]), "event": str(row["event"]), "payload": payload})
        return out

