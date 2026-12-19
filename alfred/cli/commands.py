"""Command handling for the interactive shell.

Each command is a small function registered in COMMANDS. handle_command() parses a line,
runs the command and turns expected failures into readable messages.
"""
from __future__ import annotations

from typing import Callable

from alfred.actions.desktop.control import NeedsApproval
from alfred.exceptions import AlfredError, LLMError
from alfred.core.mode_memory import remember_mode
from alfred.types import ConsultationType, Mode

Handler = Callable[[object, str], str]
COMMANDS: dict[str, tuple[Handler, str]] = {}


def command(name: str, help_text: str) -> Callable[[Handler], Handler]:
    def register(func: Handler) -> Handler:
        COMMANDS[name] = (func, help_text)
        return func
    return register


MODE_WORDS = {
    "learn": (Mode.PASSIVE, "LEARN: watching and learning silently, no suggestions"),
    "suggest": (Mode.MONITORING, "SUGGEST: suggestions only, never opens apps by itself"),
    "auto": (Mode.ACTIVE, "AUTO: suggests, and opens apps you have approved for automatic opening"),
}
MODE_NAMES = {Mode.PASSIVE: "learn", Mode.MONITORING: "suggest", Mode.ACTIVE: "auto",
              Mode.HALT: "halted", Mode.OFF: "off"}


def mode_name(runtime) -> str:
    return MODE_NAMES.get(runtime.state.mode, str(runtime.state.mode))


def _switch(runtime, word: str) -> str:
    mode, text = MODE_WORDS[word]
    runtime.modes.set_mode(mode)
    remember_mode(runtime, mode)
    return f"Mode is now {text}"


@command("mode", "mode [learn|suggest|auto]: show or change what Alfred may do")
def _mode(runtime, arg: str) -> str:
    word = arg.lower()
    if not word:
        lines = [f"Current mode: {mode_name(runtime)}"]
        lines += [f"  mode {w:<8} {text}" for w, (_, text) in MODE_WORDS.items()]
        lines.append("  stop         HALT everything (kill switch)")
        return "\n".join(lines)
    if word not in MODE_WORDS:
        raise AlfredError("Choose one of: learn, suggest, auto. ('stop' halts everything.)")
    return _switch(runtime, word)


@command("stop", "HALT: kill switch, stops everything")
def _stop(runtime, arg: str) -> str:
    runtime.halt()
    return "Alfred halted. Restart it to continue."


# Old numeric codes still work.
@command("888", "same as: mode auto")
def _active(runtime, arg: str) -> str:
    return _switch(runtime, "auto")


@command("777", "same as: mode suggest")
def _monitoring(runtime, arg: str) -> str:
    return _switch(runtime, "suggest")


@command("999", "same as: mode learn")
def _passive(runtime, arg: str) -> str:
    return _switch(runtime, "learn")


@command("666", "same as: stop")
def _halt(runtime, arg: str) -> str:
    return _stop(runtime, arg)


@command("status", "runtime status")
def _status(runtime, arg: str) -> str:
    from alfred.cli.renderers import render_status
    return f"{render_status(runtime.status())}\nmode in words: {mode_name(runtime)}"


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


@command("open", "open <anything>: an installed app, a website, or a shortcut you saved (no argument lists them)")
def _open(runtime, arg: str) -> str:
    opener = runtime.registry.get("opener")
    return opener.listing() if not arg else opener.open(arg)


