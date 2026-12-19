import datetime
import os

import pytest

from alfred.assistant.analytics import (
    fmt_duration, sessions, switch_count, time_by_app, time_by_context, total_seconds)
from alfred.assistant.contexts import Context, extract_context
from alfred.assistant.files import FileIndex
from alfred.assistant.periods import parse_period
from alfred.exceptions import AlfredError
from alfred.observer.models import Segment


# ---- contexts -----------------------------------------------------------------
def test_vscode_project_from_title():
    assert extract_context("code", "main.py - alfred - Visual Studio Code") == Context("project", "alfred")
    assert extract_context("code", "\u25cf app.py - my-site - Visual Studio Code") == Context("project", "my-site")
    assert extract_context("code", "alfred - Visual Studio Code") == Context("project", "alfred")
    assert extract_context("code", "Welcome - Visual Studio Code") is None


def test_office_document_from_title():
    assert extract_context("winword", "Q3 Report.docx - Word") == Context("document", "Q3 Report.docx")
    assert extract_context("excel", "Budget.xlsx - Excel") == Context("document", "Budget.xlsx")
    assert extract_context("winword", "Document1 - Word") is None


def test_browser_page_from_title():
    assert extract_context("chrome", "Python docs - Google Chrome") == Context("page", "Python docs")
    assert extract_context("chrome", "Inbox and 3 more pages - Google Chrome") == Context("page", "Inbox")
    assert extract_context("chrome", "New Tab - Google Chrome") is None


def test_unknown_apps_and_empty_titles_give_nothing():
    assert extract_context("spotify", "Song - Artist") is None
    assert extract_context("code", "") is None and extract_context(None, "x") is None


# ---- periods ------------------------------------------------------------------
NOW = datetime.datetime(2026, 12, 18, 15, 0).timestamp()   # a Friday


def day(d, h=0, m=0):
    return datetime.datetime(2026, 12, d, h, m).timestamp()


def test_periods():
    assert parse_period("today", NOW)[:2] == (day(18), NOW)
    assert parse_period("Yesterday", NOW)[:2] == (day(17), day(18))
    assert parse_period("this week", NOW)[:2] == (day(14), NOW)          # Monday the 14th
    assert parse_period("last_week", NOW)[:2] == (day(7), day(14))
    assert parse_period("last 7 days", NOW)[0] == day(12)
    with pytest.raises(AlfredError):
        parse_period("next century", NOW)


# ---- analytics ----------------------------------------------------------------
def seg(start, end, app="code", title=""):
    return Segment(start, end, app, None, title)


SEGS = [
    seg(day(18, 9), day(18, 10), "code", "a.py - alfred - Visual Studio Code"),
    seg(day(18, 10), day(18, 10, 30), "chrome", "Docs - Google Chrome"),
    seg(day(18, 10, 30), day(18, 11), "code", "b.py - alfred - Visual Studio Code"),
    seg(day(18, 14), day(18, 15), "winword", "Plan.docx - Word"),
    seg(day(17, 23, 30), day(18, 0, 30), "code", "x - other - Visual Studio Code"),   # crosses midnight
]


def test_time_by_app_clips_to_the_range():
    t = time_by_app(SEGS, day(18), day(19))
    assert t["code"] == pytest.approx(3600 + 1800 + 1800)   # includes 30 minutes after midnight
    assert t["winword"] == 3600


def test_time_by_context_groups_files_into_projects():
    t = time_by_context(SEGS, day(18), day(19))
    assert t[Context("project", "alfred")] == pytest.approx(5400)
    assert t[Context("document", "Plan.docx")] == 3600


def test_sessions_split_on_long_pauses():
    s = sessions(SEGS, day(18, 8), day(18, 23))
    assert [(x.start, x.end) for x in s] == [(day(18, 9), day(18, 11)), (day(18, 14), day(18, 15))]
    assert s[0].apps == ["code", "chrome"]


def test_switches_and_totals_and_format():
    assert switch_count(SEGS, day(18, 8), day(18, 23)) == 3          # code>chrome>code>winword
    assert total_seconds(SEGS, day(18, 8), day(18, 23)) == 3600 * 3
    assert fmt_duration(30) == "<1m" and fmt_duration(3000) == "50m" and fmt_duration(5400) == "1h30m"


# ---- files --------------------------------------------------------------------
@pytest.fixture
def tree(tmp_path):
    docs = tmp_path / "Documents"
    (docs / "projects" / "alfred").mkdir(parents=True)
    (docs / "Plan.docx").write_text("x")
    (docs / "Budget 2026.xlsx").write_text("x")
    (docs / ".ssh").mkdir()
    (docs / ".ssh" / "id_rsa").write_text("secret")
    (docs / "server.pem").write_text("secret")
    (docs / "node_modules").mkdir()
    (docs / "node_modules" / "plan.js").write_text("x")
    outside = tmp_path / "private"
    outside.mkdir()
    (outside / "plan-secret.txt").write_text("x")
    return tmp_path, docs, outside


def test_find_matches_names_and_skips_secrets(tree):
    _, docs, _ = tree
    idx = FileIndex([str(docs)])
    assert [os.path.basename(h.path) for h in idx.find("plan")] == ["Plan.docx"]
    assert idx.find("budget 2026")[0].kind == "file"
    assert idx.find("id_rsa") == [] and idx.find("server") == []
    assert [h.kind for h in idx.find("alfred")] == ["dir"]
    assert idx.find("alfred", kind="file") == []


def test_paths_outside_the_roots_are_refused(tree):
    _, docs, outside = tree
    idx = FileIndex([str(docs)])
    assert idx.allowed(str(docs / "Plan.docx"))
    assert not idx.allowed(str(outside / "plan-secret.txt"))
    assert not idx.allowed(str(docs / ".." / "private" / "plan-secret.txt"))   # traversal


def test_symlink_cannot_escape_the_root(tree):
    _, docs, outside = tree
    link = docs / "link"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    idx = FileIndex([str(docs)])
    assert not idx.allowed(str(link / "plan-secret.txt"))
    assert all("private" not in h.path for h in idx.find("secret"))


def test_exact_needs_a_unique_match(tree):
    _, docs, _ = tree
    (docs / "projects" / "Plan.docx").write_text("x")
    idx = FileIndex([str(docs)])
    assert idx.exact("Plan.docx") is None                  # two files with that name
    assert idx.exact("Budget 2026.xlsx").endswith("Budget 2026.xlsx")


def test_deny_list_ignores_folders_above_the_chosen_root(tmp_path):
    """A root that happens to live under e.g. AppData or .venv is still the user's choice."""
    from alfred.assistant.files import FileIndex
    root = tmp_path / "AppData" / "Local" / "Docs"
    (root / "node_modules").mkdir(parents=True)
    (root / "Plan.docx").write_text("x")
    (root / "node_modules" / "plan.js").write_text("x")
    (root / "plan.pem").write_text("x")
    idx = FileIndex([str(root)])
    assert [os.path.basename(h.path) for h in idx.find("plan")] == ["Plan.docx"]
    assert idx.allowed(str(root / "Plan.docx"))
    assert not idx.allowed(str(root / "node_modules" / "plan.js"))
    assert not idx.allowed(str(root / "plan.pem"))
