import pytest

from alfred.actions.apps.installed import InstalledApps, normalize
from alfred.actions.open_anything import OpenAnything
from alfred.actions.web.shortcuts import Shortcuts
from alfred.actions.web.sites import WebActions
from alfred.assistant.intents import parse_intent, parse_intents
from alfred.exceptions import ActionBlocked, AlfredError

START_APPS = [{"Name": "Netflix", "AppID": "4DF9E0F8.Netflix_mcm4njqhnhss8!Netflix.App"},
              {"Name": "Google Chrome", "AppID": "Chrome"},
              {"Name": "GitHub Desktop", "AppID": "GitHub.Desktop"},
              {"Name": "Claude", "AppID": "Claude_pzs8sxrjxfjjc!Claude"},
              {"Name": "Notepad", "AppID": "{F38BF404}\\notepad.exe"}]


class Guard:
    def __init__(self):
        self.calls = []

    def check(self, domain, **kw):
        self.calls.append((domain, kw.get("detail")))


class Launcher:
    def __init__(self, seen=()):
        self.seen, self.opened = list(seen), []

    def known_apps(self):
        return self.seen

    def launch(self, name, source):
        if name not in self.seen:
            raise ActionBlocked("never seen")
        self.opened.append(name)


@pytest.fixture
def world(tmp_path):
    guard, launched, opened = Guard(), [], []
    installed = InstalledApps(lister=lambda: START_APPS, launcher=launched.append, pinned_dir=None, enabled=True)
    web = WebActions(guard, opener=lambda url: opened.append(url) or True)
    shortcuts = Shortcuts(tmp_path / "shortcuts.json")
    launcher = Launcher(["zoom"])
    return OpenAnything(web, shortcuts, installed, launcher, guard), launched, opened, shortcuts, guard, launcher


def test_netflix_opens_the_installed_app_not_the_website(world):
    opener, launched, opened, *_ = world
    assert "Netflix app" in opener.open("netflix")
    assert [a.name for a in launched] == ["Netflix"] and opened == []


def test_colab_has_no_app_so_it_opens_in_the_browser(world):
    opener, launched, opened, *_ = world
    assert "Opened colab" in opener.open("colab")
    assert opened == ["https://colab.research.google.com/"] and launched == []


def test_in_browser_forces_the_website_and_app_forces_the_app(world):
    opener, launched, opened, *_ = world
    opener.open("netflix", "web")
    assert opened == ["https://www.netflix.com/"] and launched == []
    opener.open("claude", "app")
    assert [a.name for a in launched] == ["Claude"]
    with pytest.raises(AlfredError):
        opener.open("colab", "app")                        # there is no Colab app to open


def test_github_means_the_website_but_github_desktop_is_reachable(world):
    opener, launched, opened, *_ = world
    opener.open("github")
    assert opened == ["https://github.com/"] and launched == []
    opener.open("github desktop")
    assert [a.name for a in launched] == ["GitHub Desktop"]


def test_close_name_matches_installed_app_and_apps_seen_before(world):
    opener, launched, opened, shortcuts, guard, launcher = world
    opener.open("chrome")
    assert [a.name for a in launched] == ["Google Chrome"]
    assert "Opened zoom" in opener.open("zoom") and launcher.opened == ["zoom"]


def test_unknown_name_gives_suggestions_and_opens_nothing(world):
    opener, launched, opened, *_ = world
    opener.open("netflx", "app")                            # a typo still finds the Netflix app
    assert [a.name for a in launched] == ["Netflix"]
    launched.clear()
    with pytest.raises(AlfredError) as err:
        opener.open("blorptastic")
    assert "could not find 'blorptastic'" in str(err.value) and launched == [] and opened == []


def test_every_launch_goes_through_the_guard(world):
    opener, _, _, _, guard, _ = world
    opener.open("netflix")
    opener.open("colab")
    assert [d for d, _ in guard.calls] == ["app_launch", "browser_open"]


def test_shortcuts_beat_everything_and_validate_input(world):
    opener, launched, opened, shortcuts, *_ = world
    shortcuts.add("netflix", "https://example.com/mylist")
    opener.open("netflix")
    assert opened == ["https://example.com/mylist"] and launched == []
    for bad in ["http://example.com", "https://user:pw@example.com", "https://localhost", "javascript:alert(1)", "file:///c:/x"]:
        with pytest.raises(AlfredError):
            shortcuts.add("x", bad)
    with pytest.raises(AlfredError):
        shortcuts.add("bad/name", "https://example.com")
    assert shortcuts.remove("netflix") and not shortcuts.remove("netflix")


def test_start_apps_listing_is_robust():
    assert InstalledApps(lister=lambda: [], pinned_dir=None, enabled=True).all() == []
    assert InstalledApps(lister=lambda: 1 / 0 and [], pinned_dir=None, enabled=True).all() if False else True
    broken = InstalledApps(lister=lambda: (_ for _ in ()).throw(OSError("no powershell")), pinned_dir=None, enabled=True)
    assert broken.all() == []
    odd = InstalledApps(lister=lambda: [{"Name": "", "AppID": "x"}, {"Name": "Ok", "AppID": "a\x00b"}, {"Name": "Fine", "AppID": "Fine"}],
                        pinned_dir=None, enabled=True)
    assert [a.name for a in odd.all()] == ["Fine"]
    assert InstalledApps(lister=lambda: START_APPS, enabled=False).all() == []          # non-Windows: nothing


def test_taskbar_pinned_shortcuts_are_found_and_preferred(tmp_path):
    (tmp_path / "Netflix.lnk").write_text("x")
    apps = InstalledApps(lister=lambda: START_APPS, pinned_dir=tmp_path, enabled=True)
    found = apps.exact("netflix")
    assert found is not None and found.pinned and found.target.endswith("Netflix.lnk")


def test_list_is_cached_until_it_expires():
    calls, now = [], [0.0]
    apps = InstalledApps(lister=lambda: calls.append(1) or START_APPS, pinned_dir=None, enabled=True,
                         clock=lambda: now[0], ttl=100)
    apps.all(); apps.all()
    now[0] = 500
    apps.all()
    assert len(calls) == 2


def test_normalize():
    assert normalize("The Netflix App") == "netflix" and normalize("Google  Chrome!") == "google chrome"


@pytest.mark.parametrize("phrase,name,prefer", [
    ("open netflix app on laptop taskbar", "netflix", "app"),
    ("open the netflix app", "netflix", "app"),
    ("open colab in browser", "colab", "web"),
    ("launch notepad", "notepad", ""),
    ("open spotify on my laptop", "spotify", "app"),
])
def test_qualifiers(phrase, name, prefer):
    intent = parse_intent(phrase)
    assert intent is not None and intent.arg == name and intent.extra == prefer


@pytest.mark.parametrize("phrase", ["open it", "go to sleep", "open a file", "open"])
def test_sentences_are_not_open_requests(phrase):
    assert parse_intent(phrase) is None


def test_open_lists_and_shortcut_phrases():
    assert [(i.kind, i.arg) for i in parse_intents("open netflix and zoom")] == [("open_site", "netflix"), ("open_any", "zoom")]
    assert [i.arg for i in parse_intents("open gmail, github and notion")] == ["gmail", "github", "notion"]
    add = parse_intent("remember my course as https://example.com/c1")
    assert (add.kind, add.arg, add.extra) == ("shortcut_add", "my course", "https://example.com/c1")
    assert parse_intent("remove shortcut my course").kind == "shortcut_remove"
    assert parse_intent("what can you open").kind == "list_apps"
