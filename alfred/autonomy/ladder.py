"""Trust ladder: Alfred starts by suggesting. A routine may be opened automatically only after
you accepted it several times in a row AND explicitly grant it. Any dismissal demotes it."""
from __future__ import annotations

import time
from contextlib import closing
from dataclasses import dataclass

from alfred.exceptions import AlfredError

SUGGEST = "suggest"
AUTO = "auto"


@dataclass
class TrustState:
    key: str
    level: str = SUGGEST
    accepts: int = 0
    streak: int = 0
    dismissals: int = 0


class TrustLadder:
    def __init__(self, db, auto_after: int = 5, max_autonomy: str = "auto", clock=time.time) -> None:
        self.db = db
        self.auto_after = auto_after
        self.max_autonomy = max_autonomy
        self.clock = clock
        with closing(db.connect()) as con, con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS trust (
                    key TEXT PRIMARY KEY, level TEXT NOT NULL DEFAULT 'suggest',
                    accepts INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0,
                    dismissals INTEGER NOT NULL DEFAULT 0, updated REAL
                )""")

    def state(self, key: str) -> TrustState:
        with closing(self.db.connect()) as con:
            r = con.execute("SELECT key, level, accepts, streak, dismissals FROM trust WHERE key=?", (key,)).fetchone()
        return TrustState(*r) if r else TrustState(key)

    def level(self, key: str) -> str:
        """The level Alfred may act at right now (the global cap can only lower it)."""
        if self.max_autonomy != "auto":
            return SUGGEST
        return self.state(key).level

    def _save(self, st: TrustState) -> None:
        with closing(self.db.connect()) as con, con:
            con.execute(
                "INSERT OR REPLACE INTO trust (key, level, accepts, streak, dismissals, updated) VALUES (?,?,?,?,?,?)",
                (st.key, st.level, st.accepts, st.streak, st.dismissals, self.clock()))

    def record_accept(self, key: str) -> TrustState:
        st = self.state(key)
        st.accepts += 1
        st.streak += 1
        self._save(st)
        return st

    def record_dismiss(self, key: str) -> TrustState:
        st = self.state(key)
        st.dismissals += 1
        st.streak = 0
        st.level = SUGGEST   # a dismissal always takes back automatic opening
        self._save(st)
        return st

    def eligible_for_auto(self, key: str) -> bool:
        st = self.state(key)
        return self.max_autonomy == "auto" and st.level == SUGGEST and st.streak >= self.auto_after

    def grant_auto(self, key: str) -> None:
        if self.max_autonomy != "auto":
            raise AlfredError("Automatic opening is disabled (ALFRED_MAX_AUTONOMY=suggest).")
        if not self.eligible_for_auto(key):
            st = self.state(key)
            raise AlfredError(f"Not yet: {st.streak} accepts in a row, {self.auto_after} needed.")
        st = self.state(key)
        st.level = AUTO
        self._save(st)

    def revoke(self, key: str) -> None:
        st = self.state(key)
        st.level, st.streak = SUGGEST, 0
        self._save(st)

    def entries(self) -> list[TrustState]:
        with closing(self.db.connect()) as con:
            rows = con.execute("SELECT key, level, accepts, streak, dismissals FROM trust ORDER BY key").fetchall()
        return [TrustState(*r) for r in rows]

    def totals(self) -> tuple[int, int]:
        entries = self.entries()
        return sum(e.accepts for e in entries), sum(e.dismissals for e in entries)
