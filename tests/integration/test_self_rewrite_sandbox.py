import pytest

from alfred.cli.commands import handle_command
from alfred.exceptions import ApprovalRequired


def test_improvement_is_held_until_approved(runtime):
    result = runtime.run_self_improvement("prompts")
    assert result["validated"] is True
    assert result["status"] == "pending_approval"
    assert runtime.registry.get("memory").get_latest("promotions", "prompts") is None
    runtime.approve_improvement("prompts")
    assert runtime.registry.get("memory").get_latest("promotions", "prompts") is not None


def test_protected_targets_are_refused(runtime):
    with pytest.raises(ApprovalRequired):
        runtime.run_self_improvement("kill_switch")


def test_approve_without_pending_is_a_clean_error(runtime):
    assert "Cannot do that" in handle_command(runtime, "approve prompts")


def test_halted_runtime_refuses_actions(runtime):
    handle_command(runtime, "666")
    assert "halted" in handle_command(runtime, "improve prompts").lower()
