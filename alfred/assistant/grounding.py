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


# Claims about Alfred's own senses or switches. Small models invent these ("the camera is not enabled"), so they are only
# allowed when the records (which include Alfred's real state) actually say something about the camera or microphone.
_SENSE_CLAIM = re.compile(
    r"\bI (?:can|could|am able to|will be able to|do|don't|do not|cannot|can't)\s+(?:actually\s+)?(?:see|hear|watch|recogni[sz]e|read your (?:face|screen|expression|emotion))\b"
    r"|\b(?:camera|microphone|mic|face (?:check|recognition))\s+(?:is|are|isn't|aren't)\s+(?:currently\s+|right now\s+)?(?:not\s+)?(?:enabled|disabled|on|off|working|active|available|connected)\b"
    r"|\bI (?:have|don't have|do not have) (?:access to )?(?:the |your )?(?:camera|microphone|mic|screen)\b", re.I)


_STATE_CLAIM = re.compile(r"\b(camera|microphone|mic)\s+(is|are|isn't|aren't)\s+(?:currently\s+|right now\s+)?((?:not\s+)?)"
                          r"(enabled|disabled|on|off|working|active|available|connected)\b", re.I)
_CAM_ON = re.compile(r"camera and microphone are ON right now", re.I)
_CAM_OFF = re.compile(r"camera is OFF right now", re.I)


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
    state = _STATE_CLAIM.search(answer)
    if state:                                    # "the camera is not enabled": compare with what the camera is really doing
        negated = bool(state.group(3)) or state.group(2).lower().endswith("n't")
        flips = negated != (state.group(4).lower() in ("disabled", "off"))
        says_on = not flips
        if (says_on and _CAM_OFF.search(evidence) and not _CAM_ON.search(evidence)) or \
                (not says_on and _CAM_ON.search(evidence) and not _CAM_OFF.search(evidence)):
            bad.append(f"'{state.group(0)}' (that is not what my camera state says)")
    claim = _SENSE_CLAIM.search(answer)
    if claim and not re.search(r"camera|microphone|face check|face-to-face", evidence, re.I):
        bad.append(f"'{claim.group(0)}' (nothing in my records says what the camera or microphone is doing)")
    seen, out = set(), []
    for item in bad:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def honest_fallback(records: str) -> str:
    return ("I can't back that up from my records, so I won't guess. "
            "Here is what I actually have on record:\n" + (records or "(nothing recorded yet)"))
