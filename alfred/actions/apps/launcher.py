"""Opens apps. Only apps Alfred has already seen you use, only by their known path, never with arguments."""
from __future__ import annotations

import os
import subprocess
import sys

from alfred.exceptions import ActionBlocked


def default_opener(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606 - path comes from observed processes
    else:
        subprocess.Popen([path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def default_path_opener(exe: str | None, path: str) -> None:
    """Open a file or folder, with the given program or the system default."""
    if exe:
        subprocess.Popen([exe, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined]  # noqa: S606 - path was checked against the allowed folders
    else:
        tool = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([tool, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class AppLauncher:
    def __init__(self, store, guard, opener=default_opener, exists=os.path.isfile,
                 path_opener=default_path_opener) -> None:
        self.store = store
        self.guard = guard
        self._open = opener
        self._exists = exists
        self._open_path = path_opener

    def known_apps(self) -> list[str]:
        return sorted(self.store.known_exes())

    def resolve(self, app: str) -> str:
        path = self.store.known_exes().get(app.lower())
        if not path:
            raise ActionBlocked(
                f"Alfred has never seen '{app}' in use. Open it yourself once and Alfred will learn it.")
        if not self._exists(path):
            raise ActionBlocked(f"'{app}' was at {path}, but that file no longer exists.")
        return path

    def launch(self, app: str, source: str) -> str:
        """source says who asked: 'user', 'accepted' or 'auto'. Raises if the guard refuses."""
        self.guard.check("app_launch", detail=f"{app} ({source})")
        path = self.resolve(app)
        self._open(path)
        return path

    def open_path(self, path: str, with_app: str | None = None, approved: bool = False) -> str:
        """Open a file or folder. The caller must already have checked the path is inside an allowed
        folder; this needs the user's approval and may use only an app Alfred has seen."""
        self.guard.check("assistant_action", approved=approved, detail=f"open {path}")
        exe = self.resolve(with_app) if with_app else None
        self._open_path(exe, path)
        return path
