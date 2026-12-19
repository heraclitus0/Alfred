from alfred.cli.commands import handle_command


class Scripted:
    def __init__(self):
        self.prompts = []

    def ask(self, prompt, thread_id=None, consultation_type=None):
        self.prompts.append(prompt)
        return '{"answer": "model"}'


def setup(runtime):
    opened = []
    web = runtime.registry.get("web")
    web._open = lambda url: opened.append(url) or True
    web._fetch = lambda url: '"videoId":"abcdefghijk"'
    llm = Scripted()
    runtime.registry.get("assistant").llm = llm
    return opened, llm


def test_youtube_and_mood_and_ai_commands_work_without_the_model(runtime):
    opened, llm = setup(runtime)
    assert "top YouTube result" in handle_command(runtime, "open youtube and play latest top video on doomsday trailer")
    assert "sad mood" in handle_command(runtime, "i feel sad play some music")
    assert "Claude with your prompt" in handle_command(runtime, "open claude and ask what is entropy")
    assert "YouTube Music" in handle_command(runtime, "play my recently played playlist")
    assert opened[0].endswith("watch?v=abcdefghijk")
    assert opened[2].startswith("https://claude.ai/new?q=what")
    assert llm.prompts == []                     # not one of these touched the model


def test_unknown_name_is_reported_with_help_and_opens_nothing(runtime):
    opened, llm = setup(runtime)
    out = handle_command(runtime, "open chrome")
    assert "could not find 'chrome'" in out and "apps" in out
    assert opened == [] and llm.prompts == []


def test_halted_alfred_opens_nothing(runtime):
    opened, llm = setup(runtime)
    handle_command(runtime, "stop")
    assert "Cannot do that" in handle_command(runtime, "open youtube")
    assert opened == []


def test_questions_about_alfred_are_answered_from_facts_not_the_model(runtime):
    opened, llm = setup(runtime)
    out = handle_command(runtime, "now you are in learn mode are you?,what more modes are there and what have you learnt or observed")
    assert "I am in 'learn' mode" in out and "mode suggest" in out and "mode auto" in out
    assert "No routines yet" in out and "focus segments" in out
    assert llm.prompts == []


def test_go_without_number_runs_the_only_waiting_action(tmp_path, monkeypatch):
    from alfred.cli import commands
    ran = []

    class Q:
        def pending(self):
            return [type("P", (), {"id": 4})()]
        def go(self, pid):
            ran.append(pid)
            return "done"

    class R:
        class registry:
            @staticmethod
            def get(name):
                return Q()

            @staticmethod
            def has(name):
                return False
    assert commands._go(R, "") == "done" and ran == [4]


def test_go_without_number_when_nothing_waits():
    from alfred.cli import commands

    class Q:
        def pending(self):
            return []

    class R:
        class registry:
            @staticmethod
            def get(name):
                return Q()
    assert "nothing" in commands._go(R, "").lower() or "no action" in commands._go(R, "").lower()



def test_vague_request_asks_then_uses_the_next_message(runtime):
    opened, llm = setup(runtime)
    reply = handle_command(runtime, "open the top video in youtube")
    assert "look for" in reply.lower() and opened == []
    assert "top YouTube result" in handle_command(runtime, "the movie name is dooms day")
    assert opened[0].endswith("watch?v=abcdefghijk") and llm.prompts == []


def test_slot_can_be_cancelled_and_does_not_swallow_real_commands(runtime):
    opened, llm = setup(runtime)
    handle_command(runtime, "play something on youtube")
    assert "cancel" in handle_command(runtime, "never mind").lower() and opened == []
    handle_command(runtime, "play something on youtube")
    assert "mode" in handle_command(runtime, "status").lower() and opened == []      # a real command wins
    assert "Opened" in handle_command(runtime, "open github")                          # and the slot is gone
    assert len(opened) == 1


def test_search_commands(runtime):
    opened, llm = setup(runtime)
    handle_command(runtime, "search wikipedia for alan turing")
    handle_command(runtime, "navigate to pune airport")
    assert opened == ["https://en.wikipedia.org/w/index.php?search=alan+turing",
                      "https://www.google.com/maps/search/pune+airport"]


def test_chained_requests_run_in_order_and_again_repeats(runtime):
    opened, llm = setup(runtime)
    reply = handle_command(runtime, "open gmail and github")
    assert opened == ["https://mail.google.com/", "https://github.com/"] and reply.count("Opened") == 2
    handle_command(runtime, "again")
    assert len(opened) == 4
    handle_command(runtime, "repeat")
    assert len(opened) == 6


def test_again_with_nothing_to_repeat(runtime):
    opened, llm = setup(runtime)
    assert "nothing to repeat" in handle_command(runtime, "again").lower()


def test_open_anything_end_to_end(runtime, tmp_path):
    from alfred.actions.apps.installed import InstalledApps
    opened, llm = setup(runtime)
    launched = []
    opener = runtime.registry.get("opener")
    opener.installed = InstalledApps(lister=lambda: [{"Name": "Netflix", "AppID": "Netflix.App"}],
                                     launcher=launched.append, pinned_dir=None, enabled=True)
    assert "Netflix app" in handle_command(runtime, "open netflix app on laptop taskbar")
    assert "Opened colab" in handle_command(runtime, "open colab in browser")
    assert "Saved" in handle_command(runtime, "remember my course as https://example.com/c1")
    assert "your shortcut" in handle_command(runtime, "open my course")
    assert "Sites:" in handle_command(runtime, "what can you open")
    assert "Removed" in handle_command(runtime, "remove shortcut my course")
    assert "could not find 'course'" in handle_command(runtime, "open my course")
    assert [a.name for a in launched] == ["Netflix"]
    assert opened == ["https://colab.research.google.com/", "https://example.com/c1"] and llm.prompts == []


