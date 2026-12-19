"""What Alfred is allowed to do inside a website, written as plain data you can read and edit.

A recipe is a short list of steps on one site. The only things a step can do are: go to a page on the
site, wait, click, click the left-most of several things (a profile picker), follow the first matching
link, press Enter, and read one piece of text. There is NO typing action, so a recipe cannot enter a
password, a card number or anything else. Sites are allow-listed per recipe and checked after every step.

Selectors are the part that breaks when a site redesigns. Fix them without touching code by putting a
changed recipe in data/browser_recipes.json (same shape, same checks).
"""
from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

from alfred.exceptions import AlfredError

STEP_KINDS = {"goto", "login_check", "wait", "click", "leftmost", "first_link", "press", "sleep", "extract"}
ALLOWED_KEYS = {"Enter", "Escape", "Space", "ArrowLeft", "ArrowRight", "ArrowDown", "ArrowUp"}

RECIPES: dict[str, dict] = {
    # choose the left-most profile, search for a title, open the first result and press Play
    "netflix_play": {
        "hosts": ["netflix.com"],
        "steps": [
            {"kind": "goto", "url": "https://www.netflix.com/browse"},
            {"kind": "login_check", "patterns": ["/login", "/signin"]},
            {"kind": "leftmost", "selector": "a.profile-link, [data-uia='profile-link'], .profile-link", "optional": True, "timeout": 4000},
            {"kind": "goto", "url": "https://www.netflix.com/search?q={q}"},
            {"kind": "first_link", "selector": "a[href*='/watch/'], a[href*='/title/']"},
            {"kind": "click", "selector": "[data-uia='play-button'], button[aria-label='Play']", "optional": True, "timeout": 6000},
        ],
        "done": "Opened Netflix, chose your left-most profile and pressed Play on the first result for '{q}'.",
    },
    # Netflix's public Top 10 page for a country: open the #1 title and press Play
    "netflix_top": {
        "hosts": ["netflix.com"],
        "steps": [
            {"kind": "goto", "url": "https://www.netflix.com/browse"},
            {"kind": "login_check", "patterns": ["/login", "/signin"]},
            {"kind": "leftmost", "selector": "a.profile-link, [data-uia='profile-link'], .profile-link", "optional": True, "timeout": 4000},
            {"kind": "goto", "url": "https://www.netflix.com/tudum/top10/{country}"},
            {"kind": "first_link", "selector": "a[href*='/title/']"},
            {"kind": "click", "selector": "[data-uia='play-button'], button[aria-label='Play']", "optional": True, "timeout": 6000},
        ],
        "done": "Opened Netflix's Top 10 for {country}, chose your left-most profile and pressed Play on the #1 title.",
    },
    "spotify_play": {
        "hosts": ["spotify.com"],
        "steps": [
            {"kind": "goto", "url": "https://open.spotify.com/search/{q}"},
            {"kind": "login_check", "patterns": ["/login"]},
            {"kind": "click", "selector": "[data-testid='play-button']", "optional": True, "timeout": 8000},
        ],
        "done": "Opened Spotify and pressed Play on the first result for '{q}'. (Spotify needs Premium to play on the web.)",
    },
    # send a prompt: the site pre-fills it from ?q=, Alfred presses Enter. It does not read the answer.
    "claude_send": {
        "hosts": ["claude.ai"],
        "steps": [
            {"kind": "goto", "url": "https://claude.ai/new?q={q}"},
            {"kind": "login_check", "patterns": ["/login"]},
            {"kind": "sleep", "ms": 2500},
            {"kind": "press", "key": "Enter"},
        ],
        "done": "Sent your prompt to Claude. I cannot read the answer; it is on the page.",
    },
    "chatgpt_send": {
        "hosts": ["chatgpt.com"],
        "steps": [
            {"kind": "goto", "url": "https://chatgpt.com/?q={q}"},
            {"kind": "login_check", "patterns": ["/auth/login"]},
            {"kind": "sleep", "ms": 2500},
            {"kind": "press", "key": "Enter"},
        ],
        "done": "Sent your prompt to ChatGPT. I cannot read the answer; it is on the page.",
    },
    "login_netflix": {"hosts": ["netflix.com"], "steps": [{"kind": "goto", "url": "https://www.netflix.com/login"}],
                      "done": "Netflix's sign-in page is open in Alfred's browser. Sign in yourself (I never type passwords); "
                              "it will remember you."},
    "login_spotify": {"hosts": ["spotify.com"], "steps": [{"kind": "goto", "url": "https://accounts.spotify.com/login"}],
                      "done": "Spotify's sign-in page is open in Alfred's browser. Sign in yourself; it will remember you."},
    "login_claude": {"hosts": ["claude.ai"], "steps": [{"kind": "goto", "url": "https://claude.ai/login"}],
                     "done": "Claude's sign-in page is open in Alfred's browser. Sign in yourself; it will remember you."},
    "login_chatgpt": {"hosts": ["chatgpt.com"], "steps": [{"kind": "goto", "url": "https://chatgpt.com/auth/login"}],
                      "done": "ChatGPT's sign-in page is open in Alfred's browser. Sign in yourself; it will remember you."},
}


