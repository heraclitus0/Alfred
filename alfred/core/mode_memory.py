"""Remember the chosen mode across restarts.

Only PASSIVE and MONITORING are restored. ACTIVE (which may open apps by itself) and HALT are never
restored: after a restart you choose those again on purpose.
"""
from __future__ import annotations

from pathlib import Path

from alfred.types import Mode

RESTORABLE = {Mode.PASSIVE, Mode.MONITORING}


def _file(runtime) -> Path:
    return Path(runtime.registry.get("settings").data_dir) / "mode.txt"


def remember_mode(runtime, mode: Mode) -> None:
    path = _file(runtime)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(mode.name if mode in RESTORABLE else Mode.PASSIVE.name, encoding="utf-8")


def restore_mode(runtime) -> Mode:
    """Call after boot(). Returns the mode now in effect."""
    try:
        saved = Mode[_file(runtime).read_text(encoding="utf-8").strip()]
    except (OSError, KeyError):
        return runtime.state.mode
    if saved in RESTORABLE:
        runtime.modes.set_mode(saved)
    return runtime.state.mode
