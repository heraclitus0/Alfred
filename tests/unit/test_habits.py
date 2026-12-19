import datetime

import pytest

from alfred.learning.context import place_of, time_bucket
from alfred.learning.habits import (
    HabitModel, build_routines, detect_arrivals, learn_home_ssid, top_apps, transitions,
)
from alfred.observer.models import Segment
from alfred.settings import Settings

NOW = datetime.datetime(2026, 12, 18, 23, 0).timestamp()


def at(days_ago, hour, minute=0):
    d = datetime.datetime(2026, 12, 18) - datetime.timedelta(days=days_ago)
    return d.replace(hour=hour, minute=minute).timestamp()


def evening(days_ago, apps, ssid="home-wifi", hour=18, spend=120):
    """One evening arrival: the given apps opened one after another."""
    start, segs = at(days_ago, hour, 30), []
    for app in apps:
        segs.append(Segment(start, start + spend, app, f"C:\\{app}.exe", ssid=ssid))
        start += spend + 2
    return segs


def workday(days_ago):
    return [Segment(at(days_ago, 10), at(days_ago, 17), "excel", "C:\\excel.exe", ssid="office-wifi")]


class MemStore:
    def __init__(self, segs):
        self.segs = segs

    def since(self, ts):
        return [s for s in self.segs if s.end >= ts]


def settings(**kw):
    return Settings(**kw)


def model(segs, **kw):
    m = HabitModel(MemStore(segs), settings(**kw), clock=lambda: NOW)
    m.refresh()
    return m


ROUTINE = ["chrome", "code", "spotify"]


def ten_evenings():
    segs = []
    for d in range(1, 11):
        segs += workday(d) + evening(d, ROUTINE)
    return segs


def test_buckets_and_place():
    assert time_bucket(at(1, 8)) == "morning" and time_bucket(at(1, 18)) == "evening"
    assert time_bucket(at(1, 23)) == "night" and time_bucket(at(1, 13)) == "afternoon"
    assert place_of("home", "home") == "home"
    assert place_of("cafe", "home") == "elsewhere" and place_of(None, "home") == "unknown"
    assert place_of("cafe", None) == "unknown"          # home not learned yet


def test_arrival_needs_a_gap_and_ignores_flicker():
    segs = evening(1, ["chrome", "code"]) + [Segment(at(1, 18, 30) + 1, at(1, 18, 30) + 2, "calc")]
    arrivals = detect_arrivals(segs, gap=1800, window=600)
    assert len(arrivals) == 1
    assert arrivals[0].apps == ["chrome", "code"]          # the 1-second 'calc' flicker is ignored


def test_window_limits_which_apps_count():
    segs = evening(1, ["a", "b", "c", "d", "e", "f"], spend=200)   # a new app every 202s: d starts at 606s
    assert detect_arrivals(segs, 1800, 600)[0].apps == ["a", "b", "c"]   # d starts after the 600s window


def test_home_network_is_learned_from_evenings():
    m = model(ten_evenings())
    assert m.home_ssid == "home-wifi"
    assert model(ten_evenings(), home_ssid="override").home_ssid == "override"


def test_learn_home_needs_evenings_on_several_days():
    assert learn_home_ssid(evening(1, ["chrome"], spend=60)) is None
    two_days = evening(1, ["chrome"]) + evening(2, ["chrome"])
    assert learn_home_ssid(two_days) is None
    assert learn_home_ssid(two_days + evening(3, ["chrome"])) == "home-wifi"


def test_routine_learned_in_order():
    m = model(ten_evenings())
    routine = m.routine_for("home-wifi", at(0, 18, 40))
    assert routine.apps == ROUTINE and routine.support >= 10
    assert all(c > 0.7 for c in routine.app_confidence.values())


def test_rare_apps_do_not_join_the_routine():
    segs = []
    for d in range(1, 11):
        apps = ROUTINE + (["steam"] if d == 3 else [])
        segs += workday(d) + evening(d, apps)
    assert "steam" not in model(segs).routine_for("home-wifi", at(0, 18)).apps


def test_not_enough_arrivals_means_no_routine():
    segs = workday(1) + evening(1, ROUTINE) + workday(2) + evening(2, ROUTINE)
    assert model(segs).routines == []
    assert "No routines yet" in model(segs).describe()


def test_recent_behaviour_outweighs_old():
    old = [s for d in range(40, 52) for s in evening(d, ["chrome", "word"])]
    new = [s for d in range(1, 9) for s in evening(d, ["code", "spotify"])]
    routine = model(old + new, min_support=3).routine_for("home-wifi", at(0, 18))
    assert routine.apps[:2] == ["code", "spotify"] and "word" not in routine.apps


def test_suggestions_skip_apps_already_open_and_explain_themselves():
    m = model(ten_evenings())
    arrival = detect_arrivals(evening(0, ["chrome"]), 1800, 600)[0]
    suggestions = m.suggestions_for(arrival)
    assert [s.app for s in suggestions] == ["code", "spotify"]
    assert "arrivals" in suggestions[0].reason and suggestions[0].trust_key == "home:evening:code"


def test_latest_arrival_only_when_fresh():
    segs = ten_evenings()
    m = model(segs)
    assert m.latest_arrival() is None                         # NOW is 23:00, arrival was 18:30
    fresh = HabitModel(MemStore(segs + evening(0, ["chrome"], hour=22)), settings(), clock=lambda: at(0, 22, 40))
    fresh.refresh()
    assert fresh.latest_arrival().apps == ["chrome"]


def test_top_apps_and_transitions():
    segs = ten_evenings()
    ranked = top_apps(segs, "home", "evening", "home-wifi", NOW)
    assert {a for a, _ in ranked} == set(ROUTINE) and sum(s for _, s in ranked) == pytest.approx(1.0, abs=0.01)
    assert transitions(segs)["chrome"]["code"] == 10
    m = model(segs)
    assert m.next_after("chrome")[0] == ("code", 1.0)


def test_build_routines_with_no_arrivals():
    assert build_routines([], "x", NOW) == []


def test_cli_habits_and_suggest(settings):
    from alfred.app import build_runtime
    from alfred.cli.commands import handle_command
    rt = build_runtime(settings)
    rt.boot()
    assert "No routines yet" in handle_command(rt, "habits")
    assert "Not enough history" in handle_command(rt, "suggest")
