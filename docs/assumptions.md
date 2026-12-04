# Assumptions

Every place where the problem statement is ambiguous, and the reading we took.
Each one is also shown in the UI where it affects a number.

## A1. Fixtures are team-generated (simulated)
The organizer pack was not available. `fixtures/make_fixtures.py` rebuilds it from the
statement. See `docs/fixtures-inventory.md`. Replace with the organizer pack when it arrives.

## A2. Errata reading
Part II checks use `fixtures/corrected/` and the Section 17 readings: 0.07% / 0.7× for B;
`upstream_rq_pending_overflow` counts the UO 503s and `upstream_cx_overflow` only queues;
the same commit lowered `http1MaxPendingRequests`; D = 3,600 / 32,400 = 11.1% with load
amplification ≈ 1.08×; G flaps ≈ 0.7% ↔ 14%. Part I files stay available, and the UI states
which reading a run used.

## A3. Long-window assumption for the 5-minute fixtures
A 5-minute fixture has no 1 h / 6 h / 1 d / 3 d data. We assume the prior part of each long
window was clean, at the 0% error rate. Scenario A: 1 h burn = 14.2% × 5/60 ÷ 0.1% ≈ 11.8×,
which is < 14.4×, so tier 1 does not page on this data alone. Implemented: it is
`long_window_prior` in `config/slo.yaml`, written into every tier decision's `long_basis` and
into the evaluation's `assumption` text. We also report how long the observed rate must last
before tier 1 pages (A: ≈ 1.1 min after the window). Setting `assumption: sustained,
error_rate: 0.142` makes tier 1 fire on the same stored data. The 72 h file (R8) needs no
assumption.

## A4. Emergency pattern
Declared in config as commit messages matching `^EMERGENCY-` or a change-record ID whose
record type is `emergency`. "hotfix" is a hint, not a match (CFG-014 `is_emergency: false`).

## A5. "Now" during replay
A replayed fixture's clock is the window end (02:05:00+06:00). Human-recency ages are measured
from that clock, so F's change at 01:43 is 22 minutes old.

## A6. Fixture key names and extra blocks
The spec shows only `request_observations`. We named the other lists `metric_series`,
`log_lines`, `trace_spans` and `config_revisions` (Section 10 / A.3 names). `topology`,
`change_events` and `simulation` are our design. The fixture adapter (implemented) also
accepts common aliases.

## A7. Retries without a request ID
The baseline compact rows have no `request_id`. A row with `attempt_number > 1` exists only
because an earlier attempt failed, so the `retry_of_failed` rule removes every such row. The
first attempt carries the user-visible outcome. If a retry row SUCCEEDED, that request did not
fail for the user, so one failure is subtracted. When rows carry `request_id` (advanced files),
attempts are grouped and the LAST attempt's outcome is the user-visible one. On the metric
path, the edge counter already counts each user request once. The retry rule removes 0 there
and says so. Amplification comes from `upstream_rq_total / (total − upstream_rq_retry)`.

## A8. Detection (when an incident is opened)
Loading data is not detecting an incident. Observe opens one when any of these hold. All
thresholds are in `config/slo.yaml` under `detection`:
- the user-visible burn over the observed window exceeds 1×;
- canary traffic fails above 5%;
- the limiter sheds more than 5% of edge traffic;
- a pod is in CrashLoopBackOff.

Otherwise the pipeline ends at Observe and returns the reason. Excluded traffic is real user
pain, so B, C and E open incidents even though their user SLI is healthy.

## A9. Budget traffic
The 30-day budget assumes traffic at the observed user-visible rate:
- A: 100 req/s × 30 d = 259,200,000 requests, so the budget is 259,200 failures;
- A's 4,260 failures use 1.64% of it.

The prior part of the budget window uses the A3 prior. The text is shown as `traffic_basis`.

## A10. Object targets in our fixtures
Real Istio and Kubernetes objects say what they apply to: VirtualService hosts, an EnvoyFilter's
workloadSelector, the workload of a Rollout or Deployment. The generator writes these as `host` and
`workload` / `workload_selector`. Attribution ties a change to the failing path only through
these exact, normalised identifiers. It never compares names for similarity. A revision on an
object missing from the directory is reported as unknown and left for manual review.

## A11. Attribution wording and evidence
- **Ranking by mechanism.** Candidates are ranked by mechanism. A field marked "direct"
  produces the observed flag itself, e.g. `http1MaxPendingRequests` → 503 UO. One marked
  "contributing" only shapes it, e.g. `maxConnections` → queueing.
