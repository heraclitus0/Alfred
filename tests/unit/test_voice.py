import pytest

from alfred.cli.commands import handle_command
from alfred.voice.voice import SilenceDetector, Voice, _speakable, voice_allowed


def run(detector, pattern, dt=0.1):
    """pattern: list of loudness values; returns the state the detector ended on and the step it did so."""
    for i, level in enumerate(pattern):
        state = detector.feed(level, dt)
        if state != "continue":
            return state, i
    return "continue", len(pattern)


def test_stops_after_the_speaker_pauses():
    state, step = run(SilenceDetector(silence_s=1.0), [0.0] * 5 + [0.2] * 10 + [0.0] * 30)
    assert state == "stop" and step == 5 + 10 + 9        # 1.0 s of quiet after speech


def test_gives_up_if_nobody_speaks_and_never_records_forever():
    assert run(SilenceDetector(wait_s=2.0), [0.0] * 100)[0] == "nospeech"
    assert run(SilenceDetector(max_s=3.0), [0.5] * 100)[0] == "stop"          # a long monologue is cut at the limit


def test_a_short_pause_inside_a_sentence_does_not_stop_it():
    state, _ = run(SilenceDetector(silence_s=1.2), [0.3] * 5 + [0.0] * 6 + [0.3] * 5)
    assert state == "continue"


class FakeSpeaker:
    def __init__(self):
        self.said, self.stopped = [], 0

    def __call__(self, text):
        self.said.append(text)

    def stop(self):
        self.stopped += 1


def make(audio=b"x", words="open github"):
    return Voice(recorder=lambda seconds: audio, transcriber=lambda a: f"  {words} ", speaker=FakeSpeaker())


def test_listen_returns_words_and_nothing_else():
    assert make().listen() == "open github"
    assert make(audio=None).listen() == ""
    assert make(audio=[]).listen() == ""


def test_replies_are_spoken_only_when_voice_is_on_and_stay_short():
    v = make()
    v.say("hello")
    assert v.speaker.said == []
    v.speaking = True
    v.say("line one\n- line two\n[1] line three\nline four\nline five\n")
    assert len(v.speaker.said) == 1 and v.speaker.said[0].startswith("line one line two")
    assert "line five" not in v.speaker.said[0] and len(_speakable("x" * 5000)) <= 600


@pytest.mark.parametrize("phrase,ok", [
    ("open netflix", True), ("play lofi beats", True), ("what did I do today", True), ("how are you", True),
    ("status", True), ("go 1", True), ("memory", True), ("memory search demo", True), ("stop", True),
    ("memory clear", False), ("memory forget demo", False), ("mode auto", False), ("auto", False),
    ("remember mycourse as https://example.com/x", False), ("remove shortcut mycourse", False),
    ("browser on", False), ("browser login netflix", False), ("improve", False), ("revoke code", False), ("forget", False),
])
def test_what_may_be_run_by_voice(phrase, ok):
    assert voice_allowed(phrase) is ok


def test_listen_command_shows_what_it_heard_and_runs_it(runtime):
    runtime.registry.get("web")._open = lambda url: True
    runtime.registry.get("voice").recorder = lambda s: b"audio"
    runtime.registry.get("voice").transcriber = lambda a: "open github"
    out = handle_command(runtime, "listen")
    assert out.startswith('Heard: "open github"') and "Opened github" in out


def test_listen_refuses_dangerous_commands_and_handles_silence(runtime):
    voice = runtime.registry.get("voice")
    voice.recorder, voice.transcriber = (lambda s: b"a"), (lambda a: "memory clear")
    assert "only take that kind of command typed" in handle_command(runtime, "listen")
    voice.recorder = lambda s: None
    assert "did not hear" in handle_command(runtime, "listen")


def test_voice_command_toggles_and_reports(runtime):
    voice = runtime.registry.get("voice")
    voice.speaker = FakeSpeaker()
    assert "on" in handle_command(runtime, "voice on").lower() and voice.speaking
    assert "off" in handle_command(runtime, "voice off").lower() and not voice.speaking and voice.speaker.stopped == 1
    assert "push-to-talk" in handle_command(runtime, "voice")
