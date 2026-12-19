import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from alfred.app import build_runtime  # noqa: E402

if __name__ == "__main__":
    runtime = build_runtime()
    runtime.scheduler.run_once_due_jobs()
    print("Scheduler tick complete")
