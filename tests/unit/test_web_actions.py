import urllib.error
import urllib.parse

import pytest

from alfred.actions.web.sites import MOODS, SITES, WebActions, prompt_url, youtube_search_url
from alfred.assistant.intents import Intent, parse_intent
from alfred.exceptions import ActionBlocked, AlfredError


class Guard:
    def __init__(self, blocked=False):
        self.blocked, self.seen = blocked, []

    def check(self, domain, approved=False, detail=""):
        self.seen.append((domain, detail))
        if self.blocked:
            raise ActionBlocked("halted")


def web(html='{"videoId":"abcdefghijk"}', blocked=False, opens=True):
    opened = []
    w = WebActions(Guard(blocked), opener=lambda url: opened.append(url) or opens, fetch=lambda url: html)
    return w, opened


# ---- understanding what was typed ------------------------------------------------------------------------
@pytest.mark.parametrize("text,expected", [
    ("open youtube", Intent("open_site", "youtube")),
    ("Open Gmail", Intent("open_site", "gmail")),
    ("open youtube and play my recently played playlist", Intent("recent_music")),
    ("can you play my recent playlist please", Intent("recent_music")),
    ("I feel sad play some music", Intent("play_mood", "sad")),
    ("play some chill music", Intent("play_mood", "chill")),
    ("I'm feeling happy, play music", Intent("play_mood", "happy")),
    ("open youtube and play latest top video on doomsday trailer", Intent("play", "doomsday trailer", "newest")),
    ("play doomsday trailer", Intent("play", "doomsday trailer")),
    ("play lofi beats on youtube", Intent("play", "lofi beats")),
    ("open claude and ask what is a transformer", Intent("ask_ai", "claude", "what is a transformer")),
    ("ask chatgpt to write a haiku about rain", Intent("ask_ai", "chatgpt", "write a haiku about rain")),
    ("prompt claude: summarise my day", Intent("ask_ai", "claude", "summarise my day")),
    ("open claude", Intent("ask_ai", "claude", "")),
    ("what modes are there", Intent("about_self")),
    ("what have you learnt about me", Intent("about_self")),
    ("what can you do", Intent("about_self")),
])
def test_phrases_are_understood(text, expected):
    assert parse_intent(text) == expected


@pytest.mark.parametrize("text", [
    "hello", "open chrome", "open", "play", "youtube", "how long was I in excel today",
    "watch my screen carefully", "today was a long day", "ask how long I was in excel", "review week", ""])
def test_everything_else_is_left_alone(text):
    assert parse_intent(text) is None


# ---- doing it ---------------------------------------------------------------------------------------------
def test_play_opens_the_top_video():
    w, opened = web()
    assert "top YouTube result" in w.play("doomsday trailer").message
    assert opened == ["https://www.youtube.com/watch?v=abcdefghijk"]


def test_play_falls_back_to_search_results_when_youtube_cannot_be_read():
    for html in ("<html>consent page</html>", None):
        opened = []

        def fetch(url, html=html):
            if html is None:
                raise urllib.error.URLError("offline")
            return html
        w = WebActions(Guard(), opener=lambda u: opened.append(u) or True, fetch=fetch)
        assert "opened the YouTube results" in w.play("lofi beats").message
        assert opened[0].startswith("https://www.youtube.com/results?search_query=lofi+beats")


def test_newest_sorts_by_upload_date():
    assert youtube_search_url("x", newest=True).endswith("&sp=CAI%253D")
    assert "sp=" not in youtube_search_url("x")


def test_mood_uses_its_search_and_unknown_mood_is_refused():
    w, opened = web()
    assert w.play_mood("sad").message.startswith("For a sad mood")
    assert all(m in MOODS for m in ("happy", "sad", "chill", "focus", "workout"))
    with pytest.raises(AlfredError, match="do not know the mood"):
        w.play_mood("zzz")


def test_recent_music_opens_youtube_music_and_is_honest():
    w, opened = web()
    assert "cannot press play" in w.recent_music().message and opened == [SITES["youtube music"]]


def test_ask_ai_prefills_and_encodes_the_prompt():
    w, opened = web()
    w.ask_ai("claude", "what is 2+2? & more #x")
    url = opened[0]
    assert url.startswith("https://claude.ai/new?q=") and "&" not in url.split("?q=")[1]
    assert urllib.parse.unquote(url.split("?q=")[1]) == "what is 2+2? & more #x"
    assert prompt_url("chatgpt", "hi").startswith("https://chatgpt.com/?q=")


def test_only_fixed_hosts_can_ever_be_opened():
    w, opened = web()
    w.play("x\nhttps://evil.example/login")
    w.ask_ai("chatgpt", "https://evil.example @ ../../")
    w.open_site("github")
    assert all(urllib.parse.urlparse(u).hostname in {"www.youtube.com", "chatgpt.com", "github.com"} for u in opened)
    with pytest.raises(AlfredError):
        w.open_site("evil.example")
    with pytest.raises(AlfredError):
        w.ask_ai("bing", "x")


def test_kill_switch_blocks_and_browser_failure_is_reported():
    w, opened = web(blocked=True)
    with pytest.raises(ActionBlocked):
        w.open_site("youtube")
    assert opened == []
    w2, _ = web(opens=False)
    with pytest.raises(AlfredError, match="did not open"):
        w2.open_site("youtube")


def test_empty_play_is_refused_and_empty_prompt_just_opens_the_site():
    w, opened = web()
    with pytest.raises(AlfredError):
        w.play("   ")
    assert "Opened claude" in w.ask_ai("claude", "").message


import pytest as _pytest
from alfred.assistant.intents import parse_intent as _parse


@_pytest.mark.parametrize("phrase,arg,extra", [
    ("i mean in youtube open the top video on review of the movie dooms day", "review of the movie dooms day", ""),
    ("can you open the video on review of doomsday in youtube", "review of doomsday", ""),
    ("open the top video on doomsday review in youtube", "doomsday review", ""),
    ("in youtube play lofi", "lofi", ""),
    ("search youtube for doomsday review", "doomsday review", ""),
    ("show me doomsday review on youtube", "doomsday review", ""),
    ("in youtube open the latest video on doomsday trailer", "doomsday trailer", "newest"),
])
def test_youtube_phrasings_anywhere_in_sentence(phrase, arg, extra):
    intent = _parse(phrase)
    assert intent is not None and intent.kind == "play"
    assert (intent.arg, intent.extra) == (arg, extra)


@_pytest.mark.parametrize("phrase", ["what is youtube", "youtube", "open youtube", "is youtube down", "the movie name is dooms day"])
def test_youtube_phrasings_do_not_overmatch(phrase):
    intent = _parse(phrase)
    assert intent is None or intent.kind == "open_site"
