"""Command handling for the interactive shell.

Each command is a small function registered in COMMANDS. handle_command() parses a line,
runs the command and turns expected failures into readable messages.
"""
from __future__ import annotations

from typing import Callable

from alfred.exceptions import AlfredError
from alfred.types import ConsultationType, Mode

Handler = Callable[[object, str], str]
COMMANDS: dict[str, tuple[Handler, str]] = {}


def command(name: str, help_text: str) -> Callable[[Handler], Handler]:
    def register(func: Handler) -> Handler:
        COMMANDS[name] = (func, help_text)
        return func
    return register


@command("888", "set ACTIVE mode")
def _active(runtime, arg: str) -> str:
    runtime.modes.set_mode(Mode.ACTIVE)
    return "Alfred set to ACTIVE"


@command("777", "set MONITORING mode: suggest only, never open apps by itself")
def _monitoring(runtime, arg: str) -> str:
    runtime.modes.set_mode(Mode.MONITORING)
    return "Alfred set to MONITORING (suggestions only)"


@command("999", "set PASSIVE mode")
def _passive(runtime, arg: str) -> str:
    runtime.modes.set_mode(Mode.PASSIVE)
    return "Alfred set to PASSIVE"


@command("666", "HALT: kill switch, stops everything")
def _halt(runtime, arg: str) -> str:
    runtime.halt()
    return "Alfred halted"


@command("status", "runtime status")
def _status(runtime, arg: str) -> str:
    from alfred.cli.renderers import render_status
    return render_status(runtime.status())


@command("open-chatgpt", "open ChatGPT in the browser [topic]")
def _open_chatgpt(runtime, arg: str) -> str:
    runtime.open_chatgpt(arg or None)
    return "Opened ChatGPT"


@command("consult", "ask the model about <topic> (self improvement)")
def _consult(runtime, arg: str) -> str:
    if not arg:
        return "Usage: consult <topic>"
    out = runtime.consult(ConsultationType.SELF_IMPROVEMENT, arg, {"user_input": arg})
    return out.get("response", "No response")


@command("world", "ask the model about <topic> (world awareness)")
def _world(runtime, arg: str) -> str:
    if not arg:
        return "Usage: world <topic>"
    out = runtime.consult(ConsultationType.WORLD_AWARENESS, arg, {"user_input": arg})
    return out.get("response", "No response")


@command("improve", "draft a self improvement for <target>; held until you approve")
def _improve(runtime, arg: str) -> str:
    if not arg:
        return "Usage: improve <target>"
    result = runtime.run_self_improvement(arg)
    if result["status"] == "pending_approval":
        return (f"Draft ready in {result['candidate_path']}.\n"
                f"Review it, then run: approve {arg}")
    return "The model's answer was not usable, so nothing was held. Try again."


@command("approve", "approve a held improvement: approve <target>")
def _approve(runtime, arg: str) -> str:
    if not arg:
        return "Usage: approve <target>"
    runtime.approve_improvement(arg)
    return f"Approved and recorded: {arg}"


def _fmt_duration(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes // 60}h{minutes % 60:02d}m" if minutes >= 60 else f"{minutes}m"


@command("observe", "observe [status|pause|resume]: control activity recording")
def _observe(runtime, arg: str) -> str:
    privacy = runtime.registry.get("privacy")
    store = runtime.registry.get("activity_store")
    if arg == "pause":
        privacy.paused = True
        runtime.registry.get("sampler").close()
        return "Observation paused. Nothing is being recorded."
    if arg == "resume":
        privacy.paused = False
        return "Observation resumed."
    state = "PAUSED" if privacy.paused else "on"
    return (f"Observation {state}. {store.count()} focus segments stored locally; "
            f"titles: {privacy.title_mode}.")


@command("today", "what Alfred saw you use today")
def _today(runtime, arg: str) -> str:
    import datetime
    midnight = datetime.datetime.combine(datetime.date.today(), datetime.time.min).timestamp()
    totals: dict[str, float] = {}
    for seg in runtime.registry.get("activity_store").since(midnight):
        totals[seg.app] = totals.get(seg.app, 0.0) + seg.duration
    if not totals:
        return "Nothing recorded today yet."
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])[:8]
    return "\n".join(f"  {app:<20} {_fmt_duration(sec)}" for app, sec in ranked)


