"""Understands a few direct, typed instructions with plain patterns, no language model involved.

That matters twice: it works when Ollama is down, and text read from windows or files can never
become one of these instructions, because only what the user typed is ever parsed here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from alfred.actions.web.sites import MOODS, SITES


@dataclass(frozen=True)
class Intent:
    kind: str          # open_site | play | play_mood | recent_music | ask_ai | about_self
    arg: str = ""
    extra: str = ""    # prompt text, or "newest"


_POLITE = re.compile(r"^(?:(?:hey|hi|ok|okay)[ ,]+)?(?:alfred[ ,]+)?(?:(?:can|could|would|will) you[ ,]+)?"
                     r"(?:please[ ,]+|pls[ ,]+)?(?:go ahead and )?", re.I)
_TAIL = re.compile(r"[ ,.!?]*(?:for me|please|pls|now|thanks|thank you)?[ ,.!?]*$", re.I)
_AI = r"(claude|chat ?gpt|chatgpt)"
_FILLER = re.compile(r"^(?:the |a |my |some )?(?:(latest|newest|new|recent)\s+)?(?:top\s+)?(?:video|videos|song|songs|trailer)?"
                     r"(?:\s+(?:on|of|about|for|by))?\s*", re.I)


def _clean(text: str) -> str:
    text = _POLITE.sub("", text.strip())
    return _TAIL.sub("", text).strip()


def _ai_name(raw: str) -> str:
    return "claude" if raw.lower() == "claude" else "chatgpt"


def parse_intent(raw: str) -> Intent | None:
    text = _clean(raw)
    low = text.lower()
    if not low:
        return None

    # ---- about Alfred itself (answered from real data, never invented) ----
    if re.search(r"\bwhat (?:more )?modes?\b|\bwhich modes?\b|\bwhat mode\b|\bmodes (?:are|do) (?:there|you)\b", low) \
            or re.search(r"\b(?:what|which) (?:have|did|do) you (?:learn|learnt|learned|observe|observed|notice|noticed|know)",
                         low) \
            or re.search(r"\bwhat can you do\b|\bwhat are you able to do\b|\byour capabilities\b", low) \
            or re.search(r"\bare you in \w+ mode\b|\bwhat do you know about me\b", low):
        return Intent("about_self")

    # ---- Claude / ChatGPT: "open claude and ask <x>", "ask chatgpt <x>", "prompt claude <x>" ----
    m = re.match(rf"^(?:open|launch|start|go to)\s+{_AI}(?:\s+and\s+(?:ask|prompt|tell|say|type|write)\s*(?:it|him)?"
                 rf"(?:\s+(?:to|about|that))?|\s*[:,-]|\s+(?:and\s+)?(?:about|with))?\s*(.*)$", text, re.I)
    if m:
        return Intent("ask_ai", _ai_name(m.group(1)), m.group(2).strip())
    m = re.match(rf"^(?:ask|prompt|tell|message)\s+{_AI}\s*(?:to|about|that|:|,)?\s*(.*)$", text, re.I)
    if m:
        return Intent("ask_ai", _ai_name(m.group(1)), m.group(2).strip())

    # ---- recently played ----
    if re.search(r"\b(?:play|open|resume|start|show)\b.*\bmy\b.*\b(?:recent(?:ly)?(?: played)?|last played|latest|history)\b"
                 r".*\b(?:playlist|music|songs?|played|history)\b", low):
        return Intent("recent_music")

    # ---- mood music ----
    moods = "|".join(sorted(MOODS, key=len, reverse=True))
    m = (re.search(rf"\b(?:play|put on)\s+(?:some\s+|a\s+)?({moods})\s+(?:music|songs?|playlist|mix|vibes?)\b", low)
         or re.search(rf"\b(?:i(?:'m| am)\s+feeling|i\s+feel|i(?:'m| am)|my mood is|mood[: ]+)\s*({moods})\b.*"
                      rf"\b(?:play|music|songs?)\b", low)
         or re.search(rf"\bplay\s+music\s+(?:for|to)\s+(?:a\s+|my\s+)?({moods})\b", low))
    if m:
        return Intent("play_mood", m.group(1))

    # ---- open youtube and play X / play X on youtube / youtube X ----
    m = (re.match(r"^(?:open|launch|go to)\s+(?:youtube|yt)\s+and\s+(?:play|search(?: for)?|find|watch)\s+(.+)$", text, re.I)
         or re.match(r"^(?:youtube|yt)\s+(?:play|search(?: for)?)?\s*(.+)$", text, re.I)
         or re.match(r"^play\s+(.+?)(?:\s+(?:on|in|from)\s+(?:youtube|yt))?$", text, re.I)
         or re.match(r"^watch\s+(.+?)\s+(?:on|in|from)\s+(?:youtube|yt)$", text, re.I))
    if m and not re.fullmatch(r"(?:youtube|yt)", m.group(1).strip(), re.I):
        body = m.group(1).strip()
        parts = _FILLER.match(body)
        newest = bool(parts and parts.group(1))
        query = body[parts.end():].strip() if parts and parts.end() < len(body) else body
        return Intent("play", query or body, "newest" if newest else "")

    # ---- YouTube mentioned anywhere: "in youtube open the top video on X", "X in youtube", "search youtube for X" ----
    if re.search(r"\b(?:youtube|yt)\b", low):
        q = re.sub(r"^(?:i\s+mean|i\s+meant|actually|no|so|and|then)[ ,]+", "", text, flags=re.I)
        q = re.sub(r"\b(?:in|on|from|at|via|using)\s+(?:youtube|yt)\b", " ", q, flags=re.I)
        q = re.sub(r"\b(?:youtube|yt)\b\s*(?:and|then|for)?", " ", q, flags=re.I)
        q = re.sub(r"\s+", " ", q).strip(" ,.")
        verb = re.match(r"^(?:open|play|watch|search(?: for)?|find|look up|show(?: me)?|put on|start|get)\b\s*", q, re.I)
        if verb:
            body = _POLITE.sub("", q[verb.end():]).strip()
            parts = _FILLER.match(body)
            newest = bool(parts and parts.group(1))
            query = body[parts.end():].strip() if parts else body
            query = query or body
            if query and query.lower() not in ("youtube", "yt", "it", "something"):
                return Intent("play", query, "newest" if newest else "")

    # ---- plain "open <site>" ----
    m = re.match(r"^(?:open|launch|go to)\s+(.+)$", text, re.I)
    if m and m.group(1).strip().lower() in SITES:
        return Intent("open_site", m.group(1).strip().lower())
    m = re.match(r"^(?:open|launch|go to)\s+(?:yt)$", text, re.I)
    if m:
        return Intent("open_site", "youtube")
    return None
