import json
import time
from types import SimpleNamespace

import pytest

from alfred.assistant.grounding import unsupported
from alfred.exceptions import LLMError
from alfred.memory.context_store import ContextStore
from alfred.memory.rag import Hit, Retriever
from alfred.memory.selffacts import build_facts
from alfred.memory.vectors import OllamaEmbedder, VectorStore, cosine
from alfred.storage.db import Database

AXES = {"food": ("pizza", "dinner", "lunch", "hungry"), "code": ("python", "bug", "script", "programming")}


class ConceptEmbedder:
    """Stands in for a real embedding model: words about the same thing land on the same axis."""

    def __init__(self):
        self.calls = 0

    def embed(self, texts):
        self.calls += 1
        out = []
        for t in texts:
            low = t.lower()
            out.append([float(sum(w in low for w in words)) + 0.01 for words in AXES.values()])
        return out


class Down:
    def embed(self, texts):
        raise LLMError("down")


def retriever(tmp_path, embedder=None):
    db = Database(tmp_path / "a.db")
    ctx = ContextStore(db, retention_days=10)
    vec = VectorStore(tmp_path / "v.db", embedder) if embedder else None
    return Retriever(ctx, None, retention_days=10, top_k=3, vectors=vec), ctx


def test_meaning_search_finds_what_word_search_cannot(tmp_path):
    emb = ConceptEmbedder()
    r, ctx = retriever(tmp_path, emb)
    ctx.add("note", "ordered pizza on friday")
    ctx.add("note", "fixed a python bug in the script")
    hits = r.search("what did I eat for dinner")                  # no shared words with the note
    assert hits and "pizza" in hits[0].text
    plain, ctx2 = retriever(tmp_path / "x")                      # word search alone has nothing
    ctx2.add("note", "ordered pizza on friday")
    assert plain.search("what did I eat for dinner") == []


def test_vectors_are_cached_and_forgotten_with_the_memory(tmp_path):
    emb = ConceptEmbedder()
    r, ctx = retriever(tmp_path, emb)
    ctx.add("note", "ordered pizza on friday")
    r.search("dinner")
    first = emb.calls
    r.search("dinner")
    assert emb.calls == first + 1                                 # the item was not embedded again, only the question

    def stored():
        import sqlite3
        con = sqlite3.connect(tmp_path / "v.db")
        try:
            return con.execute("SELECT count(*) FROM vectors").fetchone()[0]
        finally:
            con.close()

    assert stored() == 1
    r.vectors.rank("dinner", [("note", "a different item")])      # the pizza note is no longer in the memory (retention)
    assert stored() == 1                                          # its vector was deleted; only the live item's remains
    r.vectors.rank("dinner", [])
    assert stored() == 0


def test_when_embeddings_are_unavailable_word_search_still_works(tmp_path):
    r, ctx = retriever(tmp_path, Down())
    ctx.add("note", "ordered pizza on friday")
    assert "pizza" in r.search("pizza")[0].text


def test_embedder_backs_off_after_a_failure_and_parses_the_reply():
    now = [0.0]

    class Resp:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self.body

    ok = OllamaEmbedder("m", "http://x", opener=lambda req, timeout: Resp(json.dumps({"embeddings": [[1, 0], [0, 1]]}).encode()), clock=lambda: now[0])
    assert ok.embed(["a", "b"]) == [[1, 0], [0, 1]]
    calls = []

    def broken(req, timeout):
        calls.append(1)
        raise OSError("not installed")

    bad = OllamaEmbedder("m", "http://x", opener=broken, clock=lambda: now[0])
    with pytest.raises(LLMError):
        bad.embed(["a"])
    with pytest.raises(LLMError):
        bad.embed(["a"])
    assert len(calls) == 1                                        # it did not hammer a missing model
    now[0] = 400.0
    with pytest.raises(LLMError):
        bad.embed(["a"])
    assert len(calls) == 2
    assert cosine([1, 0], [1, 0]) == 1.0 and cosine([1, 0], [0, 1]) == 0.0 and cosine([0, 0], [1, 1]) == 0.0


def runtime_for_facts(camera_live, enabled=False, enrolled=False):
    from alfred.companion.session import SharedCamera
    owner = SimpleNamespace(camera=SharedCamera() if camera_live else None, enabled=enabled, enrolled=lambda: enrolled)
    parts = {"settings": SimpleNamespace(model="llama3.2:3b", backend="ollama", context_retention_days=10), "owner": owner,
             "voice": SimpleNamespace(speaking=False), "desktop": SimpleNamespace(enabled=True, allowed_apps=lambda: ["netflix"]),
             "browser": SimpleNamespace(enabled=False), "reminders": SimpleNamespace(upcoming=lambda: [])}
    return SimpleNamespace(registry=SimpleNamespace(has=lambda n: n in parts, get=lambda n: parts[n]))


def test_facts_about_alfred_reflect_the_real_state():
    text = " ".join(h.text for h in build_facts(runtime_for_facts(False)))
    assert "camera is OFF right now" in text and "No face is enrolled" in text and "netflix" in text
    assert "CANNOT" in text and "facial expression" in text
    live = " ".join(h.text for h in build_facts(runtime_for_facts(True, enabled=True, enrolled=True)))
    assert "camera and microphone are ON right now" in live and "Face check is ON" in live


def test_questions_about_alfred_are_shown_its_real_state_first(tmp_path):
    r, ctx = retriever(tmp_path)
    r.extra = lambda: build_facts(runtime_for_facts(False))
    out = r.records("can you see me?")
    assert "[about Alfred, true now]" in out and "camera is OFF right now" in out
    assert "[about Alfred" not in r.records("how long did i spend in excel")


def test_invented_claims_about_the_camera_are_caught_but_true_ones_pass():
    on = "[about Alfred, true now] The camera and microphone are ON right now (face-to-face window open)."
    off = "[about Alfred, true now] The camera is OFF right now."
    assert unsupported("The camera is not enabled.", on) and unsupported("The camera is on.", off)
    assert not unsupported("The camera is currently on.", on) and not unsupported("The camera is off right now.", off)
    assert unsupported("I can see you through the camera.", "nothing here") and not unsupported("I can see you.", on)
    assert not unsupported("Hello! How can I help?", "")


def test_hit_line_for_facts():
    assert Hit(time.time(), "self", "x").line().startswith("[about Alfred, true now]")
