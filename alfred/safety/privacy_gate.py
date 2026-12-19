"""Activity details (app names, project and document names) may only go to a cloud model if you opted in."""
from __future__ import annotations

from alfred.exceptions import ApprovalRequired

LOCAL_BACKENDS = ("ollama", "stub")


def ensure_llm_allowed(settings, purpose: str) -> None:
    if settings.backend in LOCAL_BACKENDS or settings.allow_cloud_reflection:
        return
    raise ApprovalRequired(
        f"{purpose} would be sent to the '{settings.backend}' cloud service. "
        "Set ALFRED_ALLOW_CLOUD_REFLECTION=1 if you accept that, or use a local Ollama model.")
