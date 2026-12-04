"""R3: blast radius, internal amplification vs user-visible impact, and severity.

- Blast radius follows the dependency graph FORWARD from the edge to the failing
  upstream only. Services that merely share a team or call the failing service from
  the other direction are listed as "not widened", with the reason, never counted.
- Internal vs user-visible: the internal failed-attempt rate and the user-visible
  rate are shown side by side with the counters they come from. The budget is
  charged once, on the user-visible rate.
- Severity follows the Section 3 table with an explainable rule (no formula from
  report counts or log volume): SEV-1 from the burn ladder, SEV-2 from a confined
  blast radius, SEV-3 for no measured user-visible impact, UNATTRIBUTED when user
  impact is measured but no mechanism locates it.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from core.config import DetectionConfig, SeverityConfig, SloSpec
from core.model import MetricSeries, Topology
from core.slo.burn import BurnReport
from core.slo.sli import SliMeasurement
from core.slo.windows import parse_duration

UNLOCATED_MODES = ("UNKNOWN", "AMBIGUOUS")


@dataclass(frozen=True)
class ImpactInput:
    spec: SloSpec
    measurement: SliMeasurement  # request path (per-route counts live in extra["by_route"])
    evaluation: BurnReport
    attribution: Mapping[str, Any]  # Attribution.to_dict()
    topology: Topology
    metrics: Sequence[MetricSeries]
    severity: SeverityConfig
    detection: DetectionConfig


@dataclass
class Impact:
    affected: dict[str, Any]
    scope: dict[str, Any]
    internal_vs_user: dict[str, Any]
    severity: dict[str, Any]
    not_widened: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ------------------------------------------------------------------ blast radius
def _path(topo: Topology, start: str, goal: str) -> list[str]:
    """Shortest forward path start -> goal over the dependency graph (caller -> callee)."""
    prev: dict[str, str | None] = {start: None}
    q = deque([start])
    while q:
        cur = q.popleft()
        if cur == goal:
            out = []
            node: str | None = cur
            while node is not None:
                out.append(node)
                node = prev[node]
            return out[::-1]
        for d in topo.dependencies:
            if d.get("from") == cur and d.get("to") not in prev:
                prev[d["to"]] = cur
                q.append(d["to"])
    return []


def _failing_services(inp: ImpactInput) -> list[str]:
    hosts = (inp.attribution.get("failure_mode") or {}).get("failing_hosts") or []
    return sorted({inp.topology.service_for_host(h) for h in hosts} - {""})


def _routes(inp: ImpactInput, through: set[str] | None) -> list[dict[str, Any]]:
    allowed = inp.evaluation.allowed_error_rate
    by_route = inp.measurement.extra.get("by_route", {})
    cfg = {r.route: r for r in inp.topology.routes}
    out = []
    for route, c in by_route.items():
        rc = cfg.get(route)
        via = sorted(set(rc.upstreams) & through) if (rc and through is not None) else []
        if through is not None and not via:
            continue
        if (c.get("error_rate") or 0) > allowed:
            out.append({"route": route, "requests": c["requests"], "failed": c["failed"],
                        "error_rate": c["error_rate"], "via": via})
    return out


def _not_widened(topo: Topology, affected: list[str], failing: list[str]) -> list[dict[str, Any]]:
    out: dict[str, str] = {}
    owners = {s.id: s.owner for s in topo.services}
    for f in failing:
        for d in topo.dependencies:
            caller = d.get("from")
            if d.get("to") == f and caller not in affected and caller not in out:
                out[caller] = (f"calls {f} ({d.get('path', 'internal')} path), but it is not on the path from "
                               f"the edge to the failure; its own traffic is not user-visible here")
        for s in topo.services:
            if s.id not in affected and s.id not in out and s.id not in failing and owners.get(f) == s.owner:
                out[s.id] = f"shares owner {s.owner} with {f}; a shared team is not a dependency"
    return [{"service": k, "why": v} for k, v in out.items()]


def _scope(inp: ImpactInput, mode: str, failing: list[str]) -> tuple[dict[str, Any], dict[str, Any], list]:
    m, topo, spec = inp.measurement, inp.topology, inp.spec
    uv = {"requests": m.user_visible_total, "failed": m.user_visible_failed, "error_rate": m.error_rate}
    affected: dict[str, Any] = {"services": [], "routes": [], "user_visible": uv,
                                "canary": dict(m.canary), "shed": dict(m.shed)}
    if mode == "CANARY":
        affected["services"] = [spec.measured_at, spec.service]  # canary traffic enters at the edge
        return {"kind": "canary", "rollouts": list(m.canary.get("source", [])), **m.canary,
                "note": f"only the canary subset of {spec.service} fails; stable traffic is unaffected"}, affected, []
    if mode == "POD":
        return {"kind": "pod", **dict(inp.attribution.get("scope") or {})}, affected, []
    if mode == "RL":
        affected["services"] = [spec.measured_at]
        return {"kind": "edge_limiter", "workload": spec.measured_at, **m.shed}, affected, []
    if failing:
        services: list[str] = []
        for f in failing:
            for s in _path(topo, spec.measured_at, f) or [spec.measured_at, spec.service, f]:
                if s not in services:
                    services.append(s)
        routes = _routes(inp, set(failing))
        affected["services"], affected["routes"] = services, routes
        with_traffic = [r for r, c in m.extra.get("by_route", {}).items() if c["requests"]]
        if set(failing) - {spec.service}:
            kind = "dependency"
        elif len(routes) < len(with_traffic):
            kind = "routes"
        else:
            kind = "service"
        return ({"kind": kind, "failing_services": failing, "routes": [r["route"] for r in routes]},
                affected, _not_widened(topo, services, failing))
    affected["routes"] = _routes(inp, None)
    return {"kind": "unlocated", "reason": f"failure mode {mode}: no mechanism locates the failure"}, affected, []


# ------------------------------------------------------------------ internal vs user
def _least_labelled(series: Sequence[MetricSeries], name: str, workload: str) -> list[MetricSeries]:
    found = [s for s in series if s.name == name and s.labels.get("source_workload") == workload]
    if not found:
        return []
    least = min(len(s.labels) for s in found)
    return [s for s in found if len(s.labels) == least]


def _internal_vs_user(inp: ImpactInput) -> dict[str, Any]:
    m = inp.measurement
    picked = {n: _least_labelled(inp.metrics, n, inp.spec.service)
              for n in ("upstream_rq_total", "upstream_rq_retry", "upstream_rq_5xx")}
    counters = [{"name": s.name, "id": s.id, "value": s.value, "labels": dict(s.labels)}
                for ss in picked.values() for s in ss]
    a, r, f5 = (sum(s.value for s in picked[n]) for n in ("upstream_rq_total", "upstream_rq_retry", "upstream_rq_5xx"))
    if picked["upstream_rq_total"] and picked["upstream_rq_5xx"]:
        source = "metric_series (upstream_rq_* at the caller's sidecar)"
        internal = f5 / a if a else None
        load = a / (a - r) if picked["upstream_rq_retry"] and a > r else None
        per_failed = f5 / (f5 - r) if picked["upstream_rq_retry"] and f5 > r else None
    else:
        rt = m.retries or {}
        source = "request_observations (attempt rows; no upstream_rq_* counters in the data)"
        internal, load, per_failed = (rt.get("failed_attempt_rate"), rt.get("load_amplification"),
                                      rt.get("attempts_per_failed_request"))
    user = m.error_rate
    return {
        "internal_error_rate": internal, "user_visible_error_rate": user,
        "error_rate_ratio": internal / user if internal is not None and user else None,
        "load_amplification": load, "attempts_per_failed_request": per_failed,
        "counters": counters, "source": source,
        "budget_charged": {"failures": m.user_visible_failed, "rate": user,
                           "basis": f"each user request once, at {inp.spec.measured_at}; retried attempts are not "
                                    "charged again"},
        "readings": "error_rate_ratio is Part I's 'ratio of the two rates'; errata #4 reads attempts per failed "
                    "request and load amplification total / (total - retry). All three are shown.",
    }


# ------------------------------------------------------------------ severity
def _leg_minutes(err: float, prior: float, allowed: float, factor: float, window_s: int, observed_s: float,
                 measured_burn: float | None) -> float | None:
    """Minutes until this window's burn exceeds `factor` if the observed rate persists."""
    if window_s <= observed_s:
        return 0.0 if (measured_burn or 0) > factor else None
    if err <= prior:
        return None
    need = (factor * allowed - prior) * window_s / (err - prior)
    return None if need > window_s else max(need - observed_s, 0) / 60


