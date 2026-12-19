"""Loads the YAML policy files in configs/ (fails closed: unknown domains are not allowed)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from alfred.constants import ROOT

CONFIG_DIR = ROOT / "configs"


@lru_cache(maxsize=None)
def load_yaml(name: str) -> dict:
    path = CONFIG_DIR / f"{name}.yaml"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def domain_policy(domain: str) -> dict | None:
    """Return the policy for an action domain, or None if the domain is not declared."""
    return (load_yaml("autonomy_policies").get("domains") or {}).get(domain)
