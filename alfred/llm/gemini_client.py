from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Callable

from alfred.exceptions import LLMError
from alfred.llm.base import BaseConsultClient


class GeminiConsultClient(BaseConsultClient):
    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        timeout: float = 60.0,
        opener: Callable = urllib.request.urlopen,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        self.model = model
        self.timeout = timeout
        self._open = opener
        self._sleep = sleep

    def ask(self, prompt: str, thread_id: str | None = None, consultation_type: str | None = None) -> str:
        if not self.api_key:
            raise LLMError("GEMINI_API_KEY is not set.")
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()
        headers = {"Content-Type": "application/json", "x-goog-api-key": self.api_key}
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                request = urllib.request.Request(url, data=body, headers=headers)
                with self._open(request, timeout=self.timeout) as response:
                    data = json.loads(response.read())
                text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                if not text:
                    raise LLMError("Gemini returned an empty response.")
                return text
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code == 429 and attempt < 2:
                    self._sleep(30 * (attempt + 1))   # rate limited: back off and retry
                    continue
                break
            except (urllib.error.URLError, OSError, ValueError, KeyError, IndexError) as exc:
                last_error = exc
                break
        raise LLMError(f"Gemini request failed: {last_error}")
