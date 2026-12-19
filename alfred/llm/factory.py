from __future__ import annotations

from alfred.exceptions import LLMError
from alfred.llm.base import BaseConsultClient
from alfred.settings import Settings


def make_llm_client(settings: Settings) -> BaseConsultClient:
    """Build the backend named by ALFRED_BACKEND. All of them share one model setting."""
    backend = settings.backend
    if backend == "ollama":
        from alfred.llm.ollama_client import OllamaConsultClient
        return OllamaConsultClient(settings.model, settings.ollama_url, settings.llm_timeout)
    if backend == "openai":
        from alfred.llm.openai_client import OpenAIConsultClient
        return OpenAIConsultClient(settings.model)
    if backend == "gemini":
        from alfred.llm.gemini_client import GeminiConsultClient
        return GeminiConsultClient(settings.model)
    if backend == "stub":
        from alfred.llm.stub_client import StubClient
        return StubClient()
    raise LLMError(f"Unknown ALFRED_BACKEND '{backend}'. Use ollama, openai, gemini or stub.")
