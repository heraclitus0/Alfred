from __future__ import annotations

import sys

from alfred.app import build_runtime
from alfred.core.mode_memory import restore_mode
from alfred.cli.interactive_shell import AlfredShell
from alfred.companion import Companion, choose_interface, run_companion
from alfred.exceptions import AlfredError

OBSERVE_NOTICE = (
    "Observation is ON. Alfred records, on this machine only: the app in focus, its window title "
    "(emails and long numbers redacted), idle time, Wi-Fi name and power state.\n"
    "It never records keystrokes or screen contents. 'observe pause' pauses it, "
    "'forget yes' deletes everything it has learned.\n"
    "Alfred starts in 'learn' mode (silent). Type 'mode' to see or change it: suggest, auto. 'stop' halts everything."
)


COMPANION_NOTICE = (
    "Face-to-face mode: a camera window opens. Say 'hi Alfred'. The camera and microphone are on only while that window is open;\n"
    "nothing is recorded or saved, and speech not addressed to Alfred is thrown away. Press Q or say 'close camera' to stop.\n"
    "Prefer typing? Start with:  alfred --text   (or:  companion default text)")


def _announce(runtime, text: str) -> None:
    """A reminder is due: say it on screen, as a Windows notification, and aloud if voice is on."""
    print(f"\n[reminder] {text}", flush=True)
    try:
        from alfred.notifications.toast import send_toast
        send_toast("Alfred", text)
    except Exception:
        pass
    if runtime.registry.has("voice"):
        runtime.registry.get("voice").say(text)


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    runtime = build_runtime()
    runtime.boot()
    restore_mode(runtime)
    settings = runtime.registry.get("settings")
    if settings.observe:
        print(OBSERVE_NOTICE)
    heartbeat = runtime.registry.get("heartbeat")
    heartbeat.start()
    runtime.start_workers()
    reminders = runtime.registry.get("reminders")
    reminders.announce = lambda text: _announce(runtime, text)
    reminders.tick()                                      # anything that came due while Alfred was off
    reminders.start()
    try:
        mode, why = choose_interface(argv, settings.data_dir)
        if why:
            print(why)
        if mode == "companion":
            print(COMPANION_NOTICE)
            try:
                companion = Companion(runtime)
                print(run_companion(runtime, companion=companion))
                if companion.to_text:
                    AlfredShell(runtime).run()
            except AlfredError as exc:
                print(f"Face-to-face mode stopped: {exc}\nUsing the text prompt instead.")
                AlfredShell(runtime).run()
        else:
            AlfredShell(runtime).run()
    finally:
        reminders.stop()
        runtime.stop_workers()
        runtime.registry.get("sampler").close()
        heartbeat.stop()
