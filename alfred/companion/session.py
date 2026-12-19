"""Talk to Alfred face to face: a visible camera window, 'hi Alfred', spoken replies.

What it does and does not do (also shown in the window):
  * the camera is on only while this window is open; frames live in memory for a moment, nothing is saved
  * the microphone listens while the window is open; speech that is not addressed to Alfred is thrown away unread
    (it is never stored, logged or sent anywhere), and the mic is muted while Alfred speaks
  * if the owner check is on, Alfred answers only when it sees you; anyone else gets a refusal
  * it does not read your facial expression
"""
from __future__ import annotations

import importlib.util
import os
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from alfred.companion.wake import is_goodbye, is_noise, is_shutdown, is_text_switch, looks_like_request, wake_remainder
from alfred.exceptions import AlfredError

AWAKE_SECONDS = 30.0
FARE_THE_WELL = "Goodbye. I am still here: say 'hi Alfred' when you want me."


@dataclass
class Reply:
    say: list[str] = field(default_factory=list)
    quit: bool = False
    heard: str = ""
    to_text: bool = False


class Companion:
    """The conversation rules. Pure logic: give it what was heard, it says what to answer. Tested without a camera."""

    def __init__(self, runtime, handle=None, clock=time.monotonic, awake_s: float = AWAKE_SECONDS) -> None:
        self.runtime, self.clock, self.awake_s = runtime, clock, awake_s
        self.awake_until = 0.0
        self.to_text = False
        if handle is None:
            from alfred.cli.commands import handle_command
            handle = handle_command
        self.handle = handle

    @property
    def awake(self) -> bool:
        return self.clock() < self.awake_until

    def listen_mode(self) -> str:
        """'wake' = only after 'hi Alfred'; 'always' = any request while I am watching; 'auto' (default) = always once the
        face check is on (so only the recognised owner can be obeyed), otherwise wake word."""
        try:
            path = self.runtime.registry.get("settings").data_dir / "listen.txt"
            mode = path.read_text(encoding="utf-8").strip()
            return mode if mode in ("wake", "always", "auto") else "auto"
        except Exception:
            return "auto"

    def always_on(self) -> bool:
        mode = self.listen_mode()
        if mode != "auto":
            return mode == "always"
        owner = self._owner()
        return owner is not None and bool(owner.enabled)

    def relevant(self, text: str) -> bool:
        """Is this for Alfred at all? Anything else is dropped before Alfred even pauses its listening."""
        if not text.strip():
            return False
        if wake_remainder(text) is not None:
            return True
        if is_noise(text):
            return False                                    # 'Thank you.' invented from silence, 'um', a lone word
        return self.awake or (self.always_on() and looks_like_request(text))

    def greeting(self) -> str:
        owner = self._owner()
        if owner is not None and not owner.enabled and not owner.enrolled():
            return "Ready. Press E to set up face recognition so I obey only you. Say hi Alfred to start."
        return "Ready. Just talk to me." if self.always_on() else "Ready. Say hi Alfred."

    def _owner(self):
        return self.runtime.registry.get("owner") if self.runtime.registry.has("owner") else None

    def hear(self, text: str) -> Reply:
        text = text.strip()
        if not self.relevant(text):
            return Reply()                                   # not for me: ignored, not kept anywhere
        remainder = wake_remainder(text)
        woke = remainder is not None
        cold = not woke and not self.awake                   # picked up without its name and without a conversation going
        command = remainder if woke else text
        if is_shutdown(text):
            return Reply([self._goodbye_and_close()], quit=True, heard=text)
        if is_text_switch(text):
            self.awake_until, self.to_text = 0.0, True
            return Reply(["Switching to the text prompt. Type 'companion' to bring the camera back."], quit=True, to_text=True, heard=text)
        if is_goodbye(command or text):
            self.awake_until = 0.0
            return Reply([FARE_THE_WELL], heard=text)

        owner = self._owner()
        if owner is not None and owner.enabled:
            verdict = owner.verify(fresh=woke)               # a new 'hi Alfred' always looks again; follow-ups use the recent look
            if not owner.permits(verdict):
                self.awake_until = 0.0
                if cold:
                    return Reply()                           # someone else talking near the laptop: no reply, no lock-out drama
                return Reply([owner.refusal(verdict)], heard=text)
        self.awake_until = self.clock() + self.awake_s
        if not command:
            seen = owner is not None and owner.enabled
            return Reply(["Hi, I can see you. What can I do?" if seen else "Hi, I am listening. What can I do?"], heard=text)

        from alfred.voice.voice import voice_allowed
        if not voice_allowed(command):
            return Reply(["I only take that kind of command typed, not spoken."], heard=text)
        try:
            answer = self.handle(self.runtime, command)
        except SystemExit:
            return Reply([self._goodbye_and_close()], quit=True, heard=text)
        except AlfredError as exc:
            answer = f"I could not do that: {exc}"
        return Reply([answer] if answer else ["Done."], heard=text)

    @staticmethod
    def _goodbye_and_close() -> str:
        return "Closing the camera. Goodbye."


