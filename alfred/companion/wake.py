"""Understanding what was said, in plain code (no model): is it for Alfred, and is it goodbye?

Speech recognition often writes the name a little wrong ("Alford", "Alfrid"), so the first word is compared loosely.
"""
from __future__ import annotations

import difflib
import re

GREETINGS = {"hi", "hey", "hello", "hay", "hai", "yo", "ok", "okay", "good", "morning", "evening", "afternoon", "night"}
NAME = "alfred"
ALIASES = {"offered", "allfred", "olfred", "alford", "alfrid", "alfread", "elfred", "alfrad"}   # common mis-hearings


def _is_name(word: str) -> bool:
    word = re.sub(r"[^a-z]", "", word.lower())
    if word in ALIASES:
        return True
    return len(word) >= 5 and difflib.SequenceMatcher(None, word, NAME).ratio() >= 0.8


def wake_remainder(text: str) -> str | None:
    """None if this was not addressed to Alfred. Otherwise what follows the name ('' for a bare 'hi Alfred')."""
    words = text.strip().split()
    i = 0
    while i < len(words) and re.sub(r"[^a-z]", "", words[i].lower()) in GREETINGS and i < 2:
        i += 1
    if i < len(words) and _is_name(words[i]):
        return " ".join(words[i + 1:]).strip(" ,.!?:;-")
    if i + 1 < len(words) and _is_name(words[i] + words[i + 1]):          # "Al Fred", "I'll Fred"
        return " ".join(words[i + 2:]).strip(" ,.!?:;-")
    return None


_BYE = re.compile(r"^\W*(?:(?:ok(?:ay)?|alright|thanks?|thank you)\W+)*(?:alfred\W+)?"
                  r"(?:bye|goodbye|good night|see you|that'?s all|that is all|go to sleep|stop listening|never ?mind)\b", re.I)
_SHUT = re.compile(r"\b(?:close (?:the )?camera|shut ?down alfred|quit alfred|exit alfred|turn off (?:the )?camera|stop the camera)\b", re.I)


def is_goodbye(text: str) -> bool:
    return bool(_BYE.match(text.strip()))


_TEXT = re.compile(r"\b(?:(?:switch|go|change|back) (?:over )?to (?:the )?(?:text|typing|prompt|keyboard)(?: mode)?|text mode|let me type|i(?:'ll| will) type)\b", re.I)
NOISE = {"you", "thank you", "thanks", "thanks for watching", "thank you for watching", "bye", "okay", "ok", "uh", "um", "hmm", "mm", "huh",
         "the", "so", "yeah", "yes", "no", "oh", "ah", "right", "well", "and", "i", "a", "it", "is", "that"}     # Whisper invents these from silence
SINGLE_OK = {"stop", "status", "help", "again", "skip", "today", "brief", "review", "resume", "habits", "suggest", "doctor", "pending", "go"}
REQUEST_STARTS = {"open", "play", "search", "google", "show", "tell", "what", "whats", "who", "when", "where", "why", "how", "can", "could",
                  "would", "will", "do", "does", "did", "is", "are", "remind", "set", "start", "stop", "turn", "close", "click", "press",
                  "go", "find", "make", "write", "explain", "launch", "watch", "put", "switch", "take", "give", "list", "check", "status",
                  "help", "again", "skip", "today", "brief", "review", "resume", "habits", "suggest", "timer", "cancel", "clear", "ask",
                  "remember", "note", "summarise", "summarize", "call", "send", "type", "look", "listen", "read", "increase", "decrease",
                  "lower", "raise", "mute", "unmute", "pause", "continue", "next", "previous", "doctor", "pending", "i", "my"}


def is_noise(text: str) -> bool:
    t = re.sub(r"[^a-z' ]", "", text.lower()).strip()
    if len(t) < 3 or t in NOISE:
        return True
    return len(t.split()) == 1 and t not in SINGLE_OK


def looks_like_request(text: str) -> bool:
    """Is this probably something said TO Alfred (a request or question) rather than talk with someone else in the room?"""
    t = text.strip()
    if t.endswith("?"):
        return True
    words = re.sub(r"[^a-z' ]", "", t.lower()).split()
    if not words:
        return False
    if words[0] in REQUEST_STARTS and words[0] not in ("i", "my") or (words[0] in ("i", "my") and len(words) > 3 and bool(re.search(r"\b(?:want|need|feel|am|remind|wanna)\b", " ".join(words[:3])))):
        return True
    from alfred.assistant.intents import parse_intents
    return bool(parse_intents(t))


def is_text_switch(text: str) -> bool:
    return bool(_TEXT.search(text))


def is_shutdown(text: str) -> bool:
    return bool(_SHUT.search(text))
