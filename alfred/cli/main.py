from __future__ import annotations

from alfred.app import build_runtime
from alfred.core.mode_memory import restore_mode
from alfred.cli.interactive_shell import AlfredShell
from alfred.exceptions import AlfredError

OBSERVE_NOTICE = (
    "Observation is ON. Alfred records, on this machine only: the app in focus, its window title "
    "(emails and long numbers redacted), idle time, Wi-Fi name and power state.\n"
    "It never records keystrokes or screen contents. 'observe pause' pauses it, "
    "'forget yes' deletes everything it has learned.\n"
    "Alfred starts in 'learn' mode (silent). Type 'mode' to see or change it: suggest, auto. 'stop' halts everything."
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
    whatsapp = runtime.registry.get("whatsapp")
    if settings.whatsapp_enabled:
        try:
            whatsapp.start()
        except AlfredError as exc:
            print(f"WhatsApp channel not started: {exc}")
    try:
        AlfredShell(runtime).run()
    finally:
        whatsapp.stop()
        runtime.stop_workers()
        runtime.registry.get("sampler").close()
        heartbeat.stop()
