# Roadmap: planned modules not implemented yet

These one-line placeholder modules came with the original scaffold. Nothing imported them, so they were
removed from the package to keep it honest. They are kept here as a list of ideas. Some were one-line sketches
(for example a risk classifier); all are recoverable from git. Parts of this vision now live in real
features elsewhere (observer, learning, assistant, proactive).

Recover any file from git history, for example: `git show 7da8c69~1:alfred/doctrine/risk.py`.

- **alfred/actions/**: approvals, policies, rollback
- **alfred/actions/browser/**: generic_site, selectors, sessions
- **alfred/actions/finance/**: broker_stub, execution_guardrails, scenario_builder, watchlists
- **alfred/actions/local/**: app_launcher, files, folders, notifications
- **alfred/actions/projects/**: artifact_reader, deploy_preparer, repo_builder
- **alfred/autonomy/**: domain_caps, escalation
- **alfred/doctrine/**: bandwidth, conviction, curiosity_bounds, epistemic_posture, mission_weights, reality_anchor, risk, silence, trust_gradient
- **alfred/llm/**: continuation, response_parser, safety_filters, session_manager
- **alfred/memory/ingestion/**: file_importer, note_importer, replay_importer
- **alfred/memory/retrieval/**: confidence_filters, rankers, selectors
- **alfred/memory/stores/**: artifact_store, consultation_store, episodic_store, identity_store, mission_store, narrative_store, research_thread_store, trust_store
- **alfred/memory/summarizers/**: consultation_summarizer, event_summarizer, mission_summarizer, trajectory_summarizer
- **alfred/missions/**: blockers, planner, playbook_router, scorer, serializers, state_machine, timelines
- **alfred/narrative/**: arc_builder, convergence_detector, drift_detector, long_arc_reports, mission_alignment
- **alfred/notifications/**: batcher, channels, formatter, urgency
- **alfred/prompts/**: evaluator, registry, thread_resumer
- **alfred/reasoning/**: contradiction_detector, detail_extractor, nuance_mapper, option_analyzer, unresolved_tracker
- **alfred/research_threads/**: insight_graph, signal_linker, thread_selector, unresolved_memory
- **alfred/self_improvement/**: benchmark_runner, lineage, rejection_log, replay_tester
- **alfred/telemetry/**: dashboards, evaluations, events, metrics, traces
- **alfred/user_model/**: behavior_signals, fatigue_model, interruption_profile, preferences, rhythms, trajectory_model
- **alfred/utils/**: diffs, hashing, ids, jsonx, time, validation
- **alfred/watchers/**: signal_scorer
- **alfred/watchers/device/**: battery, load, network
- **alfred/watchers/lifestyle/**: media_patterns, music_patterns, routine_patterns
- **alfred/watchers/projects/**: blocker_detector, deadline_risk, file_drift, repo_watcher
- **alfred/watchers/world/**: geopolitics, macro_markets, relevance_mapper, source_ranker
