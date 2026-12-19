from __future__ import annotations

from alfred.llm.base import is_substantive


class SelfRewriteSandbox:
    def __init__(self, sandbox_manager) -> None:
        self.sandbox_manager = sandbox_manager

    def run(self, proposal: dict) -> dict:
        target = proposal["target"]
        response = proposal["response"]
        path = self.sandbox_manager.create_trial(target)
        candidate = path / "candidate_patch.txt"
        candidate.write_text(response, encoding="utf-8")
        return {
            "target": target,
            "sandbox_path": str(path),
            "candidate_path": str(candidate),
            "validated": is_substantive(response),   # a real answer, not an error marker
            "proposal": proposal,
        }
