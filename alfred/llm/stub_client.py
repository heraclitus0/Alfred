from __future__ import annotations

from alfred.llm.base import BaseConsultClient


class StubClient(BaseConsultClient):
    """Offline, deterministic backend for demos and tests. Select with ALFRED_BACKEND=stub."""

    def ask(self, prompt: str, thread_id: str | None = None, consultation_type: str | None = None) -> str:
        return (
            f"[stub:{consultation_type or 'consultation'}] This is a placeholder answer from the "
            f"offline stub backend. Prompt began: {prompt[:120]!r}"
        )
