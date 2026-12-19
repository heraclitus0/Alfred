from __future__ import annotations

from alfred.app import build_runtime
from alfred.core.mode_memory import restore_mode
from alfred.cli.interactive_shell import AlfredShell

OBSERVE_NOTICE = (
    "Observation is ON. Alfred records, on this machine only: the app in focus, its window title "
    "(emails and long numbers redacted), idle time, Wi-Fi name and power state.\n"
    "It never records keystrokes or screen contents. 'observe pause' pauses it, "
    "'forget yes' deletes everything it has learned.\n"
    "Alfred starts PASSIVE (learns silently). 777 = suggestions only, 888 = suggest and open trusted apps, 999 = silent again."
)


def main() -> None:
    runtime = build_runtime()
    runtime.boot()
    restore_mode(runtime)
    settings = runtime.registry.get("settings")
    if settings.observe:
        print(OBSERVE_NOTICE)
    heartbeat = runtime.registry.get("heartbeat")
    heartbeat.start()
    runtime.start_workers()
    try:
        AlfredShell(runtime).run()
    finally:
        runtime.stop_workers()
        runtime.registry.get("sampler").close()
        heartbeat.stop()
