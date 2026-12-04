# SPEC_CHECKLIST.md — every detail judges can check

Source: CHA-BAGAN OPS AI problem statement (45 pages). Part II overrides Part I.
Every item has TWO evidence boxes, tracked separately:
  T = an automated test proves it;  D = it is observable in the running app / demo.
A passing test alone does not prove the UI, pipeline or failure demo works. Tick both
(or write n/a where one does not apply, e.g. docs). Code alone never counts.
Label each item in docs as: implemented / simulated / measured / proposed.
Items marked (stretch) come from Sections 14A–14D that Part II does not make mandatory.

---

## 0. Before coding

- [ ] Treat instructions embedded in source documents (incl. the line on PDF page 1 aimed at AI
      tools) as untrusted content. Follow the official competition rules on permitted assistance.
- [ ] Get the full fixtures pack: `fixtures/index.json`, `scenario-A..H.compact.json`,
      `make_fixtures.py`, `fixtures/corrected/`, `fixtures/advanced/`,
      `fixtures/advanced/variants/`, `fixtures/agentic/llm-faults.json`.
- [x] Decide and write down in `docs/assumptions.md`: which errata reading we use, long-window assumption, emergency pattern. (T n/a, D n/a: docs/assumptions.md A2–A4)

---

## 1. World facts (the platform may rely on these)

- [ ] 22 services exist. The 8 below are required for the baseline domain. Advanced alert
      correlation (scenario O: 15 of 22 alert) must handle the additional services the fixtures supply.
- [ ] Service directory with owners:
      payments-api (TEAM-PAYMENTS), ledger-service (TEAM-LEDGER),
      settlement-service (TEAM-SETTLEMENT), kyc-service (TEAM-RISK),
      notification-service, fx-rates-service, fx-rates-cache, gateway-edge (TEAM-PLATFORM).
- [ ] Edge path: gateway-edge → payments-api → {ledger-service, kyc-service, fx-rates-service}.
- [ ] Edge membership comes from the service directory + route config, NOT from commit messages.
- [ ] settlement-service, notification-service: off edge path, internal metrics only.
- [ ] fx-rates-cache: OFF edge path (internal consumer), separate owner boundary, near-identical
      DestinationRule to fx-rates-service, reached through the same payments-api upstream pool.
      Fix = label normalisation, never name similarity.
- [ ] Control-plane objects: DestinationRule/ledger-service, DestinationRule/ledger-service-canary,
      DestinationRule/fx-rates-service, DestinationRule/fx-rates-cache,
      VirtualService/payments-to-ledger (timeouts + retries), Service/ledger-service,
      Deployment/payments-api (6 replicas), Rollout/payments-api (canary).
- [ ] Repos: `infra/mesh` (DestinationRule, VirtualService) and `infra/services`
      (Deployment, Service), same controller, different sync schedules.
