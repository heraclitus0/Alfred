import pytest

from alfred.app import build_runtime
from alfred.observer.models import Snapshot
from alfred.observer.privacy import Privacy
from alfred.observer.probes import NullProbe, app_name_from_exe, parse_ssid
from alfred.observer.sampler import ActivitySampler
from alfred.observer.store import ActivityStore
from alfred.storage.db import Database


class FakeProbe:
    def __init__(self):
        self.next = None

    def snapshot(self):
        return self.next


def snap(app="chrome", title="Inbox", idle=0.0, ssid="home-wifi", exe=r"C:\x\chrome.exe"):
    return Snapshot(ts=0, app=app, exe=exe, title=title, idle_seconds=idle, ssid=ssid, on_ac=True)


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def parts(tmp_path):
    db = Database(str(tmp_path / "a.db"))
    db.init()
    store = ActivityStore(db)
    probe, clock = FakeProbe(), Clock()
    sampler = ActivitySampler(probe, Privacy("full", (r"\b\d{6,}\b",), ("keepass",)), store,
                              idle_threshold=300, max_gap=60, clock=clock)
    return sampler, probe, clock, store


def step(parts, seconds, snapshot):
    sampler, probe, clock, _ = parts
    clock.t += seconds
    probe.next = snapshot
    sampler.poll()


def test_same_app_extends_one_segment(parts):
    for _ in range(4):
        step(parts, 5, snap())
    segs = parts[3].since(0)
    assert len(segs) == 1 and segs[0].app == "chrome"
    assert segs[0].duration == pytest.approx(15)


def test_app_switch_starts_new_segment(parts):
    step(parts, 5, snap("chrome"))
    step(parts, 5, snap("code", title="main.py"))
    assert [s.app for s in parts[3].since(0)] == ["chrome", "code"]


def test_idle_closes_segment_at_last_input_time(parts):
    step(parts, 5, snap())
    step(parts, 5, snap())
    step(parts, 600, snap(idle=500))      # user left 500s ago
    seg = parts[3].since(0)[0]
    assert seg.end == pytest.approx(1000 + 10 + 100)   # now(1610) - idle(500)
    assert parts[0].current is None


def test_long_silence_does_not_stretch_segment(parts):
    step(parts, 5, snap())
    step(parts, 3600, snap())             # laptop slept for an hour
    segs = parts[3].since(0)
    assert len(segs) == 2
    assert segs[0].duration < 10


def test_blocked_app_and_pause_record_nothing(parts):
    step(parts, 5, snap("keepass"))
    parts[0].privacy.paused = True
    step(parts, 5, snap("chrome"))
    assert parts[3].count() == 0


def test_titles_are_redacted_and_app_only_mode_drops_them():
    p = Privacy("full", (r"\b\d{6,}\b", r"[\w.+-]+@[\w-]+\.\w+"), ())
    out = p.apply(snap(title="Invoice 12345678 for bob@corp.com"))
    assert "12345678" not in out.title and "bob@corp.com" not in out.title
    assert Privacy("app_only").apply(snap(title="secret")).title == ""
    with pytest.raises(ValueError):
        Privacy("everything")


def test_known_exes_keeps_latest_path(parts):
    step(parts, 5, snap("chrome", exe=r"C:\old\chrome.exe"))
    step(parts, 5, snap("code", exe=r"C:\v\code.exe"))
    step(parts, 5, snap("chrome", exe=r"C:\new\chrome.exe"))
    assert parts[3].known_exes()["chrome"] == r"C:\new\chrome.exe"


def test_delete_all_and_purge(parts):
    step(parts, 5, snap())
    parts[0].close()
    assert parts[3].purge_before(10**9) == 1
    step(parts, 5, snap())
    assert parts[3].delete_all() == 1


def test_parse_ssid_ignores_bssid():
    out = "    Name : Wi-Fi\n    SSID                   : Home Net\n    BSSID                  : aa:bb:cc\n"
    assert parse_ssid(out) == "Home Net"
    assert parse_ssid("") is None


def test_app_name_from_exe():
    assert app_name_from_exe(r"C:\Program Files\Google\Chrome\Chrome.EXE") == "chrome"
    assert app_name_from_exe(None) is None


def test_null_probe_reports_nothing():
    assert NullProbe().snapshot() is None


def test_runtime_commands_observe_today_forget(settings):
    from alfred.cli.commands import handle_command
    probe = FakeProbe()
    rt = build_runtime(settings, probe=probe)
    rt.boot()
    probe.next = snap()
    rt.registry.get("sampler").poll()
    assert "1 focus segments" in handle_command(rt, "observe")
    assert "paused" in handle_command(rt, "observe pause").lower()
    assert "PAUSED" in handle_command(rt, "observe")
    assert "confirm" in handle_command(rt, "forget")
    assert "Deleted 1" in handle_command(rt, "forget yes")
