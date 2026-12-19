"""Decides what may be recorded. Runs before anything touches the database."""
from __future__ import annotations

import dataclasses
import re

from alfred.observer.models import Snapshot

IGNORED_APPS = frozenset({"lockapp", "logonui"})   # lock screen is not activity


class Privacy:
    def __init__(
        self,
        title_mode: str = "full",
        redact_patterns: tuple[str, ...] = (),
        blocked_apps: tuple[str, ...] = (),
    ) -> None:
        if title_mode not in {"full", "app_only"}:
            raise ValueError("title_mode must be 'full' or 'app_only'")
        self.title_mode = title_mode
        self._patterns = [re.compile(p, re.IGNORECASE) for p in redact_patterns]
        self._blocked = {a.lower() for a in blocked_apps}
        self.paused = False

    def apply(self, snap: Snapshot | None) -> Snapshot | None:
        """Return the snapshot to store, or None if nothing may be recorded."""
        if snap is None or self.paused or not snap.app:
            return None
        if snap.app in IGNORED_APPS or snap.app in self._blocked:
            return None
        return dataclasses.replace(snap, title=self._clean_title(snap.title))

    def _clean_title(self, title: str) -> str:
        if self.title_mode == "app_only":
            return ""
        for pattern in self._patterns:
            title = pattern.sub("[redacted]", title)
        return title