@command("memory", "memory [search <q> | forget <text> | clear]: what Alfred remembers (kept 10 days, then deleted)")
def _memory(runtime, arg: str) -> str:
    context, retriever = runtime.registry.get("context"), runtime.registry.get("retriever")
    sub, _, rest = arg.strip().partition(" ")
    rest = rest.strip()
    if sub == "search" and rest:
        hits = retriever.search(rest, k=8)
        return "\n".join(h.line() for h in hits) or f"Nothing in memory matches '{rest}'."
    if sub == "forget" and rest:
        return f"Forgot {context.forget(rest)} item(s) containing '{rest}'."
    if sub == "clear":
        return f"Cleared {context.clear()} remembered item(s). Your activity log is separate (see 'today')."
    if arg.strip():
        return "Use: memory | memory search <words> | memory forget <text> | memory clear"
    import datetime
    items = context.since()
    counts = {k: sum(1 for i in items if i.kind == k) for k in ("note", "user", "action", "assistant")}
    settings = runtime.registry.get("settings")
    lines = [f"Memory: {len(items)} items kept for {context.retention_days} days, then deleted automatically "
             f"({counts['note']} notes, {counts['user']} of your messages, {counts['action']} actions, "
             f"{counts['assistant']} checked answers).",
             f"Separate from this, the activity log used to learn your routines keeps {settings.retention_days} days."]
    shown = [i for i in items if i.kind in ("note", "action")][-6:]
    if shown:
        lines.append("Latest:")
        lines += [f"  [{datetime.datetime.fromtimestamp(i.ts):%a %H:%M}] {i.text}" for i in shown]
    return "\n".join(lines)


@command("score", "replay your history and measure how good Alfred's suggestions would have been")
def _score(runtime, arg: str) -> str:
    import time
    from alfred.learning.replay import replay
    settings = runtime.registry.get("settings")
    segments = runtime.registry.get("activity_store").since(time.time() - settings.retention_days * 86400)
    return replay(segments, settings).describe()


@command("why", "what Alfred held back instead of suggesting, and why")
def _why(runtime, arg: str) -> str:
    return runtime.registry.get("gate").describe_held()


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


@command("ask", "ask <question>: ask about your own work in plain words (local model; read-only)")
def _ask(runtime, arg: str) -> str:
    if not arg:
        return "Ask something, for example: ask how much time did I spend in Excel this week?"
    return runtime.registry.get("assistant").ask(arg)


@command("reset", "forget the current conversation (activity data is untouched)")
def _reset(runtime, arg: str) -> str:
    runtime.registry.get("assistant").reset()
    return "Conversation cleared."


@command("review", "review [today|yesterday|week]: how your time was spent")
def _review(runtime, arg: str) -> str:
    import time
    from alfred.assistant import briefings
    store = runtime.registry.get("activity_store")
    if arg in ("week", "7d"):
        return briefings.weekly_review(store, time.time())
    return briefings.daily_review(store, time.time(), arg or "today")


@command("brief", "morning brief: yesterday, where you left off, what you usually open")
def _brief(runtime, arg: str) -> str:
    import time
    from alfred.assistant import briefings
    return briefings.morning_brief(runtime.registry.get("activity_store"), runtime.registry.get("habits"), time.time())


@command("resume", "reopen the projects and documents from your last work session (asks first)")
def _resume(runtime, arg: str) -> str:
    import time
    from alfred.assistant import briefings
    reg = runtime.registry
    plan = briefings.resume_plan(reg.get("activity_store"), reg.get("files"), reg.get("launcher"),
                                 reg.get("settings"), time.time())
    toolbox = reg.get("toolbox")
    lines = [f"Last session: {plan.label}"] if plan.label else []
    for item in plan.items:
        pid = toolbox.queue_open(item.path, item.app)
        lines.append(f"  [{pid}] {item.description}" + (f" (in {item.app})" if item.app else ""))
    lines += [f"  - {note}" for note in plan.notes]
    if plan.items:
        lines.append("Nothing is open yet. 'go <n>' to open one, 'go all' for all, 'skip <n>' to drop one.")
    return "\n".join(lines) or "Nothing to resume yet."


@command("actions", "list actions waiting for your OK")
def _actions(runtime, arg: str) -> str:
    return runtime.registry.get("actions").describe()


@command("go", "go [n|all]: approve and run a waiting action (a bare 'go' works when only one is waiting)")
def _go(runtime, arg: str) -> str:
    queue = runtime.registry.get("actions")
    waiting = [p.id for p in queue.pending()]
    if arg == "all" or (not arg and len(waiting) == 1):
        if not waiting:
            return "No actions are waiting."
        results = [_run_one(queue, pid) for pid in waiting]
    elif not arg and not waiting:
        return "Nothing is waiting for approval, so there is nothing to approve. Just tell me what to do."
    else:
        results = [_run_one(queue, _action_number(arg))]
    for result in results:
        if "not done" not in result:
            _log_action(runtime, result)
    return "\n".join(results)


