"""Drives a visible browser window for the few things a plain link cannot do (pick a profile, press Play).

Safety, in short: Alfred uses its OWN browser profile (separate from your Chrome) which you sign in to
yourself once; it never types anything (see recipes.py); it only stays on the recipe's sites; the window is
visible so you can watch and close it at any time; and it only runs when you typed the request.

Needs Playwright:  pip install playwright   (it uses your installed Chrome, which Netflix/Spotify need for
their copy protection; the bundled Chromium usually cannot play them).
"""
from __future__ import annotations

import threading
import urllib.parse
from pathlib import Path
from typing import Callable

from alfred.actions.browser.recipes import host_allowed, load_recipes
from alfred.exceptions import AlfredError


class NeedsLogin(AlfredError):
    pass


def _launch_real(user_dir: str):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise AlfredError("Browser control needs Playwright: run  pip install playwright  once.") from None
    pw = sync_playwright().start()
    common = dict(user_data_dir=user_dir, headless=False, viewport=None, args=["--no-first-run", "--no-default-browser-check"])
    try:
        ctx = pw.chromium.launch_persistent_context(channel="chrome", **common)
    except Exception:
        try:
            ctx = pw.chromium.launch_persistent_context(**common)          # no Chrome installed: bundled Chromium
        except Exception as exc:
            pw.stop()
            raise AlfredError("I could not start a browser. Install Google Chrome, or run:  playwright install chromium"
                              f"  ({type(exc).__name__})") from None
    ctx._alfred_pw = pw
    return ctx


class BrowserDriver:
    def __init__(self, guard, data_dir: Path, launcher: Callable[[str], object] = _launch_real,
                 recipes: dict | None = None) -> None:
        self.guard, self.data_dir, self._launcher = guard, Path(data_dir), launcher
        self._recipes = recipes
        self._ctx = None
        self._lock = threading.Lock()

    # ---- on / off (remembered between runs) --------------------------------
    @property
    def flag_file(self) -> Path:
        return self.data_dir / "browser.flag"

    @property
    def enabled(self) -> bool:
        return self.flag_file.is_file()

    def set_enabled(self, on: bool) -> None:
        if on:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self.flag_file.write_text("on", encoding="utf-8")
        else:
            self.flag_file.unlink(missing_ok=True)
            self.close()

    def recipes(self) -> dict:
        return self._recipes if self._recipes is not None else load_recipes(self.data_dir)

    def close(self) -> None:
        ctx, self._ctx = self._ctx, None
        if ctx is not None:
            try:
                ctx.close()
                pw = getattr(ctx, "_alfred_pw", None)
                if pw is not None:
                    pw.stop()
            except Exception:
                pass

    def _context(self):
        if self._ctx is not None:
            try:
                self._ctx.pages                      # raises if the user closed the whole browser
                return self._ctx
            except Exception:
                self._ctx = None
        profile = self.data_dir / "browser_profile"
        profile.mkdir(parents=True, exist_ok=True)
        self._ctx = self._launcher(str(profile))
        return self._ctx

    # ---- running a recipe ---------------------------------------------------
    def run(self, name: str, **variables: str) -> str:
        recipes = self.recipes()
        recipe = recipes.get(name)
        if recipe is None:
            raise AlfredError(f"I have no browser recipe called '{name}'.")
        self.guard.check("browser_open", detail=f"drive {name}")
        values = {k: str(v)[:200] for k, v in variables.items()}
        with self._lock:
            ctx = self._context()
            pages = ctx.pages
            page = pages[0] if pages else ctx.new_page()
            for number, step in enumerate(recipe["steps"], 1):
                try:
                    self._step(page, step, recipe["hosts"], values)
                except NeedsLogin:
                    raise
                except AlfredError:
                    raise
                except Exception as exc:
                    if step.get("optional"):
                        continue
                    raise AlfredError(f"Step {number} ({step['kind']}) did not work on {recipe['hosts'][0]}: "
                                      f"{type(exc).__name__}. If the site changed its layout, the selector in "
                                      "data/browser_recipes.json needs updating. The window is left open for you.") from None
        return recipe["done"].format(**{**{"q": "", "country": ""}, **values})

    def _step(self, page, step: dict, hosts: list[str], values: dict) -> None:
        kind, timeout = step["kind"], int(step.get("timeout", 15000))
        if kind == "goto":
            url = step["url"].format(q=urllib.parse.quote(values.get("q", ""), safe=""),
                                     country=urllib.parse.quote(_slug(values.get("country", "")), safe=""))
            page.goto(url, wait_until="domcontentloaded", timeout=20000)
        elif kind == "login_check":
            if any(p in page.url for p in step["patterns"]):
                site = hosts[0].split(".")[0]
                raise NeedsLogin(f"You are not signed in to {site} in Alfred's browser yet. Say 'browser login {site}', "
                                 "sign in yourself in the window, then ask again.")
        elif kind == "wait":
            page.wait_for_selector(step["selector"], timeout=timeout)
        elif kind == "click":
            page.locator(step["selector"]).first.click(timeout=timeout)
        elif kind == "leftmost":
            loc = page.locator(step["selector"])
            loc.first.wait_for(state="visible", timeout=timeout)
            best, best_x = None, None
            for i in range(min(loc.count(), 12)):
                box = loc.nth(i).bounding_box()
                if box and (best_x is None or box["x"] < best_x):
                    best, best_x = i, box["x"]
            if best is None:
                raise RuntimeError("nothing to pick")
            loc.nth(best).click(timeout=timeout)
        elif kind == "first_link":
            link = page.locator(step["selector"]).first
            link.wait_for(state="attached", timeout=timeout)
            href = urllib.parse.urljoin(page.url, link.get_attribute("href") or "")
            if not host_allowed(href, hosts) or not href.startswith(("https://", "http://127.0.0.1")):
                raise AlfredError("The first result points somewhere outside the allowed site, so I did not follow it.")
            page.goto(href, wait_until="domcontentloaded", timeout=20000)
        elif kind == "press":
            page.keyboard.press(step["key"])
        elif kind == "sleep":
            page.wait_for_timeout(min(int(step.get("ms", 1000)), 10000))
        elif kind == "extract":
            values["text"] = page.locator(step["selector"]).first.inner_text(timeout=timeout)
        if not host_allowed(page.url, hosts) and page.url not in ("about:blank", ""):
            page.goto("about:blank")
            raise AlfredError("The page left the allowed site, so I stopped.")


def _slug(country: str) -> str:
    import re
    slug = re.sub(r"[^a-z]+", "-", country.lower()).strip("-")
    return {"us": "united-states", "usa": "united-states", "america": "united-states", "uk": "united-kingdom",
            "britain": "united-kingdom", "uae": "united-arab-emirates"}.get(slug, slug)
