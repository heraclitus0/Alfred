from __future__ import annotations


class DiagnosticsEngine:
    def __init__(self, memory, ladder=None) -> None:
        self.memory = memory
        self.ladder = ladder

    def inspect_target(self, target: str) -> dict:
        evidence = {
            "target": target,
            "symptoms": [],
            "recent_context": self.memory.list_recent("consultation_learning", limit=5),
        }
        if target == "recommendation_logic" and self.ladder is not None:
            accepts, dismissals = self.ladder.totals()
            total = accepts + dismissals
            evidence["suggestion_stats"] = {"accepted": accepts, "dismissed": dismissals}
            if total and dismissals / total > 0.5:
                evidence["symptoms"].append(
                    f"{dismissals} of {total} suggestions were dismissed: routines may be over-fitted or too eager")
        if not evidence["symptoms"]:
            evidence["symptoms"] = ["needs better specificity", "needs more concrete next steps"]
        return evidence
