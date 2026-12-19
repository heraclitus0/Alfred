import datetime

import pytest

from alfred.autonomy.ladder import AUTO, SUGGEST, TrustLadder
from alfred.actions.apps.launcher import AppLauncher
from alfred.exceptions import ActionBlocked, AlfredError, ApprovalRequired, LLMError
from alfred.learning.habits import HabitModel
from alfred.learning.reflection import Reflector
from alfred.observer.models import Segment
from alfred.proactive.engine import ProactiveEngine
from alfred.safety.guard import ActionGuard
from alfred.settings import Settings
from alfred.storage.db import Database
from alfred.types import Mode

ROUTINE = ["chrome", "code", "spotify"]
EXES = {a: f"C:\\{a}.exe" for a in ROUTINE}


def seg(start, app, spend=120, ssid="home-wifi"):
    return Segment(start, start + spend, app, EXES.get(app, f"C:\\{app}.exe"), ssid=ssid)


def evening(day, apps, hour=18, minute=30):
    base = datetime.datetime(2026, 12, day, hour, minute).timestamp()
    return [seg(base + i * 122, app) for i, app in enumerate(apps)]


class Switch:
    engaged = False


class MemStore:
    def __init__(self, segs):
        self.segs = segs

    def since(self, ts):
        return [s for s in self.segs if s.end >= ts]

    def known_exes(self):
        return dict((s.app, s.exe) for s in sorted(self.segs, key=lambda s: s.start) if s.exe)


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path / "t.db"))
    d.init()
    return d


# ---- trust ladder -----------------------------------------------------------

def test_ladder_requires_streak_and_explicit_grant(db):
    ladder = TrustLadder(db, auto_after=3)
    key = "home:evening:code"
    assert ladder.level(key) == SUGGEST
    for _ in range(2):
        ladder.record_accept(key)
    with pytest.raises(AlfredError, match="Not yet"):
        ladder.grant_auto(key)
    ladder.record_accept(key)
    assert ladder.eligible_for_auto(key) and ladder.level(key) == SUGGEST   # eligible is not granted
    ladder.grant_auto(key)
    assert ladder.level(key) == AUTO


def test_dismissal_demotes_and_resets_streak(db):
    ladder = TrustLadder(db, auto_after=1)
    ladder.record_accept("k")
    ladder.grant_auto("k")
    ladder.record_dismiss("k")
    assert ladder.level("k") == SUGGEST and ladder.state("k").streak == 0
    assert ladder.totals() == (1, 1)


def test_global_cap_blocks_auto(db):
    ladder = TrustLadder(db, auto_after=1, max_autonomy="suggest")
    ladder.record_accept("k")
    with pytest.raises(AlfredError, match="disabled"):
        ladder.grant_auto("k")
    assert ladder.level("k") == SUGGEST


def test_revoke(db):
    ladder = TrustLadder(db, auto_after=1)
    ladder.record_accept("k")
    ladder.grant_auto("k")
    ladder.revoke("k")
    assert ladder.level("k") == SUGGEST


# ---- launcher ----------------------------------------------------------------

def make_launcher(segs, opened, exists=lambda p: True, switch=None):
    return AppLauncher(MemStore(segs), ActionGuard(switch or Switch()), opener=opened.append, exists=exists)


def test_launcher_opens_only_known_apps_by_known_path():
    opened = []
    launcher = make_launcher(evening(10, ROUTINE), opened)
    assert launcher.launch("CODE", "user") == "C:\\code.exe" and opened == ["C:\\code.exe"]
    with pytest.raises(ActionBlocked, match="never seen"):
        launcher.launch("powershell", "user")
    assert opened == ["C:\\code.exe"]


def test_launcher_refuses_missing_file_and_halted_state():
    with pytest.raises(ActionBlocked, match="no longer exists"):
        make_launcher(evening(10, ROUTINE), [], exists=lambda p: False).launch("code", "user")
    switch = Switch()
    switch.engaged = True
    opened = []
    with pytest.raises(ActionBlocked, match="halted"):
        make_launcher(evening(10, ROUTINE), opened, switch=switch).launch("code", "user")
    assert opened == []


# ---- proactive engine --------------------------------------------------------