def host_allowed(url: str, hosts: list[str]) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in hosts)


def validate(name: str, recipe: dict) -> dict:
    """Reject anything that could type, wander off the site, or run code. Returns the recipe unchanged."""
    hosts = recipe.get("hosts")
    if not isinstance(hosts, list) or not hosts or not all(isinstance(h, str) and re.fullmatch(r"[a-z0-9.-]+", h) for h in hosts):
        raise AlfredError(f"Recipe '{name}': 'hosts' must be a list of site names.")
    steps = recipe.get("steps")
    if not isinstance(steps, list) or not steps or len(steps) > 20:
        raise AlfredError(f"Recipe '{name}': 1 to 20 steps are allowed.")
    for i, step in enumerate(steps, 1):
        kind = step.get("kind") if isinstance(step, dict) else None
        if kind not in STEP_KINDS:
            raise AlfredError(f"Recipe '{name}' step {i}: '{kind}' is not allowed. Allowed: {', '.join(sorted(STEP_KINDS))}.")
        for key in ("selector", "url"):
            value = step.get(key, "")
            if not isinstance(value, str) or re.search(r"password|passwd|card|cvv|otp", value, re.I) \
                    or re.search(r"javascript:|data:|file:", value, re.I):
                raise AlfredError(f"Recipe '{name}' step {i}: '{key}' is not allowed.")
        if kind == "goto":
            url = step.get("url", "")
            probe = url.replace("{q}", "x").replace("{country}", "x")
            if not url.startswith("https://") or not host_allowed(probe, hosts):
                raise AlfredError(f"Recipe '{name}' step {i}: pages must be https and on {', '.join(hosts)}.")
        if kind in ("click", "leftmost", "first_link", "wait", "extract") and not step.get("selector"):
            raise AlfredError(f"Recipe '{name}' step {i}: '{kind}' needs a selector.")
        if kind == "press" and step.get("key") not in ALLOWED_KEYS:
            raise AlfredError(f"Recipe '{name}' step {i}: only these keys can be pressed: {', '.join(sorted(ALLOWED_KEYS))}.")
    return recipe


def load_recipes(data_dir: Path | None = None) -> dict[str, dict]:
    """Built-in recipes, plus any you changed or added in data/browser_recipes.json (checked the same way)."""
    recipes = {name: validate(name, r) for name, r in RECIPES.items()}
    path = Path(data_dir) / "browser_recipes.json" if data_dir else None
    if path and path.is_file():
        try:
            extra = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise AlfredError(f"data/browser_recipes.json could not be read: {exc}") from None
        if not isinstance(extra, dict):
            raise AlfredError("data/browser_recipes.json must be an object of recipes.")
        for name, recipe in extra.items():
            recipes[name] = validate(name, recipe)
    return recipes
