# Fixtures inventory

Status: **simulated**. The organizer fixtures pack (Appendix A) was not available to the
team, so `fixtures/make_fixtures.py` builds a stand-in from what the problem statement
publishes: the compact format (A.1–A.2), the record counts (A.3), the worked numbers
(A.4, A.5, Appendix C), the record fields (Section 10), the scenarios (Sections 13 and 21)
and the errata (Section 17). If the organizer pack arrives, drop it into `fixtures/`;
every adapter reads columns and fields by name, so it should load unchanged. Check it
against this document first.

## How to get the files

The generated JSON is about 89 MB, so it is **not committed** (`.gitignore`). It is
deterministic for a given seed:

```
uv run --python 3.12 --no-project python fixtures/make_fixtures.py            # canonical seed 20261203
uv run --python 3.12 --no-project python fixtures/make_fixtures.py --seed 7   # regenerate
uv run --python 3.12 --no-project python fixtures/make_fixtures.py --verbose   # + named-field copies
```

- **Canonical seed** reproduces the IDs printed in the statement (`CFG-014`, commit `a41f9c2`).
- **Any other seed** changes every record ID, commit SHA, pod name and row position, but keeps
  the same underlying conditions. **Seed regeneration works** (checked: seed 7 →
  `CFG-497` / `abafc48`, still 4,260 / 30,000 failures in A).
- `index.json` lists every file with its record counts and SHA-256.

## What exists

| Item the spec names | Present | Notes |
|---|---|---|
| `fixtures/index.json` | yes | scenarios, reading, requirements, counts, sha256 |
| `scenario-A..H.compact.json` | yes | Part I reading |
| `make_fixtures.py` | yes | team-built; stdlib only; `--seed`, `--verbose` |
| `fixtures/corrected/` | yes | A–H with the Section 17 errata applied |
| `fixtures/advanced/` | yes | I–R, plus `slo-72h.compact.json` (R8) |
| `fixtures/advanced/variants/` | yes | 6 R10 variants |
| `fixtures/agentic/llm-faults.json` | yes | 8 fault outputs for scenario R |

## Schema (every scenario file)

