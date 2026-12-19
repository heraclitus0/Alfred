"""Web actions built by code from fixed templates. Nothing here follows a URL the user or a model typed:
only these hosts can ever be opened, and free text is always URL-encoded into a query.

Alfred can open a page and tell you what it opened. It cannot see the page, press play, or read the
answer once a site is open.
"""
from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from typing import Callable

from alfred.exceptions import AlfredError

SITES = {
    "youtube": "https://www.youtube.com/",
    "youtube music": "https://music.youtube.com/",
    "gmail": "https://mail.google.com/",
    "google": "https://www.google.com/",
    "github": "https://github.com/",
    "maps": "https://www.google.com/maps",
    "claude": "https://claude.ai/new",
    "chatgpt": "https://chatgpt.com/",
    "netflix": "https://www.netflix.com/",
    "spotify": "https://open.spotify.com/",
    "colab": "https://colab.research.google.com/",
    "drive": "https://drive.google.com/",
    "docs": "https://docs.google.com/document/",
    "sheets": "https://docs.google.com/spreadsheets/",
    "slides": "https://docs.google.com/presentation/",
    "calendar": "https://calendar.google.com/",
    "meet": "https://meet.google.com/",
    "gemini": "https://gemini.google.com/",
    "whatsapp": "https://web.whatsapp.com/",
    "linkedin": "https://www.linkedin.com/",
    "twitter": "https://x.com/",
    "reddit": "https://www.reddit.com/",
    "stackoverflow": "https://stackoverflow.com/",
    "wikipedia": "https://en.wikipedia.org/",
    "notion": "https://www.notion.so/",
    "figma": "https://www.figma.com/",
    "outlook": "https://outlook.live.com/",
    "amazon": "https://www.amazon.in/",
    "prime video": "https://www.primevideo.com/",
    "hotstar": "https://www.hotstar.com/",
    "perplexity": "https://www.perplexity.ai/",
    "kaggle": "https://www.kaggle.com/",
    "huggingface": "https://huggingface.co/",
    "leetcode": "https://leetcode.com/",
}

# other things people call them
ALIASES = {
    "google colab": "colab", "colaboratory": "colab", "google drive": "drive", "gdrive": "drive",
    "google docs": "docs", "google sheets": "sheets", "google slides": "slides", "google calendar": "calendar",
    "google meet": "meet", "yt": "youtube", "yt music": "youtube music", "x": "twitter", "hugging face": "huggingface",
    "stack overflow": "stackoverflow", "gpt": "chatgpt", "chat gpt": "chatgpt", "mail": "gmail", "email": "gmail",
    "prime": "prime video", "amazon prime": "prime video", "disney hotstar": "hotstar", "whats app": "whatsapp",
}

# site -> search URL template; the query is always URL-encoded into it
SEARCH_URLS = {
    "google": "https://www.google.com/search?q={}",
    "maps": "https://www.google.com/maps/search/{}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={}",
    "github": "https://github.com/search?q={}",
    "netflix": "https://www.netflix.com/search?q={}",
    "spotify": "https://open.spotify.com/search/{}",
}

# what Alfred cannot do once the page is open, said every time so nobody expects it
SEARCH_NOTES = {"netflix": " I cannot choose a profile or press play for you.", "spotify": " I cannot press play for you."}

_COUNTRIES = {"us": "united-states", "usa": "united-states", "america": "united-states", "uk": "united-kingdom",
              "britain": "united-kingdom", "uae": "united-arab-emirates"}

# mood -> what to search on YouTube
MOODS = {
    "happy": "happy upbeat songs mix", "sad": "sad songs playlist", "chill": "chill lofi mix",
    "relaxed": "relaxing music mix", "relaxing": "relaxing music mix", "calm": "calm peaceful music",
    "focus": "deep focus music", "focused": "deep focus music", "study": "study music mix",
    "work": "deep focus music", "workout": "workout motivation music mix", "gym": "gym workout music",
    "energetic": "high energy music mix", "party": "party hits mix", "romantic": "romantic songs playlist",
    "sleep": "sleep music", "sleepy": "sleep music", "angry": "angry rock music mix",
    "nostalgic": "nostalgic songs mix", "comforting": "comforting soft songs playlist", "morning": "good morning music", "driving": "road trip songs mix",
    "motivated": "motivational music mix", "lofi": "lofi hip hop mix", "bollywood": "bollywood hits mix",
}

_VIDEO_ID = re.compile(r'"videoId":"([A-Za-z0-9_-]{11})"')
Opener = Callable[[str], object]
Fetcher = Callable[[str], str]


def youtube_search_url(query: str, newest: bool = False) -> str:
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    return url + "&sp=CAI%253D" if newest else url          # CAI%3D = sort by upload date


def watch_url(video_id: str) -> str:
    return "https://www.youtube.com/watch?v=" + video_id


