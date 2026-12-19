from __future__ import annotations
import time

from dotenv import load_dotenv
from alfred.core.runtime import AlfredRuntime
from alfred.storage.db import Database
from alfred.memory.base import MemoryFacade
from alfred.consultation.manager import ConsultationManager
from alfred.research_threads.manager import ResearchThreadManager
from alfred.prompts.prompt_engineer import PromptEngineer
from alfred.llm.factory import make_llm_client
from alfred.settings import Settings
from alfred.safety.guard import ActionGuard
from alfred.core.claustrum_memory import ClaustumMemory
from alfred.actions.browser.operator import BrowserOperator
from alfred.actions.projects.sandbox_manager import SandboxManager
from alfred.self_improvement.diagnostics import DiagnosticsEngine
from alfred.self_improvement.weakness_detector import WeaknessDetector
from alfred.self_improvement.proposal_builder import ProposalBuilder
from alfred.self_improvement.sandbox_runner import SelfRewriteSandbox
from alfred.self_improvement.promoter import PromotionManager
from alfred.autonomy.approval_engine import ApprovalEngine
from alfred.safety.audit import AuditLogger
from alfred.safety.kill_switch import KillSwitch
from alfred.missions.manager import MissionManager
from alfred.notifications.manager import NotificationManager
from alfred.watchers.manager import WatcherManager
from alfred.user_model.primary_core import PrimaryCore
from alfred.core.heartbeat import Heartbeat
from alfred.observer.probes import default_probe
from alfred.observer.privacy import Privacy
from alfred.observer.sampler import ActivitySampler
from alfred.observer.store import ActivityStore
from alfred.learning.habits import HabitModel
from alfred.learning.reflection import Reflector
from alfred.autonomy.ladder import TrustLadder
from alfred.actions.apps.launcher import AppLauncher
from alfred.proactive.engine import ProactiveEngine
from alfred.proactive.gate import ReplayCache, SuggestionGate
from alfred.actions.apps.installed import InstalledApps
from alfred.presence.owner import OwnerGuard
from alfred.voice.voice import Voice
from alfred.actions.browser.driver import BrowserDriver
from alfred.actions.desktop import DesktopControl, UiaBackend
from alfred.assistant.reminders import Reminders
from alfred.memory.context_store import ContextStore
from alfred.memory.rag import Retriever
from alfred.actions.open_anything import OpenAnything
from alfred.actions.web.shortcuts import Shortcuts
from alfred.actions.web.sites import WebActions
from alfred.assistant.intents import Followups
from alfred.assistant.actions import ActionQueue
from alfred.assistant.agent import Assistant
from alfred.assistant.files import FileIndex
from alfred.assistant.tools import ToolBox


