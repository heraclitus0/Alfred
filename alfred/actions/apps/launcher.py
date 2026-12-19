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


class AppLauncher:
    def __init__(self, store, guard, opener=default_opener, exists=os.path.isfile) -> None:
        self.store = store
        self.guard = guard
        self._open = opener
        self._exists = exists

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
