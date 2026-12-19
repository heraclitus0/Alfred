import io
import json
import subprocess
import sys

import pytest

from alfred.mcp_server import MemoryServer, PROTOCOL_VERSIONS, build_server, serve
from alfred.memory.context_store import ContextStore
from alfred.memory.rag import Retriever
from alfred.observer.models import Segment
from alfred.observer.store import ActivityStore
from alfred.storage.db import Database


@pytest.fixture
def server(tmp_path):
    db = Database(str(tmp_path / "m.db")); db.init()
    context = ContextStore(db, 10)
    act = ActivityStore(db)
    import time
    now = time.time()
    act.add(Segment(now - 600, now - 60, "code", "c:\\code.exe", "x - main.py"))
    context.add("note", "the demo is on friday")
    return MemoryServer(context, Retriever(context, act), share_activity=False), context, act


def rpc(server, method, params=None, mid=1):
    msg = {"jsonrpc": "2.0", "method": method}
    if mid is not None:
        msg["id"] = mid
    if params is not None:
        msg["params"] = params
    return server.handle(msg)


def test_initialize_negotiates_and_declares_tools(server):
    s = server[0]
    reply = rpc(s, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t"}})
    assert reply["result"]["protocolVersion"] == "2025-03-26" and "tools" in reply["result"]["capabilities"]
    assert rpc(s, "initialize", {"protocolVersion": "1999-01-01"})["result"]["protocolVersion"] == PROTOCOL_VERSIONS[0]
    assert rpc(s, "notifications/initialized", mid=None) is None            # notifications get no reply
    assert rpc(s, "ping")["result"] == {}


def test_tools_list_hides_activity_unless_sharing_is_on(server):
    s, context, act = server
    names = [t["name"] for t in rpc(s, "tools/list")["result"]["tools"]]
    assert names == ["search_memory", "recent_context", "remember"]
    on = MemoryServer(context, Retriever(context, act), share_activity=True)
    assert "activity_summary" in [t["name"] for t in rpc(on, "tools/list")["result"]["tools"]]


def call(server, name, args=None):
    reply = rpc(server, "tools/call", {"name": name, "arguments": args or {}})
    return reply["result"]["content"][0]["text"], reply["result"]["isError"]


def test_search_recent_and_remember(server):
    s = server[0]
    text, err = call(s, "search_memory", {"query": "when is the demo"})
    assert "friday" in text and not err
    assert "Saved" in call(s, "remember", {"note": "buy milk"})[0]
    assert "buy milk" in call(s, "recent_context")[0]
    assert "Nothing in memory" in call(s, "search_memory", {"query": "zebra"})[0]


def test_activity_is_private_by_default_and_available_when_enabled(server):
    s, context, act = server
    text, err = call(s, "activity_summary", {"period": "today"})
    assert err and "ALFRED_MCP_SHARE_ACTIVITY" in text
    assert "Activity" not in call(s, "search_memory", {"query": "code main"})[0]     # and search does not leak it either
    on = MemoryServer(context, Retriever(context, act, include_activity=True), share_activity=True)
    assert "code" in call(on, "activity_summary", {"period": "today"})[0]


def test_bad_input_is_an_error_not_a_crash(server):
    s = server[0]
    assert call(s, "search_memory", {})[1] is True
    assert call(s, "nope")[1] is True
    assert call(s, "activity_summary", {"period": "forever"})[1] is True
    assert rpc(s, "tools/call", {})["error"]["code"] == -32602
    assert rpc(s, "does/not/exist")["error"]["code"] == -32601
    assert s.handle("not an object")["error"]["code"] == -32600
    assert s.handle({"jsonrpc": "1.0", "id": 1, "method": "ping"})["error"]["code"] == -32600


def test_no_tool_can_open_or_change_anything_on_the_laptop(server):
    names = {t["name"] for t in rpc(server[0], "tools/list")["result"]["tools"]}
    assert not any(w in n for n in names for w in ("open", "launch", "run", "delete", "exec"))


def test_stdio_loop_survives_garbage(server):
    out = io.StringIO()
    lines = "\n".join(["{broken", json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"}), ""])
    serve(server[0], io.StringIO(lines), out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert replies[0]["error"]["code"] == -32700 and replies[1] == {"jsonrpc": "2.0", "id": 7, "result": {}}


def test_real_subprocess_speaks_clean_json_on_stdout(tmp_path):
    # a deliberately bare environment, like the one some MCP clients launch servers with
    env = {"ALFRED_DATA_DIR": str(tmp_path), "ALFRED_DB_PATH": str(tmp_path / "s.db"), "ALFRED_BACKEND": "stub",
           "PATH": __import__("os").environ.get("PATH", ""), "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "remember", "arguments": {"note": "hello from mcp"}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "search_memory", "arguments": {"query": "hello mcp"}}}]
    proc = subprocess.run([sys.executable, "-m", "alfred.mcp_server"], input="\n".join(map(json.dumps, msgs)) + "\n",
                          capture_output=True, text=True, env=env, timeout=60)
    replies = [json.loads(line) for line in proc.stdout.splitlines()]            # every stdout line must be JSON
    assert [r["id"] for r in replies] == [1, 2, 3], proc.stderr[-800:]
    assert "hello from mcp" in replies[2]["result"]["content"][0]["text"]


def test_build_server_reads_environment(tmp_path):
    env = {"ALFRED_DB_PATH": str(tmp_path / "e.db"), "ALFRED_DATA_DIR": str(tmp_path), "ALFRED_BACKEND": "stub",
           "ALFRED_MCP_SHARE_ACTIVITY": "1", "ALFRED_CONTEXT_RETENTION_DAYS": "4"}
    server = build_server(env)
    assert server.share_activity and server.context.retention_days == 4