class SharedCamera:
    """What the owner check sees: the session's own recent frames, so two programs never fight over the camera."""

    def __init__(self, size: int = 8) -> None:
        self._frames: deque = deque(maxlen=size)
        self._lock = threading.Lock()

    def push(self, frame) -> None:
        with self._lock:
            self._frames.append(frame)

    def frames(self, count: int = 3, gap: float = 0.25):
        with self._lock:
            have = list(self._frames)
        if not have:
            raise AlfredError("The camera has not given me a picture yet.")
        step = max(1, len(have) // count)
        return have[::-1][::step][:count]


# ---- the real camera, window and microphone loop --------------------------------------------------

def missing_parts() -> list[str]:
    """Packages the face-to-face mode needs and this machine lacks."""
    need = {"opencv-python": "cv2", "numpy": "numpy", "sounddevice": "sounddevice", "faster-whisper": "faster_whisper"}
    return [pip for pip, mod in need.items() if importlib.util.find_spec(mod) is None]


def choose_interface(argv: list[str], data_dir, missing: list[str] | None = None) -> tuple[str, str]:
    """('companion'|'text', why). Face to face is the default when it can run; --text always gives the prompt."""
    from pathlib import Path
    if "--text" in argv:
        return "text", ""
    gone = missing_parts() if missing is None else missing
    if "--companion" in argv:
        return "companion", ""
    pref = Path(data_dir) / "interface.txt"
    if pref.is_file() and pref.read_text(encoding="utf-8").strip() == "text":
        return "text", ""
    if gone:
        return "text", "Face-to-face mode needs:  pip install " + " ".join(gone) + "   (using the text prompt for now)"
    return "companion", ""


def _wrap(text: str, width: int = 62, lines: int = 3) -> list[str]:
    text = " ".join(text.split()).encode("ascii", "replace").decode()
    out, cur = [], ""
    for word in text.split(" "):
        if len(cur) + len(word) + 1 > width:
            out.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    out.append(cur)
    return [ln for ln in out if ln][:lines]


class CvScreen:
    """OpenCV camera + preview window. The window says what is on and what is not recorded."""
    TITLE = "Alfred (Q quit, S silence, T text, E face setup)"
    last_key = 0

    def __init__(self, index: int | None = None) -> None:
        import os
        self.index = int(os.environ.get("ALFRED_CAMERA", "0")) if index is None else index
        self.cap = None
        self.cv2 = None

    def open(self) -> None:
        import cv2
        self.cv2 = cv2
        from alfred.presence.camera import open_camera
        self.cap, self.description = open_camera(cv2)
        print(f"[camera] using {self.description}", flush=True)

    def read(self):
        ok, frame = self.cap.read()
        return frame if ok else None

    def show(self, frame, lines: list[str]) -> bool:
        """Draw the status text, show the frame. False when you pressed Q/Esc or closed the window."""
        cv2 = self.cv2
        shown = frame.copy()
        h = shown.shape[0]
        cv2.rectangle(shown, (0, 0), (shown.shape[1], 26), (0, 0, 0), -1)
        cv2.putText(shown, "Alfred - camera on, nothing saved | Q quit  S silence  T text  E face", (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        y = h - 12 - 22 * (len(lines) - 1)
        if lines:
            cv2.rectangle(shown, (0, y - 20), (shown.shape[1], h), (0, 0, 0), -1)
        for ln in lines:
            cv2.putText(shown, ln, (8, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
            y += 22
        cv2.imshow(self.TITLE, shown)
        key = cv2.waitKey(1) & 0xFF
        self.last_key = key
        try:
            gone = cv2.getWindowProperty(self.TITLE, cv2.WND_PROP_VISIBLE) < 1
        except Exception:
            gone = False
        return key not in (ord("q"), ord("Q"), 27) and not gone

    def close(self) -> None:
        if self.cap is not None:
            self.cap.release()
        if self.cv2 is not None:
            try:
                self.cv2.destroyAllWindows()
            except Exception:
                pass


def run_companion(runtime, screen=None, voice=None, shared: SharedCamera | None = None, companion: Companion | None = None,
                  max_frames: int | None = None, greet: bool = True) -> str:
    """Open the camera window and talk until you close it. Returns a short closing line."""
    screen = screen or CvScreen()
    voice = voice or runtime.registry.get("voice")
    shared = shared or SharedCamera()
    companion = companion or Companion(runtime)
    owner = runtime.registry.get("owner") if runtime.registry.has("owner") else None
    heard: queue.Queue[str] = queue.Queue()
    stop = threading.Event()
    show_heard = os.environ.get("ALFRED_SHOW_HEARD", "1") != "0"
    state = {"heard": "", "status": "Say 'hi Alfred'", "you": "", "alfred": "", "muted": 0, "busy": False, "problem": ""}

    speak_lock = threading.Lock()

    def say_now(line: str) -> None:
        """Speak one line with the microphone muted (so Alfred never hears itself). Safe to call from any thread."""
        with speak_lock:
            state["busy"] = True
            state["muted"] += 1
            state["alfred"], state["status"] = line, "Speaking... (press S to silence)"
            print(f"alfred> {line}", flush=True)
            try:
                voice.say(line)
                waiter = getattr(voice.speaker, "wait", None)
                if waiter:
                    waiter(60.0)
            finally:
                state["muted"] += 1
                state["busy"] = False
                state["status"] = "Listening (awake)" if companion.awake else "Say 'hi Alfred'"

    def listener() -> None:
        state["status"] = "Loading the speech model (first time downloads it)..."
        try:
            started = time.monotonic()
            getattr(voice, "preload", lambda: None)()
            print(f"[timing] speech model ready in {time.monotonic() - started:.1f}s", flush=True)
        except AlfredError as exc:
            state["problem"] = str(exc)
            stop.set()
            return
        state["status"] = "Say 'hi Alfred'"
        if greet:
            say_now(companion.greeting())
        while not stop.is_set():
            if state["busy"]:
                time.sleep(0.15)
                continue
            epoch = state["muted"]
            try:
                text = voice.listen(8.0)
                if text:
                    print(f"[timing] heard: transcribing took {getattr(voice, 'last_transcribe_s', 0.0):.1f}s", flush=True)
            except AlfredError as exc:
                state["problem"] = str(exc)
                stop.set()
                return
            except Exception as exc:                                  # a bad block of audio must not end the session
                state["problem"] = f"listening failed ({type(exc).__name__})"
                time.sleep(0.5)
                continue
            if text and not state["busy"] and epoch == state["muted"]:   # drop anything heard while Alfred was talking
                mine = companion.relevant(text)
                if show_heard:                                         # on this screen only; never saved
                    print(f'[heard] "{text}"' + ("" if mine else "   (not for me: say 'hi Alfred' first)"), flush=True)
                    state["heard"] = ("Heard: " if mine else "Not for me: ") + text
                heard.put(text)

    def brain() -> None:
        while not stop.is_set():
            try:
                text = heard.get(timeout=0.3)
            except queue.Empty:
                continue
            if not companion.relevant(text):
                continue                                         # other people's talk: gone, unread, never stored
            state["busy"] = True
            state["muted"] += 1
            state["status"] = "Thinking..."
            try:
                t1 = time.monotonic()
                reply = companion.hear(text)
                print(f"[timing] understood in {time.monotonic() - t1:.1f}s (transcribing took part of the wait before that)", flush=True)
                if reply.heard:
                    state["you"] = reply.heard
                for line in reply.say:
                    say_now(line)
                if reply.quit:
                    stop.set()
            except Exception as exc:
                state["alfred"] = f"Something went wrong ({type(exc).__name__})."
            finally:
                state["status"] = "Listening (awake)" if companion.awake else "Say 'hi Alfred'"
                state["muted"] += 1
                state["busy"] = False

    def face_setup() -> None:
        """Key E: download the face models if needed, enrol from the live window, test, switch the face check on."""
        if owner is None or state.get("setup"):
            return
        state["setup"] = True
        try:
            say_now("Setting up face recognition. Look straight at the camera and turn your head slightly.")
            say_now(owner.quickstart(pause=1.0))
        except AlfredError as exc:
            say_now(f"I could not set it up: {exc}")
        except Exception as exc:
            say_now(f"Face setup failed ({type(exc).__name__}).")
        finally:
            state["setup"] = False

    reminders = runtime.registry.get("reminders") if runtime.registry.has("reminders") else None
    old_announce = reminders.announce if reminders is not None else None
    if reminders is not None:
        reminders.announce = lambda text: say_now(text)          # reminders are spoken properly, not over your voice
    try:                                                          # load the model now so the first real question is quick
        llm = runtime.registry.get("assistant").llm
        warm = getattr(llm, "warm", None)
        if warm:
            threading.Thread(target=warm, daemon=True, name="alfred-warmup").start()
    except Exception:
        pass
    old_camera, old_speaking = (owner.camera if owner is not None else None), voice.speaking
    screen.open()
    if owner is not None:
        owner.camera = shared
    voice.speaking = True
    threads = [threading.Thread(target=listener, daemon=True, name="alfred-ears"),
               threading.Thread(target=brain, daemon=True, name="alfred-brain")]
    for t in threads:
        t.start()
    frames = 0
    try:
        while not stop.is_set():
            frame = screen.read()
            if frame is None:
                time.sleep(0.05)
                continue
            shared.push(frame)
            lines = [state["status"]]
            if state["heard"]:
                lines += _wrap(state["heard"], lines=1)
            if state["you"]:
                lines += _wrap("You: " + state["you"], lines=1)
            if state["alfred"]:
                lines += _wrap("Alfred: " + state["alfred"], lines=2)
            if not screen.show(frame, lines):
                break
            key = getattr(screen, "last_key", 0)
            if key in (ord("s"), ord("S")):
                voice.stop()                                      # S = be quiet right now
            elif key in (ord("t"), ord("T")):
                companion.to_text = True                          # T = back to the typed prompt
                break
            elif key in (ord("e"), ord("E")) and not state.get("setup"):
                threading.Thread(target=face_setup, daemon=True, name="alfred-face-setup").start()
            frames += 1
            if max_frames is not None and frames >= max_frames:
                break
    finally:
        stop.set()
        voice.stop()
        for t in threads:
            t.join(timeout=2.0)
        screen.close()
        if reminders is not None:
            reminders.announce = old_announce
        voice.speaking = old_speaking
        if owner is not None:
            owner.camera = old_camera
    if state["problem"]:
        raise AlfredError(state["problem"])
    return "Switched to the text prompt." if companion.to_text else "Camera closed."