def test_netflix_requests_from_the_screenshot_never_touch_youtube(runtime):
    from alfred.actions.apps.installed import InstalledApps
    opened, llm = setup(runtime)
    launched = []
    runtime.registry.get("opener").installed = InstalledApps(
        lister=lambda: [{"Name": "Netflix", "AppID": "Netflix.App"}], launcher=launched.append, pinned_dir=None, enabled=True)
    out = handle_command(runtime, "can you play top 1 movie in india in netflix")
    assert "Top 10 for India" in out and "cannot" in out
    out = handle_command(runtime, "can you open netflix and play latest movie")
    assert "Netflix app" in out and "cannot choose a profile" in out and "search netflix for latest movie" in out
    assert opened == ["https://www.netflix.com/tudum/top10/india"]          # only the Top 10 page; nothing on youtube.com
    assert [a.name for a in launched] == ["Netflix"] and llm.prompts == []   # the app was launched exactly once
    assert "Netflix search for 'dune'" in handle_command(runtime, "play dune on netflix")
    assert opened[-1] == "https://www.netflix.com/search?q=dune"


def test_browser_mode_routes_netflix_requests_to_the_driver_and_off_keeps_the_old_behaviour(runtime):
    opened, llm = setup(runtime)
    browser = runtime.registry.get("browser")
    calls = []
    browser.run = lambda name, **kw: calls.append((name, kw)) or f"driven {name}"
    out = handle_command(runtime, "play dune on netflix")
    assert "Netflix search" in out and "browser on" in out and calls == []          # off: search page + a hint
    browser.set_enabled(True)
    assert handle_command(runtime, "play dune on netflix") == "driven netflix_play"
    assert handle_command(runtime, "play top 1 movie in india in netflix") == "driven netflix_top"
    out = handle_command(runtime, "can you open netflix and play latest movie")
    assert "cannot drive the desktop app" in out and "driven netflix_play" in out
    assert calls == [("netflix_play", {"q": "dune"}), ("netflix_top", {"country": "india"}), ("netflix_play", {"q": "latest movie"})]
    assert "Browser control is ON" in handle_command(runtime, "browser status")
    assert "Use:" in handle_command(runtime, "browser dance")
    handle_command(runtime, "browser login netflix")
    handle_command(runtime, "browser send claude hello there")
    assert calls[-2:] == [("login_netflix", {}), ("claude_send", {"q": "hello there"})]
    browser.set_enabled(False)
    assert "Netflix search" in handle_command(runtime, "play dune on netflix")


def test_desktop_app_control_asks_once_then_plays_in_the_real_app_not_a_browser(runtime, tmp_path):
    from alfred.actions.desktop.control import DesktopControl
    from tests.unit.test_desktop import FakeNetflix, Guard
    opened, llm = setup(runtime)
    fake = FakeNetflix()
    runtime.registry.register("desktop", DesktopControl(Guard(), tmp_path / "d", fake, (), sleep=lambda s: None))
    browser_calls = []
    runtime.registry.get("browser").run = lambda *a, **k: browser_calls.append(a) or "browser"

    assert "off" in handle_command(runtime, "click play in netflix")
    assert "Netflix search" in handle_command(runtime, "play dune on netflix")           # off: old web behaviour, nothing driven
    assert fake.clicked == []

    assert "Desktop control is ON" in handle_command(runtime, "desktop on")
    out = handle_command(runtime, "play dune on netflix")
    assert "desktop allow netflix" in out and fake.clicked == []                         # needs your OK first, nothing clicked
    assert "may now click" in handle_command(runtime, "desktop allow netflix")
    out = handle_command(runtime, "again")                                               # the refused request is repeated
    assert fake.clicked == ["Asha", "Search", "Dune", "Play"] and "Pressed Play" in out
    assert browser_calls == [] and opened == ["https://www.netflix.com/search?q=dune"]  # no browser, no new web page

    fake.state, fake.clicked = "profiles", []
    handle_command(runtime, "play top 1 movie in india in netflix")
    assert fake.clicked == ["Asha", "Movie A", "Play"]

    fake.state, fake.clicked = "title", []
    assert "Clicked 'Play'" in handle_command(runtime, "click play in netflix")
    assert "will not click" in handle_command(runtime, "click buy now in netflix")
    assert "Cannot do that" in handle_command(runtime, "click play in notepad")


def test_desktop_commands_cannot_be_given_by_voice_and_unsupported_systems_fall_back(runtime, tmp_path):
    from alfred.actions.desktop.control import DesktopControl
    from alfred.voice.voice import voice_allowed
    from tests.unit.test_desktop import Guard

    class NotWindows:
        def available(self):
            return "Desktop control only works on Windows."

    assert not voice_allowed("desktop allow netflix") and not voice_allowed("desktop on")
    opened, _ = setup(runtime)
    d = DesktopControl(Guard(), tmp_path / "d", NotWindows(), ())
    runtime.registry.register("desktop", d)
    d.set_enabled(True)
    assert "Netflix search" in handle_command(runtime, "play dune on netflix")           # backend unusable here, so the web page is used
    assert handle_command(runtime, "desktop on") == "Desktop control only works on Windows."
    assert "Not usable here" in handle_command(runtime, "desktop status")
