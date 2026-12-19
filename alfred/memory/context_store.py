"""What Alfred remembers about your conversations and what it did: your messages, its own actions,
notes you asked it to keep, and the answers it gave that were checked against real records.

Everything is local (SQLite) and anything older than the retention window (10 days by default) is
deleted automatically. Reads ignore expired items even before the daily purge has run.
"""
from __future__ import annotations

import re
import time
from contextlib import closing
from dataclasses import dataclass
from typing import Callable, Iterable

KINDS = ("user", "assistant", "action", "note")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
MAX_TEXT = 800


@dataclass(frozen=True)
class ContextItem:
    id: int
    ts: float
    kind: str          # user | assistant | action | note
    text: str
    source: str = ""


class ContextStore:
    def __init__(self, db, retention_days: int = 10, clock: Callable[[], float] = time.time) -> None:
        self.db, self.retention_days, self.clock = db, max(1, retention_days), clock
        with closing(self.db.connect()) as con, con:
            con.execute("""CREATE TABLE IF NOT EXISTS context_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, kind TEXT NOT NULL,
                text TEXT NOT NULL, source TEXT NOT NULL DEFAULT '')""")
            con.execute("CREATE INDEX IF NOT EXISTS idx_context_ts ON context_items(ts)")
        self.purge()

    # ---- writing ----------------------------------------------------------
    def add(self, kind: str, text: str, source: str = "", ts: float | None = None) -> int | None:
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}")
        text = _CONTROL.sub(" ", text or "").strip()[:MAX_TEXT]
        if not text:
            return None
        now = self.clock() if ts is None else ts
        with closing(self.db.connect()) as con, con:
            last = con.execute("SELECT kind, text FROM context_items ORDER BY id DESC LIMIT 1").fetchone()
            if last and last == (kind, text):                       # do not store the same line twice in a row
                return None
            return con.execute("INSERT INTO context_items (ts, kind, text, source) VALUES (?,?,?,?)",
                               (now, kind, text, source[:40])).lastrowid

    # ---- reading ----------------------------------------------------------
    @property
    def cutoff(self) -> float:
        return self.clock() - self.retention_days * 86400

    def since(self, ts: float = 0.0, kinds: Iterable[str] | None = None) -> list[ContextItem]:
        ts = max(ts, self.cutoff)
        sql, args = "SELECT id, ts, kind, text, source FROM context_items WHERE ts >= ?", [ts]
        if kinds:
            kinds = list(kinds)
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args += kinds
        with closing(self.db.connect()) as con:
            rows = con.execute(sql + " ORDER BY ts, id", args).fetchall()
        return [ContextItem(*r) for r in rows]

    def recent(self, n: int = 10, kinds: Iterable[str] | None = None) -> list[ContextItem]:
        return self.since(0.0, kinds)[-n:]

    def count(self) -> int:
        return len(self.since())

    # ---- deleting ---------------------------------------------------------
    def purge(self) -> int:
        with closing(self.db.connect()) as con, con:
            return con.execute("DELETE FROM context_items WHERE ts < ?", (self.cutoff,)).rowcount

    def forget(self, text: str) -> int:
        """Delete every remembered item containing this text (case-insensitive)."""
        needle = text.strip().lower()
        if not needle:
            return 0
        with closing(self.db.connect()) as con, con:
            return con.execute("DELETE FROM context_items WHERE lower(text) LIKE ? ESCAPE '\\'",
                               ("%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",)).rowcount

    def clear(self) -> int:
        with closing(self.db.connect()) as con, con:
            return con.execute("DELETE FROM context_items").rowcount
