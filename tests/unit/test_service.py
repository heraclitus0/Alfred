import os
import threading

import pytest

from alfred import service
from alfred.exceptions import AlfredError
from alfred.notifications.toast import send_toast


def test_toast_windows_passes_text_as_environment_not_code():
    calls = []
    ok = send_toast("Alfred", "it's \"quoted\"; rm -rf", platform="win32",
                    runner=lambda cmd, env=None: calls.append((cmd, env)) or True)
    cmd, env = calls[0]
    assert ok and cmd[0] == "powershell"
    assert "rm -rf" not in " ".join(cmd) and "rm -rf" in env["ALFRED_TOAST_BODY"]


def test_toast_other_platforms_and_failure_fallback():
    calls = []
    send_toast("T", "B", platform="linux", runner=lambda cmd, env=None: calls.append(cmd) or False)
    assert calls[0][:2] == ["notify-send", "--"]
    assert send_toast("T", "B", platform="darwin", runner=lambda cmd, env=None: False) is False


def test_toast_truncates_long_text():
    seen = {}
    send_toast("x" * 500, "y" * 900, platform="win32", runner=lambda c, env=None: seen.update(env) or True)
    assert len(seen["ALFRED_TOAST_TITLE"]) == 100 and len(seen["ALFRED_TOAST_BODY"]) == 300


def test_autostart_install_and_uninstall(tmp_path):
    path = service.install("C:/Py/python.exe", tmp_path, target=tmp_path / "Startup")
    text = path.read_text()
    assert "alfred.service run" in text and "C:/Py/python.exe" in text
    assert service.uninstall(tmp_path / "Startup") is True
    assert service.uninstall(tmp_path / "Startup") is False


def test_autostart_needs_windows(monkeypatch):
    monkeypatch.delenv("APPDATA", raising=False)
    with pytest.raises(AlfredError):
        service.startup_dir()


def test_service_run_starts_and_stops_cleanly(settings, capsys):
    from alfred.app import build_runtime
    stop = threading.Event()
    stop.set()                                   # return immediately after start
    service.run(build=lambda: build_runtime(settings), stop_event=stop, toast=lambda t, b: True)
    assert "running in the background" in capsys.readouterr().out


def test_notifications_use_toast_when_service_registered(runtime, capsys):
    shown = []
    runtime.registry.register("toast", lambda title, msg: shown.append(msg) or True)
    runtime.registry.get("proactive").notify("hello there")
    assert shown == ["hello there"] and "[ALFRED]" not in capsys.readouterr().out


def test_lock_blocks_a_second_instance_and_replaces_stale_ones(tmp_path):
    lock = tmp_path / "alfred.lock"
    service.acquire_lock(lock)
    lock.write_text(str(os.getppid()))        # our parent process is alive on every OS
    with pytest.raises(AlfredError, match="already running"):
        service.acquire_lock(lock)
    lock.write_text("999999999")              # no such process: stale
    service.acquire_lock(lock)
    service.release_lock(lock)
    assert not lock.exists()
