"""Read-only file search, limited to folders you choose. Never reads file contents."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

DENY_NAMES = {".env", "id_rsa", "id_ed25519", "known_hosts", "credentials", "credentials.json", "secrets.json"}
DENY_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".kdbx", ".ppk", ".keystore")
DENY_DIRS = {".git", ".ssh", ".aws", ".gnupg", "node_modules", "appdata", "$recycle.bin", "__pycache__", ".venv"}


@dataclass
class FileHit:
    path: str
    kind: str        # file | dir
    modified: float


class FileIndex:
    def __init__(self, roots: tuple[str, ...] | list[str], max_depth: int = 4, max_visited: int = 50000) -> None:
        self.roots = [os.path.realpath(r) for r in roots if r and os.path.isdir(r)]
        self.max_depth = max_depth
        self.max_visited = max_visited

    def allowed(self, path: str) -> bool:
        """Inside a chosen root (after resolving links) and not a secret-looking file."""
        real = os.path.realpath(path)
        root = next((r for r in self.roots if real == r or real.startswith(r + os.sep)), None)
        if root is None:
            return False
        # Only folders BELOW the chosen root count: the root itself is your choice, wherever it lives.
        below = {p.lower() for p in real[len(root):].split(os.sep) if p}
        name = os.path.basename(real).lower()
        return not (below & DENY_DIRS or name in DENY_NAMES or name.endswith(DENY_SUFFIXES))

    def find(self, query: str, limit: int = 10, kind: str | None = None) -> list[FileHit]:
        tokens = [t for t in re.split(r"\W+", query.lower()) if t]
        if not tokens:
            return []
        hits: list[FileHit] = []
        visited = 0
        for root in self.roots:
            for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                depth = dirpath[len(root):].count(os.sep)
                dirnames[:] = [d for d in dirnames if d.lower() not in DENY_DIRS and not d.startswith(".")]
                if depth >= self.max_depth:
                    dirnames[:] = []
                entries = [(d, "dir") for d in dirnames] + [(f, "file") for f in filenames]
                for name, entry_kind in entries:
                    visited += 1
                    if visited > self.max_visited:
                        return self._rank(hits, limit)
                    if kind and entry_kind != kind:
                        continue
                    lowered = name.lower()
                    if all(t in lowered for t in tokens):
                        full = os.path.join(dirpath, name)
                        if self.allowed(full):
                            try:
                                hits.append(FileHit(full, entry_kind, os.path.getmtime(full)))
                            except OSError:
                                pass
        return self._rank(hits, limit)

    @staticmethod
    def _rank(hits: list[FileHit], limit: int) -> list[FileHit]:
        return sorted(hits, key=lambda h: -h.modified)[:limit]

    def exact(self, name: str, kind: str | None = None) -> str | None:
        """The single file/folder called exactly `name`, or None if missing or ambiguous."""
        lowered = name.lower()
        matches = [h for h in self.find(name, limit=50, kind=kind) if os.path.basename(h.path).lower() == lowered]
        return matches[0].path if len(matches) == 1 else None
