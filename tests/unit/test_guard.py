import pytest

from alfred.exceptions import ActionBlocked, ApprovalRequired
from alfred.safety.guard import ActionGuard


class Switch:
    engaged = False


def test_allows_low_sensitivity_domain():
    ActionGuard(Switch()).check("browser_open")


def test_unknown_domain_is_refused():
    with pytest.raises(ActionBlocked):
        ActionGuard(Switch()).check("format_disk")


def test_needs_approval_until_given():
    guard = ActionGuard(Switch())
    with pytest.raises(ApprovalRequired):
        guard.check("promote_rewrite")
    guard.check("promote_rewrite", approved=True)


def test_critical_is_never_allowed_even_when_approved():
    with pytest.raises(ActionBlocked):
        ActionGuard(Switch()).check("destructive_change", approved=True)


def test_kill_switch_blocks_everything():
    switch = Switch()
    switch.engaged = True
    with pytest.raises(ActionBlocked, match="halted"):
        ActionGuard(switch).check("browser_open")
