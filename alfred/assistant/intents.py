"""Understands a few direct, typed instructions with plain patterns, no language model involved.

That matters twice: it works when Ollama is down, and text read from windows or files can never
become one of these instructions, because only what the user typed is ever parsed here.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from alfred.actions.web.sites import ALIASES, MOODS, SEARCH_URLS, SITES
from alfred.mood.reader import is_crisis, is_feeling_statement


@dataclass(frozen=True)
class Intent:
    kind: str          # open_site | play | play_mood | recent_music | ask_ai | about_self | search | need_query
    #       | open_any | list_apps | shortcut_add | shortcut_remove | remember | recall
    #       | play_on | play_in_app | netflix_top | desktop_click | see_me | remind | reminders_list | reminders_clear
    arg: str = ""
    extra: str = ""    # prompt text, or "newest"


_POLITE = re.compile(r"^(?:(?:hey|hi|ok|okay)[ ,]+)?(?:alfred[ ,]+)?(?:(?:can|could|would|will) you[ ,]+)?"
                     r"(?:please[ ,]+|pls[ ,]+)?(?:go ahead and )?", re.I)
_TAIL = re.compile(r"[ ,.!?]*(?:for me|please|pls|now|thanks|thank you)?[ ,.!?]*$", re.I)
_AI = r"(claude|chat ?gpt|chatgpt)"
_FILLER = re.compile(r"^(?:the |a |my |some )?(?:(latest|newest|new|recent)\s+)?(?:top\s+)?(?:video|videos|song|songs|trailer)?"
                     r"(?:\s+(?:on|of|about|for|by))?\s*", re.I)


def _fix_youtube_typos(text: str) -> str:
    def fix(m: re.Match) -> str:
        word = m.group(0)
        if word.lower() in ("youtube", "youtuber", "youtubers") or len(word) < 5:
            return word
        return "youtube" if difflib.SequenceMatcher(None, word.lower(), "youtube").ratio() >= 0.8 else word
    return re.sub(r"[A-Za-z]+", fix, text)


def _clean(text: str) -> str:
    text = _fix_youtube_typos(text)
    text = _POLITE.sub("", text.strip())
    return _TAIL.sub("", _TAIL.sub("", text)).strip()


def _ai_name(raw: str) -> str:
    return "claude" if raw.lower() == "claude" else "chatgpt"


def parse_intent(raw: str) -> Intent | None:
    text = _clean(raw)
    low = text.lower()
    if not low:
        return None

    # ---- someone who may be in danger: always first, always the same careful reply, never the model ----
    if is_crisis(low):
        return Intent("crisis")

    # ---- reminders and timers: understood by plain code ----
    from alfred.assistant.reminders import CLEAR, LIST, is_reminder_request
    stripped = raw.strip().strip(" .!?")
    if LIST.match(stripped):
        return Intent("reminders_list")
    if CLEAR.match(stripped):
        return Intent("reminders_clear")
    if is_reminder_request(stripped):
        return Intent("remind", stripped)

    # ---- "can you see me?": answered from real camera state, never by the model ----
    if re.fullmatch(r"(?:alfred[, ]+)?(?:can|do|could) you (?:actually )?(?:see|hear) me(?: (?:now|right now|properly))?\??|"
                    r"(?:are you able to see me|am i visible|do you see me|what do you see|can you see my face|is the camera (?:on|working))\??",
                    raw.strip().lower().strip(" .!"), re.I):
        return Intent("see_me", "hear" if " hear " in f" {raw.lower()} " else "see")

    # ---- how you are doing (from your activity) and how you say you feel (your words) ----
    if re.fullmatch(r"(?:how am i doing|how have i been(?: doing)?|am i overworking(?: myself)?|check on me|check[- ]?in)\??", low):
        return Intent("checkin")
    mood = is_feeling_statement(text)
    if mood:
        return Intent("feeling", mood.label, text)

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

    # ---- click/press a named button inside an app on your desktop: "click play in spotify" ----
    m = re.match(r"^(?:click|press|tap|hit)\s+(?:on\s+)?(?:the\s+)?(.+?)\s+(?:in|on|inside)\s+(?:the\s+)?(.+?)(?:\s+app)?$", text, re.I)
    if m and m.group(1).lower() not in _VAGUE:
        return Intent("desktop_click", m.group(2).strip().lower(), m.group(1).strip())

    # ---- play X on Netflix / Spotify (never YouTube): "play top 1 movie in india in netflix" ----
    m = re.match(r"^(?:play|watch|put on)\s+(.+?)\s+(?:on|in|from|via|using)\s+(?:the\s+)?(netflix|spotify)(\s+app)?$", text, re.I)
    if m:
        service, query, in_app = m.group(2).lower(), m.group(1).strip(), bool(m.group(3))
        top = re.match(r"^(?:the\s+)?(?:top|best|#?1)\s*(?:\d+|ten)?\s*(movie|film|show|series)s?\s+(?:in|of|for|from)\s+(?:the\s+)?([a-z][a-z ]*)$", query, re.I)
        if top and service == "netflix":
            return Intent("netflix_top", top.group(2).strip().lower(), "movie" if top.group(1).lower() in ("movie", "film") else "show")
        return Intent("play_in_app" if in_app else "play_on", service, query)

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
        if (query or body).lower() in _VAGUE:
            return Intent("need_query", "youtube", "newest" if newest else "")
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
            if body:                       # 'open youtube' alone is a plain site open, handled below
                parts = _FILLER.match(body)
                newest = bool(parts and parts.group(1))
                query = body[parts.end():].strip() if parts else body
                if query and query.lower() not in _VAGUE:
                    return Intent("play", query, "newest" if newest else "")
                return Intent("need_query", "youtube", "newest" if newest else "")

    # ---- searches on a few fixed sites ----
    sites = "|".join(SEARCH_URLS)
    m = (re.match(rf"^(?:search|look up|find)\s+(?:on\s+)?({sites})\s+(?:for\s+)?(.+)$", text, re.I)
         or re.match(rf"^({sites})\s+(?:for\s+)?(.+)$", text, re.I))
    if m and m.group(1).lower() in SEARCH_URLS and m.group(1).lower() != "maps":
        explicit = re.match(r"^(?:search|look up|find)\b", text, re.I) is not None
        if explicit or m.group(1).lower() in ("google", "wikipedia", "github"):
            return Intent("search", m.group(1).lower(), m.group(2).strip())
    m = re.match(rf"^(?:search|look up|find|show(?: me)?)\s+(?:for\s+)?(.+?)\s+(?:on|in|using)\s+(?:google\s+)?({sites})$", text, re.I)
    if m and m.group(2).lower() in SEARCH_URLS:
        return Intent("search", m.group(2).lower(), m.group(1).strip())
    m = (re.match(r"^(?:navigate|directions?|route)\s+(?:to|for)\s+(.+)$", text, re.I)
         or re.match(r"^where is\s+(.+?)\s+on\s+(?:google\s+)?maps$", text, re.I))
    if m:
        return Intent("search", "maps", m.group(1).strip())
    m = re.match(r"^(?:search for|look up)\s+(.+)$", text, re.I)
    if m:
        return Intent("search", "google", m.group(1).strip())

    # ---- recall from real records: "what did I do today", "what have I been doing yesterday" ----
    m = re.match(r"^what (?:did|have|was|were) i\b.*?\b(today|yesterday|this week|last week|past week|last 7 days|the last week)\b", low)
    if m or re.match(r"^what have i (?:done|been (?:doing|up to)|worked on)\??$", low):
        when = m.group(1) if m else "today"
        return Intent("recall", "today" if when == "today" else "yesterday" if when == "yesterday" else "week")

    # ---- notes to keep for later ----
    m = re.match(r"^(?:remember|note(?: down)?|keep in mind|don'?t forget|make a note)\s*(?:that|:)?\s+(?!.*https?://)(.{3,})$", text, re.I)
    if m:
        return Intent("remember", m.group(1).strip())

    # ---- shortcuts and what Alfred can open ----
    m = re.match(r"^(?:remember|save|add|bookmark|create)\s+(?:a\s+)?(?:shortcut\s+)?(?:for\s+)?(.+?)\s+(?:as|=|->|is|at)\s+(https?://\S+)$", text, re.I)
    if m:
        return Intent("shortcut_add", m.group(1).strip(), m.group(2))
    m = re.match(r"^(?:remove|delete|drop)\s+(?:the\s+)?shortcut\s+(?:for\s+)?(.+)$", text, re.I)
    if m:
        return Intent("shortcut_remove", m.group(1).strip())
    if re.fullmatch(r"(?:apps|shortcuts|(?:list|show)(?: me)?(?: all)?(?: my)?(?: the)? (?:apps|shortcuts|sites)|"
                    r"what (?:apps|sites|programs) (?:can|do) you (?:open|have|know)|what can you open)", low):
        return Intent("list_apps")

    # ---- "open <anything>": a site, a shortcut, or an app installed on this laptop ----
    m = re.match(r"^(?:open|launch|go to)\s+(.+)$", text, re.I)
    if m:
        return _open_intent(m.group(1), allow_go=text.lower().startswith("go to"))
    return None


_STOP_NAMES = {"it", "that", "this", "them", "one", "something", "anything", "file", "files", "folder", "folders",
               "everything", "up", "a file", "the file"}
_APP_Q = re.compile(r"\s+(?:(?:on|in|from)\s+(?:my\s+|the\s+)?(?:laptop|computer|pc|desktop)(?:\s+taskbar)?|"
                    r"(?:on|from|in)\s+(?:my\s+|the\s+)?taskbar|(?:desktop\s+)?app(?:lication)?|desktop)$", re.I)
_WEB_Q = re.compile(r"\s+(?:(?:in|on|from|via)\s+(?:my\s+|the\s+)?(?:browser|chrome|edge|web|internet)|website|site|online|web)$", re.I)


def _split_qualifier(raw: str) -> tuple[str, str]:
    """'netflix app on laptop taskbar' -> ('netflix', 'app'); 'colab in browser' -> ('colab', 'web')."""
    name, prefer = raw.strip().lower(), ""
    for _ in range(3):
        for rx, kind in ((_APP_Q, "app"), (_WEB_Q, "web")):
            hit = rx.search(name)
            if hit:
                name, prefer = name[:hit.start()].strip(), prefer or kind
                break
        else:
            break
    name = re.sub(r"^(?:the|a)\s+", "", name)
    return name, prefer


def _open_intent(raw: str, allow_go: bool = False) -> Intent | None:
    name, prefer = _split_qualifier(raw)
    name = ALIASES.get(name, name) if name in ALIASES else name
    if not name or name in _STOP_NAMES or len(name.split()) > 3 or not re.fullmatch(r"[a-z0-9][a-z0-9 .+#&'-]*", name):
        return None
    if name in SITES and not prefer:
        return Intent("open_site", name)
    if allow_go and name not in SITES and not prefer:
        return None                      # 'go to sleep' is talk, not a request to open something
    if not prefer and len(name) >= 5 and " " not in name:
        close = difflib.get_close_matches(name, [k for k in SITES if " " not in k], n=1, cutoff=0.8)
        if close:
            return Intent("open_site", close[0])
    return Intent("open_any", name, prefer)


_VAGUE = {"it", "something", "anything", "some video", "a video", "video", "videos", "the top video"}
_VERBS = r"open|play|ask|search|google|watch|launch|navigate|directions?"
_SPLIT = re.compile(r"\s*(?:[,;]\s*(?:and\s+)?(?:then\s+)?|\band\s+(?:then\s+)?|\bthen\s+)"
                    rf"(?=(?:{_VERBS})\b|(?:{'|'.join(map(re.escape, [*SITES, *ALIASES]))})\b)", re.I)


def parse_intents(raw: str) -> list[Intent]:
    """One request, or several chained with 'and' / 'then' ('play lofi and then open claude').
    The chain is used only when every part is understood. A lone intent is returned as a list of one."""
    if is_crisis(raw):
        return [Intent("crisis")]
    cleaned = _clean(raw)
    lst = re.match(r"^(?:open|launch)\s+(.+)$", cleaned, re.I)
    if lst and re.search(r"\s*(?:,|\band\b)\s*", lst.group(1)):
        names = [n for n in re.split(r"\s*(?:,|\band\b)\s*", lst.group(1)) if n.strip()]
        if 2 <= len(names) <= 5 and not any(re.match(rf"(?:{_VERBS})\b", n, re.I) for n in names):
            found = [_open_intent(n) for n in names]
            if all(found):
                return found
    parts = [p for p in _SPLIT.split(cleaned) if p.strip()]
    if 1 < len(parts) <= 4:
        parsed = [parse_intent(p) or _bare_site(p) for p in parts]
        service = None
        for i, intent in enumerate(parsed):
            if intent is None:
                break
            if intent.kind in ("open_site", "open_any"):
                service = intent.arg if intent.arg in ("netflix", "spotify") else None
            elif intent.kind == "play" and service and not re.search(r"\b(?:youtube|yt)\b", parts[i], re.I):
                query = ("latest " if intent.extra == "newest" else "") + intent.arg
                parsed[i] = Intent("play_in_app", service, query)      # 'open netflix and play X' = Netflix, not YouTube
        if all(parsed):
            merged: list[Intent] = []
            for i, intent in enumerate(parsed):
                nxt = parsed[i + 1] if i + 1 < len(parsed) else None
                if intent.kind == "open_site" and intent.arg == "youtube" and nxt and nxt.kind in ("play", "play_mood", "recent_music"):
                    continue          # 'open youtube and play X' should open one tab, not two
                if intent.kind in ("open_site", "open_any") and nxt and nxt.kind == "play_in_app" and nxt.arg == intent.arg:
                    continue          # the play step opens the app itself: do not launch it twice
                merged.append(intent)
            return merged
    single = parse_intent(raw)
    return [single] if single else []


def _bare_site(part: str) -> Intent | None:
    name, _ = _split_qualifier(part)
    return _open_intent(part) if name in SITES or name in ALIASES else None


_SLOT_ANSWER = re.compile(r"^(?:(?:the\s+)?(?:movie|song|video|show|thing|name|title|topic)(?:\s+(?:name|title))?\s+(?:is|was)\s+|"
                          r"it(?:'?s|\s+is)\s+(?:called\s+)?|its\s+called\s+|called\s+|i\s+mean\s+|search\s+for\s+)", re.I)
_CANCEL = {"cancel", "nevermind", "never mind", "no", "nothing", "forget it", "stop that"}


def extract_slot_answer(reply: str) -> str:
    """The user's answer to 'what should I look for?': 'the movie name is dune' -> 'dune'."""
    return _SLOT_ANSWER.sub("", reply.strip()).strip(" .!?\"'")


def is_cancel(reply: str) -> bool:
    return reply.strip().lower().strip(" .!") in _CANCEL


class Followups:
    """Tiny conversation state: one question Alfred asked and is waiting on, and the last thing it did
    (so 'again' works). Held in memory only, and cleared after a single reply."""

    def __init__(self) -> None:
        self._pending: tuple[str, bool] | None = None
        self.last: list[Intent] | None = None

    def ask(self, what: str, newest: bool = False) -> None:
        self._pending = (what, newest)

    def take(self) -> tuple[str, bool] | None:
        pending, self._pending = self._pending, None
        return pending

    def remember(self, intents: list[Intent]) -> None:
        self.last = list(intents)
