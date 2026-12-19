from __future__ import annotations

from contextlib import closing

from alfred.observer.models import Segment


class ActivityStore:
    """Focus segments in SQLite. Local only."""

    def __init__(self, db) -> None:
        self.db = db
        with closing(self.db.connect()) as con, con:
            con.execute("""
                CREATE TABLE IF NOT EXISTS focus_segments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    start_ts REAL NOT NULL,
                    end_ts REAL NOT NULL,
                    app TEXT NOT NULL,
                    exe TEXT,
                    title TEXT,
                    ssid TEXT,
                    on_ac INTEGER
                )
            """)
            con.execute("CREATE INDEX IF NOT EXISTS idx_focus_start ON focus_segments(start_ts)")

    @staticmethod
    def _row(r) -> Segment:
        return Segment(id=r[0], start=r[1], end=r[2], app=r[3], exe=r[4], title=r[5] or "",
                       ssid=r[6], on_ac=None if r[7] is None else bool(r[7]))

    _COLS = "id, start_ts, end_ts, app, exe, title, ssid, on_ac"

    def add(self, seg: Segment) -> int:
        with closing(self.db.connect()) as con, con:
            cur = con.execute(
                "INSERT INTO focus_segments (start_ts, end_ts, app, exe, title, ssid, on_ac) VALUES (?,?,?,?,?,?,?)",
                (seg.start, seg.end, seg.app, seg.exe, seg.title, seg.ssid,
                 None if seg.on_ac is None else int(seg.on_ac)),
            )
            return int(cur.lastrowid)

    def extend(self, seg_id: int, end: float) -> None:
        with closing(self.db.connect()) as con, con:
            con.execute("UPDATE focus_segments SET end_ts=? WHERE id=?", (end, seg_id))

    def since(self, ts: float) -> list[Segment]:
        with closing(self.db.connect()) as con:
            rows = con.execute(
                f"SELECT {self._COLS} FROM focus_segments WHERE end_ts>=? ORDER BY start_ts", (ts,)
            ).fetchall()
        return [self._row(r) for r in rows]

    def last(self) -> Segment | None:
        with closing(self.db.connect()) as con:
            r = con.execute(f"SELECT {self._COLS} FROM focus_segments ORDER BY start_ts DESC LIMIT 1").fetchone()
        return self._row(r) if r else None

    def count(self) -> int:
        with closing(self.db.connect()) as con:
            return con.execute("SELECT COUNT(*) FROM focus_segments").fetchone()[0]

    def known_exes(self) -> dict[str, str]:
        """app name -> most recently seen executable path."""
        with closing(self.db.connect()) as con:
            rows = con.execute(
                "SELECT app, exe FROM focus_segments WHERE exe IS NOT NULL ORDER BY start_ts"
            ).fetchall()
        return {app: exe for app, exe in rows}   # later rows overwrite earlier ones

    def purge_before(self, ts: float) -> int:
        with closing(self.db.connect()) as con, con:
            return con.execute("DELETE FROM focus_segments WHERE end_ts<?", (ts,)).rowcount

    def delete_all(self) -> int:
        with closing(self.db.connect()) as con, con:
            return con.execute("DELETE FROM focus_segments").rowcount
