"""Turns words like 'yesterday' into a time range, so the model never has to do date arithmetic."""
from __future__ import annotations

import datetime

from alfred.exceptions import AlfredError

PERIODS = ("today", "yesterday", "last_7_days", "this_week", "last_week")


def _midnight(d: datetime.date) -> float:
    return datetime.datetime.combine(d, datetime.time.min).timestamp()


def parse_period(text: str, now: float) -> tuple[float, float, str]:
    """Return (start, end, label). Weeks start on Monday."""
    key = (text or "today").strip().lower().replace(" ", "_").replace("-", "_")
    today = datetime.datetime.fromtimestamp(now).date()
    monday = today - datetime.timedelta(days=today.weekday())
    if key == "today":
        return _midnight(today), now, "today"
    if key == "yesterday":
        return _midnight(today - datetime.timedelta(days=1)), _midnight(today), "yesterday"
    if key in ("last_7_days", "week", "past_week"):
        return _midnight(today - datetime.timedelta(days=6)), now, "the last 7 days"
    if key == "this_week":
        return _midnight(monday), now, "this week"
    if key == "last_week":
        return _midnight(monday - datetime.timedelta(days=7)), _midnight(monday), "last week"
    raise AlfredError(f"Unknown period '{text}'. Use one of: {', '.join(PERIODS)}.")
