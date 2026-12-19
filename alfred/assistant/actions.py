"""Things the assistant wants to do wait here until the user says 'go <n>'."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from alfred.exceptions import AlfredError

TTL_SECONDS = 2 * 3600


@dataclass
class Proposal:
    id: int
    description: str
    runner: Callable[[], str]
    created: float


class ActionQueue:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._items: dict[int, Proposal] = {}
        self._next = 1

    def propose(self, description: str, runner: Callable[[], str]) -> int:
        self._expire()
        pid = self._next
        self._next += 1
        self._items[pid] = Proposal(pid, description, runner, self.clock())
        return pid

    def _take(self, pid: int) -> Proposal:
        self._expire()
        item = self._items.pop(pid, None)
        if item is None:
            raise AlfredError(f"No waiting action number {pid}. Type 'actions' to see them.")
        return item

    def go(self, pid: int) -> str:
        return self._take(pid).runner()

    def skip(self, pid: int) -> str:
        return f"Skipped: {self._take(pid).description}"

    def pending(self) -> list[Proposal]:
        self._expire()
        return list(self._items.values())

    def describe(self) -> str:
        items = self.pending()
        if not items:
            return "No actions are waiting for your approval."
        return "\n".join(f"  {p.id}: {p.description}   (go {p.id} / skip {p.id})" for p in items)

    def _expire(self) -> None:
        cutoff = self.clock() - TTL_SECONDS
        for pid in [i for i, p in self._items.items() if p.created < cutoff]:
            del self._items[pid]
