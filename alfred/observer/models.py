from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Snapshot:
    """One reading of the machine's state."""
    ts: float
    app: str | None            # lowercase process name without .exe, e.g. "chrome"
    exe: str | None            # full path of the process, used to launch it later
    title: str                 # window title
    idle_seconds: float        # seconds since last keyboard/mouse input
    ssid: str | None = None    # connected Wi-Fi name
    on_ac: bool | None = None  # plugged in?


@dataclass
class Segment:
    """A continuous stretch of using one app (and window title)."""
    start: float
    end: float
    app: str
    exe: str | None = None
    title: str = ""
    ssid: str | None = None
    on_ac: bool | None = None
    id: int | None = None

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)
