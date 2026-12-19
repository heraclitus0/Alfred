import json
import sys
import textwrap
import time

import pytest

from alfred.channels import whatsapp as wa
from alfred.channels.whatsapp import WhatsAppChannel, _Process, decide
from alfred.exceptions import AlfredError
from alfred.settings import Settings


class FakeProc:
    def __init__(self):
        self.sent = []
        self.terminated = False

        class In:
            def write(s, data):
                self.sent.append(json.loads(data))

            def flush(s):
                pass

        self.stdin, self.stdout = In(), iter(())

    def alive(self):
        return not self.terminated

    def terminate(self):
        self.terminated = True


def channel(handler=lambda t: f"echo:{t}", **settings):
    proc = FakeProc()
    ch = WhatsAppChannel(handler, Settings(**settings), spawn=lambda argv, env, cwd: proc, notify=lambda m: None)
    ch._proc = proc
    return ch, proc


# ---- what a WhatsApp message may do -------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "review", "review week", "brief", "today", "why", "score", "status", "actions", "resume", "stop",
    "mode suggest", "mode learn", "mode", "observe pause", "skip 1", "666", "ask how long was I in excel",
    "how long was I in excel today?", "hello", "open chrome for me please", "today was a long day"])
def test_allowed_from_whatsapp(text):
    assert decide(text, allow_actions=False)[0] is True


@pytest.mark.parametrize("text", [
    "forget yes", "improve x", "approve x", "consult a", "world a", "open chrome", "open-chatgpt", "exit",
    "tick", "auto 1", "accept 1", "dismiss 1", "revoke 1", "888", "777", "999", "mode auto", "whatsapp stop",
    "observe nonsense", "go 1"])
def test_refused_from_whatsapp(text):
    allowed, why = decide(text, allow_actions=False)
    assert allowed is False and why


def test_go_only_with_the_explicit_setting():
    assert decide("go 1", allow_actions=True)[0] is True
    assert "ALFRED_WHATSAPP_ALLOW_ACTIONS" in decide("go 1", allow_actions=False)[1]
    assert decide("go all", allow_actions=False)[0] is False


def test_command_case_and_spacing_do_not_bypass_the_list():
    assert decide("  FORGET   yes ", False)[0] is False
    assert decide("Open chrome", False)[0] is False


# ---- the channel --------------------------------------------------------------------------------
def test_message_runs_handler_and_sends_reply():
    ch, proc = channel()
    assert ch.handle_message("review") == "echo:review"
    assert proc.sent == [{"type": "send", "text": "echo:review"}]


def test_refused_command_never_reaches_the_handler():
    seen = []
    ch, proc = channel(handler=lambda t: seen.append(t) or "ran")
    ch.handle_message("forget yes")
    assert seen == [] and "laptop" in proc.sent[0]["text"]


def test_empty_message_and_help_show_help():
    ch, proc = channel()
    ch.handle_message("")
    ch.handle_message("help")
    assert all("#alfred" in m["text"] for m in proc.sent)
    assert "laptop with 'go" in proc.sent[0]["text"]


def test_handler_error_is_not_leaked():
    def boom(text):
        raise RuntimeError("secret path C:\\Users\\x")
    ch, proc = channel(handler=boom)
    ch.handle_message("hello there")
    assert "secret" not in proc.sent[0]["text"] and "went wrong" in proc.sent[0]["text"]


def test_incoming_rate_limit_and_recovery():
    now = {"t": 0.0}
    ch, proc = channel()
    ch.clock = lambda: now["t"]
    for _ in range(wa.MAX_INCOMING_PER_WINDOW):
        ch.handle_message("hi there")
    assert "a lot of messages" in ch.handle_message("hi there")
    now["t"] += wa.WINDOW_SECONDS + 1
    assert ch.handle_message("hi there") == "echo:hi there"


def test_long_replies_are_truncated():
    ch, proc = channel(handler=lambda t: "x" * 10000)
    ch.handle_message("hello there")
    assert len(proc.sent[0]["text"]) == wa.MAX_REPLY_CHARS


def test_events_ready_status_and_message():
    notes = []
    ch, proc = channel(handler=lambda t: "ok")
    ch.notify = notes.append
    ch._on_event({"type": "ready", "me": "911@s.whatsapp.net"})
    assert ch.state == "ready" and "linked as 911@s.whatsapp.net" in ch.status()
    ch._on_event({"type": "message", "id": "1", "text": "hello there"})
    assert proc.sent[-1]["text"] == "ok"
    ch._on_event({"type": "status", "state": "logged_out"})
    assert any("Logged out" in n for n in notes)
    ch._on_event({"type": "message", "text": 5})      # malformed: ignored, no crash
    ch._on_event({"type": "unknown"})


def test_stop_asks_the_bridge_to_quit():
    ch, proc = channel()
    ch.stop()
    assert proc.sent[-1] == {"type": "quit"} and proc.terminated and ch.state == "stopped"


def test_start_reports_missing_bridge_and_missing_node(monkeypatch, tmp_path):
    monkeypatch.setattr(wa, "BRIDGE_DIR", tmp_path)
    ch = WhatsAppChannel(lambda t: "", Settings(), notify=lambda m: None)
    with pytest.raises(AlfredError, match="npm ci"):
        ch.start()
    (tmp_path / "node_modules").mkdir()

    def no_node(argv, env, cwd):
        raise FileNotFoundError()
    ch._spawn = no_node
    with pytest.raises(AlfredError, match="Node.js was not found"):
        ch.start()


def test_real_pipes_with_a_stand_in_bridge(tmp_path, monkeypatch):
    """Runs the genuine subprocess + reader thread against a tiny script that speaks the protocol."""
    bridge = tmp_path / "fake_bridge.py"
    bridge.write_text(textwrap.dedent("""
        import json, sys
        print(json.dumps({"type": "ready", "me": "me@s.whatsapp.net"}), flush=True)
        print(json.dumps({"type": "message", "id": "1", "text": "hello there"}), flush=True)
        for line in sys.stdin:
            cmd = json.loads(line)
            if cmd["type"] == "send":
                open(sys.argv[1], "a").write(cmd["text"] + "\\n")
            if cmd["type"] == "quit":
                break
    """))
    log = tmp_path / "sent.txt"
    (tmp_path / "node_modules").mkdir()
    monkeypatch.setattr(wa, "BRIDGE_DIR", tmp_path)
    ch = WhatsAppChannel(lambda t: f"you said: {t}", Settings(data_dir=tmp_path), notify=lambda m: None,
                         spawn=lambda argv, env, cwd: _Process([sys.executable, str(bridge), str(log)], env, cwd))
    ch.start()
    for _ in range(100):
        if log.exists() and "you said: hello there" in log.read_text():
            break
        time.sleep(0.05)
    ch.stop()
    assert "you said: hello there" in log.read_text()
    assert ch.state == "stopped"
