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


def test_open_chrome_still_uses_the_app_launcher_not_the_web(runtime):
    opened, llm = setup(runtime)
    assert "never seen" in handle_command(runtime, "open chrome")
    assert opened == []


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
