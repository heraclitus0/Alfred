import pytest

from alfred.autonomy.ladder import TrustLadder
from alfred.learning.habits import Suggestion
from alfred.proactive.gate import ReplayCache, SuggestionGate, required_confidence
from alfred.settings import Settings
from alfred.storage.db import Database


@pytest.fixture
def ladder(tmp_path):
    d = Database(str(tmp_path / "g.db"))
    d.init()
    return TrustLadder(d, auto_after=3)


def sug(app="code", conf=0.9):
    return Suggestion(app, conf, "because", "home:evening")


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def test_bar_rises_with_dismissals_and_falls_with_accepts():
    assert required_confidence(0, 0, 0) == 0.6
    assert required_confidence(2, 0, 0) == 0.8
    assert required_confidence(9, 0, 0) == 0.9            # capped
    assert required_confidence(0, 10, 5) == 0.5           # floor
    assert required_confidence(1, 3, 0) == 0.6            # three accepts forgive a dismissal


def test_low_confidence_held_and_explained(ladder):
    gate = SuggestionGate(ladder, Settings())
    ok, reason = gate.check(sug(conf=0.55))
    assert not ok and "below the 60%" in reason
    assert "code" in gate.describe_held()


def test_dismissals_make_it_quieter(ladder):
    gate = SuggestionGate(ladder, Settings())
    assert gate.check(sug(conf=0.7))[0]
    ladder.record_dismiss("home:evening:code")
    ladder.record_dismiss("home:evening:code")
    assert not gate.check(sug(conf=0.7))[0]                # bar is now 80%
    assert gate.check(sug(conf=0.85))[0]


def test_replay_veto_and_unknown_history(ladder):
    gate = SuggestionGate(ladder, Settings(), replay_precision=lambda k: 0.2)
    ok, reason = gate.check(sug())
    assert not ok and "20%" in reason
    assert SuggestionGate(ladder, Settings(), replay_precision=lambda k: None).check(sug())[0]
    assert SuggestionGate(ladder, Settings(), replay_precision=lambda k: 0.9).check(sug())[0]


def test_hourly_cap_and_window_slides(ladder):
    clock = Clock()
    gate = SuggestionGate(ladder, Settings(max_suggestions_per_hour=2), clock=clock)
    assert gate.check(sug("a"))[0] and gate.check(sug("b"))[0]
    ok, reason = gate.check(sug("c"))
    assert not ok and "2 suggestions this hour" in reason
    clock.t += 3601
    assert gate.check(sug("c"))[0]


def test_gate_never_grants_automatic_opening(ladder):
    gate = SuggestionGate(ladder, Settings())
    for _ in range(20):
        gate.check(sug())
    assert ladder.level("home:evening:code") == "suggest"


def test_replay_cache_computes_once_per_ttl():
    calls = []

    class Store:
        def since(self, t):
            calls.append(t)
            return []

    clock = Clock()
    cache = ReplayCache(Store(), Settings(), clock=clock, ttl=100)
    assert cache.precision("x") is None and cache.precision("x") is None
    assert len(calls) == 1
    clock.t += 101
    cache.precision("x")
    assert len(calls) == 2
