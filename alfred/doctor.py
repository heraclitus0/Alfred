"""`doctor`: checks the parts Alfred depends on and says exactly what to type to fix each one."""
from __future__ import annotations

import importlib.util
import json
import sys
import urllib.request
from typing import Callable


def _fetch_json(url: str):
    with urllib.request.urlopen(url, timeout=3) as response:
        return json.loads(response.read())


def _has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def _mic_count() -> int:
    import sounddevice as sd
    return sum(1 for d in sd.query_devices() if d.get("max_input_channels", 0) > 0)


def run_doctor(runtime, fetch: Callable = _fetch_json, has: Callable[[str], bool] = _has,
               mics: Callable[[], int] = _mic_count, platform: str | None = None) -> str:
    settings = runtime.registry.get("settings")
    platform = platform or sys.platform
    rows: list[tuple[str, str, str]] = []                 # (status, name, detail)

    def ok(name, detail=""):
        rows.append(("OK", name, detail))

    def warn(name, detail):
        rows.append(("!!", name, detail))

    def bad(name, detail):
        rows.append(("XX", name, detail))

    # the language model
    names: list[str] | None = None
    if settings.backend == "ollama":
        try:
            names = [m.get("name", "") for m in fetch(settings.ollama_url + "/api/tags").get("models", [])]
        except Exception:
            bad("Language model", f"Cannot reach Ollama at {settings.ollama_url}. Start it (open the Ollama app, or run: ollama serve).")
        else:
            want = settings.model if ":" in settings.model else settings.model + ":latest"
            if want in names or settings.model in names:
                ok("Language model", f"{settings.model} is installed and Ollama is running.")
            else:
                have = ", ".join(names) or "none"
                bad("Language model", f"Alfred is set to '{settings.model}' but Ollama does not have it (it has: {have}). "
                                      f"Run: ollama pull {settings.model}   or set ALFRED_MODEL in .env to one you have (e.g. llama3.2:3b).")
    else:
        ok("Language model", f"backend '{settings.backend}' (not checked)")

    # meaning-based memory search (optional, makes recall and answers more accurate)
    embed = getattr(settings, "embed_model", "")
    if settings.backend == "ollama" and embed:
        have_embed = None if names is None else any(n.split(":")[0] == embed.split(":")[0] for n in names)
        if have_embed:
            ok("Memory search", f"Meaning-based search is ON ({embed}), together with word search.")
        elif have_embed is False:
            warn("Memory search", f"Word search only. For better recall run: ollama pull {embed}")

    # voice
    if has("sounddevice") and has("faster_whisper"):
        try:
            n = mics()
            ok("Voice", f"{n} microphone(s) found, speech model package installed.") if n else bad(
                "Voice", "No microphone found. Check Windows Settings > Privacy > Microphone.")
        except Exception as exc:
            warn("Voice", f"Could not list microphones ({type(exc).__name__}). Check Windows microphone privacy settings.")
    else:
        warn("Voice", "Not installed. Run: pip install sounddevice faster-whisper numpy")

    # camera and face check
    if has("cv2") and has("numpy"):
        owner = runtime.registry.get("owner") if runtime.registry.has("owner") else None
        if owner is None:
            warn("Face check", "Not available.")
        elif not owner.models.ready():
            warn("Face check", "Face models not downloaded. Run: vision setup")
        elif not owner.enrolled():
            warn("Face check", "No face enrolled. Run: vision enroll   then: vision on")
        elif not owner.enabled:
            warn("Face check", "Enrolled but switched off. Run: vision on")
        else:
            ok("Face check", "On: I answer only when I see you.")
    else:
        warn("Camera and face check", "Not installed. Run: pip install opencv-python numpy")

    # desktop and browser control
    if platform.startswith("win") and has("pywinauto"):
        d = runtime.registry.get("desktop")
        apps = ", ".join(d.allowed_apps()) or "none yet"
        if d.enabled:
            ok("Desktop app control", f"On. Allowed apps: {apps}.")
        else:
            warn("Desktop app control", "Off. Run: desktop on   then: desktop allow netflix")
    elif platform.startswith("win"):
        warn("Desktop app control", "Not installed. Run: pip install pywinauto")
    else:
        warn("Desktop app control", "Only works on Windows.")
    if has("playwright"):
        b = runtime.registry.get("browser")
        ok("Browser control", "On." if b.enabled else "Installed, off (run: browser on). Not needed if desktop control works.")
    else:
        ok("Browser control", "Not installed (only needed as a fallback: pip install playwright).")

    # memory
    ok("Memory", f"Conversation memory is kept {settings.context_retention_days} days, then deleted.")

    mark = {"OK": "[ok]", "!!": "[!!]", "XX": "[XX]"}
    lines = [f"{mark[s]} {n}: {d}" for s, n, d in rows]
    problems = sum(1 for s, _, _ in rows if s == "XX")
    lines.append("Everything essential works." if not problems else f"{problems} thing(s) need fixing before Alfred is fully useful (marked [XX]).")
    return "\n".join(lines)