class World:
    """Ten learned evenings plus a fresh arrival tonight where only chrome is open so far."""

    def __init__(self, db, mode, auto_after=2, opened=None, hour=18):
        history = [s for d in range(1, 11) for s in evening(d, ROUTINE)]
        today = evening(11, ["chrome"], hour=hour, minute=30)
        self.segs = history + today
        self.now = datetime.datetime(2026, 12, 11, hour, 40).timestamp()
        self.settings = Settings(auto_after_accepts=auto_after)
        habits = HabitModel(MemStore(self.segs), self.settings, clock=lambda: self.now)
        habits.refresh()
        self.opened = [] if opened is None else opened
        self.ladder = TrustLadder(db, auto_after)
        launcher = make_launcher(self.segs, self.opened)
        self.messages = []
        self.mode = mode
        self.engine = ProactiveEngine(habits, self.ladder, launcher, self.messages.append, self.settings,
                                      mode_getter=lambda: self.mode, clock=lambda: self.now)


def test_passive_mode_stays_silent_then_acts_when_mode_changes(db):
    w = World(db, Mode.PASSIVE)
    w.engine.tick()
    assert w.messages == [] and w.opened == []
    w.mode = Mode.MONITORING                      # arrival was not consumed while silent
    w.engine.tick()
    assert [p.suggestion.app for p in w.engine.pending.values()] == ["code", "spotify"]
    assert w.opened == []                         # suggestions never open anything


def test_one_arrival_is_handled_once(db):
    w = World(db, Mode.MONITORING)
    w.engine.tick()
    n = len(w.messages)
    w.engine.tick()
    assert len(w.messages) == n


def test_accept_opens_app_and_offers_auto_after_streak(db):
    w = World(db, Mode.MONITORING, auto_after=1)
    w.engine.tick()
    sid = next(iter(w.engine.pending))
    msg = w.engine.accept(sid)
    assert w.opened == ["C:\\code.exe"] and "auto" in msg
    assert w.ladder.level("home:evening:code") == SUGGEST        # offered, not granted
    assert "automatically" in w.engine.grant(sid)
    assert w.ladder.level("home:evening:code") == AUTO


def test_dismiss_does_not_open_and_unknown_id_is_an_error(db):
    w = World(db, Mode.MONITORING)
    w.engine.tick()
    sid = next(iter(w.engine.pending))
    w.engine.dismiss(sid)
    assert w.opened == [] and w.ladder.state("home:evening:code").dismissals == 1
    with pytest.raises(AlfredError):
        w.engine.accept(999)


def test_auto_opens_only_in_active_mode_with_grant(db):
    w = World(db, Mode.ACTIVE, auto_after=1)
    w.ladder.record_accept("home:evening:code")
    w.ladder.grant_auto("home:evening:code")
    w.engine.tick()
    assert w.opened == ["C:\\code.exe"]                           # granted app opened by itself
    assert [p.suggestion.app for p in w.engine.pending.values()] == ["spotify"]   # the rest still ask


def test_granted_app_is_only_suggested_in_monitoring_mode(db):
    w = World(db, Mode.MONITORING, auto_after=1)
    w.ladder.record_accept("home:evening:code")
    w.ladder.grant_auto("home:evening:code")
    w.engine.tick()
    assert w.opened == []


def test_quiet_hours_block_auto_open(db):
    w = World(db, Mode.ACTIVE, auto_after=1, hour=23)
    w.ladder.record_accept("home:evening:code")
    w.ladder.grant_auto("home:evening:code")
    assert w.engine._quiet()


def test_stale_suggestions_expire(db):
    w = World(db, Mode.MONITORING)
    w.engine.tick()
    w.now += 3 * 3600
    w.engine.tick()
    assert w.engine.pending == {}


# ---- reflection --------------------------------------------------------------

class FakeLLM:
    def __init__(self, answer="Open your editor earlier; it is part of 90% of evenings."):
        self.answer, self.prompts = answer, []

    def ask(self, prompt, thread_id=None, consultation_type=None):
        self.prompts.append(prompt)
        return self.answer


class Memory:
    def __init__(self):
        self.saved = []

    def put(self, store, key, value):
        self.saved.append((store, key))


