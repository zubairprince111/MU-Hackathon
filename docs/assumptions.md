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
which is < 14.4×, so tier 1 does not page on this data alone. It will be a config value
in `config/slo.yaml` (proposed, Task 4) and stated on screen. The 72 h file (R8) needs no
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
`change_events` and `simulation` are our design. The fixture adapter (proposed) will
also accept common aliases.
