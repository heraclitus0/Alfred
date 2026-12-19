"""Asks the language model to reflect on anonymised habit summaries. Never sends window titles."""
from __future__ import annotations

import time

from alfred.exceptions import AlfredError, LLMError
from alfred.llm.base import is_substantive
from alfred.safety.privacy_gate import ensure_llm_allowed

PROMPT = """You are helping a person improve their laptop routines. Below is a statistical summary of
their habits (app names and percentages only). Give at most 3 short, concrete suggestions, such as
routines worth automating or friction you can see. Do not invent data that is not in the summary.

{summary}
"""


class Reflector:
    def __init__(self, habits, llm, memory, settings, guard, ladder=None) -> None:
        self.habits, self.llm, self.memory = habits, llm, memory
        self.settings, self.guard, self.ladder = settings, guard, ladder

    def build_summary(self) -> str:
        """Apps, order and confidence only. Network names become 'home'/'elsewhere'; no titles."""
        lines = []
        for r in self.habits.routines:
            apps = ", ".join(f"{a} ({round(r.app_confidence[a] * 100)}%)" for a in r.apps)
            lines.append(f"- {r.place}, {r.bucket}, {r.support} arrivals, opened in this order: {apps}")
        if self.ladder:
            accepts, dismissals = self.ladder.totals()
            if accepts or dismissals:
                lines.append(f"- Suggestions so far: {accepts} accepted, {dismissals} dismissed")
        return "\n".join(lines)

    def reflect(self) -> str:
        self.guard.check("habit_reflection")
        self.habits.refresh()
        if not self.habits.routines:
            raise AlfredError("No routines learned yet, so there is nothing to reflect on.")
        ensure_llm_allowed(self.settings, "Your habit summary")
        answer = self.llm.ask(PROMPT.format(summary=self.build_summary()), consultation_type="habit_reflection")
        if not is_substantive(answer):
            raise LLMError("The model's reflection was not usable.")
        self.memory.put("reflections", "latest", {"ts": time.time(), "text": answer})
        return answer
