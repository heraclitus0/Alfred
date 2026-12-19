"""Alfred's memory as an MCP server (Model Context Protocol, JSON-RPC 2.0 over stdio).

Lets Claude Desktop, Claude Code or any MCP client search what Alfred remembers instead of guessing.

Run:   python -m alfred.mcp_server          (or the `alfred-mcp` command)

Privacy: this is read-mostly and gives clients NO way to open apps, files or sites. What your activity
log reveals (apps, projects, documents) is only shared if you set ALFRED_MCP_SHARE_ACTIVITY=1, because a
cloud model on the other end would read it. Notes, your messages and Alfred's action log are shared by
default; they are the things you asked Alfred to keep.

Nothing is ever written to stdout except protocol messages.
"""
from __future__ import annotations

import json
import os
import sys

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "alfred-memory", "version": "1.0.0"}

TOOLS = [
    {"name": "search_memory",
     "description": "Search what Alfred remembers about the user (notes they asked it to keep, what they told it, "
                    "what Alfred did, and daily activity if sharing is on). Covers the last few days only.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"},
                                                      "limit": {"type": "integer", "minimum": 1, "maximum": 10}},
                     "required": ["query"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "recent_context",
     "description": "The most recent notes and actions Alfred has recorded.",
     "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 20}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "activity_summary",
     "description": "What the user did on this laptop, from Alfred's activity log: today, yesterday or the last week. "
                    "Only available if the user enabled ALFRED_MCP_SHARE_ACTIVITY.",
     "inputSchema": {"type": "object", "properties": {"period": {"type": "string", "enum": ["today", "yesterday", "week"]}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "remember",
     "description": "Save a short note for the user to Alfred's memory (kept 10 days by default, then deleted).",
     "inputSchema": {"type": "object", "properties": {"note": {"type": "string", "maxLength": 500}}, "required": ["note"]},
     "annotations": {"readOnlyHint": False, "destructiveHint": False}},
]


class ToolError(Exception):
    pass


class MemoryServer:
    def __init__(self, context, retriever, share_activity: bool = False) -> None:
        self.context, self.retriever, self.share_activity = context, retriever, share_activity
        if not share_activity:                    # privacy is enforced here, whatever the caller configured
            retriever.include_activity = False

    # ---- tools ------------------------------------------------------------
    def call_tool(self, name: str, args: dict) -> str:
        if not isinstance(args, dict):
            raise ToolError("arguments must be an object")
        if name == "search_memory":
            query = self._text(args, "query")
            hits = self.retriever.search(query, k=self._limit(args, 5, 10))
            return "\n".join(h.line() for h in hits) or f"Nothing in memory matches '{query}'."
        if name == "recent_context":
            items = self.context.recent(self._limit(args, 8, 20), ("action", "note"))
            return "\n".join(f"[{_when(i.ts)}] ({i.kind}) {i.text}" for i in items) or "Nothing recorded yet."
        if name == "activity_summary":
            if not self.share_activity:
                raise ToolError("Activity sharing is off. The user can enable it with ALFRED_MCP_SHARE_ACTIVITY=1.")
            period = args.get("period", "today")
            if period not in ("today", "yesterday", "week"):
                raise ToolError("period must be today, yesterday or week")
            return self.retriever.recall(period)
        if name == "remember":
            note = self._text(args, "note", 500)
            self.context.add("note", note, source="mcp")
            return f"Saved. Alfred keeps it for {self.context.retention_days} days."
        raise ToolError(f"unknown tool '{name}'")

    @staticmethod
    def _text(args: dict, key: str, limit: int = 300) -> str:
        value = args.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ToolError(f"'{key}' is required and must be text")
        return value.strip()[:limit]

    @staticmethod
    def _limit(args: dict, default: int, maximum: int) -> int:
        value = args.get("limit", default)
        return value if isinstance(value, int) and 1 <= value <= maximum else default

    # ---- protocol ---------------------------------------------------------
    def handle(self, message: object) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, -32600, "Invalid request")
        method, mid, params = message.get("method"), message.get("id"), message.get("params") or {}
        notification = "id" not in message
        if not isinstance(method, str):
            return None if notification else _error(mid, -32600, "Invalid request")
        if method == "initialize":
            wanted = params.get("protocolVersion") if isinstance(params, dict) else None
            version = wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            return _ok(mid, {"protocolVersion": version, "capabilities": {"tools": {"listChanged": False}},
                             "serverInfo": SERVER_INFO,
                             "instructions": "Alfred's local memory of the user. Prefer it over guessing."})
        if method == "ping":
            return _ok(mid, {})
        if method == "tools/list":
            tools = [t for t in TOOLS if self.share_activity or t["name"] != "activity_summary"]
            return _ok(mid, {"tools": tools})
        if method == "tools/call":
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return _error(mid, -32602, "Invalid params: 'name' is required")
            try:
                text, is_error = self.call_tool(params["name"], params.get("arguments") or {}), False
            except ToolError as exc:
                text, is_error = str(exc), True
            return _ok(mid, {"content": [{"type": "text", "text": text}], "isError": is_error})
        if notification:                       # notifications/initialized, notifications/cancelled, ...
            return None
        return _error(mid, -32601, f"Method not found: {method}")


def _when(ts: float) -> str:
    import datetime
    return datetime.datetime.fromtimestamp(ts).strftime("%a %d %b %H:%M")


def _ok(mid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def build_server(env: dict | None = None) -> MemoryServer:
    from dotenv import load_dotenv
    from alfred.memory.context_store import ContextStore
    from alfred.memory.rag import Retriever
    from alfred.observer.store import ActivityStore
    from alfred.settings import Settings
    from alfred.storage.db import Database
    load_dotenv()
    env = dict(os.environ if env is None else env)
    settings = Settings.from_env(env)
    share = env.get("ALFRED_MCP_SHARE_ACTIVITY", "0").strip() in ("1", "true", "yes")
    db = Database(settings.db_path)
    db.init()
    context = ContextStore(db, retention_days=settings.context_retention_days)
    retriever = Retriever(context, ActivityStore(db), retention_days=settings.context_retention_days,
                          top_k=settings.rag_top_k, include_activity=share)
    return MemoryServer(context, retriever, share)


def serve(server: MemoryServer, stdin=None, stdout=None) -> None:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            reply = server.handle(json.loads(line))
        except ValueError:
            reply = _error(None, -32700, "Parse error")
        except Exception as exc:                            # never let one bad request end the session
            reply = _error(None, -32603, f"Internal error: {type(exc).__name__}")
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()


def main(argv: list[str] | None = None) -> int:
    serve(build_server())
    return 0


if __name__ == "__main__":                                  # pragma: no cover
    raise SystemExit(main())
