"""Desktop notifications. Windows toast via PowerShell, macOS/Linux native tools, else stdout.

Text is passed to the OS as data (an argument or environment variable), never spliced into code.
"""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Callable

_PS_SCRIPT = (
    "[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime];"
    "$t=[Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02');"
    "$n=$t.GetElementsByTagName('text');"
    "[void]$n.Item(0).AppendChild($t.CreateTextNode($env:ALFRED_TOAST_TITLE));"
    "[void]$n.Item(1).AppendChild($t.CreateTextNode($env:ALFRED_TOAST_BODY));"
    "$toast=[Windows.UI.Notifications.ToastNotification]::new($t);"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Alfred').Show($toast)"
)


def _run(cmd: list[str], env: dict | None = None) -> bool:
    try:
        subprocess.run(cmd, check=True, timeout=10, capture_output=True, env=env)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def send_toast(title: str, body: str, platform: str | None = None, runner: Callable = _run) -> bool:
    """Try a native notification; return False if none worked (caller falls back to printing)."""
    platform = platform or sys.platform
    title, body = title[:100], body[:300]
    if platform.startswith("win"):
        env = dict(os.environ, ALFRED_TOAST_TITLE=title, ALFRED_TOAST_BODY=body)
        return runner(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_SCRIPT], env)
    if platform == "darwin":
        script = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
        return runner(["osascript", "-e", script, title, body])
    return runner(["notify-send", "--", title, body])
