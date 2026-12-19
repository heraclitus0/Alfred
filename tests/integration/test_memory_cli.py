import datetime
import time

from alfred.assistant.agent import Assistant
from alfred.cli.commands import handle_command
from alfred.observer.models import Segment


class Scripted:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def ask(self, prompt, thread_id=None, consultation_type=None):
        self.prompts.append(prompt)
        return self.replies.pop(0)


HALLUCINATION = ('{"answer": "You spent 30 minutes on a project called \'Personal Finance\' and 15 minutes '
                 'on a document called \'Budget Review\'."}')


def talk(runtime, *replies):
    llm = Scripted(*replies)
    runtime.registry.get("assistant").llm = llm
    return llm


def test_invented_answer_is_challenged_then_replaced_by_the_real_records(runtime):
    context = runtime.registry.get("context")
    context.add("note", "the demo is on friday", source="user")
    llm = talk(runtime, HALLUCINATION, HALLUCINATION)
    out = handle_command(runtime, "ok go on tell me more about my work sessions")
    assert "won't guess" in out and "the demo is on friday" in out and "Personal Finance" not in out
    assert "appear nowhere in RECORDS" in llm.prompts[1]                                  # it was told why
    assert [i.kind for i in context.since() if i.kind == "assistant"] == []               # and the lie was not stored
    assert "Personal Finance" not in runtime.registry.get("assistant")._conversation()


def test_a_corrected_answer_is_accepted_and_remembered(runtime):
    context = runtime.registry.get("context")
    talk(runtime, HALLUCINATION, '{"answer": "I do not know about any sessions."}')
    assert handle_command(runtime, "what were my sessions about") == "I do not know about any sessions."
    kinds = [(i.kind, i.text) for i in context.since() if i.kind in ("user", "assistant")]
    assert kinds == [("user", "what were my sessions about"), ("assistant", "I do not know about any sessions.")]


def test_the_model_is_shown_real_records(runtime):
    runtime.registry.get("context").add("note", "my gym bag is in the car")
    llm = talk(runtime, '{"answer": "ok"}')
    handle_command(runtime, "where is my gym bag")
    assert "RECORDS" in llm.prompts[0] and "my gym bag is in the car" in llm.prompts[0]


def test_conversation_survives_a_restart_but_only_for_ten_days(runtime):
    talk(runtime, '{"answer": "Hello there."}')
    handle_command(runtime, "hello alfred how are you")
    old = runtime.registry.get("assistant")
    fresh = Assistant(old.toolbox, Scripted(), old.settings, old.guard, retriever=old.retriever,
                      context=runtime.registry.get("context"))
    fresh._seed()
    assert list(fresh.talk) == [("hello alfred how are you", "Hello there.")]
    context = runtime.registry.get("context")
    context.clock = lambda: time.time() + 11 * 86400
    again = Assistant(old.toolbox, Scripted(), old.settings, old.guard, retriever=old.retriever, context=context)
    again._seed()
    assert list(again.talk) == []


def test_recall_questions_are_answered_from_records_without_the_model(runtime):
    llm = talk(runtime)
    store = runtime.registry.get("activity_store")
    midnight = datetime.datetime.combine(datetime.date.today(), datetime.time.min).timestamp()
    store.add(Segment(midnight + 600, midnight + 600 + 2400, "code", "c:\\code.exe", "Alfred - main.py"))
    out = handle_command(runtime, "what did I do today")
    assert "code 40m" in out and llm.prompts == []


def test_actions_and_notes_are_remembered_and_visible(runtime):
    web = runtime.registry.get("web")
    web._open = lambda url: True
    assert "Noted" in handle_command(runtime, "remember that the demo is on friday")
    handle_command(runtime, "open github")
    out = handle_command(runtime, "memory")
    assert "1 notes" in out and "1 actions" in out and "10 days" in out and "Opened github" in out
    assert "demo is on friday" in handle_command(runtime, "memory search demo")
    assert "Forgot 1" in handle_command(runtime, "memory forget demo")
    assert "Nothing in memory" in handle_command(runtime, "memory search demo")
    assert "Cleared" in handle_command(runtime, "memory clear")


def test_search_memory_tool(runtime):
    runtime.registry.get("context").add("note", "wifi password hint is on the fridge")
    tool = runtime.registry.get("toolbox")
    assert "fridge" in tool.call("search_memory", {"query": "wifi hint"})
    assert "Nothing in memory" in tool.call("search_memory", {"query": "unrelated zebra"})
    assert "error" in tool.call("search_memory", {})


def test_retention_setting_is_respected(settings, monkeypatch):
    import dataclasses
    from alfred.app import build_runtime
    rt = build_runtime(dataclasses.replace(settings, context_retention_days=3))
    assert rt.registry.get("context").retention_days == 3
    assert "kept for 3 days" in handle_command(rt, "memory")
