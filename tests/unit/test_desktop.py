import pytest

from alfred.actions.desktop.backend import Element
from alfred.actions.desktop.control import DesktopControl, NeedsApproval, StepFailed
from alfred.exceptions import ActionBlocked, AlfredError


def E(name, role="Button", left=0, top=0, w=200, h=200, secret=False):
    return Element(name, role, left, top, left + w, top + h, secret, ref=name)


class FakeNetflix:
    """A small stand-in for the Netflix app: profiles -> home -> search -> results -> title page. Positions matter."""

    def __init__(self, with_search_box=False):
        self.state, self.clicked, self.typed, self.pressed, self.played = "profiles", [], [], [], []
        self.window = object()
        self.present = True
        self.extra_secret = False

    def available(self):
        return None

    def find_window(self, app):
        return self.window if self.present and app == "netflix" else None

    def focus(self, window):
        pass

    def elements(self, window, limit=400):
        s = self.state
        if s == "profiles":      # DOM order is NOT screen order: the left-most profile is listed last
            return [E("Who's watching?", "Text", 300, 50, 600, 60), E("Ben", left=500, top=300), E("Kid", left=800, top=300),
                    E("Asha", left=200, top=300), E("Manage Profiles", left=300, top=620, w=200, h=70)]
        if s == "home":
            return [E("Search", "Button", 900, 10, 80, 40), E("Top 10 Movies Today", "Text", 100, 200, 400, 40),
                    E("Movie B", left=450, top=260), E("Movie A", left=200, top=260),
                    E("Because you watched", "Text", 100, 520, 400, 40), E("Other X", left=200, top=580)]
        if s == "searching":
            return [E("Search", "Edit", 900, 10, 300, 40)]
        if s == "results":
            return [E("Search", "Edit", 900, 10, 300, 40), E("Dune Part Two", left=500, top=120), E("Dune", left=200, top=120),
                    E("Something else", left=200, top=450)]
        if s == "title":
            els = [E("Play", "Button", 200, 300, 150, 50), E("Buy now", "Button", 400, 300, 150, 50)]
            return els + ([E("Password", "Edit", 200, 400, 150, 40, secret=True)] if self.extra_secret else [])
        return []

    def click(self, el):
        self.clicked.append(el.name)
        n = el.name
        if self.state == "profiles" and n in ("Asha", "Ben", "Kid"):
            self.state = "home"
        elif self.state == "home" and n == "Search":
            self.state = "searching"
        elif self.state in ("home", "results") and n.startswith(("Movie", "Dune")):
            self.state = "title"
        elif self.state == "title" and n == "Play":
            self.played.append(n)

    def type_text(self, el, text):
        self.typed.append(text)

    def type_focused(self, text):
        self.typed.append(text)

    def press(self, keys):
        self.pressed.append(keys)
        if self.state == "searching" and keys == "{ENTER}":
            self.state = "results"


class Guard:
    def __init__(self, blocked=False):
        self.blocked = blocked

    def check(self, domain, approved=False, detail=""):
        if self.blocked:
            raise ActionBlocked("Alfred is halted (kill switch engaged).")


def make(tmp_path, backend=None, guard=None, blocked=("bitwarden",)):
    backend = backend or FakeNetflix()
    d = DesktopControl(guard or Guard(), tmp_path, backend, blocked, sleep=lambda s: None)
    return d, backend


def ready(tmp_path, **kw):
    d, b = make(tmp_path, **kw)
    d.set_enabled(True)
    d.allow("netflix")
    return d, b


def test_netflix_picks_the_leftmost_profile_searches_opens_the_first_result_and_presses_play(tmp_path):
    d, b = ready(tmp_path)
    msg = d.play("netflix", "dune")
    assert b.clicked == ["Asha", "Search", "Dune", "Play"]          # Asha is listed last in the DOM but is left-most on screen
    assert b.typed == ["dune"] and b.pressed == ["{ENTER}"] and b.played == ["Play"]
    assert "left-most profile" in msg and "Pressed Play" in msg


def test_netflix_top_movie_opens_number_one_of_the_top_10_row_and_plays(tmp_path):
    d, b = ready(tmp_path)
    msg = d.play("netflix", "", kind="movie", top=True)
    assert b.clicked == ["Asha", "Movie A", "Play"] and "Top 10" in msg      # not 'Other X' from the row below


def test_it_needs_an_ok_per_app_and_the_switch_on(tmp_path):
    d, b = make(tmp_path)
    with pytest.raises(AlfredError, match="off"):
        d.click("netflix", "play")
    d.set_enabled(True)
    with pytest.raises(NeedsApproval, match="desktop allow netflix"):
        d.play("netflix", "dune")
    assert b.clicked == []
    d.allow("netflix")
    d.play("netflix", "dune")
    assert "netflix" in d.allowed_apps()
    d.revoke("netflix")
    with pytest.raises(NeedsApproval):
        d.click("netflix", "play")


def test_password_managers_and_the_kill_switch_are_never_controlled(tmp_path):
    d, b = make(tmp_path)
    d.set_enabled(True)
    with pytest.raises(AlfredError, match="blocked"):
        d.allow("Bitwarden")
    d.allow("netflix")
    d2, _ = make(tmp_path, guard=Guard(blocked=True))
    d2.set_enabled(True)
    with pytest.raises(ActionBlocked):
        d2.click("netflix", "play")


def test_buttons_that_spend_send_or_delete_are_refused_and_nothing_is_clicked(tmp_path):
    d, b = ready(tmp_path)
    b.state = "title"
    with pytest.raises(AlfredError, match="will not click"):
        d.click("netflix", "buy now")
    assert b.clicked == []


def test_password_boxes_are_never_listed_or_typed_into(tmp_path):
    d, b = ready(tmp_path)
    b.state, b.extra_secret = "title", True
    assert "Password" not in d.look("netflix")
    with pytest.raises(StepFailed, match="text box"):
        d.type("netflix", "hunter2")
    assert b.typed == []


def test_typing_and_keys_are_limited(tmp_path):
    d, b = ready(tmp_path)
    b.state = "searching"
    with pytest.raises(AlfredError):
        d.type("netflix", "x" * 500)
    with pytest.raises(AlfredError, match="I can press"):
        d.press("netflix", "alt+f4")
    assert d.press("netflix", "enter") == "Pressed enter in netflix." and b.pressed == ["{ENTER}"]


def test_when_stuck_it_says_where_and_shows_what_it_could_see(tmp_path):
    d, b = ready(tmp_path)
    b.state = "title"          # the home screen steps cannot be done from here
    with pytest.raises(StepFailed) as err:
        d.play("netflix", "dune")
    assert "stuck at" in str(err.value) and "Play" in str(err.value)


def test_a_missing_window_is_reported_not_guessed(tmp_path):
    ticks = iter(range(0, 1000, 5))
    d = DesktopControl(Guard(), tmp_path, FakeNetflix(), (), sleep=lambda s: None, clock=lambda: next(ticks))
    d.set_enabled(True)
    d.allow("netflix")
    d.backend.present = False
    with pytest.raises(StepFailed, match="cannot see a netflix window"):
        d.click("netflix", "play")
    assert d.has_window("netflix") is False


def test_look_lists_names_once_and_stores_nothing(tmp_path):
    d, b = ready(tmp_path)
    out = d.look("netflix")
    assert "Asha" in out and "not saved" in out
    assert sorted(p.name for p in tmp_path.iterdir()) == ["desktop.flag", "desktop_apps.json"]
