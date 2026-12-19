"""Runs the real Win32 calls on Windows (CI uses real Windows runners); skipped elsewhere."""
import sys

import pytest

from alfred.observer.probes import default_probe, WindowsProbe

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Win32 only")


def test_default_probe_is_the_windows_probe():
    assert isinstance(default_probe(), WindowsProbe)


def test_idle_power_and_ssid_calls_work():
    probe = WindowsProbe()
    idle = probe._idle_seconds()
    assert isinstance(idle, float) and 0.0 <= idle < 10 * 365 * 86400
    assert probe._on_ac() in (True, False, None)
    assert probe._current_ssid() is None or isinstance(probe._current_ssid(), str)


def test_snapshot_never_raises_and_has_sane_fields():
    snap = WindowsProbe().snapshot()          # None is fine: a CI runner may have no foreground window
    if snap is not None:
        assert snap.app is None or (snap.app == snap.app.lower() and not snap.app.endswith(".exe"))
        assert isinstance(snap.title, str) and snap.idle_seconds >= 0


def test_exe_lookup_of_a_real_window_does_not_crash():
    probe = WindowsProbe()
    hwnd = probe._user32.GetDesktopWindow()
    exe = probe._exe_of(hwnd)
    assert exe is None or exe.lower().endswith(".exe")
