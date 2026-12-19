from alfred.cli.commands import handle_command


def test_runtime_boot_and_status(runtime):
    assert runtime.status().mode.value == "PASSIVE"


def test_exit_from_active_mode_does_not_crash(runtime):
    handle_command(runtime, "888")
    try:
        handle_command(runtime, "exit")
    except SystemExit:
        pass
    assert runtime.status().mode.value == "OFF"


def test_unknown_and_empty_commands(runtime):
    assert "Unknown command" in handle_command(runtime, "stauts")      # a typo of a real command
    assert handle_command(runtime, "") == ""
