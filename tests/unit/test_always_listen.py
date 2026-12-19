from types import SimpleNamespace

import pytest

from alfred.companion import Companion, is_noise, is_text_switch, looks_like_request, run_companion
from alfred.exceptions import AlfredError
from alfred.presence.owner import OWNER, STRANGER, Verdict
from tests.unit.test_companion import FakeScreen, FakeVoice


@pytest.mark.parametrize("said", ["Thank you.", "you", "um", "Okay.", "hello", "I", "mm-hmm"])
def test_silence_hallucinations_and_lone_words_are_noise(said):
    assert is_noise(said)


@pytest.mark.parametrize("said", ["open netflix", "status", "what is entropy", "stop"])
def test_real_requests_are_not_noise(said):
    assert not is_noise(said)


@pytest.mark.parametrize("said", [
    "what time is it", "play lofi on spotify", "can you see me", "remind me in ten minutes to stretch", "open collab and github",
    "how was my week", "I want to watch something", "tell me a joke"])
def test_requests_are_told_from_chat_with_other_people(said):
    assert looks_like_request(said)


@pytest.mark.parametrize("said", ["yeah I was talking to my friend yesterday", "that movie was so long", "we should go for lunch",
                                  "my brother is coming over later"])
def test_talk_with_someone_else_is_not_taken_as_a_request(said):
    assert not looks_like_request(said)


def test_text_switch_phrases():
    assert is_text_switch("switch to text mode") and is_text_switch("let me type") and is_text_switch("go to the text prompt")
    assert not is_text_switch("open notepad")


class Owner:
    def __init__(self, state=OWNER, enabled=True, enrolled=True):
        self.state, self.enabled, self.camera, self._enrolled, self.quick = state, enabled, None, enrolled, []

    def verify(self, fresh=False):
        return Verdict(self.state)

    def permits(self, verdict):
        return verdict.state == OWNER

    def refusal(self, verdict):
        return "I only take orders from my owner."

    def enrolled(self):
        return self._enrolled

    def quickstart(self, pause=1.0):
        self.quick.append(pause)
        return "Face recognition is set up and ON."


def make(tmp_path, owner, mode=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    if mode:
        (tmp_path / "listen.txt").write_text(mode)
    parts = {"owner": owner, "settings": SimpleNamespace(data_dir=tmp_path)}
    runtime = SimpleNamespace(registry=SimpleNamespace(has=lambda n: n in parts, get=lambda n: parts[n]))
    calls = []
    now = [0.0]
    return Companion(runtime, handle=lambda rt, t: calls.append(t) or f"did: {t}", clock=lambda: now[0]), calls, now


def test_with_the_face_check_on_it_answers_requests_without_hi_alfred(tmp_path):
    c, calls, now = make(tmp_path, Owner())
    assert c.hear("what is entropy").say == ["did: what is entropy"]
    assert c.hear("I will be there in five minutes").say == ["did: I will be there in five minutes"]      # a conversation is going
    now[0] = 100.0
    assert c.hear("I will be there in five minutes").say == [] and c.hear("Thank you.").say == []          # asleep again: chat ignored
    assert c.hear("open netflix").say == ["did: open netflix"]


def test_noise_is_not_answered_even_in_the_middle_of_a_conversation(tmp_path):
    c, calls, _ = make(tmp_path, Owner())
    c.hear("what is entropy")
    assert c.hear("Thank you.").say == [] and calls == ["what is entropy"]


def test_someone_else_talking_near_the_laptop_gets_silence_but_the_name_gets_a_refusal(tmp_path):
    c, calls, _ = make(tmp_path, Owner(STRANGER))
    assert c.hear("open netflix").say == [] and calls == []
    assert c.hear("hi alfred open netflix").say == ["I only take orders from my owner."] and calls == []


def test_modes(tmp_path):
    c, _, _ = make(tmp_path / "auto", Owner(enabled=False))                       # auto + no face check = the name is needed
    assert c.hear("open netflix").say == [] and c.hear("alfred open netflix").say == ["did: open netflix"]
    c2, _, _ = make(tmp_path / "wake", Owner(), mode="wake")                       # wake: the name is needed even with the face check
    assert c2.hear("open netflix").say == [] and c2.always_on() is False
    c3, _, _ = make(tmp_path / "always", Owner(enabled=False), mode="always")      # always: no name, even without the face check
    assert c3.hear("open netflix").say == ["did: open netflix"] and "Just talk" in c3.greeting()
    assert "Say hi Alfred" in c.greeting()


def test_greeting_points_to_face_setup_until_it_is_done(tmp_path):
    c, _, _ = make(tmp_path / "a", Owner(enabled=False, enrolled=False))
    assert "Press E" in c.greeting()
    c2, _, _ = make(tmp_path / "b", Owner(enabled=True))
    assert c2.greeting() == "Ready. Just talk to me."


def test_saying_text_mode_ends_the_session_for_the_prompt(tmp_path):
    c, calls, _ = make(tmp_path, Owner())
    r = c.hear("switch to text mode")
    assert r.quit and r.to_text and c.to_text and calls == []


class KeyScreen(FakeScreen):
    def __init__(self, voice, key, after=5):
        super().__init__(voice)
        self.key, self.after, self.last_key = key, after, 0

    def show(self, frame, lines):
        self.shown.append(list(lines))
        self.last_key = self.key if len(self.shown) >= self.after else 0
        import time
        time.sleep(0.005)
        return len(self.shown) < 400


def test_pressing_t_switches_to_the_text_prompt(tmp_path):
    owner = Owner()
    c, _, _ = make(tmp_path, owner)
    voice = FakeVoice([])
    out = run_companion(c.runtime, screen=KeyScreen(voice, ord("t")), voice=voice, companion=c, greet=False)
    assert out == "Switched to the text prompt." and c.to_text


def test_pressing_e_sets_up_the_face_from_the_live_window_and_tells_you(tmp_path):
    owner = Owner(enabled=False, enrolled=False)
    c, _, _ = make(tmp_path, owner)
    voice = FakeVoice([])

    class Screen(KeyScreen):
        def show(self, frame, lines):
            ok = super().show(frame, lines)
            return ok and "Face recognition is set up and ON." not in voice.said

    run_companion(c.runtime, screen=Screen(voice, ord("e")), voice=voice, companion=c, greet=False)
    assert owner.quick == [1.0]                                                # asked once, with a pause between samples
    assert voice.said[0].startswith("Setting up face recognition") and "set up and ON" in voice.said[-1]
    assert isinstance(owner.camera, type(None))                                # camera hook restored afterwards


def test_a_failed_setup_is_spoken_not_raised(tmp_path):
    owner = Owner(enabled=False, enrolled=False)

    def fail(pause=1.0):
        raise AlfredError("I need to see exactly one face.")
    owner.quickstart = fail
    c, _, _ = make(tmp_path, owner)
    voice = FakeVoice([])

    class Screen(KeyScreen):
        def show(self, frame, lines):
            return super().show(frame, lines) and not any("could not set it up" in s for s in voice.said)

    run_companion(c.runtime, screen=Screen(voice, ord("E")), voice=voice, companion=c, greet=False)
    assert any("I could not set it up: I need to see exactly one face." in s for s in voice.said)
