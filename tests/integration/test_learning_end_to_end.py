"""Drives the real sampler -> SQLite -> habit model -> proactive engine chain with a fake laptop."""
import datetime

from alfred.app import build_runtime
from alfred.cli.commands import handle_command
from alfred.observer.models import Snapshot


class Laptop:
    def __init__(self):
        self.app, self.idle, self.t = "chrome", 0.0, 0.0

    def snapshot(self):
        return Snapshot(self.t, self.app, f"C:\\apps\\{self.app}.exe", "title", self.idle, "home-wifi", True)


def test_alfred_learns_an_evening_routine_and_suggests_it(settings, capsys):
    laptop = Laptop()
    rt = build_runtime(settings, probe=laptop)
    rt.boot()
    sampler, habits = rt.registry.get("sampler"), rt.registry.get("habits")
    clock = {"t": 0.0}
    sampler.clock = habits.clock = rt.registry.get("proactive").clock = lambda: clock["t"]

    def evening(day, apps):
        start = datetime.datetime(2026, 12, day, 18, 30).timestamp()
        for i, app in enumerate(apps):
            laptop.app = app
            for second in range(0, 120, 5):               # two minutes per app, polled every 5s
                clock["t"] = start + i * 120 + second
                sampler.poll()
        return clock["t"]

    for day in range(1, 9):                                # eight evenings: chrome -> code -> spotify
        evening(day, ["chrome", "code", "spotify"])
    sampler.close()
    habits.refresh()
    assert "chrome" in habits.describe() and "home-wifi" in habits.describe()

    evening(9, ["chrome"])                                 # tonight only chrome is open so far
    handle_command(rt, "777")
    clock["t"] += 10
    rt.registry.get("proactive").tick()
    pending = rt.registry.get("proactive").pending
    assert [p.suggestion.app for p in pending.values()] == ["code", "spotify"]
    assert "arrivals" in capsys.readouterr().out           # the reason was shown to the user
    assert "code" in handle_command(rt, "pending")

    # apps are learned from what was observed, so Alfred can open code but not an unseen app
    opened = []
    rt.registry.get("launcher")._open = opened.append
    rt.registry.get("launcher")._exists = lambda p: True
    assert "Opened code" in handle_command(rt, "accept 1")
    assert opened == ["C:\\apps\\code.exe"]
    assert "could not find 'firefox'" in handle_command(rt, "open firefox")
