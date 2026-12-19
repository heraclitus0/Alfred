from __future__ import annotations
import time

from alfred.exceptions import AlfredError


class PromotionManager:
    """Stores proposals awaiting approval, and records approved ones."""

    PENDING = "pending_improvements"

    def __init__(self, memory) -> None:
        self.memory = memory

    def hold(self, result: dict) -> None:
        self.memory.put(self.PENDING, result["target"], {"held_at": time.time(), "result": result})

    def pending(self, target: str) -> dict | None:
        entry = self.memory.get_latest(self.PENDING, target)
        if not entry or entry.get("cleared"):
            return None
        return entry["result"]

    def promote(self, result: dict) -> None:
        if not result.get("validated"):
            raise AlfredError("Refusing to promote a proposal that did not validate.")
        self.memory.put("promotions", result["target"], {"promoted_at": time.time(), "result": result})
        self.memory.put(self.PENDING, result["target"], {"cleared": True, "cleared_at": time.time()})
