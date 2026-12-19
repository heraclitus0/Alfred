"""The apps installed on this laptop, read from Windows' own Start menu list (Get-StartApps), which covers
classic programs and Store apps like Netflix, plus the shortcuts pinned to your taskbar.

Alfred only ever launches an entry from that list. Your words pick *which* entry; they are never turned
into a command line.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

_NOISE = re.compile(r"\b(?:the|my|app|application|for windows|microsoft)\b")


def normalize(name: str) -> str:
    return re.sub(r"\s+", " ", _NOISE.sub(" ", re.sub(r"[^a-z0-9 ]+", " ", name.lower()))).strip()


@dataclass(frozen=True)
class InstalledApp:
    name: str
    target: str            # Start-menu AppID, or the path of a taskbar shortcut
    pinned: bool = False


def _powershell_start_apps() -> list[dict]:
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                          "Get-StartApps | ConvertTo-Json -Compress"],
                         capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout
    data = json.loads(out) if out.strip() else []
    return data if isinstance(data, list) else [data]


def _default_launch(app: InstalledApp) -> None:
    if app.pinned:
        os.startfile(app.target)                                   # type: ignore[attr-defined]  # noqa: S606
    else:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app.target], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _default_pinned_dir() -> Path | None:
    base = os.environ.get("APPDATA")
    return Path(base) / "Microsoft/Internet Explorer/Quick Launch/User Pinned/TaskBar" if base else None


class InstalledApps:
    def __init__(self, lister: Callable[[], list[dict]] = _powershell_start_apps,
                 launcher: Callable[[InstalledApp], None] = _default_launch,
                 pinned_dir: Path | None | Callable[[], Path | None] = _default_pinned_dir,
                 clock: Callable[[], float] = time.time, ttl: float = 600.0,
                 enabled: bool | None = None) -> None:
        self._lister, self._launch, self._pinned_dir, self._clock, self._ttl = lister, launcher, pinned_dir, clock, ttl
        if enabled is None:
            enabled = sys.platform == "win32" and os.environ.get("ALFRED_INSTALLED_APPS", "1") != "0"
        self._enabled = enabled
        self._cache: tuple[float, list[InstalledApp]] | None = None

    def all(self) -> list[InstalledApp]:
        if not self._enabled:
            return []
        now = self._clock()
        if self._cache and now - self._cache[0] < self._ttl:
            return self._cache[1]
        apps: dict[str, InstalledApp] = {}
        pinned = self._pinned_dir() if callable(self._pinned_dir) else self._pinned_dir
        if pinned and Path(pinned).is_dir():
            for lnk in sorted(Path(pinned).glob("*.lnk")):
                apps[normalize(lnk.stem)] = InstalledApp(lnk.stem, str(lnk), pinned=True)
        try:
            listed = self._lister()
        except (OSError, ValueError, subprocess.SubprocessError):
            listed = []
        for row in listed:
            name, app_id = str(row.get("Name", "")).strip(), str(row.get("AppID", "")).strip()
            if name and app_id and not re.search(r"[\x00-\x1f]", app_id):
                apps.setdefault(normalize(name), InstalledApp(name, app_id))
        result = sorted(apps.values(), key=lambda a: a.name.lower())
        self._cache = (now, result)
        return result

    def exact(self, query: str) -> InstalledApp | None:
        q = normalize(query)
        return next((a for a in self.all() if q and normalize(a.name) == q), None)

    def matches(self, query: str, limit: int = 3) -> list[InstalledApp]:
        """Best matches: whole-word containment first, then close spellings."""
        q = normalize(query)
        if not q:
            return []
        scored: list[tuple[float, InstalledApp]] = []
        for app in self.all():
            n = normalize(app.name)
            if n == q:
                score = 1.0
            elif q in n.split() or n.startswith(q):
                score = 0.9
            elif len(q) >= 4 and q in n:
                score = 0.8
            else:
                ratio = difflib.SequenceMatcher(None, q, n).ratio()
                score = ratio if ratio >= 0.75 else 0.0
            if score:
                scored.append((score + (0.01 if app.pinned else 0.0), app))
        return [a for _, a in sorted(scored, key=lambda t: -t[0])[:limit]]

    def launch(self, app: InstalledApp) -> None:
        self._launch(app)