def _action_number(arg: str) -> int:
    try:
        return int(arg)
    except ValueError:
        raise AlfredError("Give the action number, for example: go 1") from None


def _run_one(queue, pid: int) -> str:
    try:
        return queue.go(pid)
    except AlfredError as exc:
        return f"[{pid}] not done: {exc}"


@command("skip", "skip <n|all>: drop a waiting action")
def _skip(runtime, arg: str) -> str:
    queue = runtime.registry.get("actions")
    if arg == "all":
        return "\n".join(queue.skip(p.id) for p in queue.pending()) or "No actions are waiting."
    return queue.skip(_action_number(arg))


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


# Commands that take no argument: "today was long" or "status of my week please" is a sentence, not a command.
# stop/exit/666 are deliberately NOT here: extra words never stop them from working.
TAKES_NO_ARGUMENT = {"status", "today", "brief", "habits", "suggest", "pending", "trust", "why", "score",
                     "actions", "resume", "reset", "help", "reflect", "tick"}


def _is_sentence_not_command(name: str, arg: str) -> bool:
    if not arg:
        return False
    if name in TAKES_NO_ARGUMENT:
        return True
    return name == "open" and " " in arg          # app names are one word: "open chrome for me" is talk


def _close_command(name: str) -> str | None:
    """A mistyped command ('stauts') is a close match to a real one; 'hello' or 'hi' are not."""
    import difflib
    close = difflib.get_close_matches(name, COMMANDS, n=1, cutoff=0.8)
    return close[0] if close else None


def _run_intent(runtime, intent) -> str:
    """Typed instructions that code (not the model) understood. The user's own words are the approval."""
    if intent.kind == "about_self":
        return _about_alfred(runtime)
    if intent.kind == "need_query":
        runtime.registry.get("followups").ask("youtube", newest=intent.extra == "newest")
        return "What should I look for on YouTube? (tell me, or say 'cancel')"
    if intent.kind in ("open_site", "open_any"):
        return runtime.registry.get("opener").open(intent.arg, intent.extra)
    if intent.kind == "crisis":
        from alfred.mood.reader import CRISIS_MESSAGE
        return CRISIS_MESSAGE
    if intent.kind == "feeling":
        from alfred.mood.reader import OFFERS
        offer, playlist = OFFERS[intent.arg]
        runtime.registry.get("followups").ask(f"mood:{playlist}")
        return offer + "  (yes / no)"
    if intent.kind in ("remind", "reminders_list", "reminders_clear"):
        return _reminder_reply(runtime, intent)
    if intent.kind == "see_me":
        return _what_i_can_see(runtime, intent.arg)
    if intent.kind == "checkin":
        import time
        from alfred.mood.reader import behaviour_notes
        notes = behaviour_notes(runtime.registry.get("activity_store").since(time.time() - 3 * 86400), time.time())
        return "\n".join(notes or ["Nothing unusual in your activity: no very late nights and no marathon sessions."]) + \
            "\nI can only see your activity patterns, not how you feel. Tell me if something is up."
    if intent.kind == "recall":
        return runtime.registry.get("retriever").recall(intent.arg)
    if intent.kind == "remember":
        context = runtime.registry.get("context")
        context.add("note", intent.arg, source="user")
        return f"Noted. I will keep that for {context.retention_days} days."
    if intent.kind == "list_apps":
        return runtime.registry.get("opener").listing()
    if intent.kind == "shortcut_add":
        name = runtime.registry.get("shortcuts").add(intent.arg, intent.extra)
        return f"Saved. Say 'open {name}' any time."
    if intent.kind == "shortcut_remove":
        removed = runtime.registry.get("shortcuts").remove(intent.arg)
        return f"Removed the shortcut '{intent.arg}'." if removed else f"I have no shortcut called '{intent.arg}'."
    web = runtime.registry.get("web")
    if intent.kind == "play":
        return web.play(intent.arg, newest=intent.extra == "newest").message
    if intent.kind == "play_mood":
        return web.play_mood(intent.arg).message
    if intent.kind == "recent_music":
        return web.recent_music().message
    if intent.kind == "search":
        return web.search(intent.arg, intent.extra).message
    browser = runtime.registry.get("browser") if runtime.registry.has("browser") else None
    driving = browser is not None and browser.enabled
    desk = runtime.registry.get("desktop") if runtime.registry.has("desktop") else None
    if intent.kind == "desktop_click":
        if desk is None or not desk.enabled:
            return "Desktop control is off. Say 'desktop on' (and 'desktop allow <app>' once per app) and I will click inside your apps."
        return desk.click(intent.arg, intent.extra)
    if intent.kind in ("play_on", "play_in_app", "netflix_top"):
        service = "netflix" if intent.kind == "netflix_top" else intent.arg
        if _app_is_drivable(runtime, desk, service):
            return _play_in_desktop_app(runtime, desk, service, intent)
    if intent.kind == "play_on":
        if driving and intent.arg in ("netflix", "spotify"):
            return browser.run(f"{intent.arg}_play", q=intent.extra)
        return web.search(intent.arg, intent.extra).message + (_BROWSER_HINT if intent.arg in ("netflix", "spotify") else "")
    if intent.kind == "netflix_top":
        if driving:
            return browser.run("netflix_top", country=intent.arg)
        return web.netflix_top(intent.arg, intent.extra).message + _BROWSER_HINT
    if intent.kind == "play_in_app" and driving:
        return ("I cannot drive the desktop app, so I used it in Alfred's browser instead.\n"
                + browser.run(f"{intent.arg}_play", q=intent.extra))
    if intent.kind == "play_in_app":
        # the app was (or is being) opened by the opener; say plainly what Alfred cannot do inside it
        opened = runtime.registry.get("opener").open(intent.arg, "app")
        return (f"{opened}\nI cannot choose a profile, search or press play inside the {intent.arg.title()} app "
                f"(I cannot see or click it). For the website instead, say: search {intent.arg} for {intent.extra}")
    return web.ask_ai(intent.arg, intent.extra).message


