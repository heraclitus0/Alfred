"""Tools the assistant may call. All read-only, except propose_open, which only queues a request."""
from __future__ import annotations

import datetime
import os
import time
from typing import Callable

from alfred.assistant import analytics
from alfred.assistant.contexts import extract_context
from alfred.assistant.periods import parse_period
from alfred.exceptions import AlfredError

MAX_RESULT_CHARS = 2000

# name -> (description shown to the model)
TOOL_DOCS = {
    "current_time": "{} - the current date, time and weekday.",
    "search_memory": '{"query": "..."} - find things the user told you, what you did for them, or past activity (last 10 days).',
    "time_by_app": '{"period": "today|yesterday|last_7_days|this_week|last_week"} - time spent per app.',
    "time_by_project": '{"period": "..."} - time spent per project, document or web page.',
    "timeline": '{"period": "..."} - work sessions with start, end and apps.',
    "recent_work": '{"limit": 5} - the most recent projects/documents/pages you worked on.',
    "find_files": '{"query": "words in the file or folder name"} - search your chosen folders by name only.',
    "list_apps": "{} - the apps Alfred has seen you use (the only ones it can open).",
    "propose_app": '{"app": "<name from list_apps>"} - ask the user to approve opening an app. Nothing opens '
                   "until they say go.",
    "propose_open": '{"path": "<path from find_files>", "app": "<optional app name>"} - ask the user to '
                    "approve opening a file or folder. Nothing opens until they say go.",
}


