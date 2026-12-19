"""Your own named websites ("remember colab as https://..."). Only https links you type yourself are
accepted; they are stored on this laptop in data/shortcuts.json and opened only when you say the name."""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

from alfred.exceptions import AlfredError

_NAME = re.compile(r"^[a-z0-9][a-z0-9 ._-]{0,29}$")


class Shortcuts:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def all(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}

    def get(self, name: str) -> str | None:
        return self.all().get(name.strip().lower())

    def add(self, name: str, url: str) -> str:
        name, url = re.sub(r"\s+", " ", name.strip().lower()), url.strip().strip("<>")
        if not _NAME.match(name):
            raise AlfredError("A shortcut name is 1 to 30 letters, digits or spaces.")
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or "." not in (parts.hostname or "") or parts.username or parts.password or len(url) > 300:
            raise AlfredError("A shortcut must be a plain https:// website address (no logins in it).")
        data = self.all()
        data[name] = url
        self._write(data)
        return name

    def remove(self, name: str) -> bool:
        data = self.all()
        if data.pop(name.strip().lower(), None) is None:
            return False
        self._write(data)
        return True

    def _write(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)
