import pytest

from alfred.cli.commands import handle_command, mode_name
from alfred.types import Mode


@pytest.fixture
def rt(settings):
    from alfred.app import build_runtime
    r = build_runtime(settings)
    r.boot()
    return r


def test_mode_words_and_old_codes_are_equivalent(rt):
    assert mode_name(rt) == "learn"
    assert "suggest" in handle_command(rt, "mode suggest") and rt.state.mode == Mode.MONITORING
    handle_command(rt, "mode learn")
    handle_command(rt, "777")
    assert mode_name(rt) == "suggest"
    handle_command(rt, "mode auto")
    assert rt.state.mode == Mode.ACTIVE
    handle_command(rt, "999")
    assert mode_name(rt) == "learn"


def test_mode_without_argument_shows_state_and_options(rt):
    text = handle_command(rt, "mode")
    assert "Current mode: learn" in text and "mode auto" in text and "stop" in text
    assert "mode in words: learn" in handle_command(rt, "status")


def test_bad_word_and_stop(rt):
    assert "Choose one of" in handle_command(rt, "mode turbo")
    handle_command(rt, "stop")
    assert mode_name(rt) == "halted"


def test_word_form_is_remembered_like_the_codes(rt, settings):
    from alfred.core.mode_memory import restore_mode
    handle_command(rt, "mode suggest")
    from alfred.app import build_runtime
    r2 = build_runtime(settings); r2.boot()
    assert restore_mode(r2) == Mode.MONITORING