- **Wording.** If only contributing fields explain the failure (F, G), the cause is worded
  "correlated with", not "caused by" (errata #3).
- **Metric evidence.** It includes the user-facing error series and any series labelled with
  the candidate object, as well as the flag's counter. G's fixture has no pool counters
  ("stats trimmed"), so its metric evidence is the error series plus the self-heal revert
  counter on the object.
- **Missing upstream span.** A missing upstream SERVER span is recorded as supporting "never
  reached". Its competing explanations (sampling, broken propagation) and the checks made are
  recorded with it. It is never treated as proof.

## A12. Severity rules (R3)
The spec gives the table but "no numerical severity formula". Ours (implemented,
`core/impact`, tunables in `config/slo.yaml` `severity`), checked in this order:
1. **SEV-1** when a paging tier fires. Tiers 1–2 page and tiers 3–4 ticket (errata #11).
2. **SEV-1 (projected)** when a paging tier's short window is already over its factor and the
   long window will cross it within one more short window at the observed rate. This is needed
   because, under the A3 clean prior, A's tier 1 does not fire yet (11.8× < 14.4×), but it will
   in about 1.1 min, inside its own 5-minute short window. The reason says "projected" and gives
   the minutes. Set `sev1_on_projected_page: false` to drop this rule.
3. **SEV-2** when the failure is confined: a canary, a pod, or a failing internal dependency or
   subset of routes, with the page threshold not crossed. D (4% user-visible, ledger routes only)
   lands here.
4. **SEV-3** when there is no measured user-visible impact (burn ≤ `detection.min_user_burn`). C's
   30% shed stays SEV-3 because the primary SLI is healthy, but the shed rate is written into the
   severity reason. Shed requests are real user pain.
5. **UNATTRIBUTED** when user-visible impact is measured but no mechanism locates it.

Severity is never computed from report counts or log volume.

## A13. Blast radius
Affected services are the forward dependency path from the edge (`gateway-edge`) to the failing
upstream. Affected routes are the routes through that upstream whose error rate exceeds the
allowed rate. Services that only call the failing service from elsewhere (e.g.
`settlement-service` → ledger) or only share its team are listed as "not widened", with the
reason. Counts are requests, not people: the data has no end-user identity.

## A14. Safety chain readings (R4)
- **Clock.** "Now" is the end of the observed window (A5). Recency is strict: < 30 min.
- **Human acts.** The human acts that count are commits and merges by a human, plus human
  Kubernetes-audit changes on the object. Bots and service accounts never count. The hold names
  the most recent human edit and its age, and lists the other acts (A: farhana 12 min, merged by
  rakib 8 min).
- **Blast-radius guard.** It holds an action whose target also serves services outside the
  incident's affected set. Reverting the ledger DestinationRule also changes settlement-service's
  traffic.
- **Autonomy.** The default level comes from `config/policy.yaml` (L1). The L3 allowlist holds
  only `circuit_break`, which is a route-level runtime override, not a GitOps-managed object.
  Git remediation (R11) is held at every level.
- **Direct path.** For a GitOps-owned object the plan lists the direct (out-of-band) rollback as
  well as the Git revert. The ownership guard refuses the direct one and records it as
  `action_refused`, so the refusal is visible.

## A15. Scenario G: contention means escalate
`config/policy.yaml` `safety.contention_signals` names the counters that show a self-healing
controller reverting writes on an object (`argocd_app_selfheal_reverts_total{resource=...}`).
If such a counter is above 0 for the target, another writer is already fighting the controller.
In G, the controller log says our own earlier direct fix was reverted. The platform then:
- refuses to add another out-of-band writer;
- moves PLANNING → ESCALATED with the counter as evidence;
- records the Git revert as the recommended path for the human who resumes ownership. No
  approval is requested while the incident is escalated.

Without contention (A), the Git revert is simply held for approval.

## A16. Overview: which incident, which stage
The overview shows one incident at a time: the one picked in its selector, otherwise the newest
incident that is not RESOLVED. The Sardar tracker maps the lifecycle status to the 8 pipeline
stages: DETECTED → Observe, ATTRIBUTING → Correlate, NEEDS_REVIEW → Attribute (stopped),
ATTRIBUTED / PLANNING / AWAITING_APPROVAL → Decide, EXECUTING → Remediate, VERIFYING → Verify,
RESOLVED → all done. ESCALATED shows the last stage the incident reached. The dependency map is the
analysed source's topology (`GET /incidents/{id}/topology`) marked with the stored impact
assessment; the UI infers nothing. Burn bars use a linear scale from 0 to a rounded maximum that
covers both the value and the threshold; each bar prints its own scale ends.