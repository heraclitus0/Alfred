from __future__ import annotations

import logging
import time
from typing import Callable

from alfred.observer.models import Segment, Snapshot
from alfred.observer.privacy import Privacy
from alfred.observer.store import ActivityStore

log = logging.getLogger(__name__)


class ActivitySampler:
    """Turns periodic snapshots into focus segments. poll() does one step and is easy to test."""

    def __init__(
        self,
        probe,
        privacy: Privacy,
        store: ActivityStore,
        idle_threshold: float = 300.0,
        max_gap: float = 60.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.probe = probe
        self.privacy = privacy
        self.store = store
        self.idle_threshold = idle_threshold
        self.max_gap = max_gap   # longer silence (e.g. laptop asleep) ends the segment
        self.clock = clock
        self._current: Segment | None = None

    @property
    def current(self) -> Segment | None:
        return self._current

    def poll(self) -> None:
        now = self.clock()
        snap = self.privacy.apply(self.probe.snapshot())
        if snap is None:
            self._close(now)
            return
        if snap.idle_seconds >= self.idle_threshold:
            self._close(now - snap.idle_seconds)   # activity really ended when input stopped
            return
        cur = self._current
        if cur and now - cur.end > self.max_gap:
            self._close(cur.end)
            cur = None
        if cur and cur.app == snap.app and cur.title == snap.title:
            cur.end = now
            self.store.extend(cur.id, now)
            return
        self._close(now)
        seg = Segment(start=now, end=now, app=snap.app, exe=snap.exe, title=snap.title,
                      ssid=snap.ssid, on_ac=snap.on_ac)
        seg.id = self.store.add(seg)
        self._current = seg

    def _close(self, end: float) -> None:
        cur = self._current
        if cur is None:
            return
        cur.end = max(cur.start, end)
        self.store.extend(cur.id, cur.end)
        self._current = None

    def close(self) -> None:
        if self._current:
            self._close(self._current.end)
