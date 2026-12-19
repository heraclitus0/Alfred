"""Retrieval over Alfred's own records, so answers come from facts instead of guesses.

Nothing here calls a model or needs a download: it ranks remembered items with BM25 (word matching) and
a gentle preference for recent ones. The records it searches are:

  * your notes, your messages, and what Alfred did (the context store, 10 days)
  * one digest per day built from the activity log: apps, projects and documents, with durations

Answers Alfred gave earlier are NOT searched: only verified facts feed later answers, so a mistake can
never repeat itself as a "memory".
"""
from __future__ import annotations

import datetime
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Callable

from alfred.assistant import analytics

_STOP = set("a an the and or of to in on at is are was were be been i me my you your it its this that these those do did "
            "does done have has had with for from by as about what which who whom how when where why can could would "
            "should will just tell more please ok okay go".split())
_WORD = re.compile(r"[a-z0-9]+")
_ABOUT_ME = re.compile(r"\b(you|your|yourself|alfred|camera|microphone|mic|see|hear|face|voice|able|capable|enabled|disabled)\b")


def tokens(text: str) -> list[str]:
    out = []
    for w in _WORD.findall(text.lower()):
        if w in _STOP or len(w) < 2:
            continue
        for suffix in ("ing", "ed", "es", "s"):
            if len(w) > len(suffix) + 3 and w.endswith(suffix):
                w = w[: -len(suffix)]
                break
        out.append(w)
    return out


@dataclass(frozen=True)
class Hit:
    ts: float
    kind: str          # user | action | note | activity
    text: str
    score: float = 0.0

    def line(self, now: float | None = None) -> str:
        if self.kind == "self":
            return f"[about Alfred, true now] {self.text}"
        when = datetime.datetime.fromtimestamp(self.ts).strftime("%a %d %b %H:%M")
        return f"[{when}] {self.text}" if self.kind != "activity" else self.text


def day_digest(segments, day: datetime.date, now: float) -> str | None:
    start = datetime.datetime.combine(day, datetime.time.min).timestamp()
    end = start + 86400
    apps = analytics.time_by_app(segments, start, end)
    if not apps:
        return None
    today = datetime.date.fromtimestamp(now)
    rel = {0: "today", 1: "yesterday"}.get((today - day).days, "")
    label = f"{rel} ({day.strftime('%a %d %b')})" if rel else day.strftime("%a %d %b")
    top = sorted(apps.items(), key=lambda kv: -kv[1])[:6]
    text = f"Activity {label}: " + ", ".join(f"{a} {analytics.fmt_duration(s)}" for a, s in top)
    ctx = analytics.time_by_context(segments, start, end)
    if ctx:
        best = sorted(ctx.items(), key=lambda kv: -kv[1])[:5]
        text += ". Projects/documents/pages: " + ", ".join(f"{c.name} ({c.kind}) {analytics.fmt_duration(s)}" for c, s in best)
    first = min(s.start for s in segments if start <= s.start < end)
    last = max(s.end for s in segments if start <= s.start < end)
    text += f". Active from {datetime.datetime.fromtimestamp(first):%H:%M} to {datetime.datetime.fromtimestamp(last):%H:%M}."
    return text


