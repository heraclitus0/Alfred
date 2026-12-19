"""Decides whether a suggestion is worth interrupting you for. Plain rules, no model.

It can only make Alfred QUIETER or LOUDER about suggestions. It never grants permission to act:
automatic opening still needs your explicit 'auto <n>'.

A suggestion is held back when:
  * its confidence is below a bar that rises with every dismissal and falls with accepts, or
  * the replay score shows this habit was usually wrong on your own history, or
  * Alfred already made `max_per_hour` suggestions in the last hour.
Held suggestions are remembered with the reason so 'why' can show them.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

BASE_BAR = 0.60
MIN_BAR, MAX_BAR = 0.50, 0.95
REPLAY_FLOOR = 0.40            # habits that replay right less often than this stay silent
REPLAY_TTL = 6 * 3600
MAX_HELD = 30


@dataclass
class Held:
    ts: float
    app: str
    routine_key: str
    reason: str


def required_confidence(dismissals: int, accepts: int, streak: int) -> float:
    effective = max(0, dismissals - accepts // 3)       # three accepts forgive one dismissal
    bar = BASE_BAR + 0.10 * min(effective, 3) - 0.02 * min(streak, 5)
    return round(min(MAX_BAR, max(MIN_BAR, bar)), 3)


class ReplayCache:
    """Replay precision per habit, recomputed at most every few hours."""

    def __init__(self, store, settings, clock=time.time, ttl: float = REPLAY_TTL) -> None:
        self.store, self.settings, self.clock, self.ttl = store, settings, clock, ttl
        self._report, self._at = None, float("-inf")

    def precision(self, trust_key: str) -> float | None:
        from alfred.learning.replay import replay
        now = self.clock()
        if self._report is None or now - self._at > self.ttl:
            segments = self.store.since(now - self.settings.retention_days * 86400)
            self._report, self._at = replay(segments, self.settings), now
        return self._report.habit_precision(trust_key)


class SuggestionGate:
    def __init__(self, ladder, settings, replay_precision=None, clock=time.time) -> None:
        self.ladder, self.settings, self.clock = ladder, settings, clock
        self.replay_precision = replay_precision or (lambda key: None)
        self.recent: deque[float] = deque()
        self.held: deque[Held] = deque(maxlen=MAX_HELD)

    def check(self, suggestion) -> tuple[bool, str]:
        now = self.clock()
        while self.recent and now - self.recent[0] > 3600:
            self.recent.popleft()
        st = self.ladder.state(suggestion.trust_key)
        bar = required_confidence(st.dismissals, st.accepts, st.streak)
        if suggestion.confidence < bar:
            return self._hold(suggestion, now, f"confidence {round(suggestion.confidence * 100)}% is below "
                              f"the {round(bar * 100)}% needed after your past answers")
        past = self.replay_precision(suggestion.trust_key)
        if past is not None and past < REPLAY_FLOOR:
            return self._hold(suggestion, now, f"on your history this was right only {round(past * 100)}% of the time")
        if len(self.recent) >= self.settings.max_suggestions_per_hour:
            return self._hold(suggestion, now, f"already made {len(self.recent)} suggestions this hour")
        self.recent.append(now)
        return True, "ok"

    def _hold(self, s, now: float, reason: str) -> tuple[bool, str]:
        self.held.append(Held(now, s.app, s.routine_key, reason))
        return False, reason

    def describe_held(self) -> str:
        if not self.held:
            return "Nothing has been held back."
        import datetime
        return "\n".join(
            f"  {datetime.datetime.fromtimestamp(h.ts).strftime('%H:%M')} {h.app} ({h.routine_key}): {h.reason}"
            for h in self.held)
