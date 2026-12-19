"""Learns routines from focus segments with plain, explainable statistics (no model involved).

Core idea: an *arrival* is the first use of the laptop after a long gap (e.g. you came home).
What you open in the minutes after an arrival, in a given place and time of day, forms a routine.
Recent days count more than old ones (exponential decay), so routines adapt when your life changes.
"""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field

from alfred.learning.context import place_of, time_bucket
from alfred.observer.models import Segment

# Windows shell helpers that are not something you "open"
SHELL_APPS = frozenset({
    "searchhost", "shellexperiencehost", "startmenuexperiencehost", "textinputhost",
    "applicationframehost", "lockapp", "logonui",
})
MIN_SEGMENT_SECONDS = 5          # ignore alt-tab flicker
ROUTINE_APP_THRESHOLD = 0.6      # an app joins a routine if it appears in >= 60% (weighted) of arrivals


@dataclass
class Arrival:
    ts: float
    ssid: str | None
    apps: list[str]              # distinct apps, in order of first use


@dataclass
class Routine:
    place: str
    bucket: str
    apps: list[str]              # in the order you usually open them
    app_confidence: dict[str, float]
    support: int                 # number of arrivals this is based on

    @property
    def key(self) -> str:
        return f"{self.place}:{self.bucket}"


@dataclass
class Suggestion:
    app: str
    confidence: float
    reason: str
    routine_key: str

    @property
    def trust_key(self) -> str:
        return f"{self.routine_key}:{self.app}"


def usable(segments: list[Segment]) -> list[Segment]:
    return [s for s in segments if s.app not in SHELL_APPS and s.duration >= MIN_SEGMENT_SECONDS]


def detect_arrivals(segments: list[Segment], gap: float, window: float) -> list[Arrival]:
    segs = usable(sorted(segments, key=lambda s: s.start))
    arrivals: list[Arrival] = []
    prev_end = float("-inf")
    for i, seg in enumerate(segs):
        if seg.start - prev_end >= gap:
            apps: list[str] = []
            for later in segs[i:]:
                if later.start - seg.start > window:
                    break
                if later.app not in apps:
                    apps.append(later.app)
            arrivals.append(Arrival(ts=seg.start, ssid=seg.ssid, apps=apps))
        prev_end = max(prev_end, seg.end)
    return arrivals


def learn_home_ssid(segments: list[Segment], min_days: int = 3) -> str | None:
    """The network you use most in the evenings/nights, on at least `min_days` different days."""
    import datetime
    seconds: dict[str, float] = defaultdict(float)
    days: dict[str, set] = defaultdict(set)
    for seg in segments:
        if seg.ssid and time_bucket(seg.start) in ("evening", "night"):
            seconds[seg.ssid] += seg.duration
            days[seg.ssid].add(datetime.date.fromtimestamp(seg.start))
    eligible = {ssid: sec for ssid, sec in seconds.items() if len(days[ssid]) >= min_days}
    return max(eligible, key=eligible.get) if eligible else None


def _weight(ts: float, now: float, half_life_days: float) -> float:
    age_days = max(0.0, (now - ts) / 86400.0)
    return 0.5 ** (age_days / half_life_days)


def build_routines(
    arrivals: list[Arrival], home_ssid: str | None, now: float,
    min_support: int = 3, half_life_days: float = 21.0,
) -> list[Routine]:
    groups: dict[tuple[str, str], list[Arrival]] = defaultdict(list)
    for a in arrivals:
        groups[(place_of(a.ssid, home_ssid), time_bucket(a.ts))].append(a)

    routines: list[Routine] = []
    for (place, bucket), members in groups.items():
        n = len(members)
        if n < min_support:
            continue
        weights = [_weight(a.ts, now, half_life_days) for a in members]
        total = sum(weights)
        app_weight: dict[str, float] = defaultdict(float)
        app_pos: dict[str, float] = defaultdict(float)
        for a, w in zip(members, weights):
            for pos, app in enumerate(a.apps):
                app_weight[app] += w
                app_pos[app] += w * pos
        confidence: dict[str, float] = {}
        for app, w in app_weight.items():
            fraction = w / total
            if fraction >= ROUTINE_APP_THRESHOLD:
                confidence[app] = round(fraction * n / (n + 2), 3)   # shrink when evidence is thin
        if not confidence:
            continue
        ordered = sorted(confidence, key=lambda app: app_pos[app] / app_weight[app])
        routines.append(Routine(place, bucket, ordered, confidence, n))
    return sorted(routines, key=lambda r: (-r.support, r.key))


