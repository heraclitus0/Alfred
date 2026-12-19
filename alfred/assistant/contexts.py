"""Work out *what* you were working on (project, document, page) from app + window title.

Heuristic and deliberately simple: most apps put "<thing> - <app name>" in the title bar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_SPLIT = re.compile(r"\s[-\u2013\u2014]\s")
CODE_EDITORS = {"code": "Visual Studio Code", "cursor": "Cursor", "windsurf": "Windsurf"}
OFFICE = {"winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "onenote": "OneNote",
          "acrord32": "Adobe Acrobat", "acrobat": "Adobe Acrobat"}
BROWSERS = {"chrome": "Google Chrome", "msedge": "Microsoft Edge", "firefox": "Mozilla Firefox",
            "brave": "Brave", "opera": "Opera", "vivaldi": "Vivaldi"}
_BORING = {"welcome", "settings", "new tab", "untitled", "extensions", "get started"}
_UNSAVED = "\u25cf "   # VS Code prefixes unsaved files with a dot


@dataclass(frozen=True)
class Context:
    kind: str   # project | document | page
    name: str

    def __str__(self) -> str:
        return f"{self.kind}: {self.name}"


def _clean(parts: list[str], suffixes: set[str]) -> list[str]:
    parts = [p.strip() for p in parts if p.strip()]
    while parts and any(parts[-1].lower().startswith(s.lower()) for s in suffixes):
        parts.pop()
    return parts


def extract_context(app: str | None, title: str | None) -> Context | None:
    if not app or not title or not title.strip():
        return None
    title = title.strip().removeprefix(_UNSAVED)
    parts = _SPLIT.split(title)

    if app in CODE_EDITORS:
        parts = _clean(parts, {CODE_EDITORS[app], "[Extension Development Host]"})
        if not parts:
            return None
        # "file.py - project - Editor" -> project; "project - Editor" -> project
        name = parts[-1]
        return None if name.lower() in _BORING else Context("project", name)

    if app in OFFICE:
        parts = _clean(parts, {OFFICE[app], "Protected View", "Compatibility Mode", "Saved", "Read-Only"})
        name = _SPLIT.split(" - ".join(parts))[0] if parts else ""
        return None if not name or name.lower().startswith(("document", "book", "presentation")) else Context("document", name)

    if app in BROWSERS:
        parts = _clean(parts, {BROWSERS[app], "Personal", "Work", "Profile"})
        page = " - ".join(parts)
        page = re.sub(r"\s+and \d+ more pages?$", "", page)
        if not page or page.lower() in _BORING:
            return None
        return Context("page", page[:80])
    return None
