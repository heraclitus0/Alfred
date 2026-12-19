"""Run Alfred without a console shell, and install/remove Windows autostart.

    python -m alfred.service run        # background mode: observe, learn, notify with toasts
    python -m alfred.service install    # start automatically when you log in (Windows)
    python -m alfred.service uninstall

Autostart is only a small .cmd file in your own Startup folder; uninstall deletes it.
"""
from __future__ import annotations

import os
import signal
import sys
import threading
from pathlib import Path

from alfred.exceptions import AlfredError

STARTUP_NAME = "Alfred.cmd"


def startup_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise AlfredError("Autostart is only supported on Windows (APPDATA not set).")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _launcher_text(python: str, workdir: Path) -> str:
    return f'@echo off\r\ncd /d "{workdir}"\r\nstart "" /min "{python}" -m alfred.service run\r\n'


def install(python: str | None = None, workdir: Path | None = None, target: Path | None = None) -> Path:
    target = target or startup_dir()
    path = target / STARTUP_NAME
    target.mkdir(parents=True, exist_ok=True)
    path.write_text(_launcher_text(python or sys.executable, workdir or Path.cwd()), encoding="utf-8")
    return path


def uninstall(target: Path | None = None) -> bool:
    path = (target or startup_dir()) / STARTUP_NAME
    if path.exists():
        path.unlink()
        return True
    return False


def _pid_alive(pid: int) -> bool:
    if pid == os.getpid():
        return True
    if sys.platform.startswith("win"):
        # os.kill() would TERMINATE the process on Windows, so ask the OS read-only instead.
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except (OSError, SystemError, ValueError):
        return False
    return True


def acquire_lock(lock: Path) -> None:
    """One background Alfred at a time. A stale lock from a crashed run is replaced."""
    if lock.exists():
        try:
            other = int(lock.read_text().strip())
        except ValueError:
            other = 0
        if other and _pid_alive(other):
            raise AlfredError(f"Alfred is already running (process {other}).")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(os.getpid()))


def release_lock(lock: Path) -> None:
    try:
        if lock.read_text().strip() == str(os.getpid()):
            lock.unlink()
    except OSError:
        pass


def run(build=None, stop_event: threading.Event | None = None, toast=None) -> None:
    from alfred.app import build_runtime
    from alfred.core.mode_memory import restore_mode
    from alfred.notifications.toast import send_toast
    from alfred.types import Mode

    runtime = (build or build_runtime)()
    settings = runtime.registry.get("settings")
    lock = Path(settings.data_dir) / "alfred.lock"
    acquire_lock(lock)
    runtime.boot()
    restore_mode(runtime)
    runtime.registry.register("toast", toast or send_toast)
    stop = stop_event or threading.Event()
    if stop_event is None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
    runtime.start_workers()
    whatsapp = runtime.registry.get("whatsapp")
    if settings.whatsapp_enabled:
        try:
            whatsapp.start()
        except AlfredError as exc:
            print(f"WhatsApp channel not started: {exc}")
    runtime.registry.get("heartbeat").start()
    print(f"Alfred is running in the background (mode {runtime.state.mode.name}). Ctrl+C to stop.")
    try:
        if runtime.state.mode == Mode.PASSIVE and settings.observe:
            print("It is learning silently. Use the interactive shell (python -m alfred) and type 'mode suggest' for suggestions.")
        stop.wait()
    finally:
        whatsapp.stop()
        runtime.stop_workers()
        runtime.registry.get("sampler").close()
        runtime.registry.get("heartbeat").stop()
        release_lock(lock)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    action = args[0] if args else "run"
    try:
        if action == "run":
            run()
        elif action == "install":
            print(f"Alfred will start when you log in: {install()}")
        elif action == "uninstall":
            print("Autostart removed." if uninstall() else "Autostart was not installed.")
        else:
            print(__doc__)
            return 2
    except AlfredError as exc:
        print(f"Cannot do that: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
