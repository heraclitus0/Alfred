import threading
import time
from types import SimpleNamespace

import pytest

from alfred.companion import Companion, SharedCamera, choose_interface, is_goodbye, is_shutdown, run_companion, wake_remainder
from alfred.companion.session import _wrap
from alfred.exceptions import AlfredError
from alfred.presence.owner import NO_FACE, OWNER, STRANGER, Verdict


@pytest.mark.parametrize("said,rest", [
    ("hi alfred", ""), ("Hey Alford, open youtube", "open youtube"), ("alfred play lofi", "play lofi"),
    ("good morning Alfred", ""), ("Hello Alfrid what is entropy?", "what is entropy"), ("ok hi alfred open netflix", "open netflix"),
    ("hey al fred open netflix", "open netflix"), ("hi offered", ""), ("Hi Alford.", "")])
def test_wake_phrases_are_found_even_when_the_name_is_misheard(said, rest):
    assert wake_remainder(said) == rest


@pytest.mark.parametrize("said", ["hello there", "make alfredo sauce tonight", "open youtube", "this is a manifred", "hi", "I will fred"])
def test_other_speech_is_not_for_alfred(said):
    assert wake_remainder(said) is None


def test_goodbye_and_shutdown_phrases():
    assert is_goodbye("bye alfred") and is_goodbye("ok that's all") and is_goodbye("thanks, goodbye")
    assert not is_goodbye("play bye bye bye") and not is_goodbye("open youtube")
    assert is_shutdown("close camera") and is_shutdown("please shut down alfred") and not is_shutdown("close youtube")


class FakeOwner:
    def __init__(self, state=OWNER, enabled=True):
        self.state, self.enabled, self.verifies, self.camera = state, enabled, [], None

    def verify(self, fresh=False):
        self.verifies.append(fresh)
        return Verdict(self.state)

    def permits(self, verdict):
        return verdict.state == OWNER

    def refusal(self, verdict):
        return "I only take orders from my owner."


def world(owner=None):
    parts = {"owner": owner} if owner else {}
    runtime = SimpleNamespace(registry=SimpleNamespace(has=lambda n: n in parts, get=lambda n: parts[n]))
    calls, now = [], [0.0]

    def handle(rt, text):
        calls.append(text)
        return f"did: {text}"

    return Companion(runtime, handle=handle, clock=lambda: now[0], awake_s=30), calls, now


def test_it_ignores_speech_not_addressed_to_it_and_answers_when_woken():
    c, calls, now = world()
    assert c.hear("what a lovely day").say == [] and calls == []
    assert c.hear("hi alfred").say == ["Hi, I am listening. What can I do?"]
    r = c.hear("open youtube and play lofi")                    # no need to repeat the name while it is awake
    assert calls == ["open youtube and play lofi"] and r.say == ["did: open youtube and play lofi"]
    now[0] = 100.0                                              # it fell asleep again
    assert c.hear("open netflix").say == [] and len(calls) == 1
    assert c.hear("alfred open netflix").say == ["did: open netflix"]


def test_goodbye_sleeps_and_shutdown_closes():
    c, calls, now = world()
    c.hear("alfred hello")
    assert "Goodbye" in c.hear("bye alfred").say[0] and not c.awake
    assert c.hear("play something").say == []
    r = c.hear("alfred close camera")
    assert r.quit and calls == ["hello"]


def test_dangerous_commands_are_not_taken_by_voice():
    c, calls, _ = world()
    r = c.hear("alfred memory clear")
    assert "typed" in r.say[0] and calls == []


def test_with_the_face_check_on_only_the_owner_is_answered_and_each_wake_looks_again():
    owner = FakeOwner(OWNER)
    c, calls, _ = world(owner)
    assert c.hear("hi alfred").say == ["Hi, I can see you. What can I do?"]
    c.hear("play lofi")
    assert owner.verifies == [True, False]                       # a fresh look on wake, the recent look afterwards
    for state in (STRANGER, NO_FACE):
        stranger = FakeOwner(state)
        c2, calls2, _ = world(stranger)
        assert c2.hear("alfred open netflix").say == ["I only take orders from my owner."]
        assert calls2 == [] and not c2.awake


def test_with_the_face_check_off_it_still_works():
    c, calls, _ = world(FakeOwner(enabled=False))
    assert c.hear("alfred open netflix").say == ["did: open netflix"]


def test_errors_and_exit_commands_are_spoken_not_raised():
    runtime = SimpleNamespace(registry=SimpleNamespace(has=lambda n: False, get=None))

    def boom(rt, text):
        raise AlfredError("no")

    assert "could not do that: no" in Companion(runtime, handle=boom).hear("alfred open x").say[0]

    def leave(rt, text):
        raise SystemExit

    assert Companion(runtime, handle=leave).hear("alfred status").quit


