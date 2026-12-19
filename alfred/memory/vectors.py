"""Meaning-based search (embeddings) to go with the word-based search in rag.py.

Each remembered item is turned into a list of numbers by a small local embedding model (Ollama, e.g. nomic-embed-text), kept
in a local SQLite file, and compared with the question by cosine similarity. Nothing leaves the laptop. If the embedding
model is not installed or Ollama is down, Alfred quietly uses word search only, so this can only help, never break.

Vectors follow the same retention rule as the memory: any vector whose item is no longer in the memory is deleted.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from alfred.exceptions import LLMError

MAX_DOCS = 1500           # newest items only: keeps a search fast in plain Python


class OllamaEmbedder:
    def __init__(self, model: str, base_url: str = "http://localhost:11434", timeout: float = 20.0,
                 opener: Callable = urllib.request.urlopen, clock: Callable[[], float] = time.monotonic) -> None:
        self.model, self.url, self.timeout, self._open, self._clock = model, base_url.rstrip("/") + "/api/embed", timeout, opener, clock
        self._down_until = 0.0

    @property
    def available(self) -> bool:
        return self._clock() >= self._down_until

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.available:
            raise LLMError("embedding model unavailable (will retry shortly)")
        body = json.dumps({"model": self.model, "input": texts, "keep_alive": "30m"}).encode()
        request = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        try:
            with self._open(request, timeout=self.timeout) as response:
                vectors = json.loads(response.read()).get("embeddings")
        except (urllib.error.URLError, OSError, ValueError) as exc:
            self._down_until = self._clock() + 300.0            # not installed or not running: do not retry for 5 minutes
            raise LLMError(f"embedding model unavailable: {exc}") from exc
        if not vectors or len(vectors) != len(texts):
            self._down_until = self._clock() + 300.0
            raise LLMError("embedding model returned nothing")
        return vectors


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def key(kind: str, text: str) -> str:
    return hashlib.sha1(f"{kind}\n{text}".encode("utf-8")).hexdigest()


class VectorStore:
    def __init__(self, path: Path, embedder) -> None:
        self.path, self.embedder = Path(path), embedder
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._con() as con:
            con.execute("CREATE TABLE IF NOT EXISTS vectors (k TEXT PRIMARY KEY, vec TEXT NOT NULL)")

    def _con(self):
        con = sqlite3.connect(self.path)
        return con

    def rank(self, query: str, docs: list[tuple[str, str]], limit: int = 20) -> list[int]:
        """docs = [(kind, text)]. Returns indexes of the docs, most similar first. Raises LLMError if embedding is unavailable."""
        docs = docs[-MAX_DOCS:] if len(docs) > MAX_DOCS else docs
        offset = 0
        keys = [key(k, t) for k, t in docs]
        with self._lock:
            con = self._con()
            try:
                have = {k: json.loads(v) for k, v in con.execute("SELECT k, vec FROM vectors")}
                missing = [i for i, k in enumerate(keys) if k not in have]
                for start in range(0, len(missing), 32):                       # embed new items in small batches
                    batch = missing[start:start + 32]
                    for i, vec in zip(batch, self.embedder.embed([docs[i][1][:600] for i in batch])):
                        have[keys[i]] = vec
                        con.execute("INSERT OR REPLACE INTO vectors VALUES (?, ?)", (keys[i], json.dumps(vec)))
                live = set(keys)                                                # retention: forget vectors of forgotten items
                gone = [k for k in have if k not in live]
                if gone and len(gone) < 100000:
                    con.executemany("DELETE FROM vectors WHERE k = ?", [(k,) for k in gone])
                con.commit()
            finally:
                con.close()
            q = self.embedder.embed([query[:600]])[0]
        scored = sorted(((cosine(q, have[k]), i + offset) for i, k in enumerate(keys) if k in have), reverse=True)
        return [i for s, i in scored[:limit] if s > 0.3]