@command("habits", "show the routines Alfred has learned")
def _habits(runtime, arg: str) -> str:
    habits = runtime.registry.get("habits")
    habits.refresh()
    return habits.describe()


@command("suggest", "what you usually use right now, and after your current app")
def _suggest(runtime, arg: str) -> str:
    habits = runtime.registry.get("habits")
    habits.refresh()
    current = runtime.registry.get("sampler").current
    top = habits.top_now(current.ssid if current else None)
    if not top:
        return "Not enough history for this place and time of day yet."
    lines = ["Around now you usually use: " + ", ".join(f"{a} ({round(s * 100)}%)" for a, s in top)]
    if current:
        after = habits.next_after(current.app)
        if after:
            lines.append(f"After {current.app} you often open: "
                         + ", ".join(f"{a} ({round(s * 100)}%)" for a, s in after))
    return "\n".join(lines)


def _number(arg: str) -> int:
    try:
        return int(arg)
    except ValueError:
        raise AlfredError("Give the suggestion number, e.g. 'accept 1'.") from None


@command("pending", "list open suggestions")
def _pending(runtime, arg: str) -> str:
    return runtime.registry.get("proactive").describe_pending()


@command("accept", "accept <n>: open the suggested app")
def _accept(runtime, arg: str) -> str:
    return runtime.registry.get("proactive").accept(_number(arg))


@command("dismiss", "dismiss <n>: decline a suggestion (also withdraws auto-open)")
def _dismiss(runtime, arg: str) -> str:
    return runtime.registry.get("proactive").dismiss(_number(arg))


@command("auto", "auto <n>: let Alfred open it by itself (after repeated accepts)")
def _auto(runtime, arg: str) -> str:
    return runtime.registry.get("proactive").grant(_number(arg))


@command("revoke", "revoke <n>: turn automatic opening off again")
def _revoke(runtime, arg: str) -> str:
    return runtime.registry.get("proactive").revoke(_number(arg))


@command("trust", "show what Alfred may do by itself")
def _trust(runtime, arg: str) -> str:
    entries = runtime.registry.get("ladder").entries()
    if not entries:
        return "No feedback yet. Alfred only suggests."
    return "\n".join(f"  {e.key:<32} {e.level:<8} accepted {e.accepts}, in a row {e.streak}, dismissed {e.dismissals}"
                     for e in entries)


@command("open", "open <app>: open an app Alfred has seen you use")
def _open(runtime, arg: str) -> str:
    launcher = runtime.registry.get("launcher")
    if not arg:
        return "Apps Alfred can open: " + (", ".join(launcher.known_apps()) or "none seen yet")
    launcher.launch(arg, "user")
    return f"Opened {arg}."


@command("reflect", "ask the model to reflect on your habits (no window titles are sent)")
def _reflect(runtime, arg: str) -> str:
    return runtime.registry.get("reflector").reflect()


@command("forget", "forget yes: delete all recorded activity and learned habits")
def _forget(runtime, arg: str) -> str:
    if arg != "yes":
        return "This deletes everything Alfred has recorded about your activity. Run 'forget yes' to confirm."
    runtime.registry.get("sampler").close()
    removed = runtime.registry.get("activity_store").delete_all()
    return f"Deleted {removed} recorded segments."


@command("tick", "run background loops once")
def _tick(runtime, arg: str) -> str:
    runtime.loops.run_once()
    runtime.scheduler.run_once_due_jobs()
    return "Tick complete"


@command("exit", "shut down")
def _exit(runtime, arg: str) -> str:
    runtime.shutdown()
    raise SystemExit(0)


@command("help", "list commands")
def _help(runtime, arg: str) -> str:
    return "\n".join(f"  {name:<14} {text}" for name, (_, text) in sorted(COMMANDS.items()))


def handle_command(runtime, raw: str) -> str:
    raw = raw.strip()
    if not raw:
        return ""
    name, _, arg = raw.partition(" ")
    entry = COMMANDS.get(name)
    if entry is None:
        return "Unknown command. Type 'help'."
    try:
        return entry[0](runtime, arg.strip())
    except AlfredError as exc:
        return f"Cannot do that: {exc}"
