import json
import time

from alfred.cli.commands import handle_command
from alfred.exceptions import LLMError
from alfred.observer.models import Segment


class Scripted:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def ask(self, prompt, thread_id=None, consultation_type=None):
        self.prompts.append(prompt)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def talk(runtime, *replies):
    llm = Scripted(*replies)
    runtime.registry.get("assistant").llm = llm
    return llm


def test_plain_sentences_reach_the_model_commands_do_not(runtime):
    llm = talk(runtime, '{"answer": "Hello! How can I help?"}')
    assert handle_command(runtime, "hello alfred") == "Hello! How can I help?"
    assert len(llm.prompts) == 1
    assert "Current mode" in handle_command(runtime, "mode")      # a command: model not called
    assert len(llm.prompts) == 1


def test_single_unknown_word_is_a_typo_not_a_chat(runtime):
    llm = talk(runtime)
    out = handle_command(runtime, "stauts")
    assert "Unknown command" in out and "status" in out and llm.prompts == []


def test_sentences_starting_with_a_command_word_are_chat_but_stop_stays_literal(runtime):
    llm = talk(runtime, '{"answer": "Today was busy."}', '{"answer": "ok"}')
    assert handle_command(runtime, "today was a long day") == "Today was busy."
    assert handle_command(runtime, "habits are hard to build") == "ok"
    assert "halted" in handle_command(runtime, "stop everything now").lower()
    assert len(llm.prompts) == 2


def test_single_word_greetings_are_chat_not_typos(runtime):
    llm = talk(runtime, '{"answer": "Hi there!"}', '{"answer": "Hello!"}', '{"answer": "Thanks!"}')
    assert handle_command(runtime, "hi") == "Hi there!"
    assert handle_command(runtime, "hello") == "Hello!"     # close to 'help' by letters, but not a typo of it
    assert handle_command(runtime, "thanks") == "Thanks!"
    assert len(llm.prompts) == 3


def test_question_mark_makes_a_single_word_a_question(runtime):
    talk(runtime, '{"answer": "Fine."}')
    assert handle_command(runtime, "hi?") == "Fine."


def test_follow_up_sees_the_earlier_exchange_and_reset_forgets(runtime):
    llm = talk(runtime, '{"answer": "You used code a lot."}', '{"answer": "Yesterday was lighter."}', '{"answer": "ok"}')
    handle_command(runtime, "how long was I in code today")
    handle_command(runtime, "and yesterday then")
    assert "how long was I in code today" in llm.prompts[1] and "You used code a lot." in llm.prompts[1]
    handle_command(runtime, "reset")
    handle_command(runtime, "something new here")
    assert "how long was I in code today" not in llm.prompts[2]


def test_model_down_gives_a_friendly_message_and_commands_still_work(runtime):
    talk(runtime, LLMError("connection refused"))
    out = handle_command(runtime, "tell me something about cats")
    assert "Is Ollama running" in out and "connection refused" in out
    assert "Current mode" in handle_command(runtime, "mode")


def test_app_open_is_queued_and_needs_go(runtime):
    now = time.time()
    runtime.registry.get("activity_store").add(Segment(now - 600, now - 300, "chrome", "C:\\chrome.exe", "x"))
    launched = []
    launcher = runtime.registry.get("launcher")
    launcher._open = launched.append
    launcher._exists = lambda p: True
    talk(runtime, json.dumps({"tool": "propose_app", "args": {"app": "chrome"}}), '{"answer": "Queued chrome."}')
    out = handle_command(runtime, "could you get chrome started for me")      # model-proposed: needs your go
    assert "go 1 / skip 1" in out and launched == []
    assert "Opened chrome" in handle_command(runtime, "go 1") and launched == ["C:\\chrome.exe"]


def test_unseen_app_cannot_be_queued(runtime):
    llm = talk(runtime, json.dumps({"tool": "propose_app", "args": {"app": "powershell"}}), '{"answer": "I cannot."}')
    handle_command(runtime, "could you get powershell going")
    assert "never seen" in llm.prompts[1] and handle_command(runtime, "actions").startswith("No actions")


def test_halted_alfred_does_not_chat(runtime):
    llm = talk(runtime)
    handle_command(runtime, "stop")
    assert "Cannot do that" in handle_command(runtime, "hello there") and llm.prompts == []


def test_typed_open_request_opens_directly_without_the_model(runtime):
    now = time.time()
    runtime.registry.get("activity_store").add(Segment(now - 600, now - 300, "chrome", "C:\\chrome.exe", "x"))
    launched = []
    launcher = runtime.registry.get("launcher")
    launcher._open = launched.append
    launcher._exists = lambda p: True
    llm = talk(runtime)
    assert "Opened chrome" in handle_command(runtime, "please open chrome for me")
    assert launched == ["C:\\chrome.exe"] and llm.prompts == []