def reflector(db, settings, llm, segs=None):
    segs = segs or [s for d in range(1, 11) for s in evening(d, ROUTINE)]
    habits = HabitModel(MemStore(segs), settings, clock=lambda: datetime.datetime(2026, 12, 11, 20).timestamp())
    habits.refresh()
    mem = Memory()
    return Reflector(habits, llm, mem, settings, ActionGuard(Switch()), TrustLadder(db)), mem


def test_reflection_sends_no_titles_or_network_names(db):
    llm = FakeLLM()
    segs = [Segment(s.start, s.end, s.app, s.exe, title="Salary review - bob@corp.com", ssid="MyHomeNet")
            for d in range(1, 11) for s in evening(d, ROUTINE)]
    r, mem = reflector(db, Settings(backend="ollama"), llm, segs)
    assert r.reflect() and mem.saved == [("reflections", "latest")]
    prompt = llm.prompts[0]
    assert "Salary" not in prompt and "MyHomeNet" not in prompt and "corp.com" not in prompt
    assert "chrome" in prompt and "home" in prompt


def test_reflection_needs_opt_in_for_cloud_backends(db):
    r, _ = reflector(db, Settings(backend="openai"), FakeLLM())
    with pytest.raises(ApprovalRequired, match="cloud"):
        r.reflect()
    r, _ = reflector(db, Settings(backend="openai", allow_cloud_reflection=True), FakeLLM())
    assert r.reflect()


def test_reflection_rejects_unusable_answer_and_empty_history(db):
    r, mem = reflector(db, Settings(backend="ollama"), FakeLLM("ok"))
    with pytest.raises(LLMError):
        r.reflect()
    assert mem.saved == []
    r, _ = reflector(db, Settings(backend="ollama"), FakeLLM(), segs=evening(1, ROUTINE))
    with pytest.raises(AlfredError, match="No routines"):
        r.reflect()


# ---- self-improvement uses the real signal -----------------------------------

def test_diagnostics_report_dismissed_suggestions(db):
    from alfred.self_improvement.diagnostics import DiagnosticsEngine
    ladder = TrustLadder(db)
    ladder.record_accept("a")
    ladder.record_dismiss("b")
    ladder.record_dismiss("c")
    evidence = DiagnosticsEngine(Memory_with_recent(), ladder).inspect_target("recommendation_logic")
    assert evidence["suggestion_stats"] == {"accepted": 1, "dismissed": 2}
    assert "dismissed" in evidence["symptoms"][0]


class Memory_with_recent:
    def list_recent(self, store, limit=5):
        return []


# ---- end to end through the shell ------------------------------------------------

def test_cli_flow_with_a_fake_laptop(settings, monkeypatch):
    from alfred.app import build_runtime
    from alfred.cli.commands import handle_command
    rt = build_runtime(settings)
    rt.boot()
    assert "never seen" in handle_command(rt, "open code")
    assert "Apps Alfred can open: none" in handle_command(rt, "open")
    assert "No open suggestions" in handle_command(rt, "pending")
    assert "No feedback yet" in handle_command(rt, "trust")
    assert "Give the suggestion number" in handle_command(rt, "accept abc")
    assert "Cannot do that" in handle_command(rt, "accept 7")
    assert "SUGGEST" in handle_command(rt, "777")
    assert "Cannot do that" in handle_command(rt, "reflect")        # no routines yet
    handle_command(rt, "666")
    assert "halted" in handle_command(rt, "open code").lower()


def test_engine_holds_back_suggestions_the_gate_rejects(db):
    from alfred.proactive.gate import SuggestionGate
    segs = []
    for d in range(1, 8):
        segs += evening(d, ROUTINE)
    segs += evening(8, ["chrome"], hour=18)
    now = datetime.datetime(2026, 12, 8, 18, 33).timestamp()
    store = MemStore(segs)
    st = Settings()
    habits = HabitModel(store, st, clock=lambda: now)
    habits.refresh()
    ladder = TrustLadder(db, auto_after=3)
    shown = []
    gate = SuggestionGate(ladder, st, replay_precision=lambda key: 0.1)     # history says: always wrong
    engine = ProactiveEngine(habits, ladder, AppLauncher(store, ActionGuard(Switch())), shown.append, st,
                             mode_getter=lambda: Mode.MONITORING, clock=lambda: now, gate=gate)
    engine.tick()
    assert shown == [] and len(gate.held) >= 1
