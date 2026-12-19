from __future__ import annotations

import logging

from alfred.cli.commands import handle_command, mode_name

log = logging.getLogger(__name__)


class AlfredShell:
    def __init__(self, runtime) -> None:
        self.runtime = runtime

    def _speak(self, text: str) -> None:
        if self.runtime.registry.has("voice"):
            self.runtime.registry.get("voice").say(text)

    def run(self) -> None:
        print("Alfred ready. Type 'help' for commands.")
        while True:
            try:
                raw = input(f"alfred[{mode_name(self.runtime)}]> ")
            except (EOFError, KeyboardInterrupt):
                print()
                self._shutdown()
                break
            try:
                result = handle_command(self.runtime, raw)
                if result:
                    print(result)
                    self._speak(result)
            except SystemExit:
                print("Exiting Alfred.")
                break
            except Exception as exc:  # one bad command must not end the session
                log.exception("command failed: %r", raw)
                print(f"Error: {exc}")

    def _shutdown(self) -> None:
        try:
            self.runtime.shutdown()
        except Exception:
            log.exception("shutdown failed")
