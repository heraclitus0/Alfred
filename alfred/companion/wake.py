"""Understanding what was said, in plain code (no model): is it for Alfred, and is it goodbye?

Speech recognition often writes the name a little wrong ("Alford", "Alfrid"), so the first word is compared loosely.
"""
from __future__ import annotations

import difflib
import re

GREETINGS = {"hi", "hey", "hello", "hay", "hai", "yo", "ok", "okay", "good", "morning", "evening", "afternoon", "night"}
NAME = "alfred"


def _is_name(word: str) -> bool:
    word = re.sub(r"[^a-z]", "", word.lower())
    return len(word) >= 5 and difflib.SequenceMatcher(None, word, NAME).ratio() >= 0.8


def wake_remainder(text: str) -> str | None:
    """None if this was not addressed to Alfred. Otherwise what follows the name ('' for a bare 'hi Alfred')."""
    words = text.strip().split()
    i = 0
    while i < len(words) and re.sub(r"[^a-z]", "", words[i].lower()) in GREETINGS and i < 2:
        i += 1
    if i < len(words) and _is_name(words[i]):
        return " ".join(words[i + 1:]).strip(" ,.!?:;-")
    return None


_BYE = re.compile(r"^\W*(?:(?:ok(?:ay)?|alright|thanks?|thank you)\W+)*(?:alfred\W+)?"
                  r"(?:bye|goodbye|good night|see you|that'?s all|that is all|go to sleep|stop listening|never ?mind)\b", re.I)
_SHUT = re.compile(r"\b(?:close (?:the )?camera|shut ?down alfred|quit alfred|exit alfred|turn off (?:the )?camera|stop the camera)\b", re.I)


def is_goodbye(text: str) -> bool:
    return bool(_BYE.match(text.strip()))


def is_shutdown(text: str) -> bool:
    return bool(_SHUT.search(text))