class Retriever:
    def __init__(self, context, activity=None, retention_days: int = 10, top_k: int = 5,
                 clock: Callable[[], float] = time.time, half_life_days: float = 5.0,
                 include_activity: bool = True, extra: Callable[[], list[Hit]] | None = None, vectors=None) -> None:
        self.context, self.activity, self.retention_days, self.top_k = context, activity, retention_days, top_k
        self.clock, self.half_life, self.include_activity = clock, half_life_days, include_activity
        self.extra, self.vectors = extra, vectors        # extra: facts about Alfred itself; vectors: meaning-based search

    # ---- the corpus -------------------------------------------------------
    def digests(self, days_back: int | None = None) -> list[Hit]:
        if self.activity is None or not self.include_activity:
            return []
        now = self.clock()
        days = min(days_back if days_back is not None else self.retention_days, self.retention_days)
        segments = self.activity.since(now - (days + 1) * 86400)
        today = datetime.date.fromtimestamp(now)
        hits = []
        for back in range(days, -1, -1):
            day = today - datetime.timedelta(days=back)
            text = day_digest(segments, day, now)
            if text:
                hits.append(Hit(datetime.datetime.combine(day, datetime.time(12)).timestamp(), "activity", text))
        return hits

    def corpus(self) -> list[Hit]:
        items = [Hit(i.ts, i.kind, i.text) for i in self.context.since(0.0, ("user", "action", "note"))]
        facts: list[Hit] = []
        if self.extra is not None:
            try:
                facts = list(self.extra())
            except Exception:
                facts = []                                   # a failing fact source must never break answering
        return items + self.digests() + facts

    # ---- ranking ----------------------------------------------------------
    def search(self, query: str, k: int | None = None) -> list[Hit]:
        q = tokens(query)
        docs = self.corpus()
        if not q or not docs:
            return []
        toks = [tokens(d.text) for d in docs]
        avg = sum(len(t) for t in toks) / len(toks) or 1.0
        df = Counter(w for t in toks for w in set(t))
        n, now, scored = len(docs), self.clock(), []
        for doc, t in zip(docs, toks):
            tf = Counter(t)
            score = 0.0
            for w in set(q):
                if tf[w]:
                    idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                    score += idf * tf[w] * 2.5 / (tf[w] + 1.5 * (0.25 + 0.75 * len(t) / avg))
            if score > 0:
                age_days = max(0.0, (now - doc.ts) / 86400)
                score *= 0.5 + 0.5 * 0.5 ** (age_days / self.half_life)
                scored.append(Hit(doc.ts, doc.kind, doc.text, round(score, 4)))
        scored.sort(key=lambda h: (-h.score, -h.ts))
        limit = k or self.top_k
        if self.vectors is None:
            return scored[:limit]
        try:                                                  # meaning-based ranking, fused with the word-based one
            order = self.vectors.rank(query, [(d.kind, d.text) for d in docs])
        except Exception:
            return scored[:limit]
        fused: dict[int, float] = {}
        index = {(d.kind, d.text): i for i, d in enumerate(docs)}
        for rank, hit in enumerate(scored[:20]):
            fused[index[(hit.kind, hit.text)]] = fused.get(index[(hit.kind, hit.text)], 0.0) + 1 / (60 + rank)
        for rank, i in enumerate(order):
            fused[i] = fused.get(i, 0.0) + 1 / (60 + rank)
        best = sorted(fused, key=lambda i: (-fused[i], -docs[i].ts))[:limit]
        return [Hit(docs[i].ts, docs[i].kind, docs[i].text, round(fused[i] * 100, 4)) for i in best]

    def recall(self, period: str) -> str:
        """Plain facts for 'what did I do today/yesterday/this week', with no model involved."""
        now = self.clock()
        today = datetime.date.fromtimestamp(now)
        span = {"today": 0, "yesterday": 1, "week": 6}[period]
        days = [today - datetime.timedelta(days=span)] if period != "week" else \
            [today - datetime.timedelta(days=n) for n in range(6, -1, -1)]
        segments = self.activity.since(now - (span + 2) * 86400) if self.activity is not None else []
        lines = []
        for day in days:
            digest = day_digest(segments, day, now) if self.include_activity else None
            if digest:
                lines.append(digest)
            start = datetime.datetime.combine(day, datetime.time.min).timestamp()
            for item in self.context.since(start, ("action", "note")):
                if item.ts < start + 86400:
                    lines.append(Hit(item.ts, item.kind, item.text).line(now))
        label = {"today": "today", "yesterday": "yesterday", "week": "the last 7 days"}[period]
        return "\n".join(lines) if lines else f"I have nothing recorded for {label} (records are kept {self.retention_days} days)."

    # ---- what the model is shown -----------------------------------------
    def records(self, question: str, max_chars: int = 1800) -> str:
        """A compact block of real records for one question: today and yesterday, recent actions and notes,
        and whatever matches the question. Every line is a fact from this laptop."""
        now = self.clock()
        lines: list[str] = []
        seen: set[str] = set()

        def add(hit: Hit) -> None:
            line = hit.line(now)
            if line not in seen:
                seen.add(line)
                lines.append(line)

        if _ABOUT_ME.search(question.lower()) and self.extra is not None:
            try:                                              # a question about Alfred itself: its real state comes first
                for fact in self.extra():
                    add(fact)
            except Exception:
                pass
        for d in self.digests(days_back=1):
            add(d)
        for hit in self.search(question):
            add(hit)
        for item in self.context.recent(6, ("action", "note")):
            add(Hit(item.ts, item.kind, item.text))
        text = "\n".join(lines) or "(nothing recorded yet)"
        return text if len(text) <= max_chars else text[:max_chars].rsplit("\n", 1)[0]