def _log_action(runtime, message: str) -> None:
    """Keep a line about what Alfred just did, so later questions are answered from fact."""
    if runtime.registry.has("context"):
        runtime.registry.get("context").add("action", message.split("\n")[0], source="alfred")


def _reminder_reply(runtime, intent) -> str:
    import time
    from alfred.assistant.reminders import parse_reminder, when_text
    store = runtime.registry.get("reminders")
    now = time.time()
    if intent.kind == "reminders_clear":
        return f"Cleared {store.clear()} reminder(s)."
    if intent.kind == "reminders_list":
        items = store.upcoming()
        return "\n".join(f"{when_text(d['due'], now)}: {d['text']}" for d in items) if items else "You have no reminders set."
    parsed = parse_reminder(intent.arg, now)
    if parsed is None:
        return "I did not catch when. Try: remind me in 10 minutes to stretch"
    store.add(*parsed)
    return f"OK, I will remind you {when_text(parsed[0], now)}: {parsed[1]}"


def _what_i_can_see(runtime, sense: str) -> str:
    """The honest answer about the camera and microphone, built from what is actually switched on right now."""
    from alfred.companion.session import SharedCamera
    from alfred.presence.owner import NO_FACE, OWNER, OWNER_WITH_OTHERS, STRANGER
    owner = runtime.registry.get("owner") if runtime.registry.has("owner") else None
    live = owner is not None and isinstance(owner.camera, SharedCamera)
    if sense == "hear":
        return ("I can hear you right now: the microphone is on in face-to-face mode, and I only act on what is addressed to me."
                if live else "The microphone is only on in face-to-face mode, and that is not running now. Start it with 'companion'.")
    if not live:
        return "The camera is off right now. It is on only while the face-to-face window is open (start it with 'companion')."
    if not owner.enabled:
        return ("The camera is on and I get its picture, but my face check is off, so I cannot tell who is in front of it. "
                "Say 'vision setup', 'vision enroll' and 'vision on' and I will recognise you. (I do not read expressions.)")
    verdict = owner.verify(fresh=True)
    return {OWNER: "Yes, I can see you and I recognise you.",
            OWNER_WITH_OTHERS: "I can see you, and someone else is in view too.",
            STRANGER: "I can see someone, but I do not recognise them.",
            NO_FACE: "The camera is on, but I cannot find a face in the picture right now. Face the camera in good light."}.get(
        verdict.state, f"I cannot check right now: {verdict.detail}")


