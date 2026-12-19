import time

from alfred.assistant.files import FileIndex
from alfred.cli.commands import handle_command
from alfred.observer.models import Segment


def test_assistant_commands_end_to_end(runtime, tmp_path):
    now = time.time()
    runtime.registry.get("activity_store").add(
        Segment(now - 7200, now - 3600, "code", "/bin/code", "a.py - demo - Visual Studio Code"))
    (tmp_path / "demo").mkdir()
    runtime.registry.register("files", FileIndex([str(tmp_path)]))
    runtime.registry.get("toolbox").files = runtime.registry.get("files")

    assert "Review for today" in handle_command(runtime, "review")
    assert "Review for" in handle_command(runtime, "review week")
    assert "Good day" in handle_command(runtime, "brief")
    assert "No actions" in handle_command(runtime, "actions")
    assert "Give the action number" in handle_command(runtime, "go x")
    assert "No waiting action" in handle_command(runtime, "go 9")
    assert "Ask something" in handle_command(runtime, "ask")

    out = handle_command(runtime, "resume")          # queues the project; opens nothing
    assert "[1] project demo" in out and "Nothing is open yet" in out
    assert "open" in handle_command(runtime, "actions")
    assert "Skipped" in handle_command(runtime, "skip all")
    assert "No actions are waiting" in handle_command(runtime, "skip all")


def test_ask_with_stub_backend_returns_text(runtime):
    assert handle_command(runtime, "ask how long was I in code today?")


def test_score_command_with_no_history(runtime):
    assert "Not enough history" in handle_command(runtime, "score")
