"""Turns learned routines into suggestions or, where you have granted it, automatic actions."""
from __future__ import annotations

import datetime
import time
from dataclasses import dataclass
from typing import Callable

from alfred.autonomy.ladder import AUTO, TrustLadder
from alfred.exceptions import AlfredError
from alfred.learning.habits import HabitModel, Suggestion
from alfred.types import Mode

MAX_HISTORY = 50
PENDING_TTL_SECONDS = 2 * 3600


@dataclass
class Pending:
    id: int
    suggestion: Suggestion
    created: float


class ProactiveEngine:
    """Modes decide how much Alfred does: PASSIVE = learn silently, MONITORING = suggest,
    ACTIVE = suggest, and open apps you have granted automatic opening for."""

    def __init__(self, habits: HabitModel, ladder: TrustLadder, launcher, notify: Callable[[str], None],
                 settings, mode_getter: Callable[[], Mode], audit=None, clock=time.time, gate=None) -> None:
        self.habits, self.ladder, self.launcher = habits, ladder, launcher
        self.notify, self.settings, self.mode_getter = notify, settings, mode_getter
        self.audit, self.clock, self.gate = audit, clock, gate
        self.pending: dict[int, Pending] = {}
        self.history: dict[int, Suggestion] = {}   # every suggestion shown, for accept/auto by id
        self._next_id = 1
        self._handled_arrival: float | None = None

    # ---- background step -------------------------------------------------
    def tick(self) -> None:
        mode = self.mode_getter()
        self._expire()
        if mode not in (Mode.MONITORING, Mode.ACTIVE):
            return   # PASSIVE: learn silently. The arrival stays unhandled so switching mode soon still works.
        arrival = self.habits.latest_arrival()
        if arrival is None or arrival.ts == self._handled_arrival:
            return
        self._handled_arrival = arrival.ts
        for suggestion in self.habits.suggestions_for(arrival):
            if mode == Mode.ACTIVE and self.ladder.level(suggestion.trust_key) == AUTO and not self._quiet():
                self._auto_open(suggestion)
            elif self.gate is None or self.gate.check(suggestion)[0]:
                self._offer(suggestion)
            else:
                self._log("held", suggestion)

    def _auto_open(self, s: Suggestion) -> None:
        try:
            self.launcher.launch(s.app, "auto")
            self._log("auto_open", s)
            self.notify(f"Opened {s.app} for your {s.routine_key} routine. {s.reason} "
                        f"Say 'revoke {self._remember(s)}' if you do not want that.")
        except AlfredError as exc:
            self.notify(f"Could not open {s.app}: {exc}")

    def _offer(self, s: Suggestion) -> None:
        sid = self._remember(s)
        self.pending[sid] = Pending(sid, s, self.clock())
        self.notify(f"Suggestion {sid}: open {s.app}? {s.reason} (accept {sid} / dismiss {sid})")

    # ---- user decisions --------------------------------------------------
    def accept(self, sid: int) -> str:
        item = self._take(sid)
        self.launcher.launch(item.suggestion.app, "accepted")
        state = self.ladder.record_accept(item.suggestion.trust_key)
        self._log("accepted", item.suggestion)
        msg = f"Opened {item.suggestion.app}."
        if self.ladder.eligible_for_auto(item.suggestion.trust_key):
            msg += (f" You have accepted this {state.streak} times in a row. "
                    f"Run 'auto {sid}' if Alfred should open it by itself next time.")
        return msg

    def dismiss(self, sid: int) -> str:
        item = self._take(sid)
        self.ladder.record_dismiss(item.suggestion.trust_key)
        self._log("dismissed", item.suggestion)
        return f"Dismissed. Alfred will suggest {item.suggestion.app} less eagerly (automatic opening is off for it)."

    def grant(self, sid: int) -> str:
        s = self._suggestion(sid)
        self.ladder.grant_auto(s.trust_key)
        self._log("auto_granted", s)
        return f"From now on Alfred opens {s.app} automatically for {s.routine_key} (in ACTIVE mode). 'revoke {sid}' undoes this."

    def revoke(self, sid: int) -> str:
        s = self._suggestion(sid)
        self.ladder.revoke(s.trust_key)
        self._log("auto_revoked", s)
        return f"Automatic opening of {s.app} for {s.routine_key} is off again."

    # ---- helpers ---------------------------------------------------------
    def _suggestion(self, sid: int) -> Suggestion:
        if sid not in self.history:
            raise AlfredError(f"No suggestion with number {sid}.")
        return self.history[sid]

    def _take(self, sid: int) -> Pending:
        item = self.pending.pop(sid, None)
        if item is None:
            raise AlfredError(f"No open suggestion with number {sid}. Type 'pending' to see them.")
        return item

    def _remember(self, s: Suggestion) -> int:
        sid = self._next_id
        self._next_id += 1
        self.history[sid] = s
        for old in sorted(self.history)[:-MAX_HISTORY]:
            del self.history[old]
        return sid

    def _expire(self) -> None:
        cutoff = self.clock() - PENDING_TTL_SECONDS
        for sid in [i for i, p in self.pending.items() if p.created < cutoff]:
            del self.pending[sid]

    def _quiet(self) -> bool:
        hour = datetime.datetime.fromtimestamp(self.clock()).hour
        start, end = self.settings.quiet_start_hour, self.settings.quiet_end_hour
        return hour >= start or hour < end if start > end else start <= hour < end

    def _log(self, event: str, s: Suggestion) -> None:
        if self.audit:
            self.audit.record("proactive", {"event": event, "app": s.app, "routine": s.routine_key})

    def describe_pending(self) -> str:
        if not self.pending:
            return "No open suggestions."
        return "\n".join(f"  {p.id}: open {p.suggestion.app} - {p.suggestion.reason}" for p in self.pending.values())
