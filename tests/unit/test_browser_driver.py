import http.server
import threading

import pytest

from alfred.actions.browser.driver import BrowserDriver, NeedsLogin
from alfred.actions.browser.recipes import RECIPES, host_allowed, load_recipes, validate
from alfred.exceptions import AlfredError

GATE = """<div style="display:flex;flex-direction:row-reverse;gap:20px">
<a class="profile-link" href="/choose?p=right">Right</a><a class="profile-link" href="/choose?p=middle">Middle</a>
<a class="profile-link" href="/choose?p=left">Left</a></div>"""   # DOM order is reversed on screen: 'Left' is last in the page


class Site(http.server.BaseHTTPRequestHandler):
    chosen: list = []
    cookie = {"set": False}

    def log_message(self, *a):
        pass

    def _send(self, body, code=200, headers=()):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html")
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path
        if path.startswith("/choose"):
            Site.chosen.append(path.split("p=")[1])
            Site.cookie["set"] = True
            return self._send("", 302, [("Location", "/browse")])
        if path == "/browse":
            return self._send("<h1>home</h1>" if Site.cookie["set"] else GATE)
        if path == "/login":
            return self._send("<h1>sign in</h1>")
        if path.startswith("/search_evil"):
            return self._send("<a href='https://evil.example/x'>bad</a>")
        if path.startswith("/search"):
            return self._send("<a href='/title/7'>Result</a>")
        if path.startswith("/title"):
            return self._send("<button data-uia='play-button' onclick=\"document.title='PLAYING'\">Play</button>")
        self._send("nope", 404)


@pytest.fixture
def site():
    Site.chosen, Site.cookie["set"] = [], False
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def chromium():
    sync_api = pytest.importorskip("playwright.sync_api")
    pw = sync_api.sync_playwright().start()
    opened = []

    def launch(user_dir):
        try:
            ctx = pw.chromium.launch_persistent_context(user_dir, headless=True)
        except Exception as exc:                      # no browser binary on this machine (e.g. CI): skip, do not fail
            pytest.skip(f"no Chromium available: {exc}")
        opened.append(ctx)
        return ctx
    yield launch
    for ctx in opened:
        ctx.close()
    pw.stop()


class Guard:
    def __init__(self):
        self.calls = []

    def check(self, domain, **kw):
        self.calls.append((domain, kw.get("detail")))


def recipe(site, **over):
    base = {"hosts": ["127.0.0.1"], "done": "ok {q}", "steps": [
        {"kind": "goto", "url": site + "/browse"},
        {"kind": "login_check", "patterns": ["/login"]},
        {"kind": "leftmost", "selector": "a.profile-link", "optional": True, "timeout": 3000},
        {"kind": "goto", "url": site + "/search?q={q}"},
        {"kind": "first_link", "selector": "a"},
        {"kind": "click", "selector": "[data-uia='play-button']", "optional": True, "timeout": 3000}]}
    base.update(over)
    return base


def test_picks_the_visually_leftmost_profile_and_presses_play(site, chromium, tmp_path):
    driver = BrowserDriver(Guard(), tmp_path, launcher=chromium, recipes={"r": recipe(site)})
    assert driver.run("r", q="dune") == "ok dune"
    assert Site.chosen == ["left"]                                     # by screen position, not page order
    assert driver._ctx.pages[0].title() == "PLAYING"
    driver.close()


def test_skips_the_profile_picker_when_it_is_not_shown(site, chromium, tmp_path):
    Site.cookie["set"] = True
    driver = BrowserDriver(Guard(), tmp_path, launcher=chromium, recipes={"r": recipe(site)})
    driver.run("r", q="dune")
    assert Site.chosen == [] and driver._ctx.pages[0].title() == "PLAYING"
    driver.close()


def test_not_signed_in_is_reported_not_typed_around(site, chromium, tmp_path):
    steps = [{"kind": "goto", "url": site + "/login"}, {"kind": "login_check", "patterns": ["/login"]}]
    driver = BrowserDriver(Guard(), tmp_path, launcher=chromium, recipes={"r": recipe(site, steps=steps)})
    with pytest.raises(NeedsLogin) as err:
        driver.run("r")
    assert "sign in yourself" in str(err.value)
    driver.close()


def test_a_link_to_another_site_is_not_followed(site, chromium, tmp_path):
    steps = [{"kind": "goto", "url": site + "/search_evil"}, {"kind": "first_link", "selector": "a"}]
    driver = BrowserDriver(Guard(), tmp_path, launcher=chromium, recipes={"r": recipe(site, steps=steps)})
    with pytest.raises(AlfredError) as err:
        driver.run("r")
    assert "outside the allowed site" in str(err.value)
    driver.close()