def build_runtime(settings: Settings | None = None, probe=None) -> AlfredRuntime:
    load_dotenv()
    settings = settings or Settings.from_env()
    db = Database(settings.db_path)
    db.init()
    memory = MemoryFacade(db)
    thread_manager = ResearchThreadManager(memory)
    prompt_engineer = PromptEngineer()
    llm_client = make_llm_client(settings)
    browser = BrowserOperator(settings.data_dir)
    sandbox = SandboxManager(settings.data_dir)
    ladder = TrustLadder(db, settings.auto_after_accepts, settings.max_autonomy)
    diagnostics = DiagnosticsEngine(memory, ladder)
    weakness = WeaknessDetector(diagnostics)
    proposal_builder = ProposalBuilder(prompt_engineer, llm_client)
    rewrite_sandbox = SelfRewriteSandbox(sandbox)
    promoter = PromotionManager(memory)
    approvals = ApprovalEngine()
    audit = AuditLogger(memory)
    kill_switch = KillSwitch(memory)
    guard = ActionGuard(kill_switch, audit)
    missions = MissionManager(memory)
    notifications = NotificationManager(memory)
    watchers = WatcherManager(memory, notifications)
    primary = PrimaryCore(memory)
    consultation = ConsultationManager(
        memory=memory,
        thread_manager=thread_manager,
        prompt_engineer=prompt_engineer,
        llm_client=llm_client,
        browser=browser,
        notifications=notifications,
        audit=audit,
    )
    runtime = AlfredRuntime(
        memory=memory,
        consultation=consultation,
        thread_manager=thread_manager,
        browser=browser,
        mission_manager=missions,
        notification_manager=notifications,
        watcher_manager=watchers,
        approval_engine=approvals,
        diagnostics=diagnostics,
        weakness_detector=weakness,
        proposal_builder=proposal_builder,
        rewrite_sandbox=rewrite_sandbox,
        promoter=promoter,
        audit=audit,
        kill_switch=kill_switch,
        primary_core=primary,
        guard=guard,
        settings=settings,
        llm_client=llm_client,
    )
    

    store = ActivityStore(db)
    privacy = Privacy(settings.title_mode, settings.redact_patterns, settings.blocked_apps)
    sampler = ActivitySampler(
        probe or default_probe(), privacy, store,
        idle_threshold=settings.idle_threshold_seconds,
        max_gap=max(60.0, settings.sample_seconds * 4),
    )
    runtime.registry.register("activity_store", store)
    runtime.registry.register("privacy", privacy)
    runtime.registry.register("sampler", sampler)
    habits = HabitModel(store, settings)
    habits.refresh()
    runtime.registry.register("habits", habits)
    if settings.observe:
        runtime.add_worker("observer", settings.sample_seconds, sampler.poll)
    runtime.add_worker("habits", 600, habits.refresh)
    runtime.add_worker("retention", 86400,
                       lambda: store.purge_before(time.time() - settings.retention_days * 86400))

    launcher = AppLauncher(store, guard)

    def notify(message: str) -> None:
        notifications.emit({"kind": "proactive", "message": message})
        toast = runtime.registry.get("toast") if runtime.registry.has("toast") else None
        if toast and toast("Alfred", message):
            return
        print(f"\n[ALFRED] {message}\nalfred> ", end="", flush=True)

    gate = SuggestionGate(ladder, settings, ReplayCache(store, settings).precision)
    proactive = ProactiveEngine(habits, ladder, launcher, notify, settings,
                                mode_getter=lambda: runtime.state.mode, audit=audit, gate=gate)
    reflector = Reflector(habits, llm_client, memory, settings, guard, ladder)
    for name, component in (("ladder", ladder), ("launcher", launcher),
                            ("proactive", proactive), ("gate", gate), ("reflector", reflector)):
        runtime.registry.register(name, component)
    if settings.observe:
        runtime.add_worker("proactive", settings.proactive_seconds, proactive.tick)

    queue = ActionQueue()
    files = FileIndex(settings.file_roots)
    context = ContextStore(db, retention_days=settings.context_retention_days)
    vectors = None
    if settings.backend == "ollama" and settings.embed_model:
        from alfred.memory.vectors import OllamaEmbedder, VectorStore
        vectors = VectorStore(settings.data_dir / "memory_vectors.db", OllamaEmbedder(settings.embed_model, settings.ollama_url))
    retriever = Retriever(context, store, retention_days=settings.context_retention_days, top_k=settings.rag_top_k, vectors=vectors)
    runtime.registry.register("context", context)
    from alfred.memory.selffacts import build_facts
    retriever.extra = lambda: build_facts(runtime)
    runtime.registry.register("retriever", retriever)
    runtime.add_worker("context_purge", 3600, context.purge)
    toolbox = ToolBox(store, files, launcher, queue, guard, retriever=retriever)
    assistant = Assistant(toolbox, llm_client, settings, guard, retriever=retriever, context=context)
    for name, component in (("actions", queue), ("files", files), ("toolbox", toolbox), ("assistant", assistant), ("settings", settings)):
        runtime.registry.register(name, component)
    web = WebActions(guard)
    shortcuts = Shortcuts(settings.data_dir / "shortcuts.json")
    for name, component in (("web", web), ("browser", BrowserDriver(guard, settings.data_dir)), ("reminders", Reminders(settings.data_dir / "reminders.json")), ("desktop", DesktopControl(guard, settings.data_dir, UiaBackend(), settings.blocked_apps)), ("voice", Voice()), ("owner", OwnerGuard(settings.data_dir)), ("shortcuts", shortcuts), ("followups", Followups()),
                            ("opener", OpenAnything(web, shortcuts, InstalledApps(), launcher, guard))):
        runtime.registry.register(name, component)

    heartbeat = Heartbeat(
        interval_seconds=settings.heartbeat_seconds,
        verbose=True,
        think=settings.heartbeat_think,
        ollama_url=settings.ollama_url + "/api/generate",
        ollama_model=settings.model,
        memory=ClaustumMemory(str(settings.data_dir / "claustrum_memory.json")),
    )
    runtime.registry.register("heartbeat", heartbeat)

    return runtime
