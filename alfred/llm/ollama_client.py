from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Callable

from alfred.exceptions import LLMError
from alfred.llm.base import BaseConsultClient


class OllamaConsultClient(BaseConsultClient):
    """Talks to an Ollama server (local, or another machine on your network)."""

    def __init__(
        self,
        model: str,
        base_url: str = "http://localhost:11434",
        timeout: float = 120.0,
        opener: Callable = urllib.request.urlopen,
    ) -> None:
        self.model = model
        self.url = base_url.rstrip("/") + "/api/generate"
        self.timeout = timeout
        self._open = opener

    def ask(self, prompt: str, thread_id: str | None = None, consultation_type: str | None = None) -> str:
        body = json.dumps({"model": self.model, "prompt": prompt, "stream": False}).encode()
        request = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        try:
            with self._open(request, timeout=self.timeout) as response:
                data = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            hint = f" Pull it with: ollama pull {self.model}" if exc.code == 404 else ""
            raise LLMError(f"Ollama returned HTTP {exc.code} for model '{self.model}'.{hint}") from exc
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise LLMError(
                f"Cannot reach Ollama at {self.url} ({exc}). Start it with 'ollama serve'."
            ) from exc
        text = (data.get("response") or "").strip()
        if not text:
            raise LLMError(f"Ollama model '{self.model}' returned an empty response.")
        return text
