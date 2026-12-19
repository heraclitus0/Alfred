"""Control apps that are already on your desktop or taskbar (Netflix, Spotify, ...), by their buttons' names.

Rules this file enforces, whatever asks:
  * off until you say `desktop on`; the kill switch stops it
  * an app is touched only after you said `desktop allow <app>` (once per app); password-manager apps never
  * it clicks and types only inside that app's own window, never reads or types into password/card boxes,
    and refuses buttons that spend money, send, delete or sign out
  * it never takes screenshots and never stores what it saw; `desktop look` only shows you the names, once
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from alfred.actions.desktop.backend import Element
from alfred.exceptions import AlfredError


class NeedsApproval(AlfredError):
    pass


class StepFailed(AlfredError):
    pass


NEVER_CLICK = ("buy", "purchase", "pay ", "payment", "checkout", "order", "subscribe", "upgrade", "delete", "remove",
               "uninstall", "send", "submit", "confirm", "sign out", "log out", "logout", "cancel membership", "unsubscribe",
               "place ")
SECRET_WORDS = ("password", "passcode", "passphrase", "pin", "cvv", "cvc", "card number", "security code", "otp", "one-time")
KEYS = {"enter": "{ENTER}", "tab": "{TAB}", "esc": "{ESC}", "escape": "{ESC}", "up": "{UP}", "down": "{DOWN}", "left": "{LEFT}",
        "right": "{RIGHT}", "space": "{SPACE}", "pageup": "{PGUP}", "pagedown": "{PGDN}", "home": "{HOME}", "end": "{END}",
        "ctrl+f": "^f", "ctrl+l": "^l", "ctrl+k": "^k", "play/pause": "{VK_MEDIA_PLAY_PAUSE}", "next": "{VK_MEDIA_NEXT_TRACK}",
        "previous": "{VK_MEDIA_PREV_TRACK}", "volume up": "{VK_VOLUME_UP}", "volume down": "{VK_VOLUME_DOWN}", "mute": "{VK_VOLUME_MUTE}"}
TILE_MIN, TILE_MAX = 60, 520
NOT_PROFILES = ("manage", "settings", "help", "exit", "back", "close", "minimize", "maximize", "restore")


def _norm(app: str) -> str:
    return re.sub(r"\s+", " ", app.strip().lower())


class DesktopControl:
    def __init__(self, guard, data_dir: Path, backend, blocked_apps=(), sleep=time.sleep, clock=time.monotonic) -> None:
        self.guard, self.data_dir, self.backend = guard, Path(data_dir), backend
        self.blocked = tuple(b.lower() for b in blocked_apps)
        self._sleep, self._clock = sleep, clock

    # ---- on/off and per-app approval (both remembered between runs) --------
    @property
    def flag_file(self) -> Path:
        return self.data_dir / "desktop.flag"

    @property
    def enabled(self) -> bool:
        return self.flag_file.is_file()

    def usable(self) -> str | None:
        return self.backend.available()

    def set_enabled(self, on: bool) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if on:
            self.flag_file.write_text("on", encoding="utf-8")
        elif self.flag_file.exists():
            self.flag_file.unlink()

    @property
    def _apps_file(self) -> Path:
        return self.data_dir / "desktop_apps.json"

    def allowed_apps(self) -> list[str]:
        try:
            data = json.loads(self._apps_file.read_text(encoding="utf-8"))
            return sorted({_norm(a) for a in data if isinstance(a, str)})
        except (OSError, ValueError):
            return []

    def _is_blocked(self, app: str) -> bool:
        return any(b in app for b in self.blocked)

    def allow(self, app: str) -> str:
        app = _norm(app)
        if not app:
            raise AlfredError("Allow which app? Example: desktop allow netflix")
        if self._is_blocked(app):
            raise AlfredError(f"{app} is on the blocked list (password managers are never controlled).")
        apps = set(self.allowed_apps()) | {app}
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._apps_file.write_text(json.dumps(sorted(apps)), encoding="utf-8")
        return f"OK. I may now click and type inside {app} (never passwords, payments, sending or deleting). Say 'desktop revoke {app}' to undo."

    def revoke(self, app: str) -> str:
        app = _norm(app)
        apps = [a for a in self.allowed_apps() if a != app]
        self._apps_file.write_text(json.dumps(apps), encoding="utf-8")
        return f"I will no longer control {app}."

    # ---- finding the window ----------------------------------------------
    def has_window(self, app: str) -> bool:
        try:
            return self.backend.find_window(_norm(app)) is not None
        except AlfredError:
            return False

    def _gate(self, app: str, what: str) -> str:
        app = _norm(app)
        self.guard.check("desktop_control", detail=f"{what} in {app}")
        if not self.enabled:
            raise AlfredError("Desktop control is off. Say 'desktop on' to turn it on.")
        if self._is_blocked(app):
            raise AlfredError(f"{app} is on the blocked list; I never control it.")
        reason = self.backend.available()
        if reason:
            raise AlfredError(reason)
        if app not in self.allowed_apps():
            raise NeedsApproval(f"I need your OK once before I control {app}. Type:  desktop allow {app}   then say 'again'.")
        return app

    def allowed_check(self, app: str) -> None:
        """Raises (with the exact words to type) unless this app may be controlled right now."""
        self._gate(app, "launch and control")

    def _window(self, app: str, wait: float = 15.0):
        end = self._clock() + wait
        while True:
            win = self.backend.find_window(app)
            if win is not None:
                self.backend.focus(win)
                return win
            if self._clock() >= end:
                raise StepFailed(f"I cannot see a {app} window. Open it first (say: open {app}) and try again.")
            self._sleep(0.5)

    # ---- reading what is on screen (names only, on request) -------------------
    def _read(self, win) -> list[Element]:
        return [e for e in self.backend.elements(win) if not e.secret and not _looks_secret(e.name)]

    @staticmethod
    def _names(els: list[Element], n: int = 25) -> str:
        seen: list[str] = []
        for e in els:
            label = f"{e.role}: {e.name}" if e.name else ""
            if label and label not in seen:
                seen.append(label)
        return "; ".join(seen[:n]) or "(nothing readable)"

    def look(self, app: str) -> str:
        app = self._gate(app, "look")
        els = self._read(self._window(app, wait=2))
        return f"In {app} I can see these controls (shown once, not saved):\n{self._names(els, 60)}"

    # ---- single actions ------------------------------------------------------
    def click(self, app: str, name: str) -> str:
        app = self._gate(app, f"click {name}")
        els = self._read(self._window(app))
        el = self._find(els, name)
        if el is None:
            raise StepFailed(f"I could not find '{name}' in {app}.\nI can see: {self._names(els)}")
        self._safe_click(el)
        return f"Clicked '{el.name}' in {app}."

    def press(self, app: str, key: str) -> str:
        app = self._gate(app, f"press {key}")
        code = KEYS.get(key.strip().lower())
        if code is None:
            raise AlfredError("I can press: " + ", ".join(sorted(KEYS)))
        self._window(app)
        self.backend.press(code)
        return f"Pressed {key} in {app}."

    def type(self, app: str, text: str, field: str = "search") -> str:
        app = self._gate(app, "type text")
        text = text.strip()
        if not text or len(text) > 200:
            raise AlfredError("I only type short text (1-200 characters).")
        els = self._read(self._window(app))
        box = next((e for e in els if e.role == "Edit" and field in e.name.lower()), None) or \
            next((e for e in els if e.role == "Edit"), None)
        if box is None:
            raise StepFailed(f"I could not find a text box in {app}.\nI can see: {self._names(els)}")
        self.backend.type_text(box, text)
        return f"Typed into the '{box.name or 'text'}' box in {app}."

    # ---- helpers --------------------------------------------------------------
    @staticmethod
    def _find(els: list[Element], name: str) -> Element | None:
        name = name.strip().lower()
        named = [e for e in els if e.name]
        exact = [e for e in named if e.name.lower() == name]
        part = [e for e in named if name in e.name.lower()]
        pool = exact or sorted(part, key=lambda e: (len(e.name), e.top, e.left))
        return pool[0] if pool else None

    def _safe_click(self, el: Element) -> None:
        low = el.name.lower() + " "
        if any(bad in low for bad in NEVER_CLICK):
            raise AlfredError(f"I will not click '{el.name}': buttons that pay, send, delete or sign out are yours to press.")
        self.backend.click(el)

    def _wait_for(self, win, test, seconds: float = 10.0) -> list[Element] | None:
        end = self._clock() + seconds
        while True:
            els = self._read(win)
            if test(els):
                return els
            if self._clock() >= end:
                return None
            self._sleep(0.7)

    @staticmethod
    def _tiles(els: list[Element]) -> list[Element]:
        return [e for e in els if TILE_MIN <= e.right - e.left <= TILE_MAX and e.bottom - e.top >= TILE_MIN
                and e.role not in ("Edit", "Window", "Pane", "Document")
                and not any(w in e.name.lower() for w in NOT_PROFILES)]

    def _leftmost_in_main_row(self, els: list[Element]) -> Element | None:
        """On a 'who is watching' style screen: the tiles sit in one row; take the left-most of the fullest row."""
        tiles = self._tiles(els)
        rows: dict[int, list[Element]] = {}
        for t in tiles:
            rows.setdefault(round(t.top / 40), []).append(t)
        if not rows:
            return None
        row = max(rows.values(), key=len)
        return min(row, key=lambda t: t.left)

    def _first_tile_below(self, els: list[Element], above: Element) -> Element | None:
        below = [t for t in self._tiles(els) if t.top >= above.bottom - 5 and t.top - above.bottom < 450]
        return min(below, key=lambda t: (round(t.top / 40), t.left)) if below else None

    def _fail(self, step: str, els: list[Element] | None) -> StepFailed:
        seen = self._names(els or [])
        return StepFailed(f"I got stuck at: {step}.\nI can see: {seen}\n"
                          "Tell me which of those to click (e.g. desktop click netflix <name>), or send me this so I can adjust the steps.")

    def _pick_profile(self, win, app: str) -> str:
        els = self._read(win)
        if not any(re.search(r"who.?s watching|choose.*profile|select.*profile", e.name, re.I) for e in els):
            return ""
        prof = self._leftmost_in_main_row(els)
        if prof is None:
            raise self._fail("choosing the left-most profile", els)
        self._safe_click(prof)
        after = self._wait_for(win, lambda es: not any(re.search(r"who.?s watching", e.name, re.I) for e in es), 12)
        if after is None:
            raise self._fail("waiting for the profile to load", els)
        return f"Chose the left-most profile ('{prof.name or 'first'}'). "

    def _press_play(self, win, app: str) -> str:
        els = self._wait_for(win, lambda es: any(re.match(r"play\b", e.name, re.I) and e.role == "Button" for e in es), 10)
        if els is None:
            raise self._fail("finding the Play button", self._read(win))
        btn = next(e for e in els if re.match(r"play\b", e.name, re.I) and e.role == "Button")
        self._safe_click(btn)
        return "Pressed Play."

    # ---- recipes: what 'play X in <app>' does ----------------------------------
    def netflix_play(self, query: str) -> str:
        app = self._gate("netflix", f"play {query}")
        win = self._window(app)
        said = self._pick_profile(win, app)
        els = self._read(win)
        box = next((e for e in els if "search" in e.name.lower() and e.role in ("Edit", "Button")), None)
        if box is None:
            raise self._fail("finding the Search box", els)
        if box.role == "Button":
            self._safe_click(box)
            self._sleep(0.8)
            els = self._read(win)
            box = next((e for e in els if e.role == "Edit"), box)
        self.backend.type_text(box, query)
        self.backend.press(KEYS["enter"])
        self._sleep(2.5)
        els = self._read(win)
        first = self._first_tile_below(els, box)
        if first is None:
            raise self._fail("finding the first search result", els)
        self._safe_click(first)
        self._sleep(1.5)
        return said + f"Searched Netflix for '{query}', opened the first result. " + self._press_play(win, app)

    def netflix_top(self, kind: str = "movie") -> str:
        app = self._gate("netflix", f"play top 1 {kind}")
        win = self._window(app)
        said = self._pick_profile(win, app)
        els = self._read(win)
        word = "movies" if kind == "movie" else "shows"
        head = next((e for e in els if re.search(rf"top 10.*{word}|top 10", e.name, re.I)), None)
        if head is None:
            raise self._fail("finding the 'Top 10' row", els)
        first = self._first_tile_below(els, head)
        if first is None:
            raise self._fail("finding the first title in the Top 10 row", els)
        self._safe_click(first)
        self._sleep(1.5)
        return (said + f"Opened #1 of '{head.name}' (the Netflix app shows the Top 10 for your account's own country). "
                + self._press_play(win, app))

    def spotify_play(self, query: str) -> str:
        app = self._gate("spotify", f"play {query}")
        win = self._window(app)
        els = self._read(win)
        box = next((e for e in els if e.role == "Edit" and "search" in e.name.lower()), None)
        if box is not None:
            self.backend.type_text(box, query)
        else:
            self.backend.press(KEYS["ctrl+l"])
            self._sleep(0.5)
            self.backend.type_focused(query)
        self.backend.press(KEYS["enter"])
        self._sleep(2.5)
        els = self._read(win)
        play = sorted((e for e in els if e.role == "Button" and e.name.lower().startswith("play ")), key=lambda e: (e.top, e.left))
        if not play:
            raise self._fail("finding a Play button on the results", els)
        self._safe_click(play[0])
        return f"Searched Spotify for '{query}' and pressed '{play[0].name}'."

    def play(self, service: str, query: str, kind: str = "movie", top: bool = False) -> str:
        if service == "netflix":
            return self.netflix_top(kind) if top else self.netflix_play(query)
        if service == "spotify":
            return self.spotify_play(query)
        raise AlfredError(f"I do not have steps for {service} yet. Use: desktop look {service} / desktop click {service} <name>")


def _looks_secret(name: str) -> bool:
    low = name.lower()
    return any(w in low for w in SECRET_WORDS)
