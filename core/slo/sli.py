"""R1: the user-visible indicator, computed from BOTH raw paths.

SLI = successful user-visible requests / total user-visible requests, measured at
the edge, after the configured exclusions. The measurement holds counts only; it
does not depend on the objective, so changing the objective recomputes budget and
burn from the SAME stored measurement (core/slo/burn.py), with no re-ingest.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from core.config import SloSpec
from core.model import MetricSeries, RequestObservation, Window
from core.slo.exclusions import RuleContext, resolve

BUCKET_S = 60


def _rate(failed: float, total: float) -> float | None:
    return failed / total if total else None


@dataclass(frozen=True)
class ExclusionResult:
    rule: str
    description: str
    removed: int
    removed_failed: int
    explanation: str
    sli_without_rule: float | None
    error_rate_without_rule: float | None


@dataclass(frozen=True)
class SliMeasurement:
    service: str
    measured_at: str
    source: str  # request_observations | metric_series
    window_start: str
    window_end: str
    window_seconds: float
    observed_total: int
    user_visible_total: int
    user_visible_failed: int
    exclusions: tuple[ExclusionResult, ...]
    canary: dict[str, Any]
    shed: dict[str, Any]
    retries: dict[str, Any]
    buckets: tuple[tuple[int, int, int], ...]  # (offset_s, user-visible total, failed)
    evidence: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def error_rate(self) -> float | None:
        return _rate(self.user_visible_failed, self.user_visible_total)

    @property
    def sli(self) -> float | None:
        e = self.error_rate
        return None if e is None else 1.0 - e

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["sli"], d["error_rate"] = self.sli, self.error_rate
        return d

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> SliMeasurement:
        fields = {k: v for k, v in d.items() if k not in ("sli", "error_rate")}
        fields["exclusions"] = tuple(ExclusionResult(**e) for e in d["exclusions"])
        fields["buckets"] = tuple(tuple(b) for b in d["buckets"])
        fields["evidence"] = tuple(d.get("evidence", ()))
        fields["notes"] = tuple(d.get("notes", ()))
        return SliMeasurement(**fields)


# ---------------------------------------------------------------- request path
def measure_from_requests(requests: Sequence[RequestObservation], spec: SloSpec, window: Window,
                          canary_routes: Sequence[Mapping[str, Any]] = ()) -> SliMeasurement:
    rules = resolve(spec.exclusions)
    ctx = RuleContext(canary_routes=tuple(canary_routes))
    rows = [r for r in requests if r.service == spec.service]
    matched = [{rule.name for rule in rules if rule.matches(r, ctx)} for r in rows]

    # user-visible outcome of a request = outcome of its LAST attempt (retries are not new requests)
    final: dict[str, tuple[int, bool]] = {}
    for r in rows:
        if r.request_id:
            prev = final.get(r.request_id)
            if prev is None or r.attempt_number > prev[0]:
                final[r.request_id] = (r.attempt_number, r.failed)
    has_ids = bool(final)

    def count(active: set[str], routes: dict[str, list[int]] | None = None) -> tuple[int, int, list[list[int]]]:
        total = failed = 0
        rescued = 0
        buckets: dict[int, list[int]] = {}
        for r, hit in zip(rows, matched, strict=True):
            off = int((r.timestamp - window.start).total_seconds()) // BUCKET_S * BUCKET_S
            if hit & active:
                if "retry_of_failed" in hit & active and not has_ids and not r.failed:
                    rescued += 1  # a successful retry: its request did not fail for the user
                    buckets.setdefault(off, [0, 0])[1] -= 1
                    if routes is not None:
                        routes.setdefault(r.route, [0, 0])[1] -= 1
                continue
            is_failed = final[r.request_id][1] if (has_ids and r.request_id and "retry_of_failed" in active) \
                else r.failed
            total += 1
            failed += is_failed
            b = buckets.setdefault(off, [0, 0])
            b[0] += 1
            b[1] += int(is_failed)
            if routes is not None:
                rc = routes.setdefault(r.route, [0, 0])
                rc[0] += 1
                rc[1] += int(is_failed)
        failed = max(0, failed - rescued)
        return total, failed, [[o, t, max(0, f)] for o, (t, f) in sorted(buckets.items())]

    all_names = {rule.name for rule in rules}
    route_counts: dict[str, list[int]] = {}
    total, failed, buckets = count(all_names, route_counts)
    by_route = {rt: {"requests": t, "failed": max(0, f), "error_rate": _rate(max(0, f), t)}
                for rt, (t, f) in sorted(route_counts.items())}
    results = []
    for rule in rules:
        first = [r for r, hit in zip(rows, matched, strict=True)
                 if rule.name in hit and not (hit - {rule.name}) & _earlier(rules, rule.name)]
        t_wo, f_wo, _ = count(all_names - {rule.name})
        results.append(ExclusionResult(
            rule=rule.name, description=rule.description, removed=len(first),
            removed_failed=sum(r.failed for r in first), explanation=rule.explain(len(first), ctx),
            sli_without_rule=None if not t_wo else 1 - f_wo / t_wo, error_rate_without_rule=_rate(f_wo, t_wo)))

    canary = [r for r in rows if r.is_canary]
    shed = [r for r, hit in zip(rows, matched, strict=True) if "mesh_rate_limited" in hit]
    # attempt-level view (internal): every attempt that is not canary or shed traffic
    attempts = [r for r, hit in zip(rows, matched, strict=True) if not hit - {"retry_of_failed"}]
    attempts_failed = sum(r.failed for r in attempts)
    first_attempts = sum(1 for r in attempts if r.attempt_number == 1)
    retry_rows = [r for r in attempts if r.attempt_number > 1]
    failed_requests = sum(1 for r in attempts if r.attempt_number == 1 and r.failed)
    retries = {
        "source": "request_observations",
        "total_attempts": len(attempts),
        "retry_attempts": len(retry_rows),
        "failed_attempts": attempts_failed,
        "failed_attempt_rate": _rate(attempts_failed, len(attempts)),
        "attempts_per_failed_request": (failed_requests + len(retry_rows)) / failed_requests
        if failed_requests and retry_rows else None,
        "load_amplification": len(attempts) / first_attempts if first_attempts else None,
    }
    return SliMeasurement(
        service=spec.service, measured_at=spec.measured_at, source="request_observations",
        window_start=window.start.isoformat(), window_end=window.end.isoformat(), window_seconds=window.seconds,
        observed_total=len(rows), user_visible_total=total, user_visible_failed=failed, exclusions=tuple(results),
        canary={"requests": len(canary), "failed": sum(r.failed for r in canary),
                "error_rate": _rate(sum(r.failed for r in canary), len(canary)),
                "source": [f"{c.get('rollout')}" for c in canary_routes if c.get("active", True)]},
        shed={"requests": len(shed), "rate": _rate(len(shed), len(rows))},
        retries=retries, buckets=tuple(tuple(b) for b in buckets), extra={"by_route": by_route},
        notes=(() if has_ids else ("request rows carry no request_id: each retry row (attempt_number > 1) is "
                                   "treated as a retry of an earlier failed attempt (assumption A7)",)))


def _earlier(rules, name: str) -> set[str]:
    names = [r.name for r in rules]
    return set(names[: names.index(name)])


# ---------------------------------------------------------------- metric path
def _pick(series: Sequence[MetricSeries], name: str, **labels: str) -> list[MetricSeries]:
    """Series of `name` matching `labels`, at the most aggregated level present (fewest
    label keys), so partitioned series are summed and aggregates are not double-counted."""
    found = [s for s in series if s.name == name and all(s.labels.get(k) == v for k, v in labels.items())]
    if not found:
        return []
    least = min(len(s.labels) for s in found)
    return [s for s in found if len(s.labels) == least]


def _sum(ss: Sequence[MetricSeries]) -> float:
    return float(sum(s.value for s in ss))


def measure_from_metrics(series: Sequence[MetricSeries], spec: SloSpec, window: Window) -> SliMeasurement:
    rules = resolve(spec.exclusions)
    edge = {"service": spec.service, "reporter": spec.measured_at}
    tot, err = _pick(series, "http_requests_total", **edge), _pick(series, "http_requests_errors_total", **edge)
    evidence: list[str] = [s.id for s in tot + err]
    notes: list[str] = []
    total, failed = _sum(tot), _sum(err)
    removed: dict[str, tuple[float, float, str]] = {}
    canary: dict[str, Any] = {"requests": 0, "failed": 0, "error_rate": None, "source": []}
    shed: dict[str, Any] = {"requests": 0, "rate": None}
    for rule in rules:
        if rule.name == "canary_route":
            ct = _pick(series, "http_requests_total", **edge, rollout="canary")
            ce = _pick(series, "http_requests_errors_total", **edge, rollout="canary")
            evidence += [s.id for s in ct + ce]
            n, f = _sum(ct), _sum(ce)
            canary = {"requests": int(n), "failed": int(f), "error_rate": _rate(f, n), "source": ["rollout=canary"]}
            removed[rule.name] = (n, f, f"removed {int(n):,} requests: rollout = canary (series label)")
        elif rule.name == "mesh_rate_limited":
            rl = [s for s in series if s.name == "envoy_http_local_rate_limited"
                  and spec.measured_at in (s.labels.get("workload"), s.labels.get("source_workload"))]
            evidence += [s.id for s in rl]
            n = _sum(rl)
            shed = {"requests": int(n), "rate": _rate(n, total)}
            removed[rule.name] = (n, min(n, failed),
                                  f"removed {int(n):,} requests: envoy_http_local_rate_limited at {spec.measured_at}")
        elif rule.name == "retry_of_failed":
            removed[rule.name] = (0, 0, "removed 0 requests: the edge counter counts each user request once; "
                                        "retries happen behind the edge (see upstream_rq_retry)")
    rem_t = sum(v[0] for v in removed.values())
    rem_f = sum(v[1] for v in removed.values())
    ut, uf = total - rem_t, failed - rem_f
    results = []
    for rule in rules:
        n, f, why = removed[rule.name]
        t_wo, f_wo = ut + n, uf + f
        results.append(ExclusionResult(rule.name, rule.description, int(n), int(f), why,
                                       None if not t_wo else 1 - f_wo / t_wo, _rate(f_wo, t_wo)))
    internal = {"source_workload": spec.service}
    rq_tot = _pick(series, "upstream_rq_total", **internal)
    rq_retry = _pick(series, "upstream_rq_retry", **internal)
    rq_5xx = _pick(series, "upstream_rq_5xx", **internal)
    evidence += [s.id for s in rq_tot + rq_retry + rq_5xx]
    a, r, f5 = _sum(rq_tot), _sum(rq_retry), _sum(rq_5xx)
    retries = {"source": "metric_series", "total_attempts": int(a) if rq_tot else None,
               "retry_attempts": int(r) if rq_retry else None, "failed_attempts": int(f5) if rq_5xx else None,
               "failed_attempt_rate": _rate(f5, a) if rq_5xx and a else None,
               "load_amplification": a / (a - r) if rq_retry and a > r else None,
               "attempts_per_failed_request": (f5 / (f5 - r)) if rq_retry and rq_5xx and f5 > r else None}
    if not tot:
        notes.append(f"no http_requests_total series for service={spec.service} reporter={spec.measured_at}")
    return SliMeasurement(
        service=spec.service, measured_at=spec.measured_at, source="metric_series",
        window_start=window.start.isoformat(), window_end=window.end.isoformat(), window_seconds=window.seconds,
        observed_total=int(total), user_visible_total=int(max(ut, 0)), user_visible_failed=int(max(uf, 0)),
        exclusions=tuple(results), canary=canary, shed=shed, retries=retries,
        buckets=((0, int(max(ut, 0)), int(max(uf, 0))),) if tot else (),
        evidence=tuple(dict.fromkeys(evidence)), notes=tuple(notes))
