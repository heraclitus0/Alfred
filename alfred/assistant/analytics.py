"""Plain statistics over focus segments. No model involved, so results are exact."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from alfred.assistant.contexts import Context, extract_context
from alfred.observer.models import Segment

SESSION_GAP_SECONDS = 300


def overlap(seg: Segment, start: float, end: float) -> float:
    return max(0.0, min(seg.end, end) - max(seg.start, start))


def time_by_app(segments: list[Segment], start: float, end: float) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for seg in segments:
        sec = overlap(seg, start, end)
        if sec:
            out[seg.app] += sec
    return dict(out)


def time_by_context(segments: list[Segment], start: float, end: float) -> dict[Context, float]:
    out: dict[Context, float] = defaultdict(float)
    for seg in segments:
        sec = overlap(seg, start, end)
        ctx = extract_context(seg.app, seg.title) if sec else None
        if ctx:
            out[ctx] += sec
    return dict(out)


@dataclass
class Session:
    start: float
    end: float
    apps: list[str]

    @property
    def duration(self) -> float:
        return self.end - self.start


def sessions(segments: list[Segment], start: float, end: float, gap: float = SESSION_GAP_SECONDS) -> list[Session]:
    """Stretches of continuous work; a pause longer than `gap` starts a new one."""
    out: list[Session] = []
    for seg in sorted(segments, key=lambda s: s.start):
        if not overlap(seg, start, end):
            continue
        s, e = max(seg.start, start), min(seg.end, end)
        if out and s - out[-1].end <= gap:
            out[-1].end = max(out[-1].end, e)
            if seg.app not in out[-1].apps:
                out[-1].apps.append(seg.app)
        else:
            out.append(Session(s, e, [seg.app]))
    return out


def switch_count(segments: list[Segment], start: float, end: float) -> int:
    inside = [s for s in sorted(segments, key=lambda s: s.start) if overlap(s, start, end)]
    return sum(1 for a, b in zip(inside, inside[1:]) if a.app != b.app)


def total_seconds(segments: list[Segment], start: float, end: float) -> float:
    return sum(time_by_app(segments, start, end).values())


def fmt_duration(seconds: float) -> str:
    minutes = int(round(seconds / 60))
    if minutes < 1:
        return "<1m"
    return f"{minutes // 60}h{minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"
