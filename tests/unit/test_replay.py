import datetime
import random

from alfred.learning.replay import ReplayReport, replay
from alfred.observer.models import Segment
from alfred.settings import Settings


def day_start(days_ago, hour=18, minute=30):
    d = datetime.datetime(2026, 12, 18) - datetime.timedelta(days=days_ago)
    return d.replace(hour=hour, minute=minute).timestamp()


def arrival(days_ago, apps, ssid="home", spend=120):
    t, out = day_start(days_ago), []
    for app in apps:
        out.append(Segment(t, t + spend, app, f"C:\\{app}.exe", ssid=ssid))
        t += spend + 2
    return out


def evenings(n):   # also gives learn_home_ssid enough evening days
    return list(range(n, 0, -1))


def test_regular_routine_scores_high_and_calibrates():
    segs = []
    for d in evenings(14):
        segs += arrival(d, ["chrome", "code", "spotify"])
    rep = replay(segs, Settings())
    assert rep.arrivals_scored >= 8
    assert rep.overall.precision == 1.0
    assert rep.habit_precision("home:evening:code") == 1.0
    assert rep.coverage == 1.0


def test_random_behaviour_scores_low():
    rng = random.Random(7)
    pool = ["chrome", "code", "spotify", "word", "excel", "slack"]
    segs = []
    for d in evenings(30):
        segs += arrival(d, ["chrome"] + rng.sample(pool[1:], 2))
    rep = replay(segs, Settings())
    assert rep.overall.made > 0
    assert rep.overall.precision < 0.7        # no real pattern: it must not look good


def test_no_peeking_at_the_future():
    """A habit that only appears in the final arrival must not be 'predicted' by it."""
    segs = []
    for d in evenings(10):
        segs += arrival(d, ["chrome", "code"])
    segs += arrival(0, ["chrome", "photoshop"])         # surprise on the last day
    rep = replay(segs, Settings())
    assert "home:evening:photoshop" not in rep.by_habit
    assert rep.missed == 1                              # the surprise counts as a miss


def test_changed_habit_is_penalised():
    segs = []
    for d in range(14, 7, -1):
        segs += arrival(d, ["chrome", "code"])
    for d in range(7, 0, -1):
        segs += arrival(d, ["chrome", "spotify"])       # life changed
    rep = replay(segs, Settings())
    assert 0.0 < rep.overall.precision < 1.0


def test_too_little_history_says_so():
    rep = replay(arrival(1, ["chrome", "code"]), Settings())
    assert rep.arrivals_scored == 0 and "Not enough history" in rep.describe()
    assert ReplayReport().habit_precision("x") is None


def test_describe_lists_calibration_and_habits():
    segs = []
    for d in evenings(14):
        segs += arrival(d, ["chrome", "code"])
    text = replay(segs, Settings()).describe()
    assert "calibration" in text and "home:evening:code" in text and "100%" in text
