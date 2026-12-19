"""Alfred's sense of how you are doing, from two honest sources: the words you type, and your activity pattern
(very late nights, hours with no break). It does NOT claim to read feelings from your face: expression-reading
is unreliable, so Alfred does not pretend to.

Nothing here is stored. A mood guess lives for one reply, is shown to the model only as a hint that may be wrong,
and is only ever used to be gentler or to OFFER something (a calmer playlist). It never acts on its own.
"""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass

from alfred.assistant import analytics

LEXICON: dict[str, tuple[str, ...]] = {
    "stressed": ("stressed", "stress", "overwhelmed", "swamped", "burnt out", "burned out", "burnout", "deadline", "too much to do",
                 "under pressure"),
    "anxious": ("anxious", "worried", "nervous", "panicking", "panic", "scared", "afraid", "on edge"),
    "sad": ("sad", "down", "lonely", "miserable", "unhappy", "heartbroken", "crying", "upset", "low"),
    "tired": ("tired", "exhausted", "sleepy", "drained", "worn out", "no energy", "fatigued"),
    "angry": ("angry", "furious", "annoyed", "irritated", "frustrated", "fed up", "pissed"),
    "happy": ("happy", "excited", "great news", "amazing", "thrilled", "so good", "celebrating", "yay"),
    "bored": ("bored", "boring", "nothing to do"),
}
_INTENSIFIERS = ("so", "very", "really", "extremely", "super", "completely", "totally", "absolutely")
_NEGATORS = ("not", "no", "never", "n't", "hardly", "isn't", "aren't", "wasn't", "don't", "didn't")

# what Alfred may OFFER (never does by itself): label -> (words to the user, mood playlist key in sites.MOODS)
OFFERS = {
    "stressed": ("That sounds like a lot. Want some calm music while you work through it?", "calm"),
    "anxious": ("That sounds uncomfortable. Want something calming on?", "calm"),
    "sad": ("I'm sorry you're feeling low. Want something comforting on, or would you rather just talk?", "comforting"),
    "tired": ("You sound worn out. Want something soft on, and maybe a proper break?", "sleep"),
    "angry": ("That sounds frustrating. Want something to help you cool down?", "calm"),
    "happy": ("Nice, glad to hear it! Want a happy mix?", "happy"),
    "bored": ("Want something with some energy to shake it up?", "energetic"),
}


@dataclass(frozen=True)
class Mood:
    label: str
    confidence: float
    evidence: tuple[str, ...]


def read(text: str) -> Mood | None:
    """The strongest mood the words suggest, or None. Negations ('not sad') cancel a match."""
    low = " " + re.sub(r"[^a-z' ]+", " ", text.lower()) + " "
    best: Mood | None = None
    for label, words in LEXICON.items():
        hits = []
        for word in words:
            for m in re.finditer(rf"(?<![a-z]){re.escape(word)}(?![a-z])", low):
                before = low[max(0, m.start() - 22):m.start()].split()[-3:]
                if any(n in before or any(b.endswith(n) for b in before) for n in _NEGATORS):
                    continue
                hits.append((word, bool(before and before[-1] in _INTENSIFIERS)))
        if hits:
            confidence = min(0.95, 0.55 + 0.2 * (len(hits) - 1) + (0.15 if any(i for _, i in hits) else 0.0))
            mood = Mood(label, round(confidence, 2), tuple(w for w, _ in hits))
            if best is None or mood.confidence > best.confidence:
                best = mood
    return best if best and best.confidence >= 0.5 else None


_FEELING = re.compile(r"^(?:i(?:'m| am| feel| have been feeling|'ve been feeling| am feeling| feel so)|feeling|im|so)\b", re.I)
_ACTIONY = re.compile(r"\b(?:play|open|search|google|remember|navigate|launch|watch)\b", re.I)


def is_feeling_statement(text: str) -> Mood | None:
    """'i feel so stressed', 'i'm tired' (a statement about oneself), not a command or a question."""
    text = text.strip()
    if not text or text.endswith("?") or len(text.split()) > 16 or _ACTIONY.search(text) or not _FEELING.match(text):
        return None
    return read(text)


# ---- the one place Alfred must never improvise --------------------------------
_CRISIS = re.compile(
    r"\b(?:kill(?:ing)? myself|suicid(?:e|al)|end(?:ing)? my (?:own )?life|want(?:ed)? to die|wish i (?:was|were) dead|"
    r"don'?t want to (?:live|be alive|be here anymore)|hurt(?:ing)? myself|self[- ]?harm|better off (?:dead|without me))\b", re.I)

CRISIS_MESSAGE = (
    "I'm really glad you told me. I'm a program on your laptop, so I can't be what you need right now, "
    "but a real person can.\n"
    "Please reach out to someone now: a friend or family member, even just to sit with you.\n"
    "If you might act on these thoughts or you're in danger, call 112 (India's emergency number) now. "
    "You can also call Tele-MANAS, India's free 24/7 mental health helpline, on 14416. "
    "If you're somewhere else, tell me where and I'll help find the right number.\n"
    "I'm here too. You don't have to be okay for me to stay.")


def is_crisis(text: str) -> bool:
    return bool(_CRISIS.search(text))


# ---- from your activity, never from the camera ---------------------------------
def behaviour_notes(segments, now: float) -> list[str]:
    day_start = datetime.datetime.combine(datetime.date.fromtimestamp(now), datetime.time.min).timestamp()
    notes: list[str] = []
    night = 0.0
    for back in (0, 1):
        start = day_start - back * 86400
        night += analytics.total_seconds(segments, start + 1 * 3600, start + 5 * 3600)
    if night >= 30 * 60:
        notes.append(f"You were active for {analytics.fmt_duration(night)} between 1am and 5am in the last two nights.")
    longest = max(analytics.sessions(segments, now - 86400, now), key=lambda s: s.duration, default=None)
    if longest and longest.duration >= 3 * 3600:
        notes.append(f"Your longest stretch without a real break was {analytics.fmt_duration(longest.duration)} "
                     f"({', '.join(longest.apps[:3])}). A short walk would help.")
    today = analytics.total_seconds(segments, day_start, now)
    if today >= 9 * 3600:
        notes.append(f"You have been active {analytics.fmt_duration(today)} today already.")
    return notes