def prompt_url(site: str, prompt: str) -> str:
    """Claude and ChatGPT both accept ?q= to pre-fill a new chat. Whether the site then sends it
    straight away or waits for you to press Enter is the site's decision."""
    base = {"claude": "https://claude.ai/new", "chatgpt": "https://chatgpt.com/"}[site]
    return base + "?q=" + urllib.parse.quote(prompt[:1500])


def _default_fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    with urllib.request.urlopen(request, timeout=6) as response:
        return response.read(1_500_000).decode("utf-8", "ignore")


@dataclass
class WebResult:
    url: str
    message: str


class WebActions:
    def __init__(self, guard, opener: Opener = webbrowser.open, fetch: Fetcher = _default_fetch) -> None:
        self.guard, self._open, self._fetch = guard, opener, fetch

    def _go(self, url: str, detail: str) -> str:
        self.guard.check("browser_open", detail=detail)
        if not self._open(url):
            raise AlfredError("The browser did not open. Is a default browser set?")
        return url

    def open_url(self, url: str, detail: str) -> WebResult:
        """Open a link the user saved themselves as a shortcut (https only, checked when it was saved)."""
        if not url.startswith("https://"):
            raise AlfredError("Only https shortcuts can be opened.")
        return WebResult(self._go(url, detail), f"Opened {detail.removeprefix('shortcut ')} (your shortcut).")

    def open_site(self, name: str) -> WebResult:
        name = ALIASES.get(name, name)
        if name not in SITES:
            raise AlfredError(f"I only open these sites: {', '.join(sorted(SITES))}.")
        return WebResult(self._go(SITES[name], f"open {name}"), f"Opened {name}.")

    def search(self, site: str, query: str) -> WebResult:
        if site not in SEARCH_URLS:
            raise AlfredError(f"I can search: {', '.join(sorted(SEARCH_URLS))}.")
        query = query.strip()[:200]
        if not query:
            raise AlfredError(f"Search {site} for what?")
        url = SEARCH_URLS[site].format(urllib.parse.quote_plus(query))
        return WebResult(self._go(url, f"search {site} for {query}"),
                         f"Opened a {site.title()} search for '{query}'." + SEARCH_NOTES.get(site, ""))

    def netflix_top(self, country: str, kind: str = "movie") -> WebResult:
        """Netflix publishes its Top 10 per country. Open that page; the #1 title is at the top of the list."""
        slug = re.sub(r"[^a-z]+", "-", country.lower()).strip("-")
        slug = _COUNTRIES.get(slug, slug)
        if not slug:
            raise AlfredError("Top 10 for which country?")
        url = f"https://www.netflix.com/tudum/top10/{slug}"
        return WebResult(self._go(url, f"netflix top 10 {slug}"),
                         f"Opened Netflix's Top 10 for {country.title()}; the #1 {kind} is at the top of its list. "
                         "I cannot open it for you or press play.")

    def play(self, query: str, newest: bool = False) -> WebResult:
        """Open the first matching YouTube video (it starts playing there). If the first result cannot
        be found, open the search results instead and say so."""
        query = query.strip()[:200]
        if not query:
            raise AlfredError("Play what? For example: play lofi beats")
        search = youtube_search_url(query, newest)
        try:
            match = _VIDEO_ID.search(self._fetch(search))
        except (urllib.error.URLError, OSError, ValueError):
            match = None
        if match:
            return WebResult(self._go(watch_url(match.group(1)), f"play {query}"),
                             f"Opened the top YouTube result for '{query}'.")
        return WebResult(self._go(search, f"search {query}"),
                         f"Could not pick a video automatically, so I opened the YouTube results for '{query}'.")

    def play_mood(self, mood: str) -> WebResult:
        query = MOODS.get(mood.lower())
        if query is None:
            raise AlfredError(f"I do not know the mood '{mood}'. Try: {', '.join(sorted(MOODS)[:12])}...")
        result = self.play(query)
        return WebResult(result.url, f"For a {mood.lower()} mood: " + result.message[0].lower() + result.message[1:])

    def recent_music(self) -> WebResult:
        url = self._go(SITES["youtube music"], "recent music")
        return WebResult(url, "Opened YouTube Music. Your recently played items are on its home page; "
                              "I cannot press play for you.")

    def ask_ai(self, site: str, prompt: str) -> WebResult:
        if site not in ("claude", "chatgpt"):
            raise AlfredError("I can open Claude or ChatGPT.")
        if not prompt.strip():
            return self.open_site(site)
        url = self._go(prompt_url(site, prompt.strip()), f"prompt {site}")
        name = "Claude" if site == "claude" else "ChatGPT"
        return WebResult(url, f"Opened {name} with your prompt filled in. If it has not sent, press Enter "
                              "there. I cannot read the answer.")