def _app_is_drivable(runtime, desk, service: str) -> bool:
    """Desktop control is on, works here, and the app is running or installed: then the real app is used, not a browser."""
    if desk is None or not desk.enabled or desk.usable() or service not in ("netflix", "spotify"):
        return False
    installed = runtime.registry.get("opener").installed
    return desk.has_window(service) or installed.exact(service) is not None


def _play_in_desktop_app(runtime, desk, service: str, intent) -> str:
    prefix = ""
    if not desk.has_window(service):
        desk.allowed_check(service)                       # ask for approval before even launching the app
        prefix = runtime.registry.get("opener").open(service, "app") + "\n"
    if intent.kind == "netflix_top":
        return prefix + desk.play(service, "", kind=intent.extra or "movie", top=True)
    return prefix + desk.play(service, intent.extra)


_BROWSER_HINT = "\nTo let me also pick your profile and press play, say 'browser on' (see the README)."


def _has_playwright() -> bool:
    import importlib.util
    return importlib.util.find_spec("playwright") is not None


@command("desktop", "desktop [on|off|status|allow <app>|revoke <app>|look <app>|click <app> <name>|press <app> <key>|type <app> <text>]: control apps on your desktop/taskbar")
def _desktop(runtime, arg: str) -> str:
    d = runtime.registry.get("desktop")
    sub, _, rest = arg.strip().partition(" ")
    rest = rest.strip()
    if sub in ("", "status"):
        reason = d.usable()
        return (f"Desktop control is {'ON' if d.enabled else 'off'}. " + (f"Not usable here: {reason}\n" if reason else "Ready.\n")
                + "Apps I may control: " + (", ".join(d.allowed_apps()) or "none yet (say: desktop allow netflix)")
                + "\nI read button names only when you ask, never take screenshots, never type passwords, and never click "
                  "buttons that pay, send, delete or sign out.")
    if sub == "on":
        reason = d.usable()
        if reason:
            return reason
        d.set_enabled(True)
        return "Desktop control is ON. Next: desktop allow netflix   (once per app), then: play top 1 movie on netflix"
    if sub == "off":
        d.set_enabled(False)
        return "Desktop control is off."
    if sub == "allow":
        return d.allow(rest)
    if sub == "revoke":
        return d.revoke(rest)
    app, _, tail = rest.partition(" ")
    if sub == "look" and app:
        return d.look(rest)
    if sub == "click" and app and tail.strip():
        return d.click(app, tail.strip())
    if sub == "press" and app and tail.strip():
        return d.press(app, tail.strip())
    if sub == "type" and app and tail.strip():
        return d.type(app, tail.strip())
    return "Use: desktop on | off | status | allow <app> | revoke <app> | look <app> | click <app> <name> | press <app> <key> | type <app> <text>"


@command("companion", "companion [default text|default companion]: talk to Alfred face to face (camera window, 'hi Alfred', spoken replies)")
def _companion(runtime, arg: str) -> str:
    from alfred.companion import missing_parts, run_companion
    word = arg.strip().lower()
    data_dir = runtime.registry.get("settings").data_dir
    if word.startswith("listen"):
        choice = word.partition(" ")[2].strip()
        path = data_dir / "listen.txt"
        if choice in ("wake", "always", "auto"):
            path.write_text(choice, encoding="utf-8")
        current = path.read_text(encoding="utf-8").strip() if path.is_file() else "auto"
        meaning = {"wake": "I answer only after 'hi Alfred'.", "always": "I answer any request I hear while I can see you.",
                   "auto": "I answer any request once the face check is on (only to you); until then I wait for 'hi Alfred'."}.get(current, "")
        return f"Listening mode: {current}. {meaning}  Change it: companion listen wake | always | auto"
    if word.startswith("default"):
        choice = word.partition(" ")[2].strip()
        if choice not in ("text", "companion"):
            return "Use: companion default text   or   companion default companion"
        (data_dir / "interface.txt").write_text(choice, encoding="utf-8")
        return f"Alfred will start in {'the text prompt' if choice == 'text' else 'face-to-face mode'} next time (alfred --text / --companion override)."
    gone = missing_parts()
    if gone:
        return "Face-to-face mode needs:  pip install " + " ".join(gone)
    print("Opening the camera window... Q quit, S silence, T text, E face setup.", flush=True)
    from alfred.companion import Companion
    return run_companion(runtime, companion=Companion(runtime))


