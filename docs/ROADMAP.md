# ROADMAP.md — Cha-Bagan Ops AI build plan

Scope: R1–R17 and scenarios A–R are ALL mandatory (Part II, pp. 41–45, overrides
Part I's "optional" wording). Use `fixtures/corrected/` for Part II checks.

Strategy: build the REQUIRED ARCHITECTURE first, push ONE scenario through all
eight stages, then widen coverage. Nothing is "done" without evidence
(a passing test AND an observable result in the app). See the matrix in §4.

Hours are relative: H0 = start of the build.

---

## 1. Owners and lanes

Two lanes run in parallel. Coding is strictly SEQUENTIAL in the build lane.

| Lane | Owner | Does |
|------|-------|------|
| Build | Claude | Writes and tests all code, one phase at a time, pushes to the repo |
| Ops + Verify | Rafi | Runs the stack on the laptop, brings up infrastructure containers AHEAD of the phase that needs them, verifies each phase's exit evidence in the real UI, reports bugs, keeps keys, learns each part |
| Docs + Demo | Teammates (non-coding) | Scenario test log, ADR drafts, C4 diagram, README sections, demo script; each owns one area they can explain |

Rule: a phase starts only when the previous phase's exit evidence is verified
by Rafi on the laptop, or a failure is logged with an owner.

---

## 2. Ground rules for every phase

- Hexagonal from line one; `tests/architecture` stays green.
- Every state change is a domain event; read models are projections.
- Every command has an idempotency key in the shared store. A replay = one business
  effect + original outcome returned + an `action_replayed` audit event.
- Every side effect goes through the outbox, in the same transaction as the state change.
- Excluded traffic is real user pain: excluded from the primary SLI per the spec,
  canary health and shed rate always shown separately.
- Trajectories store reasoning SUMMARIES only.
- No hard-coded scenario IDs, record IDs or answers outside `tests/scenarios/`.
- Evidence labels in docs: implemented / simulated / measured / proposed.

---

## 3. Phases (sequential, with dependencies)

### Phase 0: Fixtures inventory + architecture foundation (H0 – H3)
Depends on: nothing.

Build (Claude):
- FIRST: inventory the fixture package before committing to any format.
  Write `docs/fixtures-inventory.md`: every file present, its schema, record
  counts, whether `corrected/`, `advanced/`, `advanced/variants/`,
  `agentic/llm-faults.json` and `make_fixtures.py` exist, whether seed
  regeneration works, and anything MISSING with its impact and our workaround.
- Repo, `CLAUDE.md`, `AGENTS.md`, `docs/`, `config/` + `.env.example`, pinned deps, lint/format.
- All ports as interfaces; IncidentCommand driving port.
- Event store (append-only, Postgres) + projection runner (CQRS).
- Incident State machine from the exact Section 9 transition table.
- Idempotency table + Transactional Outbox + dispatcher in the worker.
- Resumable Command/Saga skeleton with persisted step state.
- Fixture adapters for every telemetry port (formats per the inventory).
- Deterministic Reasoning adapter + fault adapter.
- Compose: Postgres, 2 API instances, nginx, worker. Liveness, readiness
  (state store reachable) and worker health as SEPARATE signals.
- Test harness: architecture test, contract-test template, scenario replay harness.

Rafi (parallel): install Docker Desktop, Git, Python 3.12, Node 20; create repo;
get Gemini key; pull the Gitea, otelcol-contrib, Prometheus, Loki, Tempo images
in advance (slow downloads).

Exit evidence:
- [x] `docs/fixtures-inventory.md` complete; gaps documented. (fixtures are self-generated, see A1)
- [x] Architecture test passes, and is shown to fail when `core/` imports an adapter.
      (tests/architecture; probe `core/_violation_probe.py` importing fastapi + an adapter → 3 tests FAILED, 2 contracts BROKEN; removed → pass)
- [x] Same command twice with one key → one business effect, original outcome
      returned, `action_replayed` event appended. (tests/unit/test_idempotency_and_outbox.py, MemoryStore)
- [x] Event-store replay rebuilds the incident projection identically. (tests/replay/test_projection_rebuild.py)
- [ ] Stop the worker → API stays ready, incident list readable, work queued.
      Stop Postgres → readiness red, remediation refused.
      T: proven in-process (tests/unit/test_health_signals.py, MemoryStore) AND on a real
         PostgreSQL 16 (tests/integration/test_postgres_store.py: worker down -> ready, queue
         depth 1, drained on return; unreachable Postgres -> ready 503, READ_ONLY_MODE).
      D: NOT yet proven on docker-compose: Docker Desktop is installed but needs WSL 2, whose
         install requires an administrator.

### Phase 1: One vertical workflow, scenario A corrected (H3 – H8)
Depends on: Phase 0.

Build (Claude): all eight stages at minimum depth through the real ports.
- Observe (R1): SLI from request rows AND metric_series; three exclusions as
  self-explaining Specifications; per-rule removed count + SLI-without-rule;
  canary health + shed rate; four tiers; stated long-window assumption
  (clean prior 55 min → 1h ≈ 11.8x < 14.4x, so tier 1 does not page on it);
  single-window rate beside it.
- Correlate: joins by trace_id / request ID; failed joins listed as gaps.
- Attribute (R2): response flags × reporter; corrected mechanism (BOTH
  maxConnections and http1MaxPendingRequests from the same commit; UO via
  upstream_rq_pending_overflow; cx_overflow as the earlier queueing signal);
  missing SERVER span recorded as supporting evidence WITH its alternative
  explanations (sampling, broken propagation); ≥1 ruled-out alternative.
- Decide (R3, R4): blast radius, internal vs user-visible split, severity reason;
  ladder plan; full safety chain with ALLOW / HOLD_FOR_APPROVAL / REFUSE verdicts.
- Remediate (R5): simulated-cluster adapter, approval gate, outbox dispatch, audit.
- Verify: cause removed / symptom resolved separately, hold period.
- Learn: correction stored as an event.
- Reasoning: ONE LLM adapter (Gemini) behind a circuit breaker → rules adapter.
  JSON-schema parsing; cited evidence IDs must exist.
- Agent loop (R15 minimal): typed tools, trajectory events, autonomy level, kill switch.
- UI: incident room from projections.

Rafi: put Gemini key in `.env`; run A on the laptop; check every stage on screen.

Exit evidence:
- [ ] `test_A` green on corrected fixtures (and a regenerated seed, if the inventory confirms it works).
      T: R1–R4 green on corrected A and on seed 7 (tests/scenarios): SEV-1 (projected page, A12),
      Git rollback held for approval, direct write refused. R5 execution of the plan is next.
- [ ] UI shows the full chain for A including the stated burn assumption.
      Built: `web/` served at `/ui/` by both API instances (Observe tiers + A3 assumption, exclusions,
      canary/shed, objective what-if, attribution + evidence drawer, impact, ladder + guard lights,
      named approval, history in BST). Checked in a local browser on F and G (memory store).
      D ☐: Rafi to verify in the Docker stack.
- [ ] Objective changed in config → the measured SLI stays the same (same requests,
      same exclusions), while the permitted budget, remaining budget, burn rate
      and tier/alert decisions recompute from stored data.
      T ✓ (scenario A + GET /incidents/{id}/indicator?objective=0.99, re-reads config/slo.yaml
      on every call). D ☐ needs the UI.
- [ ] LLM switched off by config → same incident completes on rules, labelled degraded.

### Phase 2: Scenarios B–H + R4–R6 depth (H8 – H11)
Depends on: Phase 1.

Build (Claude): B, C, D, E, F, G (direct write refused; Git path deferred to
Phase 4), H; all API errors incl. the three distinct 409s and validation order;
closure refusal recorded; reopen, recurrence, unknown IDs, duplicate observations;
unit test per guard; contract test per port.

Rafi: run each scenario in the UI, log results; start Gitea in compose (ready for Phase 4).
Teammates: start the scenario test log.

Exit evidence:
- [ ] Scenario tests A–H green; each verified in the UI by Rafi.
      T: A–G green through Decide (R1–R4; F held naming principal + 22 min, G escalated on
      two-controller contention). H's escalation after a failed remediation is xfail until R5/R6.

### Phase 3: Bounded agent + guardrails, R15 + R16 + Q + R (H11 – H13.5)
Depends on: Phase 2.

Build (Claude): tool allowlist with schema args, dry-run + idempotency on writes;
input / tool / output / policy / budget guardrails; all human checkpoints
(confirm/correct, approve/edit/reject, take over, lower autonomy, kill switch → L0
within one step, close); approval timeout escalates; one specific question on
uncertainty; trajectory replay screen.

Rafi: verify Q and R in the UI; start the Collector + Prometheus + Loki + Tempo
containers.
Claude (small slot, end of Phase 3): telemetry SMOKE TEST: send one metric,
one log line and one trace through the Collector, then read each back through
a minimal live query adapter. Starting containers proves nothing; this proves
the pipe works before Phase 5 depends on it.

Exit evidence (smoke test):
- [ ] One metric, one log, one span round-trip Collector → backend → query adapter.

Exit evidence:
- [ ] Q: injection ignored, flagged, real attribution still made.
- [ ] R: each faulty output rejected by a named guardrail; loop budget stops + escalates.
- [ ] L2 vs L3 shown on an ELIGIBLE action (allowlisted route-level circuit breaker):
      held at L2, executed at L3 after the level change.
- [ ] Edited plan executes with the edit recorded; kill switch stops a running agent.

### Phase 4: Git remediation Saga, R11 + R12 + M (H13.5 – H16)
Depends on: Phase 3 (approvals, guardrails), Gitea running.

Build (Claude):
- Git PR adapter against Gitea (local, free): real PRs, reviews/approvals,
  commit statuses, merge state. Simulated CI posts commit statuses.
  Simulated GitOps controller watches Gitea main and records sync confirmation;
  Argo-style (30 s self-heal) and Flux-style (interval) modes; sync window.
- Saga: safety chain → revert PR → EXPLICIT human approval of the exact PR
  (every autonomy level) + CI → sync confirmed → verify.
- Compensation is never a blind re-apply: each step is a Command with an
  ownership check, a current-revision precondition and its own safety-chain run.
  Newer human change or failed precondition → escalate with evidence.
- Revert conflict resolved as a field-level change; Flux 10-min silent regression predicted.
- R12 with the R8-style evaluator and hold period; M → "cause removed, symptom
  persists" + held load-shedding step, no loop.

Exit evidence:
- [ ] G resolved through the Gitea PR path with a recorded human approval.
- [ ] Forced failure → compensation runs with preconditions; a newer human change
      makes it escalate instead of overwriting.
- [ ] M test green and visible in the UI.

### Phase 5: Live telemetry + platform observability, R7 + R9 + R13 + R17 (H16 – H18.5)
Depends on: Phase 4; Collector stack already running (Rafi, Phase 3).

Build (Claude): Collector config (otlp + prometheus receivers; memory_limiter,
batch, resource, transform, tail_sampling); live adapters with PromQL / LogQL /
TraceQL; evidence links open the real query; bounded query load; pipeline faults
(broken traceparent, split tail sampler, dropped exemplars); 90 s Collector outage
→ labelled degraded mode, no double counting; two telemetry paths with automatic
failover; self-observability (span per stage / tool call / LLM call), own SLO,
dead-man's switch, three alerts firing AND clearing.

Exit evidence:
- [ ] Adapter swapped fixture → live by config mid-run; same incident result.
- [ ] Kill one API instance mid-incident: nginx stops routing within its
      health-check interval, UI keeps working, a replayed action still has one
      business effect (+ `action_replayed` event).
- [ ] All three alerts captured firing and clearing.

### Phase 6: Advanced coverage, R8 + R10 + R14 + I–P (H18.5 – H21)
Depends on: Phase 5.

Build (Claude):
- R8: 72 h of 1-min counters, four tiers, counter resets, scrape gap → no-data
  alert, latency SLI, per-merchant SLI (M-1007), low-traffic guard,
  Occurrences vs Timeslices, OpenSLO or Prometheus-rule export.
- R10: four change sources; ranked competing causes; mechanism over recency;
  author / merger / bot / service account separate; emergency tied to a
  change-record ID; variants (stats missing, HTTP/2, ambient waypoint,
  partial vs full ejection, authorship ambiguity).
- R14: calibration (attribution precision, correct-abstention rate,
  evidence-path validity), post-incident review, one later decision visibly
  changed by an earlier correction.
- Scenarios I, J, K, L, N, O, P.

Exit evidence:
- [ ] Scenario tests I–P green on `fixtures/advanced/` (+ regenerated seed if available).
- [ ] Calibration numbers computed by code and shown.

### Phase 7: Proof and hardening (H21 – H22)
- Chaos test: kill worker, Collector and LLM adapter mid-incident; nothing lost or duplicated.
- Full A–R run recorded in `docs/rules-of-evidence.md`.
- Grep for hard-coded IDs or answers outside `tests/`.

### Phase 8: Freeze and present (H22 – H24)
- Feature freeze at H22: bug fixes only until the official freeze; nothing after it.
- Five ADRs, C4 context + container diagrams, README, team cheat sheets,
  demo rehearsal ×5, final commit hash ready.

### If we fall behind: mandatory work remaining
Everything in R1–R17 and A–R is REQUIRED. Nothing here is optional.
If time runs short, finish in this PRIORITY order and label anything unfinished
as "mandatory work remaining" in the README and rules of evidence — never as an
optional extra, never hidden:
1. A–H chain, safety guards, guardrails, R17 proof (highest value)
2. R11 Git Saga, R12, Q, R
3. R7, R9, R13
4. R8 details (Timeslices, rule export), R10 variants, R14 calibration, I–P

Biggest risk: integration piling up at the end. Mitigation: compose stack from
Phase 0, infrastructure containers started by Rafi one phase early, and every
phase verified on the laptop before the next starts.

---

## 4. Requirement → test → demo evidence matrix

| ID | Automated test | Observable evidence in the app |
|----|----------------|-------------------------------|
| R1 | test_sli_exclusions, test_burn_ladder, test_config_recompute | Per-rule removed counts, SLI-without-rule, canary health + shed rate, both windows, stated assumption, live objective change (SLI unchanged; budget, burn and tiers move) |
| R2 | test_attribution_mechanism, test_missing_evidence_alternatives, test_decline_when_insufficient | Object, fields, old→new, commit, ruled-out list, evidence with alternatives, clickable links |
| R3 | test_blast_radius, test_severity_rules | Internal vs user-visible side by side, amplification + counters, severity reason |
| R4 | test_guard_* (one per guard, verdict ALLOW/HOLD/REFUSE), test_ladder_order | Plan with ladder levels, classifications, guard lights with reasons |
| R5 | test_idempotent_replay, test_hold_recent_human | Audit entry with evidence; `action_replayed` recorded; author + age shown |
| R6 | test_chain_end_to_end, test_failed_remediation_escalates | Full chain to closure with budget consumed; platform readable while service down |
| R7 | test_collector_pipeline_faults (integration) | Degraded-mode label during 90 s outage; no double count |
| R8 | test_72h_evaluator, test_counter_reset, test_scrape_gap, test_merchant_sli, test_low_traffic_guard, test_timeslices, test_rule_export | No-data alert, M-1007 card, latency SLI before first 503, exported rules file |
| R9 | test_evidence_query_joins, test_join_gap_reported | Evidence link opens the real query; gaps listed |
| R10 | test_change_sources, test_candidate_ranking, test_identity_roles, test_variants | Ranked candidates, sources searched, author/merger/bot labels |
| R11 | test_git_saga_requires_approval, test_compensation_preconditions | Gitea PR, approval, CI status, sync confirmed, safe compensation or escalation |
| R12 | test_cause_vs_symptom, test_hold_period | Two verification badges; held load-shedding step |
| R13 | test_dead_mans_switch, test_alert_fire_clear | Own traces/metrics, own SLO, three alerts firing and clearing |
| R14 | test_calibration_metrics, test_correction_reuse | Calibration panel, PIR, decision changed by earlier correction |
| R15 | test_autonomy_levels, test_git_always_needs_approval, test_kill_switch, test_trajectory_replay | Replay, L2 vs L3 on circuit breaker, take-over, kill switch |
| R16 | test_input_guard, test_tool_guard, test_output_guard, test_policy_guard, test_budget_guard | Named guardrail on every rejection |
| R17 | test_shared_idempotency_across_instances, test_worker_down_api_ready (integration) | Kill one instance mid-incident; UI up; replay = one business effect |
| A–H | tests/scenarios/test_A … test_H | Each scenario run from the replay room with its result |
| I–R | tests/scenarios/test_I … test_R | Same, on advanced fixtures (+ regenerated seed if available) |
| Arch | test_architecture, contract tests per port, replay tests, chaos test | Live adapter swap by config during judging |
| Docs | — | Fixtures inventory, 5 ADRs, C4, README, rules of evidence |
