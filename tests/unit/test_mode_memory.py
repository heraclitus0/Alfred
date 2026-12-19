from alfred.cli.commands import handle_command
from alfred.core.mode_memory import restore_mode
from alfred.types import Mode


def fresh(settings):
    from alfred.app import build_runtime
    rt = build_runtime(settings)
    rt.boot()
    return rt


def test_monitoring_survives_a_restart(settings):
    rt = fresh(settings)
    handle_command(rt, "777")
    rt2 = fresh(settings)
    assert rt2.state.mode == Mode.PASSIVE          # boot always starts passive
    assert restore_mode(rt2) == Mode.MONITORING


def test_active_and_halt_are_never_restored(settings):
    rt = fresh(settings)
    handle_command(rt, "888")
    assert restore_mode(fresh(settings)) == Mode.PASSIVE
    handle_command(rt, "666")
    assert restore_mode(fresh(settings)) == Mode.PASSIVE


def test_missing_or_corrupt_file_is_ignored(settings):
    rt = fresh(settings)
    (settings.data_dir / "mode.txt").write_text("garbage")
    assert restore_mode(rt) == Mode.PASSIVE