def test_the_owner_check_uses_the_sessions_own_frames():
    cam = SharedCamera(size=4)
    with pytest.raises(AlfredError):
        cam.frames()
    for i in range(6):
        cam.push(i)
    assert cam.frames(3)[0] == 5 and len(cam.frames(3)) == 3


def test_choice_of_interface(tmp_path):
    assert choose_interface(["--text"], tmp_path, missing=[]) == ("text", "")
    assert choose_interface([], tmp_path, missing=[]) == ("companion", "")
    mode, why = choose_interface([], tmp_path, missing=["sounddevice"])
    assert mode == "text" and "pip install sounddevice" in why
    (tmp_path / "interface.txt").write_text("text")
    assert choose_interface([], tmp_path, missing=[]) == ("text", "")
    assert choose_interface(["--companion"], tmp_path, missing=[]) == ("companion", "")


def test_status_lines_are_wrapped_and_ascii_only():
    lines = _wrap("Alfred: " + "word " * 40 + "caf\u00e9 \u2014 done", width=30, lines=2)
    assert len(lines) == 2 and all(len(x) <= 30 for x in lines) and all(x.isascii() for x in lines)


class FakeScreen:
    def __init__(self, voice):
        self.voice, self.shown, self.opened, self.closed = voice, [], False, False

    def open(self):
        self.opened = True

    def read(self):
        return object()

    def show(self, frame, lines):
        self.shown.append(list(lines))
        time.sleep(0.005)
        return not (self.voice.said or self.voice.problem) or len(self.shown) < 3

    def close(self):
        self.closed = True


class FakeVoice:
    def __init__(self, script, problem=None):
        self.script, self.said, self.problem, self.speaking, self.stopped = list(script), [], problem, False, False
        self.speaker = SimpleNamespace(wait=lambda t: None)
        self.listening_while_speaking = False

    def listen(self, seconds):
        if self.problem:
            raise AlfredError(self.problem)
        time.sleep(0.01)
        return self.script.pop(0) if self.script else ""

    def say(self, text):
        assert self.speaking
        self.said.append(text)

    def stop(self):
        self.stopped = True


def test_a_whole_session_with_a_fake_camera_and_microphone():
    owner = FakeOwner(OWNER)
    owner.camera = "real camera"
    voice = FakeVoice(["people chatting nearby", "hi alfred open youtube"])
    c, calls, _ = world(owner)
    screen = FakeScreen(voice)
    shared = SharedCamera()
    out = run_companion(c.runtime, screen=screen, voice=voice, shared=shared, companion=c, max_frames=2000, greet=False)
    assert out == "Camera closed." and screen.opened and screen.closed and voice.stopped
    assert voice.said == ["did: open youtube"] and calls == ["open youtube"]       # the chatter was never answered
    assert owner.camera == "real camera" and voice.speaking is False                  # everything put back
    assert any("hi alfred" in " ".join(x).lower() for x in screen.shown) or any("Alfred:" in " ".join(x) for x in screen.shown)
    assert shared.frames(1)


def test_a_missing_microphone_ends_the_session_with_the_reason():
    voice = FakeVoice([], problem="I could not use the microphone (X).")
    c, _, _ = world()
    with pytest.raises(AlfredError, match="microphone"):
        run_companion(c.runtime, screen=FakeScreen(voice), voice=voice, companion=c, max_frames=2000, greet=False)


def test_threads_do_not_outlive_the_session():
    before = threading.active_count()
    voice = FakeVoice(["alfred hi"])
    c, _, _ = world()
    run_companion(c.runtime, screen=FakeScreen(voice), voice=voice, companion=c, max_frames=2000, greet=False)
    time.sleep(0.2)
    assert threading.active_count() <= before


def test_it_greets_at_start_and_speaks_reminders_through_the_same_muted_path():
    voice = FakeVoice([])
    reminders = SimpleNamespace(announce=lambda text: None)
    original = reminders.announce
    parts = {"reminders": reminders}
    runtime = SimpleNamespace(registry=SimpleNamespace(has=lambda n: n in parts, get=lambda n: parts[n]))
    companion = Companion(runtime, handle=lambda rt, t: "x")

    class Screen(FakeScreen):
        def show(self, frame, lines):
            self.shown.append(list(lines))
            time.sleep(0.005)
            if len(self.shown) == 40:
                reminders.announce("Reminder: stretch")          # as the reminder thread would, mid-session
            return len(self.shown) < 150 or not len(voice.said) >= 2

    out = run_companion(runtime, screen=Screen(voice), voice=voice, companion=companion, max_frames=400)
    assert out == "Camera closed."
    assert voice.said[0] == "Ready. Say hi Alfred." and "Reminder: stretch" in voice.said
    assert reminders.announce is original                       # put back afterwards