def top_apps(segments: list[Segment], place: str, bucket: str, home_ssid: str | None,
             now: float, half_life_days: float = 21.0, limit: int = 5) -> list[tuple[str, float]]:
    """Share of (recency-weighted) time per app in this place and time of day."""
    seconds: dict[str, float] = defaultdict(float)
    for seg in usable(segments):
        if place_of(seg.ssid, home_ssid) == place and time_bucket(seg.start) == bucket:
            seconds[seg.app] += seg.duration * _weight(seg.start, now, half_life_days)
    total = sum(seconds.values())
    if not total:
        return []
    ranked = sorted(seconds.items(), key=lambda kv: -kv[1])[:limit]
    return [(app, round(sec / total, 3)) for app, sec in ranked]


def transitions(segments: list[Segment], max_gap: float = 600.0) -> dict[str, dict[str, int]]:
    """How often app B follows app A within max_gap seconds."""
    out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    segs = usable(sorted(segments, key=lambda s: s.start))
    for a, b in zip(segs, segs[1:]):
        if a.app != b.app and b.start - a.end <= max_gap:
            out[a.app][b.app] += 1
    return out


@dataclass
class HabitModel:
    store: object
    settings: object
    clock: object = time.time
    lookback_days: int = 60
    arrivals: list[Arrival] = field(default_factory=list)
    routines: list[Routine] = field(default_factory=list)
    learned_home: str | None = None
    _segments: list[Segment] = field(default_factory=list)

    @property
    def home_ssid(self) -> str | None:
        return self.settings.home_ssid or self.learned_home

    def refresh(self) -> None:
        now = self.clock()
        self._segments = self.store.since(now - self.lookback_days * 86400)
        self.learned_home = learn_home_ssid(self._segments)
        self.arrivals = detect_arrivals(
            self._segments, self.settings.arrival_gap_seconds, self.settings.arrival_window_seconds)
        self.routines = build_routines(
            self.arrivals, self.home_ssid, now, self.settings.min_support, self.settings.half_life_days)

    def routine_for(self, ssid: str | None, ts: float) -> Routine | None:
        place, bucket = place_of(ssid, self.home_ssid), time_bucket(ts)
        for routine in self.routines:
            if routine.place == place and routine.bucket == bucket:
                return routine
        return None

    def latest_arrival(self, max_age: float | None = None) -> Arrival | None:
        """The most recent arrival, computed from the last day so it reacts within minutes."""
        now = self.clock()
        recent = self.store.since(now - 86400)
        found = detect_arrivals(recent, self.settings.arrival_gap_seconds, self.settings.arrival_window_seconds)
        if not found:
            return None
        arrival = found[-1]
        max_age = self.settings.arrival_window_seconds if max_age is None else max_age
        return arrival if now - arrival.ts <= max_age else None

    def suggestions_for(self, arrival: Arrival) -> list[Suggestion]:
        routine = self.routine_for(arrival.ssid, arrival.ts)
        if routine is None:
            return []
        out: list[Suggestion] = []
        for pos, app in enumerate(routine.apps):
            if app in arrival.apps:
                continue   # already open
            conf = routine.app_confidence[app]
            reason = (f"You opened {app} in about {round(conf * 100)}% of your {routine.support} "
                      f"{routine.place} {routine.bucket} arrivals (usually number {pos + 1}).")
            out.append(Suggestion(app, conf, reason, routine.key))
        return out

    def top_now(self, ssid: str | None) -> list[tuple[str, float]]:
        now = self.clock()
        return top_apps(self._segments, place_of(ssid, self.home_ssid), time_bucket(now),
                        self.home_ssid, now, self.settings.half_life_days)

    def next_after(self, app: str, limit: int = 3) -> list[tuple[str, float]]:
        counts = transitions(self._segments).get(app, {})
        total = sum(counts.values())
        if not total:
            return []
        return [(b, round(c / total, 3)) for b, c in sorted(counts.items(), key=lambda kv: -kv[1])[:limit]]

    def describe(self) -> str:
        if not self.routines:
            return ("No routines yet. Alfred needs at least "
                    f"{self.settings.min_support} similar arrivals, so keep using your laptop as usual.")
        lines = [f"Home network: {self.home_ssid or 'not known yet'}"
                 f"{' (learned)' if self.learned_home and not self.settings.home_ssid else ''}"]
        for r in self.routines:
            parts = [f"{app} ({round(r.app_confidence[app] * 100)}%)" for app in r.apps]
            lines.append(f"  {r.place}, {r.bucket} (from {r.support} arrivals): " + " -> ".join(parts))
        return "\n".join(lines)
