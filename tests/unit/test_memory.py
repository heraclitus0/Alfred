import datetime

import pytest

from alfred.assistant import grounding
from alfred.memory.context_store import ContextStore
from alfred.memory.rag import Retriever, tokens
from alfred.observer.models import Segment
from alfred.observer.store import ActivityStore
from alfred.storage.db import Database

DAY = 86400.0


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def env(tmp_path):
    clock = Clock(datetime.datetime(2026, 12, 19, 15, 0).timestamp())
    db = Database(str(tmp_path / "a.db"))
    db.init()
    return clock, ContextStore(db, retention_days=10, clock=clock), ActivityStore(db)


# ---------- retention: older than 10 days is deleted ----------
def test_items_older_than_retention_are_deleted_and_hidden(env):
    clock, ctx, _ = env
    ctx.add("note", "old note about the lab key", ts=clock.t - 11 * DAY)
    ctx.add("note", "recent note about the demo", ts=clock.t - 9 * DAY)
    assert [i.text for i in ctx.since()] == ["recent note about the demo"]      # hidden even before the purge
    assert ctx.purge() == 1                                                      # and really deleted
    clock.t += 2 * DAY                                                           # time passes: the 9-day-old note expires
    assert ctx.since() == [] and ctx.purge() == 1 and ctx.count() == 0


def test_purge_runs_on_startup(tmp_path):
    db = Database(str(tmp_path / "b.db")); db.init()
    clock = Clock(1_000_000_000.0)
    first = ContextStore(db, 10, clock)
    first.add("note", "ancient", ts=clock.t - 30 * DAY)
    ContextStore(db, 10, clock)
    import sqlite3
    assert sqlite3.connect(str(tmp_path / "b.db")).execute("select count(*) from context_items").fetchone()[0] == 0


def test_store_basics(env):
    clock, ctx, _ = env
    assert ctx.add("note", "  ") is None and ctx.add("note", "x\x00y") is not None
    assert ctx.add("note", "same") and ctx.add("note", "same") is None            # no immediate duplicates
    with pytest.raises(ValueError):
        ctx.add("bogus", "x")
    ctx.add("action", "Opened Netflix")
    assert ctx.forget("netflix") == 1 and ctx.forget("100%") == 0                  # LIKE wildcards are escaped
    assert ctx.clear() == 2


# ---------- retrieval ----------
def test_search_finds_the_right_items_and_prefers_recent(env):
    clock, ctx, _ = env
    ctx.add("note", "the demo is on friday at the lab", ts=clock.t - 8 * DAY)
    ctx.add("note", "the demo moved to monday", ts=clock.t - 1 * DAY)
    ctx.add("note", "buy milk and eggs", ts=clock.t - 1 * DAY)
    hits = Retriever(ctx, None, clock=clock).search("when is the demo?")
    assert [h.text for h in hits][:2] == ["the demo moved to monday", "the demo is on friday at the lab"]
    assert Retriever(ctx, None, clock=clock).search("quantum chromodynamics") == []


def test_assistant_answers_are_never_retrieved(env):
    clock, ctx, _ = env
    ctx.add("assistant", "You watched the doomsday trailer for 30 minutes")
    ctx.add("user", "play the doomsday trailer")
    texts = [h.text for h in Retriever(ctx, None, clock=clock).search("doomsday trailer")]
    assert texts == ["play the doomsday trailer"]


def test_activity_digests_come_from_the_real_log_and_expire_with_it(env):
    clock, ctx, act = env
    today = datetime.datetime(2026, 12, 19, 9, 0).timestamp()
    act.add(Segment(today, today + 3900, "code", "c:\\code.exe", "Alfred - main.py"))
    old = today - 12 * DAY
    act.add(Segment(old, old + 3600, "excel", "c:\\excel.exe", "old.xlsx"))
    r = Retriever(ctx, act, clock=clock)
    digest = r.recall("today")
    assert "code 1h05m" in digest and "excel" not in digest
    assert "excel" not in " ".join(h.text for h in r.corpus())                      # older than 10 days: not remembered
    assert "nothing recorded for yesterday" in r.recall("yesterday")


def test_records_block_has_today_actions_notes_and_matches(env):
    clock, ctx, act = env
    t = datetime.datetime(2026, 12, 19, 9, 0).timestamp()
    act.add(Segment(t, t + 1800, "chrome", "c:\\chrome.exe", "Docs"))
    ctx.add("action", "Opened the Netflix app.")
    ctx.add("note", "my locker code is in the blue notebook", ts=clock.t - 3 * DAY)
    block = Retriever(ctx, act, clock=clock).records("where is my locker code")
    assert "chrome 30m" in block and "Netflix" in block and "blue notebook" in block
    assert len(Retriever(ctx, act, clock=clock).records("x", max_chars=60)) <= 60


def test_tokens_drop_noise_and_simple_endings():
    assert tokens("What did I do with the Reports?") == ["report"]


# ---------- grounding: the hallucination guard ----------
RECORDS = "Activity today (Sat 19 Dec): code 1h05m, chrome 45m. Projects: report.docx (document) 20m"


def test_invented_durations_and_titles_are_caught():
    answer = ("You spent 30 minutes on a project called 'Personal Finance', 15 minutes on 'Budget Review', "
              "and 10 minutes on a page called Investment Research.")
    bad = grounding.unsupported(answer, RECORDS)
    assert "30 minutes" in bad and "'Personal Finance'" in bad and "'Budget Review'" in bad
    assert any("Investment Research" in b for b in bad)


def test_real_facts_and_honest_rounding_pass():
    assert grounding.unsupported("Mostly code, about 1 hour 5 minutes, then chrome for 45 minutes.", RECORDS) == []
    assert grounding.unsupported("You worked on 'report.docx' for 20m.", RECORDS) == []
    assert grounding.unsupported("I don't know that. Contractions like don't and it's are fine.", RECORDS) == []
    assert grounding.unsupported("You told me you spent 2 hours on it.", "You said: I spent 2 hours on it") == []


def test_durations_parse():
    assert grounding.durations("1h05m, 30 minutes, 2.5 hours, 45m, 3 mins") == [65.0, 30.0, 150.0, 45.0, 3.0]