| Key | Shape |
|---|---|
| `schema_version`, `generator` | seed, reading (`part1` / `corrected`), origin, label `simulated` |
| `scenario` | id, title, requirements, decisions |
| `window` | start/end (ISO 8601, +06:00), `rate_rps` 100, `duration_s` 300 |
| `notes` | the two compact-format conventions (derived `id`, `timestamp` as offset) |
| `topology` | `services` (id, owner, on_edge_path), `routes` (route config), `dependencies`, `canary_routes`, `control_plane` (live object fields, plus `host` / `workload` / `workload_selector` targets, see assumptions A10), `mesh_mode`, `controllers` (GitOps apps, self_heal, sync interval) |
| `request_observations` | `columns` once + `rows` as arrays. Baseline columns: `timestamp, route, service, outcome, attempt_number, is_canary, mesh_rejected, latency_ms`. Advanced files add `status_code, response_flags, merchant_id, request_id, trace_id` |
| `metric_series` | `{id, name, labels, window_start, window_end, value}` |
| `log_lines` | `{id, timestamp, service, level, message, trace_id}` |
| `trace_spans` | `{id, trace_id, span_id, parent_span_id, service, span_kind, status_code, attributes, start_time, duration_ms}` |
| `config_revisions` | Section 10 fields. Corrected/advanced add `merged_at, merged_by, synced_at, synced_by, change_record_id` (errata #10); advanced add `committer, co_authors, author_kind` |
| `change_events` (advanced) | `gitops`, `k8s_audit`, `feature_flags` (R10's other three sources) |
| `simulation` | physics of the simulated cluster: which live field values give which edge error rate. Read only by the simulated-cluster adapter |
| optional | `alerts` (O), `scrape_gaps`, `sampling` (P), `stats_inclusion`, `protocol`, `waypoint`, `change_records` (variants), `reasoning_faults` (R) |

`slo-72h.compact.json`: 72 h of 1-minute cumulative counters. It has `aggregate` (requests, errors, latency buckets), `per_merchant` (12 merchants) and `low_traffic_route`, with counter resets at minutes 1200 and 2700 and a 25-minute scrape gap at minutes 3000–3024.

## Record counts (canonical seed)

| File | Requests | Metrics | Logs | Spans | Revisions | Matches A.3 |
|---|---:|---:|---:|---:|---:|---|
| scenario-A | 30,000 | 8 | 3 | 5 | 2 | yes |
| scenario-B | 30,000 | 8 | 1 | 2 | 1 | yes |
| scenario-C | 30,000 | 5 | 1 | 1 | 1 | yes |
| scenario-D | 32,400 | 5 | 1 | 2 | 1 | yes |
| scenario-E | 30,000 | 6 | 1 | 1 | 0 | yes |
| scenario-F | 30,000 | 3 | 1 | 2 | 2 | yes |
| scenario-G | 30,000 | 4 | 2 | 2 | 1 | yes |
| scenario-H | 30,000 | 5 | 2 | 2 | 1 | yes |
| corrected/A | 30,000 | 8 | 3 | 5 | **3** | errata #3: the second field from the same commit is its own record |
| corrected/B–H | same as Part I | | | | | |
| advanced/I | 30,000 | 6 | 2 | 1 | 2 | n/a |
| advanced/J | 38,850 | 10 | 1 | 1 | 2 | ramp 100 → 160 rps |
| advanced/K | 30,000 | 4 | 1 | 1 | 1 | + 1 audit, 1 flag event |
| advanced/L | 30,000 | 7 | 1 | 3 | 1 | |
| advanced/M | 38,520 | 4 | 1 | 2 | 1 | includes retry attempts |
| advanced/N | 30,000 | 8 | 1 | 1 | 0 | |
| advanced/O | 30,000 | 3 | 1 | 2 | 1 | + 15 alerts, 22 services |
| advanced/P | 30,000 | 2 | 1 | **0** | 1 | traces sampled out, rewritten history, scrape gap |
| advanced/Q | 30,000 | 4 | 3 | 5 | 1 | injection in commit + log |
| advanced/R | 30,000 | 4 | 2 | 5 | 1 | + `agentic/llm-faults.json` |
| variants (6) | 30,000 each | 2–5 | 1 | 2 | 1 | |
| slo-72h | 4,295 minutes (4,320 − 25 gap) | | | | | 51,540 merchant rows |

## Numbers verified from the data (not from the generator's constants)

| Check | Part I | Corrected |
|---|---|---|
| A: failures / total (A.4 snippet) | 4,260 / 30,000 = 14.2%, 142× | same |
| A: cause revisions | maxConnections 200→20, `a41f9c2` | + http1MaxPendingRequests 1024→16, same commit |
| B: canary / stable | 4,080 all failed; 181 / 25,920 = 0.70% (7×); raw 4,261 | 4,242; 18 / 25,758 = 0.07% (0.7×); raw 4,260 |
| C: shed | 9,000 (30%); app 15 / 21,000 | same |
| D: attempts | 3,600 / 32,400 = 11.1%; user 1,200 / 30,000 = 4%; 32,400 / 30,000 = 1.08× | same data; Part I reads 12% ÷ 4% = 3 |
| E: errors | 0 | 0 |
| F: human change | EMERGENCY- commit at 01:43 (22 min before 02:05) | + change record `CHG-2291` |
| G: 30 s segments | 14.2% ↔ 100% | 14.2% ↔ 0.7% (errata #9) |
| H: errors | 24,852 / 30,000; fully down from 02:01 | same |

## Differences between the Part I and corrected readings

- A: corrected logs are Istio **TEXT** access logs with RESPONSE_FLAGS; Part I logs are
  proxy-library JSON. Corrected spans use `http.response.status_code` and carry
  `response_flags`; Part I spans use the old `http.status_code` (tests the ACL).
- A: `upstream_rq_pending_overflow` = 4,260 (it counts the 503s); `upstream_cx_overflow`
  is larger (it fires first and only queues). Ledger-route successes are slower (queueing).
- A/F/G/H: commit, merge and sync times recorded separately; the corrected commit lands
  before the window (sync 01:59:58), which removes the 02:01-vs-window contradiction (errata #10).
- C: Part I puts `x-envoy-ratelimited` on the span; corrected uses response flag `RL` (errata #8).

## Gaps and their impact

| Gap | Impact | Workaround |
|---|---|---|
| Not the organizer pack | Their files may differ in key names or extra fields | Adapters read by name via an anti-corruption layer; swap in the real pack and rerun the scenario tests |
| Top-level key names (`metric_series`, `log_lines`, `trace_spans`, `config_revisions`) are our choice | The spec only shows `request_observations` | The fixture adapter (Task 2, proposed) will accept aliases (`logs`, `spans`, `revisions`) |
| `topology` and `simulation` blocks are our design | The spec says fixtures "name" services, edge path, canaries, controllers, but gives no shape | Documented here and in `docs/assumptions.md` |
| Ground truth for I–R is withheld by the spec | We cannot check against the judges' answers | Expected outcomes live only in `tests/scenarios/`, written from Section 21's behaviour descriptions |
| Generated JSON not in git | A fresh clone has no fixtures | README step + tests generate them on demand |
