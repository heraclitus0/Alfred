"""Checks an answer against the records it was supposed to come from.

A small local model will happily say "you spent 30 minutes on 'Budget Review'" when nothing like that
exists. This finds the specific claims that can be checked, durations and quoted or "called X" names,
and reports the ones that appear nowhere in the records, tool results or the user's own words.
"""
from __future__ import annotations

import re

_DUR = re.compile(
    r"(?<![\w.])(?:(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)(?![a-z])(?:\s*(?:and\s*)?(\d{1,2})\s*(?:minutes?|mins?|m)(?![a-z]))?"
    r"|(\d+)\s*(?:minutes?|mins?|m)(?![a-z]))", re.I)
_QUOTED = re.compile(r"(?<![\w])['\"\u201c\u2018]([A-Za-z0-9][^'\"\u201c\u201d\u2018\u2019]{2,58}?)['\"\u201d\u2019](?![\w])")
_CALLED = re.compile(r"\b(?:called|named|titled)\s+([A-Z][\w-]*(?:\s+[A-Z][\w-]*){0,4})")


def durations(text: str) -> list[float]:
    """Every duration mentioned, in minutes ('1h05m', '30 minutes', '2.5 hours')."""
    found = []
    for m in _DUR.finditer(text):
        if m.group(1) is not None:
            found.append(float(m.group(1)) * 60 + (int(m.group(2)) if m.group(2) else 0))
        else:
            found.append(float(m.group(3)))
    return found


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower())


def unsupported(answer: str, evidence: str) -> list[str]:
    """Claims in `answer` that nothing in `evidence` backs up. Empty list = nothing wrong was found."""
    bad: list[str] = []
    known = durations(evidence)
    for m in _DUR.finditer(answer):
        minutes = (float(m.group(1)) * 60 + (int(m.group(2)) if m.group(2) else 0)) if m.group(1) is not None \
            else float(m.group(3))
        if not any(abs(minutes - k) <= max(2.0, 0.1 * k) for k in known):
            bad.append(m.group(0).strip())
    haystack = _norm(evidence)
    names = [m.group(1) for m in _QUOTED.finditer(answer)] + [m.group(1) for m in _CALLED.finditer(answer)]
    for name in names:
        if _norm(name).strip(" .") not in haystack:
            bad.append(f"'{name}'")
    seen, out = set(), []
    for item in bad:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def honest_fallback(records: str) -> str:
    return ("I can't back that up from my records, so I won't guess. "
            "Here is what I actually have on record:\n" + (records or "(nothing recorded yet)"))
