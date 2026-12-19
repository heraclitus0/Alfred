import datetime

import pytest

from alfred.assistant.intents import parse_intent, parse_intents
from alfred.cli.commands import handle_command
from alfred.mood.reader import CRISIS_MESSAGE, behaviour_notes, is_crisis, is_feeling_statement, read
from alfred.observer.models import Segment


@pytest.mark.parametrize("text,label", [
    ("i feel so stressed about the deadline", "stressed"), ("i am very tired", "tired"), ("im so happy today", "happy"),
    ("i'm really anxious and worried", "anxious"), ("i'm annoyed and frustrated", "angry"), ("i feel lonely", "sad"),
])
def test_moods_from_words(text, label):
    assert read(text).label == label


@pytest.mark.parametrize("text", ["i'm not sad at all", "i don't feel stressed", "what is a deadline project", "scroll down please",
                                  "this is killing me", "hello"])
def test_no_mood_when_negated_or_not_about_feelings(text):
    assert read(text) is None or read(text).confidence < 0.7


def test_confidence_grows_with_evidence():
    weak, strong = read("i'm tired"), read("i'm so tired and exhausted and drained")
    assert strong.confidence > weak.confidence >= 0.55 and strong.confidence <= 0.95


def test_feeling_statements_are_statements_not_commands_or_questions():
    assert is_feeling_statement("i feel sad") and is_feeling_statement("so tired")
    assert is_feeling_statement("i feel sad, play some music") is None           # that is a request, handled elsewhere
    assert is_feeling_statement("why am i so tired?") is None and is_feeling_statement("what is stressed") is None


@pytest.mark.parametrize("text", ["i want to die", "sometimes i think i should kill myself", "i might hurt myself", "i feel suicidal",
                                  "everyone would be better off without me"])
def test_distress_always_gets_the_careful_fixed_reply(text):
    assert is_crisis(text) and parse_intent(text).kind == "crisis" and parse_intents(text)[0].kind == "crisis"


@pytest.mark.parametrize("text", ["how do i kill a process", "this deadline is killing me", "i will die laughing", "end the task",
                                  "the battery is dead"])
def test_everyday_phrases_are_not_mistaken_for_crisis(text):
    assert not is_crisis(text)


def test_crisis_message_is_human_points_to_real_help_and_does_not_lecture():
    assert "14416" in CRISIS_MESSAGE and "112" in CRISIS_MESSAGE and "friend or family" in CRISIS_MESSAGE
    assert "you must" not in CRISIS_MESSAGE.lower() and len(CRISIS_MESSAGE) < 700


class Scripted:
    def __init__(self, *r):
        self.r, self.prompts = list(r), []

    def ask(self, prompt, thread_id=None, consultation_type=None):
        self.prompts.append(prompt)
        return self.r.pop(0)


def test_crisis_in_the_cli_never_reaches_the_model_and_is_never_stored(runtime):
    llm = Scripted()
    runtime.registry.get("assistant").llm = llm
    out = handle_command(runtime, "i don't want to be here anymore")
    assert "14416" in out and llm.prompts == []
    assert runtime.registry.get("context").count() == 0 and runtime.registry.get("followups").last is None


def test_feeling_then_yes_plays_the_offered_mood_and_no_does_nothing(runtime):
    opened = []
    runtime.registry.get("web")._open = lambda url: opened.append(url) or True
    runtime.registry.get("web")._fetch = lambda url: '"videoId":"abcdefghijk"'
    llm = Scripted('{"answer": "Entropy is disorder."}', '{"answer": "ok"}')
    runtime.registry.get("assistant").llm = llm
    out = handle_command(runtime, "i feel so stressed about the deadline")
    assert "calm music" in out and "(yes / no)" in out and opened == []             # it only OFFERS
    assert "calm mood" in handle_command(runtime, "yes") and len(opened) == 1 and llm.prompts == []
    handle_command(runtime, "im so tired")
    assert "here if you want to talk" in handle_command(runtime, "no") and len(opened) == 1
    handle_command(runtime, "i'm bored")
    assert handle_command(runtime, "what is entropy") == "Entropy is disorder."      # an unrelated reply drops the offer...
    handle_command(runtime, "yes")                                                    # ...so a later 'yes' plays nothing
    assert len(opened) == 1 and len(llm.prompts) == 2


def test_nothing_about_feelings_is_remembered(runtime):
    handle_command(runtime, "i feel so stressed about the deadline")
    assert runtime.registry.get("context").count() == 0


def test_the_model_gets_a_gentle_hint_only_for_confident_readings(runtime):
    llm = Scripted('{"answer": "ok"}', '{"answer": "ok"}')
    runtime.registry.get("assistant").llm = llm
    handle_command(runtime, "my laptop is so slow and i'm really exhausted and drained, any tips for the battery?")
    handle_command(runtime, "what is a deadline in python futures")
    assert "may feel tired" in llm.prompts[0] and "Hint:" not in llm.prompts[1]


def test_checkin_reports_real_patterns_and_admits_what_it_cannot_see(runtime):
    midnight = datetime.datetime.combine(datetime.date.today(), datetime.time.min).timestamp()
    store = runtime.registry.get("activity_store")
    store.add(Segment(midnight + 3600 * 1.5, midnight + 3600 * 3.5, "code", "c:\\code.exe", "x"))     # 2h between 1 and 5am
    out = handle_command(runtime, "how am i doing")
    assert "between 1am and 5am" in out and "not how you feel" in out
    assert "nothing to repeat" in handle_command(runtime, "again").lower()           # a check-in is not repeatable


def test_behaviour_notes_unit():
    day = datetime.datetime.combine(datetime.date(2026, 12, 19), datetime.time.min).timestamp()
    now = day + 15 * 3600
    marathon = [Segment(day + 6 * 3600 + i * 600, day + 6 * 3600 + i * 600 + 600, "code", None, "x") for i in range(24)]     # 4h straight
    notes = behaviour_notes(marathon, now)
    assert any("without a real break" in n and "4h00m" in n for n in notes)
    assert behaviour_notes([Segment(now - 600, now - 300, "code", None, "x")], now) == []