def _severity(inp: ImpactInput, scope: dict[str, Any], prior: float) -> dict[str, Any]:
    ev, cfg, m = inp.evaluation, inp.severity, inp.measurement
    paging = [t for t in ev.tiers if t.tier in cfg.page_tiers]

    def threshold(t, **extra):
        return {"tier": t.tier, "factor": t.factor, "long_window": t.long_window, "short_window": t.short_window,
                "long_burn": t.long_burn, "short_burn": t.short_burn, **extra}
    fired = next((t for t in paging if t.fires), None)
    if fired:
        return {"level": "SEV-1", "rule": "page_tier_fires", "threshold": threshold(fired),
                "reason": f"user-visible failures burn the budget above the page threshold: {fired.reason}"}
    err = m.error_rate or 0.0
    if cfg.sev1_on_projected_page and err:
        for t in paging:
            legs = [_leg_minutes(err, prior, ev.allowed_error_rate, t.factor, parse_duration(w), m.window_seconds, b)
                    for w, b in ((t.long_window, t.long_burn), (t.short_window, t.short_burn))]
            if None in legs:
                continue
            mins = max(legs)
            if mins * 60 <= parse_duration(t.short_window):
                return {"level": "SEV-1", "rule": "projected_page",
                        "threshold": threshold(t, minutes_to_page=mins),
                        "reason": (f"projected page: tier {t.tier} threshold {t.factor}x ({t.long_window}/"
                                   f"{t.short_window}); short window already {t.short_burn:.1f}x, long window "
                                   f"{t.long_burn:.1f}x under the stated prior crosses {t.factor}x in {mins:.1f} min "
                                   f"at the observed {err:.2%} (within one {t.short_window} short window)")}
    user_burn = ev.single_window_burn or 0.0
    impacted = user_burn > inp.detection.min_user_burn
    kind = scope["kind"]
    page_note = f"below the page threshold (tiers {', '.join(str(t.tier) for t in paging)} do not fire)"
    if kind == "canary":
        return {"level": "SEV-2", "rule": "confined_canary", "threshold": None,
                "reason": f"degradation confined to the canary ({', '.join(scope.get('rollouts') or []) or 'canary'}"
                          f"): {scope.get('failed', 0):,} of {scope.get('requests', 0):,} canary requests failed; "
                          f"user-visible burn {user_burn:.1f}x, {page_note}"}
    if kind == "pod":
        ready, desired = scope.get("ready"), scope.get("desired")
        replicas = f"; {ready:g} of {desired:g} replicas ready" if isinstance(ready, int | float) and isinstance(
            desired, int | float) else ""
        return {"level": "SEV-2", "rule": "confined_pod", "threshold": None,
                "reason": f"degradation confined to pod {scope.get('pod')} ({scope.get('reason')}) of "
                          f"{scope.get('deployment')}{replicas}; user-visible burn {user_burn:.1f}x, no page"}
    if not impacted:
        extra = ""
        if kind == "edge_limiter":
            extra = (f"; {scope.get('requests', 0):,} requests shed at {scope.get('workload')} "
                     f"({(scope.get('rate') or 0):.1%} shed rate) are real user pain, reported separately")
        return {"level": "SEV-3", "rule": "no_user_visible_impact", "threshold": None,
                "reason": f"anomaly with no measured user-visible impact: user-visible burn {user_burn:.1f}x "
                          f"<= {inp.detection.min_user_burn}x{extra}"}
    if kind in ("dependency", "routes", "service"):
        where = {"dependency": f"internal dependency {', '.join(scope.get('failing_services', []))}",
                 "routes": "a subset of routes", "service": "the service, below the page threshold"}[kind]
        routes = ", ".join(scope.get("routes") or []) or "no single route"
        return {"level": "SEV-2", "rule": f"confined_{kind}", "threshold": None,
                "reason": f"user-visible degradation confined to {where} (routes: {routes}); "
                          f"burn {user_burn:.1f}x, {page_note}"}
    return {"level": "UNATTRIBUTED", "rule": "unlocated_user_impact", "threshold": None,
            "reason": f"user-visible burn {user_burn:.1f}x measured, but no mechanism locates the failure "
                      f"({scope.get('reason')}); review requested"}


def assess(inp: ImpactInput, prior_error_rate: float = 0.0) -> Impact:
    mode = (inp.attribution.get("failure_mode") or {}).get("code", "UNKNOWN")
    failing = [] if mode in UNLOCATED_MODES else _failing_services(inp)
    scope, affected, not_widened = _scope(inp, mode, failing)
    notes = ["counts are requests, not people: the data carries no end-user identity"]
    if mode == "POD":
        notes.append("blast radius limited to the one replica; the service is not named as the cause")
    return Impact(affected=affected, scope=scope, internal_vs_user=_internal_vs_user(inp),
                  severity=_severity(inp, scope, prior_error_rate), not_widened=not_widened, notes=notes)
