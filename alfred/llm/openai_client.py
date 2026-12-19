from __future__ import annotations

import os

from alfred.exceptions import LLMError
from alfred.llm.base import BaseConsultClient


class OpenAIConsultClient(BaseConsultClient):
    def __init__(self, model: str, api_key: str | None = None) -> None:
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.model = model

    def ask(self, prompt: str, thread_id: str | None = None, consultation_type: str | None = None) -> str:
        if not self.api_key:
            raise LLMError("OPENAI_API_KEY is not set.")
        try:
            from openai import OpenAI  # type: ignore
        except ImportError as exc:
            raise LLMError("The 'openai' package is not installed (pip install openai).") from exc
        try:
            response = OpenAI(api_key=self.api_key).responses.create(model=self.model, input=prompt)
        except Exception as exc:  # the SDK raises many types; report them uniformly
            raise LLMError(f"OpenAI request failed: {exc}") from exc
        text = (getattr(response, "output_text", "") or "").strip()
        if not text:
            raise LLMError("OpenAI returned an empty response.")
        return text