class ToolBox:
    def __init__(self, store, files, launcher, queue, guard, clock: Callable[[], float] = time.time,
                 lookback_days: int = 31, retriever=None) -> None:
        self.retriever = retriever
        self.store, self.files, self.launcher = store, files, launcher
        self.queue, self.guard, self.clock = queue, guard, clock
        self.lookback_days = lookback_days
        self.created_proposals: list[int] = []

    # ---- dispatcher -------------------------------------------------------
    def describe(self) -> str:
        return "\n".join(f"- {name}: {doc}" for name, doc in TOOL_DOCS.items())

    def call(self, name: str, args: dict | None) -> str:
        args = args if isinstance(args, dict) else {}
        handler = getattr(self, f"tool_{name}", None) if name in TOOL_DOCS else None
        if handler is None:
            return f"error: unknown tool '{name}'. Available: {', '.join(TOOL_DOCS)}."
        try:
            return handler(args)[:MAX_RESULT_CHARS]
        except AlfredError as exc:
            return f"error: {exc}"

    # ---- helpers ----------------------------------------------------------
    def _segments(self):
        return self.store.since(self.clock() - self.lookback_days * 86400)

    @staticmethod
    def _str(args: dict, key: str, default: str = "", max_len: int = 200) -> str:
        value = args.get(key, default)
        if not isinstance(value, str):
            raise AlfredError(f"'{key}' must be text.")
        return value.strip()[:max_len]

    # ---- tools ------------------------------------------------------------
    def tool_current_time(self, args: dict) -> str:
        return datetime.datetime.fromtimestamp(self.clock()).strftime("%A %d %B %Y, %H:%M")

    def tool_search_memory(self, args: dict) -> str:
        query = self._str(args, "query", max_len=120)
        if not query:
            raise AlfredError("'query' is required.")
        if self.retriever is None:
            return "Memory is not available."
        hits = self.retriever.search(query, k=6)
        if not hits:
            return f"Nothing in memory matches '{query}'."
        return "\n".join(h.line() for h in hits)

    def tool_time_by_app(self, args: dict) -> str:
        start, end, label = parse_period(self._str(args, "period", "today"), self.clock())
        totals = analytics.time_by_app(self._segments(), start, end)
        if not totals:
            return f"No activity recorded for {label}."
        rows = sorted(totals.items(), key=lambda kv: -kv[1])[:10]
        return f"Time per app for {label}:\n" + "\n".join(f"{a}: {analytics.fmt_duration(s)}" for a, s in rows)

    def tool_time_by_project(self, args: dict) -> str:
        start, end, label = parse_period(self._str(args, "period", "today"), self.clock())
        totals = analytics.time_by_context(self._segments(), start, end)
        if not totals:
            return f"No projects or documents could be identified for {label} (window titles may be off)."
        rows = sorted(totals.items(), key=lambda kv: -kv[1])[:10]
        return f"Time per project/document/page for {label}:\n" + "\n".join(
            f"{c}: {analytics.fmt_duration(s)}" for c, s in rows)

    def tool_timeline(self, args: dict) -> str:
        start, end, label = parse_period(self._str(args, "period", "today"), self.clock())
        found = analytics.sessions(self._segments(), start, end)
        if not found:
            return f"No work sessions recorded for {label}."
        fmt = lambda t: datetime.datetime.fromtimestamp(t).strftime("%a %H:%M")
        return f"Work sessions for {label}:\n" + "\n".join(
            f"{fmt(s.start)}-{fmt(s.end)} ({analytics.fmt_duration(s.duration)}): {', '.join(s.apps[:5])}"
            for s in found[-15:])

    def tool_recent_work(self, args: dict) -> str:
        limit = args.get("limit", 5)
        limit = limit if isinstance(limit, int) and 1 <= limit <= 20 else 5
        seen: dict = {}
        for seg in sorted(self._segments(), key=lambda s: -s.end):
            ctx = extract_context(seg.app, seg.title)
            if ctx and ctx not in seen:
                seen[ctx] = seg.end
            if len(seen) >= limit:
                break
        if not seen:
            return "No projects or documents could be identified recently."
        now = self.clock()
        return "\n".join(f"{c} (last seen {analytics.fmt_duration(now - t)} ago)" for c, t in seen.items())

    def tool_find_files(self, args: dict) -> str:
        self.guard.check("file_search")
        query = self._str(args, "query", max_len=100)
        if not query:
            raise AlfredError("'query' is required.")
        if not self.files.roots:
            return "No folders are configured for file search (set ALFRED_FILE_ROOTS)."
        hits = self.files.find(query, limit=8)
        if not hits:
            return f"No files or folders matching '{query}'."
        return "\n".join(f"{h.kind}: {h.path}" for h in hits)

    def tool_list_apps(self, args: dict) -> str:
        apps = self.launcher.known_apps()
        return ", ".join(apps[:60]) if apps else "No apps seen yet."

    def tool_propose_app(self, args: dict) -> str:
        app = self._str(args, "app", max_len=60).lower()
        if not app:
            raise AlfredError("'app' is required.")
        self.launcher.resolve(app)           # raises unless Alfred has seen it in use

        def run() -> str:
            self.launcher.launch(app, "assistant")
            return f"Opened {app}."

        pid = self.queue.propose(f"open the app {app}", run)
        self.created_proposals.append(pid)
        return f"Queued as action {pid}. It only happens if the user says 'go {pid}'."

    def queue_open(self, path: str, app: str | None = None) -> int:
        """Queue 'open this path' for the user's approval. Nothing opens until they say go."""
        if not path or not self.files.allowed(path) or not os.path.exists(path):
            raise AlfredError("That path is not in your allowed folders or does not exist. Use find_files first.")
        if app:
            self.launcher.resolve(app)   # raises if the app was never seen in use

        def run() -> str:
            self.launcher.open_path(path, app, approved=True)
            return f"Opened {path}" + (f" with {app}." if app else ".")

        pid = self.queue.propose(f"open {path}" + (f" with {app}" if app else ""), run)
        self.created_proposals.append(pid)
        return pid

    def tool_propose_open(self, args: dict) -> str:
        pid = self.queue_open(self._str(args, "path", max_len=500), self._str(args, "app", max_len=60) or None)
        return f"Queued as action {pid}. It only happens if the user says 'go {pid}'."
