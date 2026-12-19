import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(args, stdin, cwd):
    env = dict(os.environ, ALFRED_BACKEND="stub", ALFRED_OBSERVE="0", PYTHONPATH=str(ROOT),
               ALFRED_DATA_DIR=str(cwd / "data"))
    return subprocess.run([sys.executable, *args], input=stdin, cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=60)


def test_python_dash_m_alfred_starts_and_exits(tmp_path):
    out = run(["-m", "alfred"], "mode\nexit\n", tmp_path)
    assert out.returncode == 0, out.stderr
    assert "Alfred ready" in out.stdout and "Current mode: learn" in out.stdout


def test_run_cli_script_works_from_a_fresh_clone(tmp_path):
    env_free = dict(os.environ, ALFRED_BACKEND="stub", ALFRED_OBSERVE="0", ALFRED_DATA_DIR=str(tmp_path / "data"))
    env_free.pop("PYTHONPATH", None)            # no install, no path help: like a fresh clone
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "run_cli.py")], input="exit\n",
                         cwd=tmp_path, env=env_free, capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "Alfred ready" in out.stdout


def test_service_help_and_unknown_action(tmp_path):
    out = run(["-m", "alfred.service", "bogus"], "", tmp_path)
    assert out.returncode == 2 and "alfred.service run" in out.stdout
