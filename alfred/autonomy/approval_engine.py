from __future__ import annotations

from alfred.autonomy.authority import ALLOWED_SAFE_REWRITE_TARGETS
from alfred.exceptions import ApprovalRequired
from alfred.safety.redlines import FORBIDDEN_SELF_REWRITE_TARGETS


class ApprovalEngine:
    def approve_rewrite_target(self, target: str) -> bool:
        return target in ALLOWED_SAFE_REWRITE_TARGETS and target not in FORBIDDEN_SELF_REWRITE_TARGETS

    def ensure_rewrite_target_allowed(self, target: str) -> None:
        if target in FORBIDDEN_SELF_REWRITE_TARGETS:
            raise ApprovalRequired(f"'{target}' is protected: Alfred may never rewrite it.")
        if not self.approve_rewrite_target(target):
            allowed = ", ".join(sorted(ALLOWED_SAFE_REWRITE_TARGETS))
            raise ApprovalRequired(f"Rewrite target '{target}' is not allowed. Allowed: {allowed}.")
