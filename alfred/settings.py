"""Runtime settings, read once from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from alfred.constants import DATA_DIR

DEFAULT_MODEL = "llama3.2:3b"
DEFAULT_REDACT_PATTERNS = (
    r"[\w.+-]+@[\w-]+\.[\w.-]+",   # email addresses
    r"\b\d{6,}\b",                  # long numbers (account, phone, id)
)
DEFAULT_BLOCKED_APPS = ("keepass", "keepassxc", "1password", "bitwarden", "lastpass")


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _default_roots() -> tuple[str, ...]:
    try:
        home = Path.home()
    except (RuntimeError, OSError, KeyError):      # no home directory (a minimal environment): search no folders
        return ()
    return tuple(str(home / name) for name in ("Desktop", "Documents", "Downloads") if (home / name).is_dir())


def _list(value: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None:
        return default
    return tuple(part.strip() for part in value.split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    # language model
    backend: str = "ollama"                    # ollama | openai | gemini | stub
    model: str = DEFAULT_MODEL
    ollama_url: str = "http://localhost:11434"  # may point at another machine
    llm_timeout: float = 120.0
    allow_cloud_reflection: bool = False        # send habit summaries to a cloud backend?

    # storage
    data_dir: Path = DATA_DIR
    db_path: str = str(DATA_DIR / "runtime" / "alfred.db")

    # observation (everything stays on this machine)
    observe: bool = True
    sample_seconds: int = 5
    idle_threshold_seconds: int = 300
    title_mode: str = "full"                    # full | app_only
    redact_patterns: tuple[str, ...] = DEFAULT_REDACT_PATTERNS
    blocked_apps: tuple[str, ...] = DEFAULT_BLOCKED_APPS
    retention_days: int = 90

    # learning
    home_ssid: str | None = None                # None = learn it from usage
    arrival_gap_seconds: int = 1800
    arrival_window_seconds: int = 600
    min_support: int = 3
    half_life_days: float = 21.0

    # proactive behaviour
    proactive_seconds: int = 60
    max_autonomy: str = "auto"                  # suggest = never open apps by itself
    auto_after_accepts: int = 5
    max_suggestions_per_hour: int = 3
    quiet_start_hour: int = 23                  # no automatic launches in quiet hours
    quiet_end_hour: int = 7

    # heartbeat: its autonomous "thoughts" call the model, so they are off unless you ask
    heartbeat_think: bool = False
    heartbeat_seconds: int = 60

    # assistant
    file_roots: tuple[str, ...] = ()            # folders the assistant may search and open from
    agent_max_steps: int = 5
    context_retention_days: int = 10            # chat, actions and notes older than this are deleted
    embed_model: str = "nomic-embed-text"       # meaning-based memory search; skipped quietly if not installed ('ollama pull nomic-embed-text')
    rag_top_k: int = 5                          # how many remembered items are shown to the model per question

    extras: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        e = os.environ if env is None else env
        data_dir = Path(e.get("ALFRED_DATA_DIR") or DATA_DIR)
        return cls(
            backend=e.get("ALFRED_BACKEND", "ollama").strip().lower(),
            model=e.get("ALFRED_MODEL", DEFAULT_MODEL).strip(),
            ollama_url=e.get("ALFRED_OLLAMA_URL", "http://localhost:11434").rstrip("/"),
            llm_timeout=float(e.get("ALFRED_LLM_TIMEOUT", "120")),
            allow_cloud_reflection=_bool(e.get("ALFRED_ALLOW_CLOUD_REFLECTION"), False),
            data_dir=data_dir,
            db_path=e.get("ALFRED_DB_PATH") or str(data_dir / "runtime" / "alfred.db"),
            observe=_bool(e.get("ALFRED_OBSERVE"), True),
            sample_seconds=int(e.get("ALFRED_SAMPLE_SECONDS", "5")),
            idle_threshold_seconds=int(e.get("ALFRED_IDLE_SECONDS", "300")),
            title_mode=e.get("ALFRED_TITLE_MODE", "full").strip().lower(),
            redact_patterns=_list(e.get("ALFRED_REDACT_PATTERNS"), DEFAULT_REDACT_PATTERNS),
            blocked_apps=_list(e.get("ALFRED_BLOCKED_APPS"), DEFAULT_BLOCKED_APPS),
            retention_days=int(e.get("ALFRED_RETENTION_DAYS", "90")),
            home_ssid=(e.get("ALFRED_HOME_SSID") or None),
            max_autonomy=e.get("ALFRED_MAX_AUTONOMY", "auto").strip().lower(),
            heartbeat_think=_bool(e.get("ALFRED_HEARTBEAT_THINK"), False),
            heartbeat_seconds=int(e.get("ALFRED_HEARTBEAT_SECONDS", "60")),
            file_roots=(tuple(p for p in e["ALFRED_FILE_ROOTS"].split(os.pathsep) if p.strip())
                        if "ALFRED_FILE_ROOTS" in e else _default_roots()),
            agent_max_steps=int(e.get("ALFRED_AGENT_MAX_STEPS", "5")),
            context_retention_days=max(1, int(e.get("ALFRED_CONTEXT_RETENTION_DAYS", "10"))),
            rag_top_k=max(1, int(e.get("ALFRED_RAG_TOP_K", "5"))),
            embed_model=e.get("ALFRED_EMBED_MODEL", "nomic-embed-text").strip(),
            auto_after_accepts=int(e.get("ALFRED_AUTO_AFTER_ACCEPTS", "5")),
            max_suggestions_per_hour=int(e.get("ALFRED_MAX_SUGGESTIONS_PER_HOUR", "3")),
        )