@command("doctor", "doctor: check the model, microphone, camera, face check and app control, and say how to fix what is missing")
def _doctor(runtime, arg: str) -> str:
    from alfred.doctor import run_doctor
    return run_doctor(runtime)


@command("browser", "browser [on|off|status|login <site>|send <claude|chatgpt> <prompt>]: let Alfred drive its own browser window")
def _browser(runtime, arg: str) -> str:
    driver = runtime.registry.get("browser")
    sub, _, rest = arg.strip().partition(" ")
    rest = rest.strip()
    if sub in ("", "status"):
        ready = "installed" if _has_playwright() else "NOT installed (run: pip install playwright)"
        return (f"Browser control is {'ON' if driver.enabled else 'off'}. Playwright: {ready}.\n"
                "It uses its own browser profile, which you sign in to yourself ('browser login netflix'). It never types, "
                "stays on the recipe's sites, and is a visible window you can close any time.\n"
                "Recipes: " + ", ".join(sorted(r for r in driver.recipes() if not r.startswith("login_"))))
    if sub == "on":
        if not _has_playwright():
            return "I need Playwright first. In Command Prompt run:  pip install playwright   then say 'browser on' again."
        driver.set_enabled(True)
        return ("Browser control is ON. Next: 'browser login netflix' (sign in yourself, once), then try "
                "'play top 1 movie in india on netflix'.")
    if sub == "off":
        driver.set_enabled(False)
        return "Browser control is off and its window is closed."
    if sub == "login" and rest:
        return driver.run(f"login_{rest.lower()}")
    if sub == "send" and rest:
        site, _, prompt = rest.partition(" ")
        if site.lower() not in ("claude", "chatgpt") or not prompt.strip():
            return "Use: browser send claude <your prompt>   (or chatgpt)"
        return driver.run(f"{site.lower()}_send", q=prompt.strip())
    return "Use: browser on | off | status | login <netflix|spotify|claude|chatgpt> | send <claude|chatgpt> <prompt>"


@command("listen", "listen: speak now (push-to-talk); Alfred hears you, shows what it heard, and does it")
def _listen(runtime, arg: str) -> str:
    from alfred.voice.voice import voice_allowed
    voice = runtime.registry.get("voice")
    print("Listening... (speak now, I stop when you stop)", flush=True)
    text = voice.listen()
    if not text:
        return "I did not hear anything."
    if text.lower().strip(" .!") in ("listen", "voice"):
        return f'Heard: "{text}"'
    if not voice_allowed(text):
        return f'Heard: "{text}"\nFor safety, I only take that kind of command typed, not spoken.'
    return f'Heard: "{text}"\n' + handle_command(runtime, text)


@command("voice", "voice [on|off|status]: read Alfred's replies aloud (listen is separate and push-to-talk)")
def _voice(runtime, arg: str) -> str:
    voice = runtime.registry.get("voice")
    word = arg.strip().lower()
    if word == "on":
        voice.speaking = True
        voice.say("Voice is on.")
        return "Voice is on: I will read replies aloud. Use 'listen' to talk to me. 'voice off' to stop."
    if word == "off":
        voice.speaking = False
        voice.stop()
        return "Voice is off."
    import importlib.util
    parts = {m: importlib.util.find_spec(m) is not None for m in ("sounddevice", "faster_whisper", "numpy")}
    missing = [m for m, ok in parts.items() if not ok]
    return (f"Voice replies are {'ON' if voice.speaking else 'off'}. Listening is push-to-talk ('listen'); audio is never saved. "
            + ("Ready." if not missing else "Missing packages: " + ", ".join(missing)
               + "  (run: pip install sounddevice faster-whisper numpy)"))


