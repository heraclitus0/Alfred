"""Talk to Alfred from your own WhatsApp "(You)" chat: write '#alfred <something>' and Alfred answers there.

UNOFFICIAL. This uses a small Node bridge (Baileys) that links to your account like WhatsApp Web does.
WhatsApp's terms forbid unofficial clients and automation, so the number could be banned. It is off by
default (ALFRED_WHATSAPP=1 turns it on).

What keeps it contained:
  * the bridge forwards ONLY messages in your own self-chat that start with the trigger, so nobody else
    (and none of your other chats) ever reaches Alfred;
  * what a WhatsApp message may do is a short allowlist (see REMOTE_COMMANDS): questions, reviews and
    status are fine; deleting data, self-improvement and opening apps directly are not;
  * 'go <n>' (approving a queued action) works only if ALFRED_WHATSAPP_ALLOW_ACTIONS=1;
  * replies and incoming messages are rate limited, and a reply can never re-trigger Alfred.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

from alfred.exceptions import AlfredError

BRIDGE_DIR = Path(__file__).resolve().parent / "whatsapp_bridge"
MAX_REPLY_CHARS = 3000
MAX_INCOMING_PER_WINDOW = 20
WINDOW_SECONDS = 600

# Commands that may be run from WhatsApp. Everything else that is a real command is refused there.
REMOTE_COMMANDS = {"review", "brief", "today", "habits", "suggest", "score", "why", "actions", "status",
                   "resume", "reset", "pending", "trust", "reflect", "skip", "ask", "stop", "666", "help",
                   "mode", "observe"}
REMOTE_MODE_ARGS = {"", "learn", "suggest"}            # 'mode auto' must be typed at the laptop
REMOTE_OBSERVE_ARGS = {"", "status", "pause", "resume"}

HELP = ("Write #alfred followed by a question or one of: review, brief, today, habits, suggest, score, why, "
        "actions, resume, status, mode, stop. Opening things from here is queued; approve at the laptop "
        "with 'go <n>'.")
HELP_WITH_ACTIONS = HELP.replace("approve at the laptop with", "approve with")


def decide(text: str, allow_actions: bool) -> tuple[bool, str]:
    """Is this WhatsApp message allowed to run? Returns (allowed, reason if not)."""
    from alfred.cli.commands import COMMANDS, _is_sentence_not_command
    stripped = text.strip()
    name, _, arg = stripped.partition(" ")
    name, arg = name.lower(), arg.strip().lower()
    if name not in COMMANDS or _is_sentence_not_command(name, arg):
        return True, ""                                   # plain conversation: read-only by design
    if name == "go":
        return (True, "") if allow_actions else (
            False, "Approving actions from WhatsApp is off. Approve it at the laptop with 'go <n>', "
                   "or set ALFRED_WHATSAPP_ALLOW_ACTIONS=1.")
    if name == "mode" and arg not in REMOTE_MODE_ARGS:
        return False, "Only 'mode learn' and 'mode suggest' work from WhatsApp. Use the laptop for 'auto'."
    if name == "observe" and arg not in REMOTE_OBSERVE_ARGS:
        return False, "Unknown observe option."
    if name in REMOTE_COMMANDS:
        return True, ""
    return False, f"'{name}' can only be used at the laptop."


class _Process:
    """The real bridge process. Tests replace this with a fake."""

    def __init__(self, argv: list[str], env: dict, cwd: str) -> None:
        self.proc = subprocess.Popen(
            argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1,          # stderr is inherited: the QR code shows there
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.stdin, self.stdout = self.proc.stdin, self.proc.stdout

    def alive(self) -> bool:
        return self.proc.poll() is None

    def terminate(self) -> None:
        try:
            self.proc.terminate()
        except OSError:
            pass


class WhatsAppChannel:
    def __init__(self, handler: Callable[[str], str], settings, spawn: Callable | None = None,
                 notify: Callable[[str], None] = print, clock: Callable[[], float] = time.time) -> None:
        self.handler, self.settings, self.notify, self.clock = handler, settings, notify, clock
        self._spawn = spawn or _Process
        self._proc = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._recent: deque[float] = deque()
        self.state = "stopped"
        self.me: str | None = None

    # ---- lifecycle --------------------------------------------------------
    def start(self) -> None:
        if self._proc is not None and self._proc.alive():
            raise AlfredError("The WhatsApp channel is already running.")
        if not (BRIDGE_DIR / "node_modules").is_dir():
            raise AlfredError(
                "The WhatsApp bridge is not installed. Run once:\n"
                f"  cd {BRIDGE_DIR}\n  npm ci --ignore-scripts\n(needs Node.js 20 or newer from nodejs.org)")
        env = dict(os.environ,
                   ALFRED_WA_AUTH_DIR=str(Path(self.settings.data_dir) / "whatsapp_auth"),
                   ALFRED_WA_TRIGGER=self.settings.whatsapp_trigger)
        try:
            self._proc = self._spawn([self.settings.node_path, "index.js"], env, str(BRIDGE_DIR))
        except FileNotFoundError as exc:
            raise AlfredError("Node.js was not found. Install it from nodejs.org, or set ALFRED_NODE.") from exc
        self.state = "starting"
        self._thread = threading.Thread(target=self._read_loop, name="whatsapp", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                self._write(proc, {"type": "quit"})
            except Exception:
                pass
            proc.terminate()
        self.state = "stopped"

    def status(self) -> str:
        if self.state == "ready":
            return f"WhatsApp channel linked as {self.me}. Write '{self.settings.whatsapp_trigger} hello' in your \"(You)\" chat."
        if self.state == "starting":
            return "WhatsApp channel starting. If this is the first time, scan the QR code shown in this window."
        return f"WhatsApp channel {self.state}."

    # ---- protocol ---------------------------------------------------------
    @staticmethod
    def _write(proc, obj: dict) -> None:
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    def send(self, text: str) -> None:
        proc = self._proc
        if proc is None or not text.strip():
            return
        with self._lock:
            self._write(proc, {"type": "send", "text": text.strip()[:MAX_REPLY_CHARS]})

    def _read_loop(self) -> None:
        proc = self._proc
        try:
            for line in proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    self._on_event(event)
        finally:
            if self._proc is proc:
                self.state = "stopped"
                self.notify("[WhatsApp] The bridge stopped.")

    def _on_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "ready":
            self.state, self.me = "ready", str(event.get("me", "?"))
            self.notify(f"[WhatsApp] Linked as {self.me}. Write '{self.settings.whatsapp_trigger} hello' in your (You) chat.")
        elif kind == "status":
            self.state = str(event.get("state", self.state))
            if self.state == "logged_out":
                self.notify("[WhatsApp] Logged out from your phone. Delete data/whatsapp_auth and link again.")
        elif kind == "message" and isinstance(event.get("text"), str):
            self.handle_message(event["text"])

    # ---- one incoming message ---------------------------------------------
    def handle_message(self, text: str) -> str:
        reply = self._reply_for(text)
        self.send(reply)
        return reply

    def _reply_for(self, text: str) -> str:
        now = self.clock()
        while self._recent and now - self._recent[0] > WINDOW_SECONDS:
            self._recent.popleft()
        if len(self._recent) >= MAX_INCOMING_PER_WINDOW:
            return "That is a lot of messages. Give me a few minutes."
        self._recent.append(now)
        text = text.strip()
        if not text:
            return HELP_WITH_ACTIONS if self.settings.whatsapp_allow_actions else HELP
        if text.lower() == "help":
            return HELP_WITH_ACTIONS if self.settings.whatsapp_allow_actions else HELP
        allowed, why = decide(text, self.settings.whatsapp_allow_actions)
        if not allowed:
            return why
        try:
            return self.handler(text) or "Done."
        except Exception:                                  # never leak a traceback into a chat
            return "Something went wrong while handling that. Check the laptop."
