"""The only code that touches real windows: Windows UI Automation (the same interface screen readers use).

It reads the *names* and positions of buttons and boxes in one app window, on request, and clicks or types
into them. It never takes screenshots. Everything else (what is allowed) lives in control.py, so tests can use a
fake backend and this file stays small.
"""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass

from alfred.exceptions import AlfredError


@dataclass(frozen=True)
class Element:
    name: str
    role: str            # Button, Edit, ListItem, Hyperlink, Text, ...
    left: int
    top: int
    right: int
    bottom: int
    secret: bool = False  # a password box: never typed into, never listed
    ref: object = None    # backend handle, opaque to everyone else

    @property
    def centre(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2


class UiaBackend:
    """pywinauto's UIA backend. Windows only; `pip install pywinauto`."""

    def __init__(self) -> None:
        self._desktop = None

    def available(self) -> str | None:
        """None when usable, otherwise the reason in plain words."""
        if not sys.platform.startswith("win"):
            return "Desktop control only works on Windows."
        import importlib.util
        if importlib.util.find_spec("pywinauto") is None:
            return "Desktop control needs pywinauto. In Command Prompt run:  pip install pywinauto"
        return None

    def _desk(self):
        if self._desktop is None:
            from pywinauto import Desktop
            self._desktop = Desktop(backend="uia")
        return self._desktop

    def find_window(self, app: str):
        """The top-level window whose title contains the app's name, or None."""
        app = app.lower()
        try:
            for w in self._desk().windows():
                try:
                    if app in (w.window_text() or "").lower():
                        return w
                except Exception:
                    continue
        except Exception as exc:
            raise AlfredError(f"I could not list windows ({type(exc).__name__}).") from None
        return None

    def focus(self, window) -> None:
        try:
            if window.is_minimized():
                window.restore()
            window.set_focus()
        except Exception:
            pass

    def elements(self, window, limit: int = 400) -> list[Element]:
        out: list[Element] = []
        try:
            for el in window.descendants()[:2000]:
                try:
                    info = el.element_info
                    r = el.rectangle()
                    if r.width() <= 0 or r.height() <= 0 or not info.visible:
                        continue
                    secret = False
                    try:
                        secret = bool(getattr(info, "password", False) or el.is_password())
                    except Exception:
                        pass
                    out.append(Element((info.name or "").strip(), info.control_type or "", r.left, r.top, r.right, r.bottom, secret, el))
                except Exception:
                    continue
                if len(out) >= limit:
                    break
        except Exception as exc:
            raise AlfredError(f"I could not read that window ({type(exc).__name__}).") from None
        return out

    def click(self, el: Element) -> None:
        try:
            try:
                el.ref.invoke()
            except Exception:
                el.ref.click_input()
        except Exception as exc:
            raise AlfredError(f"The click did not work ({type(exc).__name__}).") from None

    def type_text(self, el: Element, text: str) -> None:
        try:
            el.ref.click_input()
            time.sleep(0.2)
            from pywinauto.keyboard import send_keys
            send_keys(_escape(text), with_spaces=True, pause=0.02)
        except Exception as exc:
            raise AlfredError(f"Typing did not work ({type(exc).__name__}).") from None

    def type_focused(self, text: str) -> None:
        """Type into whatever has the keyboard focus right now (after the app's own search shortcut)."""
        try:
            from pywinauto.keyboard import send_keys
            send_keys(_escape(text), with_spaces=True, pause=0.02)
        except Exception as exc:
            raise AlfredError(f"Typing did not work ({type(exc).__name__}).") from None

    def press(self, keys: str) -> None:
        try:
            from pywinauto.keyboard import send_keys
            send_keys(keys)
        except Exception as exc:
            raise AlfredError(f"The key press did not work ({type(exc).__name__}).") from None

    def foreground_title(self) -> str:
        try:
            import ctypes
            h = ctypes.windll.user32.GetForegroundWindow()
            n = ctypes.windll.user32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            ctypes.windll.user32.GetWindowTextW(h, buf, n + 1)
            return buf.value
        except Exception:
            return ""


def _escape(text: str) -> str:
    """send_keys treats + ^ % ~ { } ( ) as commands; type them literally."""
    return "".join("{" + c + "}" if c in "+^%~{}()[]" else c for c in text)