_VISION_TEXT = {
    "owner": "I see you, and only you.",
    "owner_with_others": "I see you, but someone else is in view too.",
    "stranger": "I see a face that is not yours.",
    "no_face": "I cannot see any face.",
}


@command("vision", "vision [setup|enroll|test|on|off|forget|lock on|off|strict|relaxed]: make Alfred obey only your face")
def _vision(runtime, arg: str) -> str:
    owner = runtime.registry.get("owner")
    sub, _, rest = arg.strip().partition(" ")
    rest = rest.strip().lower()
    if sub in ("", "status"):
        s = owner.settings()
        return (f"Face check is {'ON' if s['enabled'] else 'off'}. Face enrolled: {'yes' if owner.enrolled() else 'no'}. "
                f"Models downloaded: {'yes' if owner.models.ready() else 'no (say: vision setup)'}. "
                f"Lock Windows on a stranger: {'yes' if s['lock'] else 'no'}. "
                f"With others in view: {'blocked (strict)' if s['strict'] else 'allowed (relaxed)'}.\n"
                "The camera opens only when you give a command, saves no pictures, and this protects Alfred, not Windows "
                "itself (a photo can fool a plain webcam). For the laptop, use Windows Hello.")
    if sub == "setup":
        hashes = owner.models.ensure()
        return ("Face models are ready (from the official OpenCV model zoo). Fingerprints, to compare if you like:\n"
                + "\n".join(f"  {n}: {h[:16]}..." for n, h in hashes.items()) + "\nNext: vision enroll")
    if sub == "quickstart":
        print("Setting up: downloading face models if needed, then look at the camera, alone, in good light...", flush=True)
        return owner.quickstart()
    if sub == "enroll":
        return "Look at the camera, alone, in good light.\n" + owner.enroll()
    if sub == "test":
        verdict = owner.verify(fresh=True)
        return _VISION_TEXT.get(verdict.state) or f"I cannot check: {verdict.detail}"
    if sub == "on":
        return owner.turn_on()
    if sub == "off":
        return owner.turn_off()
    if sub == "forget":
        return owner.forget()
    if sub in ("lock", "strict", "relaxed") and (sub != "lock" or rest in ("on", "off")):
        blocked = owner.require_owner() if (rest == "off" or sub == "relaxed") else None
        if blocked:
            return blocked
        owner._save(**({"lock": rest == "on"} if sub == "lock" else {"strict": sub == "strict"}))
        return {"lock": f"Lock-on-stranger is {rest}.", "strict": "Strict: I will not act if anyone else is in view.",
                "relaxed": "Relaxed: I will act if you are in view, even with others."}[sub]
    return "Use: vision setup | enroll | test | on | off | forget | lock on|off | strict | relaxed"


_YES = {"yes", "yeah", "yep", "yup", "sure", "ok", "okay", "please", "y", "do it", "go ahead", "yes please"}
_NO = {"no", "nope", "nah", "n", "no thanks", "not now", "no thank you"}
_AGAIN = {"again", "repeat", "repeat that", "do that again", "one more time", "once more", "do it again"}


