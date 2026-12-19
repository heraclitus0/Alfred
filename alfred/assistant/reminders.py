"""Reminders and timers, understood by plain code (no model): 'remind me in 10 minutes to stretch', 'timer for 5 minutes',
'remind me at 6:30pm to call mom'. Stored in a small file so a restart does not forget them."""
from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

from alfred.exceptions import AlfredError

_UNITS = {"second": 1, "sec": 1, "s": 1, "minute": 60, "min": 60, "m": 60, "hour": 3600, "hr": 3600, "h": 3600}
_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30,
          "forty five": 45, "sixty": 60}
_NUM = r"(\d+(?:\.\d+)?|a|an|one|two|three|four|five|ten|fifteen|twenty|thirty|forty five|sixty|half an?)"
_UNIT = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?)"
_IN = re.compile(rf"^(?:please\s+)?remind me\s+(?:in|after)\s+{_NUM}\s+{_UNIT}\s*(?:to|that|about)?\s*(.*)$", re.I)
_IN_LATE = re.compile(rf"^(?:please\s+)?remind me\s+(?:to|that|about)\s+(.+?)\s+in\s+{_NUM}\s+{_UNIT}$", re.I)
_TIMER = re.compile(rf"^(?:please\s+)?(?:set\s+)?(?:a\s+|an\s+)?(timer|alarm)\s+(?:for|of)\s+{_NUM}\s+{_UNIT}\s*(?:to|for|called)?\s*(.*)$", re.I)
_AT = re.compile(r"^(?:please\s+)?remind me\s+at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*(?:to|that|about)?\s*(.*)$", re.I)
LIST = re.compile(r"^(?:what|which|show|list)(?: me)?(?: are)?(?: my| the)?\s*(?:reminders|timers)(?: do i have| are set)?\??$|^(?:my )?reminders\??$", re.I)
CLEAR = re.compile(r"^(?:cancel|clear|delete|remove)\s+(?:all\s+)?(?:my\s+)?(?:reminders|timers)$", re.I)


def _count(word: str) -> float:
    w = word.lower()
    if w.startswith("half"):
        return 0.5
    return float(w) if re.fullmatch(r"\d+(?:\.\d+)?", w) else float(_WORDS[w])


def is_reminder_request(text: str) -> bool:
    t = text.strip().strip(" .!")
    return bool(_IN.match(t) or _IN_LATE.match(t) or _TIMER.match(t) or _AT.match(t) or LIST.match(t) or CLEAR.match(t))


def parse_reminder(text: str, now: float) -> tuple[float, str] | None:
    """(when it is due as a timestamp, what to say) or None."""
    t = text.strip().strip(" .!")
    m = _IN.match(t)
    if m:
        n, unit, what = m.group(1), m.group(2), m.group(3)
    else:
        m = _IN_LATE.match(t)
        if m:
            what, n, unit = m.group(1), m.group(2), m.group(3)
        else:
            m = _TIMER.match(t)
            if m:
                n, unit, what = m.group(2), m.group(3), m.group(4)
                what = what or f"Your {_describe(_count(n) * _seconds(unit))} {m.group(1).lower()} is up"
            else:
                m = _AT.match(t)
                if not m:
                    return None
                return _at(m, now)
    seconds = _count(n) * _seconds(unit)
    if not 1 <= seconds <= 7 * 86400:
        raise AlfredError("I can set reminders from 1 second up to 7 days.")
    return now + seconds, what.strip() or "Time is up"


def _seconds(unit: str) -> int:
    return _UNITS[unit.lower().rstrip("s")] if unit.lower().rstrip("s") in _UNITS else _UNITS[unit.lower()]


def _at(m, now: float) -> tuple[float, str]:
    hour, minute, ampm, what = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower().replace(".", ""), m.group(4).strip()
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        raise AlfredError("That is not a time I understand. Try: remind me at 6:30pm to call mom")
    base = dt.datetime.fromtimestamp(now)
    due = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if due.timestamp() <= now:
        due += dt.timedelta(days=1)                        # 'at 6pm' said at 7pm means tomorrow
    return due.timestamp(), what or "Time is up"


def _describe(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} second" + ("" if seconds == 1 else "s")
    if seconds < 3600:
        n = seconds // 60
        return f"{n} minute" + ("" if n == 1 else "s")
    h, rest = divmod(seconds, 3600)
    return f"{h} hour" + ("" if h == 1 else "s") + (f" {rest // 60} minutes" if rest >= 60 else "")


def when_text(due: float, now: float) -> str:
    left = due - now
    return f"in {_describe(left)}" if left < 6 * 3600 else "at " + dt.datetime.fromtimestamp(due).strftime("%I:%M %p on %a").lstrip("0")


class Reminders:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path, self.clock = Path(path), clock
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.announce: Callable[[str], None] = lambda text: print(f"\n[reminder] {text}", flush=True)

    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [d for d in data if isinstance(d, dict) and "due" in d and "text" in d]
        except (OSError, ValueError):
            return []

    def _save(self, items: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(items), encoding="utf-8")

    def add(self, due: float, text: str) -> None:
        with self._lock:
            items = self._load()
            if len(items) >= 50:
                raise AlfredError("That is a lot of reminders (50). Say 'clear reminders' first.")
            items.append({"due": due, "text": text[:300]})
            self._save(sorted(items, key=lambda d: d["due"]))

    def upcoming(self) -> list[dict]:
        with self._lock:
            return sorted(self._load(), key=lambda d: d["due"])

    def clear(self) -> int:
        with self._lock:
            n = len(self._load())
            self._save([])
            return n

    def tick(self) -> list[str]:
        """Announce, once, everything that has come due (also what came due while Alfred was off, if recent)."""
        now = self.clock()
        with self._lock:
            items = self._load()
            due = [d for d in items if d["due"] <= now]
            if not due:
                return []
            self._save([d for d in items if d["due"] > now])
        said = []
        for d in sorted(due, key=lambda d: d["due"]):
            late = now - d["due"]
            text = d["text"] if late < 120 else f"{d['text']} (this was due {_describe(late)} ago)"
            said.append(text)
            try:
                self.announce("Reminder: " + text)
            except Exception:
                pass
        return said

    def start(self, every: float = 2.0) -> None:
        if self._thread is not None:
            return
        self._stop.clear()

        def loop() -> None:
            while not self._stop.wait(every):
                self.tick()

        self._thread = threading.Thread(target=loop, daemon=True, name="alfred-reminders")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread = None
