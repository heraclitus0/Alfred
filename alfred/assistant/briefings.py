"""Daily review, weekly review, morning brief and 'resume where you left off'. Exact statistics, no model."""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field

from alfred.assistant import analytics
from alfred.assistant.contexts import CODE_EDITORS, extract_context
from alfred.assistant.periods import parse_period
from alfred.exceptions import AlfredError

LOOKBACK_DAYS = 31


def _clock(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M")


def _top(mapping: dict, n: int = 5) -> list[tuple]:
    return sorted(mapping.items(), key=lambda kv: -kv[1])[:n]


def daily_review(store, now: float, period: str = "today") -> str:
    start, end, label = parse_period(period, now)
    if label not in ("today", "yesterday"):
        raise AlfredError("A daily review is for 'today' or 'yesterday'. Use 'review week' for a week.")
    segs = store.since(start)
    total = analytics.total_seconds(segs, start, end)
    if total <= 0:
        return f"No activity recorded for {label}."
    found = analytics.sessions(segs, start, end)
    first, last = min(s.start for s in found), max(s.end for s in found)
    longest = max(found, key=lambda s: s.duration)
    switches = analytics.switch_count(segs, start, end)
    per_hour = switches / max(total / 3600, 0.25)
    lines = [
        f"Review for {label} ({datetime.datetime.fromtimestamp(start).strftime('%a %d %b')})",
        f"Active {analytics.fmt_duration(total)} between {_clock(first)} and {_clock(last)}; "
        f"{len(found)} work session{'s' if len(found) != 1 else ''}, longest "
        f"{analytics.fmt_duration(longest.duration)} ({_clock(longest.start)}-{_clock(longest.end)}).",
        "Top apps: " + ", ".join(f"{a} {analytics.fmt_duration(s)}" for a, s in _top(analytics.time_by_app(segs, start, end))),
    ]
    contexts = analytics.time_by_context(segs, start, end)
    if contexts:
        lines.append("Top projects/documents: " + ", ".join(f"{c.name} {analytics.fmt_duration(s)}" for c, s in _top(contexts)))
    lines.append(f"App switches: {switches} (about {per_hour:.0f} per active hour).")
    if label == "today":
        y_start, y_end, _ = parse_period("yesterday", now)
        y_total = analytics.total_seconds(store.since(y_start), y_start, y_end)
        if y_total:
            lines.append(f"Yesterday you were active {analytics.fmt_duration(y_total)} in total.")
    return "\n".join(lines)


def weekly_review(store, now: float) -> str:
    start, end, label = parse_period("last_7_days", now)
    segs = store.since(start)
    if analytics.total_seconds(segs, start, end) <= 0:
        return f"No activity recorded for {label}."
    lines = [f"Review for {label}"]
    day = datetime.datetime.fromtimestamp(start).date()
    today = datetime.datetime.fromtimestamp(now).date()
    while day <= today:
        d0 = datetime.datetime.combine(day, datetime.time.min).timestamp()
        secs = analytics.total_seconds(segs, d0, d0 + 86400)
        bar = "#" * int(round(secs / 1800))   # one # per half hour
        lines.append(f"  {day.strftime('%a %d'):<7} {bar:<20} {analytics.fmt_duration(secs) if secs else '-'}")
        day += datetime.timedelta(days=1)
    lines.append("Top apps: " + ", ".join(f"{a} {analytics.fmt_duration(s)}" for a, s in _top(analytics.time_by_app(segs, start, end))))
    contexts = analytics.time_by_context(segs, start, end)
    if contexts:
        lines.append("Top projects/documents: " + ", ".join(f"{c.name} {analytics.fmt_duration(s)}" for c, s in _top(contexts)))
    return "\n".join(lines)


# ---- resume where you left off ------------------------------------------------------------
@dataclass
class ResumeItem:
    description: str
    path: str
    app: str | None


@dataclass
class ResumePlan:
    label: str = ""
    items: list[ResumeItem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _previous_session(segs, now: float, gap: float):
    found = analytics.sessions(segs, now - LOOKBACK_DAYS * 86400, now, gap=gap)
    if not found:
        return None
    if now - found[-1].start <= 600 and len(found) >= 2:
        return found[-2]   # you only just sat down: resume the session before this one
    return found[-1]


def resume_plan(store, files, launcher, settings, now: float) -> ResumePlan:
    segs = store.since(now - LOOKBACK_DAYS * 86400)
    session = _previous_session(segs, now, settings.arrival_gap_seconds)
    plan = ResumePlan()
    if session is None:
        plan.notes.append("No earlier work session recorded yet.")
        return plan
    plan.label = (f"{datetime.datetime.fromtimestamp(session.start).strftime('%a %H:%M')}-{_clock(session.end)} "
                  f"({analytics.fmt_duration(session.duration)})")
    contexts = analytics.time_by_context(segs, session.start, session.end)
    editors: dict = {}
    for seg in segs:
        if analytics.overlap(seg, session.start, session.end) and seg.app in CODE_EDITORS:
            ctx = extract_context(seg.app, seg.title)
            if ctx:
                editors[ctx] = seg.app
    for ctx, _ in _top(contexts, 6):
        if ctx.kind == "page":
            plan.notes.append(f"You were reading: {ctx.name}")
            continue
        path = files.exact(ctx.name, kind="dir" if ctx.kind == "project" else "file")
        if path is None:
            plan.notes.append(f"{ctx} (not found, or found more than once, in your folders)")
            continue
        app = editors.get(ctx)
        if app:
            try:
                launcher.resolve(app)
            except AlfredError:
                app = None   # editor no longer installed there: fall back to the system default
        plan.items.append(ResumeItem(f"{ctx.kind} {ctx.name}", path, app))
    return plan


def morning_brief(store, habits, now: float) -> str:
    y_start, y_end, _ = parse_period("yesterday", now)
    segs = store.since(now - LOOKBACK_DAYS * 86400)
    lines = [datetime.datetime.fromtimestamp(now).strftime("Good day. It is %A %d %B, %H:%M.")]
    y_total = analytics.total_seconds(segs, y_start, y_end)
    if y_total:
        contexts = analytics.time_by_context(segs, y_start, y_end)
        top = ", ".join(c.name for c, _ in _top(contexts, 3))
        lines.append(f"Yesterday: active {analytics.fmt_duration(y_total)}" + (f", mostly {top}." if top else "."))
    else:
        lines.append("Nothing was recorded yesterday.")
    found = analytics.sessions(segs, now - LOOKBACK_DAYS * 86400, now)
    if found:
        recent = analytics.time_by_context(segs, found[-1].start, found[-1].end)
        if recent:
            lines.append("Where you left off: " + ", ".join(f"{c.name}" for c, _ in _top(recent, 3)) + ".  Type 'resume' to reopen them.")
    last = store.last()
    routine = habits.routine_for(last.ssid if last else None, now) if habits else None
    if routine:
        lines.append("You usually open now: " + " -> ".join(routine.apps) + ".")
    return "\n".join(lines)