def _try_intents(runtime, raw: str):
    """Handle a follow-up answer, 'again', or typed web/media instructions. Returns text, or None if this
    is not one of those and should go on to the normal commands."""
    from alfred.assistant.intents import extract_slot_answer, is_cancel, parse_intents
    follow = runtime.registry.get("followups")
    low = raw.strip().lower().strip(" .!")
    pending = follow.take()
    intents = parse_intents(raw)
    try:
        if pending and pending[0].startswith("mood:") and not intents:
            if low in _YES:
                return runtime.registry.get("web").play_mood(pending[0][5:]).message
            if low in _NO:
                return "Okay. I'm here if you want to talk."
        if pending and not pending[0].startswith("mood:") and not intents and low.split(" ")[0] not in COMMANDS:
            if is_cancel(raw):
                return "Okay, cancelled."
            answer = extract_slot_answer(raw)
            if answer:
                from alfred.assistant.intents import Intent
                intents = [Intent("play", answer, "newest" if pending[1] else "")]
        if not intents and low in _AGAIN:
            if not follow.last:
                return "There is nothing to repeat yet."
            intents = follow.last
        if not intents:
            return None
        messages = [_run_intent(runtime, i) for i in intents]
        if not any(i.kind in ("need_query", "crisis", "feeling", "checkin", "see_me", "reminders_list", "reminders_clear") for i in intents):
            follow.remember(intents)                      # 'again' repeats actions, never a question or a sensitive reply
        for intent, message in zip(intents, messages):
            if intent.kind not in ("need_query", "recall", "about_self", "list_apps", "remember", "crisis", "feeling", "checkin", "see_me", "reminders_list", "reminders_clear"):
                _log_action(runtime, message)
        return "\n".join(messages)
    except AlfredError as exc:
        if isinstance(exc, NeedsApproval) and intents:
            follow.remember(intents)                      # so 'again' repeats it once you have said 'desktop allow <app>'
        return f"Cannot do that: {exc}"


def _about_alfred(runtime) -> str:
    """What Alfred is, what mode it is in and what it has really learned. Built from facts, never invented."""
    import datetime
    store = runtime.registry.get("activity_store")
    habits = runtime.registry.get("habits")
    habits.refresh()
    midnight = datetime.datetime.combine(datetime.date.today(), datetime.time.min).timestamp()
    totals: dict[str, float] = {}
    for seg in store.since(midnight):
        totals[seg.app] = totals.get(seg.app, 0.0) + seg.duration
    top = sorted(totals.items(), key=lambda kv: -kv[1])[:4]
    lines = [f"I am in '{mode_name(runtime)}' mode. The modes are:"]
    lines += [f"  mode {w:<8} {text}" for w, (_, text) in MODE_WORDS.items()]
    lines.append("  stop         HALT everything (kill switch)")
    lines.append(f"What I have observed: {store.count()} focus segments stored on this laptop"
                 + (f"; today mostly {', '.join(f'{a} {_fmt_duration(s)}' for a, s in top)}." if top else "."))
    lines.append("What I have learned about your routines:")
    lines.append(habits.describe())
    lines.append("I can: answer questions about your time, review/brief/resume, suggest what you usually open, "
                 "open YouTube / play music or a mood / search Google, Maps, Wikipedia or GitHub / open Claude or "
                 "ChatGPT with a prompt / chain steps with 'and' / repeat with 'again', and open apps and "
                 "files after your OK. Type 'help' for every command.")
    return "\n".join(lines)


def _chat_or_hint(runtime, raw: str, name: str) -> str:
    """Anything that is not a command is a conversation with Alfred. Only a one-word near-miss of a
    real command is treated as a typo."""
    if len(raw.split()) == 1 and not raw.endswith("?") and _close_command(name):
        return f"Unknown command '{name}'. Did you mean '{_close_command(name)}'?"
    try:
        return runtime.registry.get("assistant").ask(raw)
    except LLMError as exc:
        return (f"I could not reach my language model ({exc}). Is Ollama running? "
                "Commands such as 'review', 'brief' and 'mode' still work.")
    except AlfredError as exc:
        return f"Cannot do that: {exc}"


def handle_command(runtime, raw: str) -> str:
    raw = raw.strip()
    if not raw:
        return ""
    name, _, arg = raw.partition(" ")
    if runtime.registry.has("owner"):
        blocked = runtime.registry.get("owner").gate(raw)
        if blocked:
            return blocked
    handled = _try_intents(runtime, raw)
    if handled is not None:
        return handled
    entry = COMMANDS.get(name)
    if entry is None or _is_sentence_not_command(name, arg.strip()):
        return _chat_or_hint(runtime, raw, name)
    try:
        return entry[0](runtime, arg.strip())
    except AlfredError as exc:
        return f"Cannot do that: {exc}"