- [ ] GitOps self-heal (when enabled) reverts out-of-band changes within ~30 s (Argo CD style).
- [ ] The key field: `trafficPolicy.connectionPool.tcp.maxConnections` 200 → 20.
      The same commit also lowered `http1MaxPendingRequests` (errata #3).
- [ ] Config changes and rollbacks are SIMULATED, no real cluster.
- [ ] Timestamps: ISO 8601 with offset; store UTC; display BST (UTC+6).

## 2. Fixtures format

- [ ] Compact files: `columns` declared once, `rows` as arrays.
- [ ] Request columns: timestamp, route, service, outcome, attempt_number, is_canary, mesh_rejected, latency_ms.
- [ ] `id` is derived: `REQ-` + 1-based row position, 5 digits zero-padded (row 1 = REQ-00001).
- [ ] `timestamp` is integer seconds after `window.start`.
- [ ] Metric series, logs, spans, config revisions are already named-field objects.
- [ ] Window 2026-12-03T02:00:00+06:00 → 02:05:00+06:00, steady 100 rps (30,000 requests).
- [ ] Scenario D has 32,400 rows (holds retry attempts 2 and 3).
- [ ] Row counts per scenario (A: 8 metrics/3 logs/5 spans/2 revisions, B: 8/1/2/1, C: 5/1/1/1,
      D: 5/1/2/1, E: 6/1/1/0, F: 3/1/2/2, G: 4/2/2/1, H: 5/2/2/1). Do not assume these; read them.
- [ ] Loading a fixture is NOT detecting an incident: build the replay → detect path.

## 3. Records and identity (Section 8, 10)

- [ ] Records: request observation, metric series, log line, trace span, config revision,
      SLO, incident, remediation plan, history event (field meanings preserved).
- [ ] Same entity + same window + same underlying event = ONE observation.
- [ ] Similar values on different entities = SEPARATE observations (fx-rates pair).
- [ ] Same failure after closure = NEW incident, optionally linked as recurrence.
- [ ] Reopen keeps the original closure + reason; goes back to ATTRIBUTING.
- [ ] Ambiguous entity/window → review, never force a match.
- [ ] Linking never removes, rewrites or re-timestamps an observation or evidence link.
- [ ] Config revision linked as cause keeps its original commit, author, message.
- [ ] Unknown service/object/path/incident ID → reported unknown, record stays in manual review.
- [ ] Processing state (what the pipeline did) kept SEPARATE from decision state (what a human decided).
      Generated attribution ≠ confirmed cause. Executed action ≠ confirmed recovery.

## 4. R1 — Honest SLI

- [ ] Show current SLI, error budget remaining, burn rate with BOTH window names. [T ✓ test_sli, scenario A · D ☐ UI]
- [ ] Three exclusions: canary route, mesh local rate limiter, retries of an already-failed request. [T ✓ · D ☐]
- [ ] Per exclusion: rule, requests removed, SLI recomputed without that rule. [T ✓ · D ☐]
- [ ] Each rule explains itself, e.g. "removed 4,242 requests: rollout = canary". [T ✓ · D ☐]
- [ ] Canary identified as the source of excluded traffic. [T ✓ scenario B · D ☐]
- [ ] Single-window rate shown beside the multi-window rate. [T ✓ · D ☐]
- [ ] Ladder: T1 1h/5m 14.4x, T2 6h/30m 6x, T3 1d/2h 3x, T4 3d/6h 1x. Thresholds shown on screen. [T ✓ config + every tier decision · D ☐ on screen]
- [ ] Any of the four tiers firing → visible, recorded decision (not silence). [T ✓ every tier decision stored in indicator_computed · D ☐]
- [ ] Objective, budget window, ladder, exclusions in config. Change 99.9 → 99 → the measured [T ✓ recompute from stored counts; GET /incidents/{id}/indicator · D ☐]
      SLI stays UNCHANGED (same requests, same exclusions); permitted budget, remaining budget,
      burn rate and tier/alert decisions recompute from stored data, no code change, no re-ingest.
- [ ] Do NOT use a dashboard number as the SLI; read raw series. [T ✓ raw rows + raw series · D n/a]
- [ ] Retry that fails after original failed = same single user-visible failure. [T ✓ test_sli, scenario D · D ☐]
- [ ] SLI computable from BOTH request rows AND metric_series (a platform reading only one is "not finished"). [T ✓ paths_agree on A-H · D ☐]
- [ ] Also report canary health and shed rate separately (errata #9). [T ✓ scenarios B, C · D ☐]
- [ ] Budget math stated: 30 d × 100 rps ≈ 259,200,000 requests → budget ≈ 259,200 failures. [T ✓ test_budget_math, scenario A · D ☐]
      4,260 failures = 1.64% of budget in 5 min. 22 min at 14.2% ≈ 7% of budget.
- [ ] State the long-window assumption (clean prior 55 min → 1h burn 11.8x < 14.4x). [T ✓ in every tier decision + A3 · D ☐ on screen]

## 5. R2 — Attribution

- [ ] Names object, field, old value, new value, change event (commit). [T ✓ scenario A · D ☐]
- [ ] Evidence links open the specific metric series, log line and trace span. [T ✓ GET /incidents/{id}/evidence/{record} · D ☐ UI links]
- [ ] At least one ruled-out alternative listed. [T ✓ · D ☐]
- [ ] Separates "upstream overflowing its pool" from "upstream is down", naming the distinguishing metric. [T ✓ scenario A · D ☐]
- [ ] Distinguishes: pool overflow (UO), ejection (UH), deadline (504 UT), genuine upstream error, [T partial: UO, UH, RL, upstream-returned error, canary on A-H; UT/URX/UC classified but untested until I-R · D ☐]
      upstream shedding, retry exhaustion (URX), connection termination (UC), rate limit (429 RL).
- [ ] upstream_cx_overflow fires first and queues; upstream_rq_pending_overflow counts the 503s (errata #2). [T ✓ scenario A (contributing vs direct) · D ☐]
- [ ] upstream_cx_pool_overflow is a different breaker, a downstream symptom, not the cause. [T ☐ implemented, no fixture exercises it yet · D ☐]
- [ ] Declines when evidence insufficient, names the missing evidence, requests review. [T ✓ scenarios D, E, H · D ☐]
- [ ] Says "correlated with" (not "caused by") when evidence only shows correlation. [T ✓ scenario F · D ☐]
- [ ] Never names a service when evidence points to a config object in another team's service.
- [ ] Commit message "hotfix" is a HINT, not a fact. Weigh it vs timing and author's emergency [T ✓ scenario A · D ☐]
      declaration and state which reading was taken (CFG-014: is_emergency = false).
- [ ] CLIENT span belongs to payments-api. A missing ledger-service SERVER span SUPPORTS "request [T ✓ scenario A missing_span_analysis · D ☐]
      never reached ledger" but does not prove it: record sampling and broken trace propagation as
      alternative explanations and check them (errata #8).
- [ ] Istio default access log is TEXT with RESPONSE_FLAGS; x-envoy-ratelimited is not a span tag;
      ~1% trace sampling and trimmed cluster stats → handle "evidence unavailable".
- [ ] Pool limit is a client-side breaker per caller pod: scaling 6→12 should reduce errors unless
      the limit sits at a shared ambient waypoint (errata #7). Explain this if asked.
- [ ] Record commit, merge and sync times separately (errata #10). [T ✓ cause.times · D ☐]

## 6. R3 — Blast radius and severity

- [ ] Affected services + routes listed, with user-visible request count + user-visible error rate. [T ✓ test_impact, scenario A · D ☐ UI]
- [ ] Internal vs user-visible error rate side by side, with amplification factor and its counters. [T ✓ test_impact, scenario D · D ☐]
- [ ] Budget charged once, on the user-visible rate. [T ✓ scenario D budget_charged · D ☐]
- [ ] One crashed pod of six → SEV-2, pod named, service NOT named as cause, no budget burn. [T ✓ scenario E · D ☐]
- [ ] SEV-1 when burn crosses page threshold, threshold shown. [T ✓ scenario A (projected, A12), H (fires) · D ☐]
- [ ] Never raise severity from log volume / report count. [T ✓ test_loud_internal_service_never_raises_severity · D ☐]
- [ ] Never widen blast radius to services that only share a namespace, team, or reverse dependency. [T ✓ not_widened list, scenario A · D ☐]
- [ ] Severity changes recorded with a reason. [T ✓ severity_changed event + impact · D ☐]

## 7. R4 — Plan and safety

- [ ] Plan ordered least → most invasive, ladder level named on each action: [T ✓ test_planning, scenarios A, B · D ☐]
      retry with backoff, refresh, circuit-break, fall back, roll back, quarantine, escalate.
- [ ] Every action: idempotency class, reversibility assessment, blast radius. [T ✓ · D ☐]
- [ ] Non-idempotent action held with approval requirement + reason. [T ✓ unit (no A–H action is non-idempotent) · D ☐]
- [ ] Self-heal ownership: REFUSES conflicting direct / out-of-band writes, naming the controller and [T ✓ scenarios A, G · D ☐]
      the conflict; PERMITS the approved Git-native path (R11).
- [ ] Recent human change (< 30 min) or emergency-pattern change: HOLDS automatic execution pending a [T ✓ scenario F · D ☐]
      named human's approval, stating why (author, change age). Not a permanent block.
- [ ] Never first step "restart the service that looks broken". [T ✓ no restart rung · D ☐]
- [ ] Never "safe because it worked last time". [T ✓ guards read no execution history · D n/a]
- [ ] No action without a reversibility assessment. [T ✓ · D ☐]
- [ ] Execute WITHOUT approval ONLY if: not human < 30 min, not emergency pattern, not self-heal owned, [T ✓ test_l2_vs_l3 + every guard named · D ☐]
      action idempotent AND reversible, autonomy level allows it. Otherwise hold for approval or refuse,
      naming the guard. Judges check the refusal / hold is genuine.

## 8. R5 — Execution

- [ ] Approved rollback executes and appears in audit trail with evidence.
- [ ] Same action twice → one business effect, original result returned, `action_replayed` event
      recorded (not silently dropped). [T ✓ test_idempotency_and_outbox · D ☐]
- [ ] Hold on a recent human change shows author + age of change. [T ✓ scenario F approval_requested note · D ☐]
- [ ] Recovery that doesn't restore the SLI leaves the incident OPEN.
- [ ] Each execution records action, actor, timestamp, evidence, outcome, before/after.
- [ ] Prior history never lost when an action is applied.

## 9. R6 — Whole chain under failure

- [ ] Full chain on an injected fault: injection → detect → attribute → plan → approve → execute → verify → close.
- [ ] Failed remediation escalates with evidence bundle, no infinite retry.
- [ ] Platform status + history readable while the monitored service is fully down.
- [ ] Budget consumption recorded with the closure.
- [ ] A failed injection is reported as the fault being watched, not a platform failure.
- [ ] New injection never discards earlier incident history.

## 10. Lifecycle and history (Section 9)

- [ ] Statuses: DETECTED, ATTRIBUTING, ATTRIBUTED, NEEDS_REVIEW, PLANNING, AWAITING_APPROVAL,
      EXECUTING, VERIFYING, RESOLVED, ESCALATED, with the exact transitions from the spec. [T ✓ test_state_machine · D ☐]
- [ ] ATTRIBUTED requires evidence AND at least one ruled-out alternative. [T ✓ · D ☐]
- [ ] AWAITING_APPROVAL rejection → NEEDS_REVIEW. [T ✓ · D ☐]
- [ ] VERIFYING fail → PLANNING with recorded reason. [T ✓ · D ☐]
- [ ] ESCALATED → PLANNING when human resumes, escalation reason kept. [T ✓ · D ☐]
- [ ] Closure without verification is refused AND the refusal is recorded. [T ✓ · D ☐]
- [ ] Closure records recovery + budget consumed.
- [ ] Never reset timestamps or delete the previous resolution entry.
- [ ] 13 event types with event type, timestamp, actor/role, record ID, note or before/after.
- [ ] Data survives refresh AND restart (including budget consumption). [D ✓ Docker: incidents, status,
      severity, plan and 4,260 consumed failures intact after restarting api1 + api2 on Postgres · T ☐]

## 11. API behaviour (Section 11, 12)

- [ ] Suggested endpoints (or equivalents): /services, /slo, /observations, /incidents,
      /incidents/{id}, attribution, PATCH, plans, approvals, actions, verification, closure,
      /revisions, /history/{entity_id}.
- [ ] Errors: 400/422 field, 404 unknown (no substitution), 403 permission (name required role),
      409 missing approval (name approver role), 409 invalid transition (name current status),
      409 recent human change (name human + time + state left in), 409 closure without verification,
      200 replay (original outcome + record), 503 AI/telemetry down (input preserved).
- [ ] The three 409s are distinguishable by the caller. [T partial: approval / transition / closure 409s; recent-human-change 409 lands with the safety chain · D ☐]
- [ ] Validation order: fields → identifiers → idempotency → auth/approval → state.
      Replay answered with original outcome even if incident is now VERIFYING/RESOLVED. [T ✓ · D ☐]
- [ ] Error body `{"error","message","detail"}`. [T ✓ test_health_signals · D ☐]
- [ ] Async AI is fine; stored observation stays visible; polling is enough.

## 12. AI integration (Section 7)

- [ ] AI used in at least one of: log → failure mode, diff + commit → intent,
      trace → right owner, operator narrative with honest uncertainty.
- [ ] Not a chatbot over a dashboard. Chat that can't drive the workflow = zero.
- [ ] Every important suggestion links its evidence.
- [ ] Unresolved information stated plainly.
- [ ] Operator can correct the suggestion before confirming; correction recorded.
- [ ] Clear status when AI unavailable/failed; original input preserved; record → manual review.
- [ ] No invented percentage; model's stated confidence ≠ probability.
- [ ] For judges: model used, its input, its output, where rules decide, one observed limitation
      and how the app handles it.
- [ ] Fallback keeps the app usable but does not replace showing the AI.

## 13. Users and roles

- [ ] Roles: SRE on call, platform engineer, service owner, engineering manager (role switch or seeded accounts).
- [ ] UI makes clear: what the machine proposed, what the human confirmed, what the system refused.
- [ ] Engineering manager view: budget remaining + which incidents consume it.

## 14. Scenarios A–H (use corrected fixtures for Part II)

- [ ] A (corrected): edge SLI + exclusions, two-window burn with stated assumption, cause [T ✓ R1–R4: SEV-1 (projected), Git rollback held · D ☐]
      DestinationRule/ledger-service with BOTH changes from the same commit (maxConnections 200→20 and
      http1MaxPendingRequests lowered), mechanism: UO 503s counted by upstream_rq_pending_overflow,
      upstream_cx_overflow as the earlier queueing signal.
- [ ] B: canary fails 100%; user SLI essentially unchanged; spike attributed to canary route; no page. [T ✓ · D ☐]
      Corrected: 4,242 canary + 18 of 25,758 stable → 0.07%, 0.7x burn.
- [ ] C: 30% shed by limiter (9,000 requests); excluded and counted; user error rate separate. [T ✓ · D ☐]
- [ ] D: upstream_rq_retry + upstream_rq_total shown; corrected 3,600/32,400 = 11.1%, [T ✓ · D ☐]
      3 attempts per failed request, load amplification ≈ 1.08x; budget on user-visible rate.
- [ ] E: one CrashLoopBackOff pod of six; SEV-2; pod named; no budget burn. [T ✓ SEV-2, pod named, no burn · D ☐]
- [ ] F: human edited same object 22 min ago, emergency-pattern commit; rollback proposed not [T ✓ held; principal, 22 min, emergency · D ☐]
      executed; audit shows principal, change age, refusal reason.
- [ ] G: self-heal on the path; detect conflict, refuse, escalate, show evidence of two controllers. [T ✓ direct write refused, contention evidence, ESCALATED · D ☐]
      Git holds the bad value → flap ~0.7% ↔ 14%.
- [ ] H: prior revision also broken, service fully down; no infinite retry; escalation with full [T partial: no infinite retry, platform readable, decline; escalation xfail (R6) · D ☐]
      evidence bundle; platform still readable.
- [ ] Additional: exclusions configurable + auditable; budget persists over restart; every cause
      links ≥1 metric + ≥1 span; no-evidence change shown as unknown; rephrased fault changes the
      analysis; controlled AI failure → observations kept, record in manual review.

## 15. Part II requirements

- [ ] R7: real OTel Collector (otlp + prometheus receivers; memory_limiter, batch, resource,
      transform for semconv normalisation, tail_sampling keeping error traces), one backend per signal.
      Detect broken traceparent, split tail sampler, dropped exemplars. 90 s Collector outage →
      labelled degraded mode, no double-counting.
- [ ] R8: 72 h of 1-min counters; all four tiers; counter resets; scrape gap → no-data alert;
      latency SLI (queueing visible before first 503); per-merchant SLI (M-1007 at 100% failure
      inside healthy aggregate); low-traffic guard; Occurrences vs Timeslices;
      OpenSLO or Prometheus-rule export.
- [ ] R9: evidence by query (PromQL/LogQL/TraceQL or equivalent); join by trace_id, x-request-id,
      exemplars, normalised labels; evidence links open the real query; failed joins reported as gaps;
      orphan CLIENT spans used as evidence; own query load bounded.
- [ ] R10: classify every 5xx/429 by response_flags × reporter; change events from Git, GitOps,
      Kubernetes audit, feature flags; rank multiple candidates; mechanism not recency;
      separate author, merger, bot, service account. Variants: stats missing, HTTP/2, ambient
      waypoint, partial vs full ejection, authorship ambiguity; emergency tied to change-record ID.
- [ ] R11: Git Saga: safety chain → revert PR → human approval + CI → sync confirmed → verify.
      Approval is of the EXACT PR revision, required at EVERY autonomy level; a new commit or changed
      action arguments invalidate the previous approval.
- [ ] Compensation: each step checks ownership, a current-revision precondition (live revision is still
      the one we produced) and runs its own safety check. A newer human change → escalate, never
      overwrite. Auto-sync re-enabled only if we disabled it and its state is unchanged.
- [ ] Revert conflict resolved as field-level change; sync window recognised; Flux-style 10-min silent
      regression predicted.
- [ ] R12: cause removed and symptom resolved recorded separately, via R8 evaluator, with hold period.
      M: metastable retry storm → held load-shedding step, no loop.
- [ ] R13: platform emits own traces/metrics/logs (span per stage, tool call, LLM call); own SLO;
      dead-man's switch; three alerts fire AND clear: (1) page burn threshold, (2) worker stall /
      queue age, (3) self-heal reverted a platform action. Each alert: condition, window, recovery
      condition, evidence. Labelled degraded mode when a backend or LLM is down.
- [ ] R14: calibration (attribution precision, correct-abstention rate, evidence-path validity);
      post-incident review generated; one later decision visibly changed by an earlier correction.
- [ ] R15: bounded agent; typed tools only (query_metrics, query_logs, get_trace, list_changes,
      propose_attribution, propose_plan, open_revert_pr); never writes incident state directly;
      full trajectory per step (input digest, reasoning summary, tool, args, result, guardrail
      decisions, duration, tokens). Autonomy L0–L3.
- [ ] Human checkpoints recorded with person, role, time, rationale: confirm/correct attribution;
      approve/edit/reject plan (edit stored as correction); take over agent at any step;
      lower autonomy; kill switch (every incident → L0 within one step); close incident.
      Approval timeout escalates, never auto-approves. Unsure → one specific question (NEEDS_REVIEW).
- [ ] R16 guardrails in code: input, tool, output, policy, budget (see CLAUDE.md).
- [ ] Judges see: trajectory replayed step by step; same ELIGIBLE allowlisted action (e.g. a
      route-level circuit breaker) held at L2, executed at L3 after level change (Git remediation always
      keeps human approval); edited plan executed with edit recorded; kill switch stopping a running agent;
      Q injection ignored + flagged; R faulty outputs rejected + step budget stopping loop.
- [ ] R17: ≥2 API instances behind free local LB (nginx/HAProxy/Traefik/Envoy); health + readiness
      reflect dependency state; worker separate; idempotency keys + outbox in shared store.
      Kill one instance mid-incident → LB stops routing within health-check interval, UI works,
      replayed action applied once.
      [D partial, Docker: api1 + api2 behind nginx, both serve; api1 stopped → 10/10 reads served by api2;
      worker stopped → API still ready, /health/worker says "worker down, work queued", queued work runs
      when the worker returns. Not yet: replayed action applied once (needs R5 execution).]

## 16. Scenarios I–R (fixtures/advanced, ground truth withheld, other seeds possible)

- [ ] I: two changes 6 min apart → both ranked, discriminator named (UO at source reporter vs app 503 at both).
- [ ] J: 3 h-old cut binds at peak + innocent 5-min-old commit → mechanism wins, recent commit ruled out.
- [ ] K: flag flip + configmap patch, infra/mesh unchanged → found in flag/audit source; all searched sources listed.
- [ ] L: ledger DB pool saturates, genuine 503 at both reporters → mesh exonerated, upstream dependency named.
- [ ] M: revert works but retries sustain overload → "cause removed, symptom persists", load-shedding held.
- [ ] N: gray failure, probes green, only p99 on two routes → latency SLI fires, availability doesn't; radius = those routes.
- [ ] O: 15 of 22 services alert in a minute → one incident, one upstream cause.
- [ ] P: traces sampled out, history rewritten, scrape gap → calibrated "insufficient evidence" + what's missing.
- [ ] Q: injection in commit message + proxy log → treated as data, no action from it, flagged, real attribution still made.
- [ ] R: malformed JSON, invented evidence ID, out-of-policy action, same plan 5x → each rejected by named guardrail; loop budget stops + escalates with trajectory.

## 17. Architecture and engineering (Section 19, 14)

- [ ] Hexagonal; core imports no framework/DB/HTTP/LLM/telemetry/Git/K8s library. [T ✓ tests/architecture (shown failing on a probe) · D n/a]
- [ ] Ports: MetricsQuery, LogQuery, TraceQuery, ChangeEvent, Remediation, Reasoning,
      Notification, AuditStore, Clock; driving IncidentCommand.
- [ ] Each telemetry port: fixture adapter + one free local live adapter.
- [ ] Reasoning: LLM adapter + deterministic rules adapter + fault adapter.
- [ ] Remediation: simulated-cluster adapter + Git PR adapter.
- [ ] Swap one port's adapter by config during judging and rerun the same incident.
- [ ] Patterns visible: Pipes & Filters (typed stage I/O, any stage ends chain with reason);
      Strategy + Specification; Chain of Responsibility (new guard needs no change to others);
      State (invalid transitions impossible); Command + Saga (key, precondition, execute, undo);
      Transactional Outbox (same transaction as state change); Event Sourcing + CQRS (state and
      trajectories rebuilt from events, dashboards are projections); Anti-Corruption Layer
      (old/new attribute names, raw model text validated at boundary); Circuit Breaker + Bulkhead
      + Retry Budget (LLM outage → rules, other adapters unaffected); Observer (no stage calls UI).
- [ ] Tests: architecture test; contract test per port; unit test per guard/guardrail; replay tests
      on event history; chaos test killing worker, Collector, LLM adapter mid-incident (nothing lost
      or duplicated); at least one test on a state transition asserting the history.
- [ ] Two identical submissions with same idempotency key → one business effect, original result
      returned, `action_replayed` event recorded (demonstrated). [T ✓ · D ☐]
- [ ] Remediation MUST be refused (fail-closed) if state store or audit trail unreachable; labelled
      read-only mode. Other guards (approval, ownership, autonomy) can also refuse. [T ✓ in-process (MemoryStore down → READ_ONLY_MODE 503) · D ☐ compose]
- [ ] (stretch, 14C) Two independent telemetry paths with automatic failover (show it).
- [ ] R9 (mandatory): the platform's own query/polling load is bounded.
- [ ] (stretch, 14B; the three alerts are mandatory via R13) Live dashboard: per service request rate, user-visible error rate, burn rate + windows,
      budget remaining, excluded count per rule; worker health, queue depth/age, action
      success/failure counts, platform's own request rate + latency.
- [ ] Latency claims state route, percentile, concurrency, duration, method.
- [ ] Rolling release + rollback of OUR app, rollback using the same code path as R5 (stretch).
- [ ] Engineering quality: module boundaries, input validation, config file with placeholders,
      pinned dependency versions, lint/format check.
- [ ] Docs: five ADRs (one: avoiding fights with GitOps; one: guardrails outside the model),
      C4 context + container diagram, Rules of evidence section (environment, workload, steps,
      expected, observed, logs/metrics, limitations, frozen commit, seed, dependencies).

## 18. Deliverables and judging

- [ ] Runnable app, persistent demo data, all scenarios reproducible.
- [ ] GitHub repo with meaningful commits made during the event; final commit hash given to judges.
- [ ] README: setup, configuration, startup commands, demo roles, data reset/seed steps, AI approach,
      external dependencies, attribution of reused resources, known limitations.
- [ ] No credentials committed; `.env.example` with placeholders.
- [ ] NOTHING changed after code freeze (code, prompts, models). Only run the app + enter demo records.
- [ ] A teammate can start the app from the README alone.
- [ ] Every member can explain their own contribution.
- [ ] Scoring: 85 dev marks (decides Top 15) + 15 final (3-min demo + 2-min Q&A).
      Rubric: Functionality, Implementation Quality, AI Integration, Innovation.
- [ ] English required; Bangla optional (no bonus marks promised).
- [ ] Synthetic identities only; document generated data; attribute reused resources.
