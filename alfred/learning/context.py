from __future__ import annotations

import datetime

BUCKETS = ("morning", "afternoon", "evening", "night")


def time_bucket(ts: float) -> str:
    hour = datetime.datetime.fromtimestamp(ts).hour
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def is_weekend(ts: float) -> bool:
    return datetime.datetime.fromtimestamp(ts).weekday() >= 5


def place_of(ssid: str | None, home_ssid: str | None) -> str:
    """'home' on the home network, 'elsewhere' on any other, 'unknown' if there is no Wi-Fi
    or the home network has not been learned yet."""
    if not ssid or not home_ssid:
        return "unknown"
    return "home" if ssid == home_ssid else "elsewhere"
