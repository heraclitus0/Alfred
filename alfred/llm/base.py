from __future__ import annotations


class BaseConsultClient:
    """A language-model backend. Implementations must raise LLMError on failure,
    never return an error message as if it were an answer."""

    def ask(self, prompt: str, thread_id: str | None = None, consultation_type: str | None = None) -> str:
        raise NotImplementedError


def looks_like_error(text: str) -> bool:
    head = text.strip()[:80].lower()
    return head.startswith("[") and "error" in head


def is_substantive(text: str | None, min_chars: int = 20) -> bool:
    """True if text is a real answer: long enough and not an error marker."""
    return bool(text) and len(text.strip()) >= min_chars and not looks_like_error(text)
