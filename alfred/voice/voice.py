"""Talk to Alfred. Push-to-talk: the microphone is only on while you run `listen`, it stops by itself when
you stop speaking, the audio is never saved (only the text is kept, like anything you type), and the
recognition runs on this laptop (faster-whisper). Replies can be read aloud with the voice Windows already has.

Install the optional parts once:   pip install sounddevice faster-whisper numpy
"""
from __future__ import annotations

import os
import time
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

from alfred.exceptions import AlfredError

SAMPLE_RATE = 16000


class SilenceDetector:
    """Decides when to stop recording. Pure logic so it is easy to test: feed it the loudness of each block."""

    def __init__(self, threshold: float = 0.015, silence_s: float = 0.8, max_s: float = 10.0, wait_s: float = 4.0) -> None:
        self.threshold, self.silence_s, self.max_s, self.wait_s = threshold, silence_s, max_s, wait_s
        self.elapsed = self.quiet = 0.0
        self.heard = False

    def feed(self, loudness: float, seconds: float) -> str:
        self.elapsed += seconds
        if loudness >= self.threshold:
            self.heard, self.quiet = True, 0.0
        else:
            self.quiet += seconds
        eps = 1e-9                                  # 0.1 added ten times is not exactly 1.0
        if self.elapsed >= self.max_s - eps:
            return "stop"
        if self.heard and self.quiet >= self.silence_s - eps:
            return "stop"
        if not self.heard and self.elapsed >= self.wait_s - eps:
            return "nospeech"
        return "continue"


def record_until_silence(max_seconds: float = 10.0):
    """Record from the default microphone until you stop talking. Returns float32 samples, or None if no speech."""
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError:
        raise AlfredError("Voice needs two packages. In Command Prompt run:  pip install sounddevice faster-whisper numpy") from None
    block = int(SAMPLE_RATE * 0.1)
    detector, chunks = SilenceDetector(max_s=max_seconds), []
    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=block) as stream:
            while True:
                data, _ = stream.read(block)
                chunks.append(data[:, 0].copy())
                state = detector.feed(float(np.sqrt(np.mean(np.square(data)))), 0.1)
                if state == "nospeech":
                    return None
                if state == "stop":
                    break
    except Exception as exc:
        raise AlfredError(f"I could not use the microphone ({type(exc).__name__}). Check Windows privacy settings: "
                          "Settings > Privacy > Microphone.") from None
    return np.concatenate(chunks)


HINT_PROMPT = "Hi Alfred. Hey Alfred, open Netflix. Alfred, play music on Spotify. Alfred, can you see me?"   # teaches it the name


class WhisperTranscriber:
    def __init__(self, model: str | None = None, language: str | None = None) -> None:
        self.model_name = model or os.environ.get("ALFRED_VOICE_MODEL", "tiny.en")
        self.language = language or os.environ.get("ALFRED_VOICE_LANGUAGE", "en")
        self._model = None

    def preload(self) -> None:
        """Load (and, the first time, download) the model now, so the first 'hi Alfred' is not the slow one."""
        if self._model is None:
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                raise AlfredError("Voice needs:  pip install sounddevice faster-whisper numpy") from None
            self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8", cpu_threads=max(2, (os.cpu_count() or 4) - 1))

    def __call__(self, audio) -> str:
        if self._model is None:
            self.preload()
        segments, _ = self._model.transcribe(audio, language=self.language, vad_filter=True, beam_size=1,
                                             initial_prompt=HINT_PROMPT)
        return " ".join(s.text.strip() for s in segments).strip()


class WindowsSpeaker:
    """Reads text aloud with the voice built into Windows. The text goes in through an environment variable,
    never into the command line, so nothing you or a web page said can become a command."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None

    def __call__(self, text: str) -> None:
        self.stop()
        if sys.platform != "win32":
            return
        env = dict(os.environ, ALFRED_SAY=text[:700])
        self._proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
             "$s.Speak($env:ALFRED_SAY)"],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait(self, timeout: float = 60.0) -> None:
        """Block until the sentence has been spoken (so the microphone is not listening to Alfred's own voice)."""
        proc = self._proc
        if proc is not None:
            try:
                proc.wait(timeout=timeout)
            except Exception:
                pass

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        self._proc = None


@dataclass
class Voice:
    recorder: Callable = record_until_silence
    transcriber: Callable = None            # type: ignore[assignment]
    speaker: Callable = None                # type: ignore[assignment]
    speaking: bool = False
    last_transcribe_s: float = 0.0

    def __post_init__(self) -> None:
        self.transcriber = self.transcriber or WhisperTranscriber()
        self.speaker = self.speaker or WindowsSpeaker()

    def listen(self, max_seconds: float = 10.0) -> str:
        audio = self.recorder(max_seconds)
        if audio is None or len(audio) == 0:
            return ""
        t0 = time.monotonic()
        try:
            return self.transcriber(audio).strip()
        finally:
            self.last_transcribe_s = time.monotonic() - t0
            del audio                       # the recording is dropped immediately; only the words survive

    def preload(self) -> None:
        loader = getattr(self.transcriber, "preload", None)
        if loader:
            loader()

    def say(self, text: str) -> None:
        if self.speaking and text.strip():
            self.speaker(_speakable(text))

    def stop(self) -> None:
        stopper = getattr(self.speaker, "stop", None)
        if stopper:
            stopper()


def _speakable(text: str) -> str:
    """First few lines, without console decoration, so long tables are not read out."""
    lines = [ln.strip(" -*[]>") for ln in text.splitlines() if ln.strip()]
    return " ".join(lines[:4])[:600]


# What may be run by voice. Everything else must be typed: a sentence you did not mean, or sound from a video
# playing nearby, must not be able to change settings or erase memory.
VOICE_COMMANDS = {"status", "today", "brief", "review", "resume", "habits", "suggest", "why", "score", "help", "actions",
                  "pending", "go", "skip", "doctor", "stop", "accept", "dismiss", "ask", "consult", "world", "reset", "memory"}
VOICE_BLOCKED_INTENTS = {"shortcut_add", "shortcut_remove"}


def voice_allowed(raw: str) -> bool:
    from alfred.assistant.intents import parse_intents
    intents = parse_intents(raw)
    if intents:
        return not any(i.kind in VOICE_BLOCKED_INTENTS for i in intents)
    name, _, arg = raw.strip().partition(" ")
    if name.lower() == "memory":
        return not arg.strip() or arg.strip().startswith("search")
    return name.lower() in VOICE_COMMANDS or name.lower() not in _all_commands()


def _all_commands() -> set[str]:
    from alfred.cli.commands import COMMANDS
    return set(COMMANDS)
