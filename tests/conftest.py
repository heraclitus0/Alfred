import pytest

from alfred.settings import Settings


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Isolated settings: everything lives in tmp_path, the offline stub backend is used."""
    monkeypatch.setenv("ALFRED_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ALFRED_DB_PATH", str(tmp_path / "alfred.db"))
    monkeypatch.setenv("ALFRED_BACKEND", "stub")
    monkeypatch.setenv("ALFRED_OBSERVE", "0")
    return Settings.from_env()


@pytest.fixture
def runtime(settings):
    from alfred.app import build_runtime
    rt = build_runtime(settings)
    rt.boot()
    return rt
