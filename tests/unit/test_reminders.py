import datetime as dt

import pytest

from alfred.assistant.reminders import Reminders, is_reminder_request, parse_reminder, when_text
from alfred.cli.commands import handle_command
from alfred.exceptions import AlfredError

NOW = dt.datetime(2026, 12, 19, 18, 0, 0).timestamp()


@pytest.mark.parametrize("said,seconds,what", [
    ("remind me in 10 minutes to stretch", 600, "stretch"),
    ("Remind me to call mom in 2 hours", 7200, "call mom"),
    ("remind me in an hour", 3600, "Time is up"),
    ("set a timer for 5 minutes", 300, "Your 5 minutes timer is up"),
    ("timer for half an hour for tea", 1800, "tea"),
    ("remind me in 30 seconds to check the oven", 30, "check the oven")])
def test_relative_reminders_and_timers(said, seconds, what):
    due, text = parse_reminder(said, NOW)
    assert due - NOW == seconds and text == what


def test_clock_time_reminders_roll_to_tomorrow_when_the_time_has_passed():
    due, text = parse_reminder("remind me at 6:30pm to call mom", NOW)
    assert dt.datetime.fromtimestamp(due) == dt.datetime(2026, 12, 19, 18, 30) and text == "call mom"
    due, _ = parse_reminder("remind me at 5pm to leave", NOW)               # 5 pm already passed at 6 pm
    assert dt.datetime.fromtimestamp(due) == dt.datetime(2026, 12, 20, 17, 0)
    due, _ = parse_reminder("remind me at 7 to eat", NOW)
    assert dt.datetime.fromtimestamp(due).hour == 7
    with pytest.raises(AlfredError):
        parse_reminder("remind me at 25:00 to x", NOW)


def test_absurd_durations_are_refused_and_other_sentences_are_not_reminders():
    with pytest.raises(AlfredError):
        parse_reminder("remind me in 9999 hours to x", NOW)
    assert parse_reminder("open youtube", NOW) is None
    assert not is_reminder_request("I will remind you later") and is_reminder_request("what reminders do i have")


def test_reminders_survive_a_restart_fire_once_and_say_when_late(tmp_path):
    clock = [NOW]
    store = Reminders(tmp_path / "r.json", clock=lambda: clock[0])
    said = []
    store.announce = said.append
    store.add(NOW + 60, "stretch")
    store.add(NOW + 600, "call mom")
    again = Reminders(tmp_path / "r.json", clock=lambda: clock[0])             # a new run of Alfred reads the same file
    assert [d["text"] for d in again.upcoming()] == ["stretch", "call mom"]
    again.announce = said.append
    clock[0] = NOW + 61
    assert again.tick() == ["stretch"] and again.tick() == []                    # only once
    clock[0] = NOW + 600 + 300                                                   # Alfred was off when it came due
    again.tick()
    assert said[0] == "Reminder: stretch" and "this was due 5 minutes ago" in said[1]


def test_the_list_is_capped_and_can_be_cleared(tmp_path):
    store = Reminders(tmp_path / "r.json", clock=lambda: NOW)
    for i in range(50):
        store.add(NOW + 100 + i, f"x{i}")
    with pytest.raises(AlfredError, match="clear reminders"):
        store.add(NOW + 999, "one too many")
    assert store.clear() == 50 and store.upcoming() == []


def test_when_text_is_human():
    assert when_text(NOW + 600, NOW) == "in 10 minutes"
    assert when_text(NOW + 8 * 3600, NOW).startswith("at ")


def test_commands_set_list_and_clear_reminders(runtime):
    assert "I will remind you in 10 minutes: stretch" in handle_command(runtime, "remind me in 10 minutes to stretch")
    assert "in 5 minutes" in handle_command(runtime, "set a timer for 5 minutes")
    listing = handle_command(runtime, "what reminders do i have")
    assert "stretch" in listing and "timer is up" in listing
    assert "Cleared 2" in handle_command(runtime, "clear reminders")
    assert handle_command(runtime, "my reminders") == "You have no reminders set."
