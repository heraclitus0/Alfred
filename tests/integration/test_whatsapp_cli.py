import dataclasses
from alfred.cli.commands import handle_command
from alfred.observer.models import Segment
import time


class Pipe:
    def __init__(self):
        self.sent = []

        class In:
            def write(s, d):
                import json
                self.sent.append(json.loads(d))

            def flush(s):
                pass
        self.stdin, self.stdout = In(), iter(())

    def alive(self):
        return True

    def terminate(self):
        pass


def wired(runtime):
    ch = runtime.registry.get("whatsapp")
    pipe = Pipe()
    ch._proc = pipe
    return ch, pipe


def test_whatsapp_status_command(runtime):
    assert "stopped" in handle_command(runtime, "whatsapp status")
    assert "Use: whatsapp" in handle_command(runtime, "whatsapp bogus")


def test_messages_drive_the_real_commands(runtime):
    now = time.time()
    runtime.registry.get("activity_store").add(Segment(now - 3600, now - 1800, "code", "/bin/code", "a - demo - Visual Studio Code"))
    ch, pipe = wired(runtime)
    ch.handle_message("review")
    assert "Review for today" in pipe.sent[-1]["text"]
    ch.handle_message("mode suggest")
    assert runtime.state.mode.name == "MONITORING"


def test_dangerous_commands_are_refused_and_do_nothing(runtime):
    now = time.time()
    store = runtime.registry.get("activity_store")
    store.add(Segment(now - 600, now - 300, "chrome", "C:\\chrome.exe", "x"))
    ch, pipe = wired(runtime)
    ch.handle_message("forget yes")
    ch.handle_message("open chrome")
    ch.handle_message("mode auto")
    assert store.count() == 1
    assert runtime.state.mode.name == "PASSIVE"
    assert all("only" in m["text"].lower() or "laptop" in m["text"].lower() for m in pipe.sent)


def test_stop_from_whatsapp_halts_alfred(runtime):
    ch, pipe = wired(runtime)
    ch.handle_message("stop")
    assert runtime.state.mode.name == "HALT"
    assert "halted" in pipe.sent[-1]["text"].lower()


def test_go_over_whatsapp_needs_the_setting(runtime, tmp_path):
    ch, pipe = wired(runtime)
    ch.handle_message("go 1")
    assert "ALFRED_WHATSAPP_ALLOW_ACTIONS" in pipe.sent[-1]["text"]
    ch.settings = dataclasses.replace(ch.settings, whatsapp_allow_actions=True)
    ch.handle_message("go 1")
    assert "No waiting action" in pipe.sent[-1]["text"]
