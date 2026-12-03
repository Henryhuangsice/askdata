"""Human review queue and feedback store (人工审核队列与反馈).

Low-confidence questions are escalated automatically; users can escalate any answer or mark it wrong.
An analyst resolves a ticket with a corrected plan (or SQL) and can promote it to a few-shot example and/or
a golden evaluation case, so the same kind of question is answered correctly next time.

SQLite (stdlib) keeps the demo dependency-free; swap for the metadata MySQL in production.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS ticket (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    source TEXT NOT NULL,              -- auto_low_confidence | user_escalation | user_feedback
    status TEXT NOT NULL DEFAULT 'open',   -- open | resolved | dismissed
    user TEXT, domain TEXT NOT NULL, role TEXT, lang TEXT,
    question TEXT NOT NULL, history TEXT,
    ai_plan TEXT, ai_sql TEXT, confidence REAL, reasons TEXT, comment TEXT,
    resolution_plan TEXT, resolution_sql TEXT, resolution_note TEXT,
    resolved_by TEXT, resolved_at TEXT, promoted TEXT
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL, user TEXT, domain TEXT, question TEXT,
    rating TEXT NOT NULL, comment TEXT, plan TEXT, sql TEXT, ticket_id INTEGER
);
"""
JSON_FIELDS = ("history", "ai_plan", "reasons", "resolution_plan", "promoted")


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


class ReviewStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)
        self._lock = asyncio.Lock()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    async def _run(self, fn, *args):
        async with self._lock:
            return await asyncio.to_thread(fn, *args)

    @staticmethod
    def _row(r: sqlite3.Row | None) -> dict | None:
        if r is None:
            return None
        d = dict(r)
        for k in JSON_FIELDS:
            if d.get(k):
                d[k] = json.loads(d[k])
        return d

    # ------------------------------------------------------------------ tickets
    def _create(self, t: dict) -> int:
        cols = ["created_at", "source", "user", "domain", "role", "lang", "question", "history", "ai_plan",
                "ai_sql", "confidence", "reasons", "comment"]
        vals = [_now(), t["source"], t.get("user"), t["domain"], t.get("role"), t.get("lang"), t["question"],
                json.dumps(t.get("history") or [], ensure_ascii=False), json.dumps(t.get("ai_plan"), ensure_ascii=False),
                t.get("ai_sql"), t.get("confidence"), json.dumps(t.get("reasons") or [], ensure_ascii=False),
                t.get("comment")]
        with self._conn() as c:
            cur = c.execute(f"INSERT INTO ticket ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)
            return int(cur.lastrowid)

    async def create_ticket(self, **t: Any) -> int:
        return await self._run(self._create, t)

    def _list(self, status: str | None, domain: str | None, user: str | None) -> list[dict]:
        q, args = "SELECT * FROM ticket WHERE 1=1", []
        for col, v in (("status", status), ("domain", domain), ("user", user)):
            if v:
                q += f" AND {col} = ?"
                args.append(v)
        with self._conn() as c:
            return [self._row(r) for r in c.execute(q + " ORDER BY id DESC LIMIT 200", args).fetchall()]

    async def list_tickets(self, status: str | None = None, domain: str | None = None,
                           user: str | None = None) -> list[dict]:
        return await self._run(self._list, status, domain, user)

    def _get(self, tid: int) -> dict | None:
        with self._conn() as c:
            return self._row(c.execute("SELECT * FROM ticket WHERE id = ?", (tid,)).fetchone())

    async def get(self, tid: int) -> dict | None:
        return await self._run(self._get, tid)

    def _resolve(self, tid: int, status: str, plan, sql, note, by, promoted) -> None:
        with self._conn() as c:
            c.execute("UPDATE ticket SET status=?, resolution_plan=?, resolution_sql=?, resolution_note=?, "
                      "resolved_by=?, resolved_at=?, promoted=? WHERE id=?",
                      (status, json.dumps(plan, ensure_ascii=False) if plan else None, sql, note, by, _now(),
                       json.dumps(promoted or [], ensure_ascii=False), tid))

    async def resolve(self, tid: int, *, plan: dict | None, sql: str | None, note: str | None, by: str,
                      promoted: list[str] | None = None, status: str = "resolved") -> None:
        await self._run(self._resolve, tid, status, plan, sql, note, by, promoted)

    # ------------------------------------------------------------------ feedback
    def _feedback(self, f: dict) -> int:
        with self._conn() as c:
            cur = c.execute("INSERT INTO feedback (created_at, user, domain, question, rating, comment, plan, sql, "
                            "ticket_id) VALUES (?,?,?,?,?,?,?,?,?)",
                            (_now(), f.get("user"), f.get("domain"), f.get("question"), f["rating"], f.get("comment"),
                             json.dumps(f.get("plan"), ensure_ascii=False), f.get("sql"), f.get("ticket_id")))
            return int(cur.lastrowid)

    async def add_feedback(self, **f: Any) -> int:
        return await self._run(self._feedback, f)

    def _stats(self) -> dict:
        with self._conn() as c:
            t = dict(c.execute("SELECT status, COUNT(*) FROM ticket GROUP BY status").fetchall())
            fb = dict(c.execute("SELECT rating, COUNT(*) FROM feedback GROUP BY rating").fetchall())
        return {"tickets": t, "feedback": fb}

    async def stats(self) -> dict:
        return await self._run(self._stats)
