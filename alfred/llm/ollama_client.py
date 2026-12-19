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

    def warm(self) -> None:
        """Load the model into memory now (an empty request), so the first real question is not the slow one."""
        body = json.dumps({"model": self.model, "keep_alive": "30m"}).encode()
        request = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        try:
            with self._open(request, timeout=self.timeout) as response:
                response.read()
        except (urllib.error.URLError, OSError, ValueError):
            pass                                                # not running yet: the real question will say so

    def ask(self, prompt: str, thread_id: str | None = None, consultation_type: str | None = None) -> str:
        payload = {"model": self.model, "prompt": prompt, "stream": False, "keep_alive": "30m"}   # stay loaded: no cold start per question
        if consultation_type == "assistant":
            # The assistant protocol is one JSON object per reply. Forcing JSON makes small models
            # (3B) far more reliable, and a low temperature keeps tool choices steady.
            payload["format"] = "json"
            payload["options"] = {"temperature": 0.2}
        body = json.dumps(payload).encode()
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
