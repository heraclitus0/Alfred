"""One checkpoint every action passes through. Fails closed."""
from __future__ import annotations

from alfred.config_loader import domain_policy
from alfred.exceptions import ActionBlocked, ApprovalRequired


class ActionGuard:
    def __init__(self, kill_switch, audit=None) -> None:
        self.kill_switch = kill_switch
        self.audit = audit

    def check(self, domain: str, approved: bool = False, detail: str = "") -> None:
        """Raise unless the action is allowed.

        approved=True means a human said yes to this specific action just now.
        Policy values: false = allowed, true = needs approved=True,
        ladder = the trust ladder decides (the caller must have consulted it).
        """
        if self.kill_switch.engaged:
            self._log("blocked", domain, detail, "kill switch engaged")
            raise ActionBlocked("Alfred is halted (kill switch engaged).")
        policy = domain_policy(domain)
        if policy is None:
            self._log("blocked", domain, detail, "undeclared domain")
            raise ActionBlocked(f"Action domain '{domain}' is not declared in autonomy policy.")
        if policy.get("sensitivity") == "critical":
            self._log("blocked", domain, detail, "critical sensitivity")
            raise ActionBlocked(f"Action domain '{domain}' is critical and never automated.")
        if policy.get("approval") is True and not approved:
            self._log("needs_approval", domain, detail, "")
            raise ApprovalRequired(f"'{domain}' needs your explicit approval.")
        self._log("allowed", domain, detail, "")

    def _log(self, outcome: str, domain: str, detail: str, reason: str) -> None:
        if self.audit:
            self.audit.record("guard", {"outcome": outcome, "domain": domain, "detail": detail, "reason": reason})
