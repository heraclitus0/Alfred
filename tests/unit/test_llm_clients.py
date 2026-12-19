import io
import json
import urllib.error

import pytest

from alfred.exceptions import LLMError
from alfred.llm.base import is_substantive
from alfred.llm.factory import make_llm_client
from alfred.llm.gemini_client import GeminiConsultClient
from alfred.llm.ollama_client import OllamaConsultClient
from alfred.settings import Settings


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_returning(payload):
    return lambda req, timeout=None: FakeResponse(json.dumps(payload).encode())


def test_ollama_returns_text():
    client = OllamaConsultClient("m", opener=opener_returning({"response": " hello "}))
    assert client.ask("hi") == "hello"


def test_ollama_unreachable_raises_instead_of_returning_error_text():
    def boom(req, timeout=None):
        raise urllib.error.URLError("refused")
    with pytest.raises(LLMError, match="ollama serve"):
        OllamaConsultClient("m", opener=boom).ask("hi")


def test_ollama_empty_response_raises():
    with pytest.raises(LLMError):
        OllamaConsultClient("m", opener=opener_returning({"response": "  "})).ask("hi")


def test_ollama_missing_model_hint():
    def not_found(req, timeout=None):
        raise urllib.error.HTTPError("u", 404, "nf", {}, None)
    with pytest.raises(LLMError, match="ollama pull"):
        OllamaConsultClient("qwen3.5:9b", opener=not_found).ask("hi")


def test_gemini_requires_key():
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        GeminiConsultClient("m", api_key="").ask("hi")


def test_gemini_retries_on_rate_limit():
    calls, sleeps = [], []

    def opener(req, timeout=None):
        calls.append(1)
        if len(calls) < 3:
            raise urllib.error.HTTPError("u", 429, "rl", {}, None)
        return FakeResponse(json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}).encode())

    client = GeminiConsultClient("m", api_key="k", opener=opener, sleep=sleeps.append)
    assert client.ask("hi") == "ok"
    assert sleeps == [30, 60]


def test_factory_and_unknown_backend():
    assert make_llm_client(Settings(backend="stub")).ask("x")
    with pytest.raises(LLMError):
        make_llm_client(Settings(backend="nope"))


def test_is_substantive_rejects_error_markers():
    assert not is_substantive("[Ollama error: refused]")
    assert not is_substantive("")
    assert not is_substantive("short")
    assert is_substantive("A real and long enough answer.")


def test_default_model_is_configurable(monkeypatch):
    monkeypatch.setenv("ALFRED_MODEL", "gemma4:12b")
    assert Settings.from_env().model == "gemma4:12b"


def test_assistant_requests_json_mode_and_low_temperature_others_do_not():
    sent = []

    def capture(req, timeout=None):
        sent.append(json.loads(req.data))
        return FakeResponse(json.dumps({"response": "{}"}).encode())

    client = OllamaConsultClient("llama3.2:3b", opener=capture)
    client.ask("q", consultation_type="assistant")
    client.ask("q", consultation_type="world")
    assert sent[0]["format"] == "json" and sent[0]["options"]["temperature"] == 0.2
    assert "format" not in sent[1] and "options" not in sent[1]


def test_default_model_is_llama_3_2_3b():
    assert Settings().model == "llama3.2:3b"