def test_a_required_step_failing_says_which_one_and_how_to_fix_it(site, chromium, tmp_path):
    steps = [{"kind": "goto", "url": site + "/browse"}, {"kind": "click", "selector": "#does-not-exist", "timeout": 500}]
    driver = BrowserDriver(Guard(), tmp_path, launcher=chromium, recipes={"r": recipe(site, steps=steps)})
    with pytest.raises(AlfredError) as err:
        driver.run("r")
    assert "Step 2 (click)" in str(err.value) and "browser_recipes.json" in str(err.value)
    driver.close()


def test_every_run_goes_through_the_guard_and_unknown_recipes_are_refused(site, chromium, tmp_path):
    guard = Guard()
    driver = BrowserDriver(guard, tmp_path, launcher=chromium, recipes={"r": recipe(site)})
    driver.run("r", q="x")
    assert guard.calls == [("browser_open", "drive r")]
    with pytest.raises(AlfredError):
        driver.run("nope")
    driver.close()


# ---------- pure logic: runs everywhere, browser or not ----------
def test_built_in_recipes_are_valid_and_cannot_type():
    recipes = load_recipes()
    assert {"netflix_play", "netflix_top", "spotify_play", "claude_send"} <= set(recipes)
    for name, r in recipes.items():
        assert all(s["kind"] != "fill" and s["kind"] != "type" for s in r["steps"]), name


@pytest.mark.parametrize("bad,why", [
    ({"hosts": ["netflix.com"], "steps": [{"kind": "fill", "selector": "input", "text": "x"}]}, "not allowed"),
    ({"hosts": ["netflix.com"], "steps": [{"kind": "click", "selector": "input[type=password]"}]}, "not allowed"),
    ({"hosts": ["netflix.com"], "steps": [{"kind": "goto", "url": "https://evil.example/x"}]}, "pages must be https"),
    ({"hosts": ["netflix.com"], "steps": [{"kind": "goto", "url": "http://www.netflix.com/x"}]}, "pages must be https"),
    ({"hosts": ["netflix.com"], "steps": [{"kind": "goto", "url": "https://netflix.com.evil.example/x"}]}, "pages must be https"),
    ({"hosts": ["netflix.com"], "steps": [{"kind": "press", "key": "Control+V"}]}, "only these keys"),
    ({"hosts": ["netflix.com"], "steps": [{"kind": "click"}]}, "needs a selector"),
    ({"hosts": [], "steps": [{"kind": "sleep"}]}, "hosts"),
    ({"hosts": ["netflix.com"], "steps": []}, "steps"),
    ({"hosts": ["netflix.com"], "steps": [{"kind": "evaluate", "selector": "x"}]}, "not allowed"),
])
def test_unsafe_recipes_are_rejected(bad, why):
    with pytest.raises(AlfredError) as err:
        validate("x", bad)
    assert why in str(err.value)


def test_user_recipe_file_is_validated_too(tmp_path):
    (tmp_path / "browser_recipes.json").write_text('{"mine": {"hosts": ["example.com"], "steps": [{"kind": "goto", "url": "https://example.com/a"}], "done": "ok"}}')
    assert "mine" in load_recipes(tmp_path)
    (tmp_path / "browser_recipes.json").write_text('{"bad": {"hosts": ["example.com"], "steps": [{"kind": "fill", "selector": "x"}]}}')
    with pytest.raises(AlfredError):
        load_recipes(tmp_path)
    (tmp_path / "browser_recipes.json").write_text("{not json")
    with pytest.raises(AlfredError):
        load_recipes(tmp_path)


def test_host_matching_is_exact_on_dots():
    assert host_allowed("https://www.netflix.com/x", ["netflix.com"]) and host_allowed("https://netflix.com", ["netflix.com"])
    assert not host_allowed("https://notnetflix.com", ["netflix.com"]) and not host_allowed("https://netflix.com.evil.io", ["netflix.com"])


def test_on_off_flag_is_remembered(tmp_path):
    d = BrowserDriver(Guard(), tmp_path, recipes=dict(RECIPES))
    assert not d.enabled
    d.set_enabled(True)
    assert BrowserDriver(Guard(), tmp_path, recipes=dict(RECIPES)).enabled
    d.set_enabled(False)
    assert not d.enabled
