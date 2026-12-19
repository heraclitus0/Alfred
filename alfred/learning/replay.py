"""Replay score: how good would Alfred's suggestions have been on your own history?

For every past arrival we rebuild the model using ONLY what happened before it, ask what it
would have suggested, and compare with what you really opened in the minutes after. Nothing is
sent anywhere and nothing is changed; this is a read-only measurement.

The first app of an arrival counts as "already open" (that is what Alfred sees when it wakes up),
so a suggestion is a hit if you opened that app later in the same arrival window.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from alfred.learning.context import place_of, time_bucket
from alfred.learning.habits import Arrival, build_routines, detect_arrivals, learn_home_ssid

CALIBRATION_EDGES = (0.0, 0.6, 0.75, 0.9, 1.01)
MIN_TRUSTED_SAMPLES = 5      # a per-habit score needs at least this many past suggestions


@dataclass
class Tally:
    made: int = 0
    hits: int = 0

    @property
    def precision(self) -> float | None:
        return self.hits / self.made if self.made else None


@dataclass
class ReplayReport:
    arrivals_seen: int = 0
    arrivals_scored: int = 0          # arrivals where the model had a routine to suggest from
    overall: Tally = field(default_factory=Tally)
    by_habit: dict[str, Tally] = field(default_factory=dict)       # trust_key -> Tally
    by_confidence: dict[str, Tally] = field(default_factory=dict)  # "60-75%" -> Tally
    missed: int = 0                   # apps you opened that were never suggested
    opened_later: int = 0             # apps you opened after the first one

    @property
    def coverage(self) -> float | None:
        """Share of the apps you opened after the first one that Alfred had suggested."""
        return None if not self.opened_later else (self.opened_later - self.missed) / self.opened_later

    def habit_precision(self, trust_key: str) -> float | None:
        """Past accuracy of one habit, or None until there are enough samples to say."""
        tally = self.by_habit.get(trust_key)
        if tally is None or tally.made < MIN_TRUSTED_SAMPLES:
            return None
        return tally.precision

    def describe(self) -> str:
        if self.arrivals_scored == 0:
            return (f"Not enough history to score yet ({self.arrivals_seen} arrivals seen). "
                    "Keep using your laptop as usual; scoring needs a few weeks of similar days.")
        lines = [
            f"Replay on {self.arrivals_seen} past arrivals ({self.arrivals_scored} had a routine to test):",
            f"  Suggestions that would have been right: {self.overall.hits} of {self.overall.made} "
            f"({round(100 * (self.overall.precision or 0))}%)",
        ]
        if self.coverage is not None:
            lines.append(f"  Apps you opened that Alfred had predicted: {round(100 * self.coverage)}%")
        lines.append("  By how sure Alfred was (calibration):")
        for label, tally in self.by_confidence.items():
            if tally.made:
                lines.append(f"    {label:<8} right {round(100 * tally.precision)}% of {tally.made}")
        lines.append("  By habit:")
        for key, tally in sorted(self.by_habit.items(), key=lambda kv: -kv[1].made):
            if tally.made >= MIN_TRUSTED_SAMPLES:
                lines.append(f"    {key:<40} {round(100 * tally.precision)}% of {tally.made}")
        return "\n".join(lines)


def _label(confidence: float) -> str:
    for lo, hi in zip(CALIBRATION_EDGES, CALIBRATION_EDGES[1:]):
        if lo <= confidence < hi:
            return f"{round(lo * 100)}-{min(100, round(hi * 100))}%"
    return "?"


def replay(segments, settings, min_history_arrivals: int = 3) -> ReplayReport:
    gap, window = settings.arrival_gap_seconds, settings.arrival_window_seconds
    arrivals: list[Arrival] = detect_arrivals(segments, gap, window)
    report = ReplayReport(arrivals_seen=len(arrivals))
    for i, current in enumerate(arrivals):
        # only arrivals that were completely over before this one began
        prior = [a for a in arrivals[:i] if a.ts + window <= current.ts]
        if len(prior) < min_history_arrivals:
            continue
        history = [s for s in segments if s.end <= current.ts]
        home = settings.home_ssid or learn_home_ssid(history)
        routines = build_routines(prior, home, current.ts, settings.min_support, settings.half_life_days)
        place, bucket = place_of(current.ssid, home), time_bucket(current.ts)
        routine = next((r for r in routines if r.place == place and r.bucket == bucket), None)
        if routine is None:
            continue
        report.arrivals_scored += 1
        already_open = set(current.apps[:1])
        later = [a for a in current.apps[1:]]
        suggested = [a for a in routine.apps if a not in already_open]
        for app in suggested:
            hit = app in later
            for tally in (report.overall,
                          report.by_habit.setdefault(f"{routine.key}:{app}", Tally()),
                          report.by_confidence.setdefault(_label(routine.app_confidence[app]), Tally())):
                tally.made += 1
                tally.hits += hit
        report.opened_later += len(later)
        report.missed += sum(1 for a in later if a not in suggested)
    report.by_confidence = dict(sorted(report.by_confidence.items()))
    return report
