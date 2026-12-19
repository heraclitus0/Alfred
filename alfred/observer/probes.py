"""Reads the machine's state. Windows is implemented; other systems get a no-op probe."""
from __future__ import annotations

import ntpath
import re
import subprocess
import sys
import time

from alfred.observer.models import Snapshot


def app_name_from_exe(path: str | None) -> str | None:
    """'C:\\Program Files\\Google\\Chrome\\chrome.exe' -> 'chrome'."""
    if not path:
        return None
    name = ntpath.basename(path.replace("/", "\\")).lower()
    return name[:-4] if name.endswith(".exe") else name or None


_SSID_RE = re.compile(r"^\s*SSID\s*:\s*(.*\S)\s*$", re.MULTILINE)   # BSSID lines start with 'B', so no match


def parse_ssid(netsh_output: str) -> str | None:
    """Extract the connected network name from `netsh wlan show interfaces` output."""
    match = _SSID_RE.search(netsh_output or "")
    return match.group(1) if match else None


class Probe:
    def snapshot(self) -> Snapshot | None:
        raise NotImplementedError


class NullProbe(Probe):
    """Used where observation is not supported. Never reports activity."""

    def snapshot(self) -> Snapshot | None:
        return None


class WindowsProbe(Probe):
    """Foreground app, window title, idle time, Wi-Fi name and power state via the Win32 API.

    Reads only these few facts. It does not read keystrokes, screen contents or file contents.
    """

    SSID_CACHE_SECONDS = 30

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._wt = wintypes
        self._user32 = ctypes.windll.user32
        self._kernel32 = ctypes.windll.kernel32
        self._kernel32.OpenProcess.restype = wintypes.HANDLE
        self._ssid: str | None = None
        self._ssid_at = 0.0

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                        ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

        self._LASTINPUTINFO = LASTINPUTINFO
        self._POWER = SYSTEM_POWER_STATUS

    def snapshot(self) -> Snapshot | None:
        ct = self._ctypes
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            return None
        length = self._user32.GetWindowTextLengthW(hwnd)
        buf = ct.create_unicode_buffer(length + 1)
        self._user32.GetWindowTextW(hwnd, buf, length + 1)
        exe = self._exe_of(hwnd)
        return Snapshot(
            ts=time.time(),
            app=app_name_from_exe(exe),
            exe=exe,
            title=buf.value,
            idle_seconds=self._idle_seconds(),
            ssid=self._current_ssid(),
            on_ac=self._on_ac(),
        )

    def _exe_of(self, hwnd) -> str | None:
        ct, wt = self._ctypes, self._wt
        pid = wt.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        handle = self._kernel32.OpenProcess(0x1000, False, pid.value)   # QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            size = wt.DWORD(1024)
            path = ct.create_unicode_buffer(1024)
            ok = self._kernel32.QueryFullProcessImageNameW(handle, 0, path, ct.byref(size))
            return path.value if ok else None
        finally:
            self._kernel32.CloseHandle(handle)

    def _idle_seconds(self) -> float:
        info = self._LASTINPUTINFO()
        info.cbSize = self._ctypes.sizeof(info)
        if not self._user32.GetLastInputInfo(self._ctypes.byref(info)):
            return 0.0
        elapsed_ms = (self._kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF   # tick counter wraps
        return elapsed_ms / 1000.0

    def _on_ac(self) -> bool | None:
        status = self._POWER()
        if not self._kernel32.GetSystemPowerStatus(self._ctypes.byref(status)):
            return None
        return {0: False, 1: True}.get(status.ACLineStatus)

    def _current_ssid(self) -> str | None:
        now = time.time()
        if now - self._ssid_at < self.SSID_CACHE_SECONDS:
            return self._ssid
        self._ssid_at = now
        try:
            out = subprocess.run(
                ["netsh", "wlan", "show", "interfaces"],
                capture_output=True, text=True, timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).stdout
            self._ssid = parse_ssid(out)
        except (OSError, subprocess.SubprocessError):
            self._ssid = None
        return self._ssid


def default_probe() -> Probe:
    if sys.platform == "win32":
        return WindowsProbe()
    return NullProbe()
