"""Print the replay score for your recorded history (same as the 'score' command)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from alfred.app import build_runtime  # noqa: E402
from alfred.learning.replay import replay  # noqa: E402

if __name__ == "__main__":
    runtime = build_runtime()
    settings = runtime.registry.get("settings")
    store = runtime.registry.get("activity_store")
    print(replay(store.since(time.time() - settings.retention_days * 86400), settings).describe())
