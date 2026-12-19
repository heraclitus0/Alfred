"""What Alfred knows about ITSELF, as facts built from its real current state each time it is asked.

This is what stops it inventing things like "the camera is not enabled": questions about Alfred are answered from these lines,
which are retrieved the same way as your own records. Each line is true now, or a fixed statement of what Alfred cannot do.
"""
from __future__ import annotations

import time

from alfred.memory.rag import Hit


def build_facts(runtime, clock=time.time) -> list[Hit]:
    now = clock()
    reg = runtime.registry
    facts: list[str] = []

    def have(name):
        return reg.has(name)

    settings = reg.get("settings") if have("settings") else None
    if settings is not None:
        facts.append(f"Alfred's language model is {settings.model}, running through {settings.backend} on this laptop. "
                     f"Alfred keeps your conversation memory {settings.context_retention_days} days, then deletes it.")
    if have("owner"):
        owner = reg.get("owner")
        from alfred.companion.session import SharedCamera
        live = isinstance(owner.camera, SharedCamera)
        facts.append("The camera and microphone are ON right now (face-to-face window open)." if live else
                     "The camera is OFF right now. The camera and microphone are on only while the face-to-face window is open.")
        if owner.enabled:
            facts.append("Face check is ON: Alfred obeys only the enrolled owner it recognises.")
        elif owner.enrolled():
            facts.append("A face is enrolled but the face check is OFF. 'vision on' switches it on.")
        else:
            facts.append("No face is enrolled, so Alfred cannot tell who is in front of the camera. Press E in the camera window or run 'vision quickstart'.")
    if have("voice"):
        facts.append("Spoken replies are ON." if reg.get("voice").speaking else "Spoken replies are off unless face-to-face mode is open.")
    if have("desktop"):
        d = reg.get("desktop")
        apps = ", ".join(d.allowed_apps()) or "none"
        facts.append(f"Desktop app control is {'ON' if d.enabled else 'OFF'}. Apps Alfred may control: {apps}.")
    if have("browser"):
        facts.append(f"Browser control is {'ON' if reg.get('browser').enabled else 'OFF'}.")
    if have("reminders"):
        n = len(reg.get("reminders").upcoming())
        facts.append(f"There are {n} reminder(s) set." if n else "There are no reminders set.")
    facts.append("Alfred CAN: open apps and websites, play YouTube, Netflix and Spotify, click named buttons inside allowed desktop apps, "
                 "set reminders and timers, tell what you did today or this week from its activity log, remember notes, check your "
                 "mood from your words and activity, talk by voice, and recognise its owner by face.")
    facts.append("Alfred CANNOT: read your screen contents or keystrokes, read your facial expression, send messages for you, "
                 "use WhatsApp, look things up on the internet by itself, or know anything about you that is not in its records.")
    return [Hit(now, "self", text) for text in facts]
