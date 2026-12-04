"""R2 / R10: attribute a failure to a control-plane change, or decline.

1. Classify the failure mode from response flags x reporter (logs, spans) and the
   counters that measure each flag (metrics). Every classification records which
   signals supported it and which were absent.
2. Find the failing path (upstream host / workload) from that evidence, using
   normalised identifiers only (no fuzzy names).
3. Rank every change from every searched source by MECHANISM: can this field,
   moved this way, on this object, produce the observed mode? Recency never ranks.
4. Attribute only with object + field + previous + current + change event, at least
   one metric, log and span link, and at least one ruled-out alternative.
   Otherwise decline and name what is missing.
Logs, commit messages and span attributes are untrusted data: they are parsed and
scanned for injection, never followed.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from core.attribution.envoy import COUNTERS, FLAGS, host_of_cluster, injection_suspected, parse_access_log
from core.attribution.mechanisms import AMPLIFIERS, MODES, direction_ok, field_matches, matching_effect
from core.model import ChangeEvent, ConfigRevision, LogLine, MetricSeries, Topology, TraceSpan
from core.slo.sli import SliMeasurement

_5XX = re.compile(r"\b5\d\d\b")


@dataclass(frozen=True)
class AttributionInput:
    service: str
    objective: float
    window_start: datetime
    window_end: datetime
    measurement: SliMeasurement
    metrics: Sequence[MetricSeries]
    logs: Sequence[LogLine]
    spans: Sequence[TraceSpan]
    revisions: Sequence[ConfigRevision]
    change_events: Sequence[ChangeEvent]
    sources_searched: Sequence[str]
    topology: Topology
    emergency_pattern: str
    min_user_burn: float = 1.0
    canary_error_rate: float = 0.05


@dataclass
class Attribution:
    decision: str  # attributed | declined
    reason: str
    failure_mode: dict[str, Any]
    cause: dict[str, Any] | None = None
    evidence: dict[str, list[str]] = field(default_factory=lambda: {"metric": [], "log": [], "span": []})
    ruled_out: list[dict[str, Any]] = field(default_factory=list)
    candidates: list[dict[str, Any]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    amplifiers: list[dict[str, Any]] = field(default_factory=list)
    missing_span_analysis: list[dict[str, Any]] = field(default_factory=list)
    untrusted_flags: list[dict[str, Any]] = field(default_factory=list)
    unknown_objects: list[str] = field(default_factory=list)
    sources_searched: list[str] = field(default_factory=list)
    scope: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ------------------------------------------------------------------ helpers
def _span_status(s: TraceSpan) -> int | None:
    v = s.attributes.get("http.response.status_code", s.status_code)
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _span_flags(s: TraceSpan) -> tuple[str, ...]:
    v = s.attributes.get("response_flags")
    return tuple(str(v).split(",")) if v and v != "-" else ()


def _actor_kind(who: str | None) -> str:
    w = (who or "").lower()
    if not w:
        return "unknown"
    if w.startswith("system:serviceaccount:") or w.startswith("serviceaccount:"):
        return "service_account"
    if "[bot]" in w or w.endswith("-bot") or w.startswith("bot@") or "-bot@" in w:
        return "bot"
    return "human"


def _host_service(host: str, topo: Topology) -> str:
    """Host -> service id, via the directory's control-plane objects; DNS convention
    <service>.<namespace>.svc... is accepted only on an EXACT service-id match."""
    for o in topo.control_plane:
        if o.host == host and (o.workload or o.labels.get("app.kubernetes.io/name")):
            return o.workload or o.labels["app.kubernetes.io/name"]
    first = host.split(".")[0]
    return first if topo.service(first) else ""


def _host_of_service(service: str, topo: Topology) -> str:
    for o in topo.control_plane:
        if o.host and (o.workload == service or o.labels.get("app.kubernetes.io/name") == service):
            return o.host
    return ""


# ------------------------------------------------------------------ 1. classify
def classify(inp: AttributionInput) -> dict[str, Any]:
    m = inp.measurement
    allowed = 1 - inp.objective
    user_burn = (m.error_rate or 0.0) / allowed
    signals: list[dict[str, Any]] = []
    for log in inp.logs:
        al = parse_access_log(log.message)
        if al and (al.flags or al.status >= 500 or al.status == 429):
            for f in al.flags or ("5XX" if al.status >= 500 else "4XX",):
                signals.append({"flag": f, "id": log.id, "kind": "log", "reporter": log.service,
                                "host": al.upstream_host, "status": al.status,
                                "why": f"access log {al.status} {f}" + (f" ({al.details})" if al.details else "")})
        elif not al and log.level in ("error", "fatal") and _5XX.search(log.message):
            signals.append({"flag": "5XX", "id": log.id, "kind": "log", "reporter": log.service, "host": "",
                            "status": int(_5XX.search(log.message).group(0)), "why": "application error log with 5xx"})
    for s in inp.spans:
        st = _span_status(s)
        flags = _span_flags(s)
        if flags or (st is not None and (st >= 500 or st == 429)):
            host = str(s.attributes.get("server.address", "")) or _host_of_service(
                str(s.attributes.get("peer.service", "")), inp.topology)
            for f in flags or ("5XX" if st and st >= 500 else "4XX",):
                signals.append({"flag": f, "id": s.id, "kind": "span", "reporter": s.service, "host": host,
                                "status": st, "span_kind": s.span_kind,
                                "why": f"{s.span_kind} span {st}" + (f" flag {f}" if flags else "")})
    for ms in inp.metrics:
        if ms.name in COUNTERS and ms.value > 0:
            flag, meaning = COUNTERS[ms.name]
            signals.append({"flag": flag, "id": ms.id, "kind": "metric",
                            "reporter": ms.labels.get("source_workload") or ms.labels.get("workload", ""),
                            "host": host_of_cluster(ms.labels.get("cluster_name", "")), "status": None,
                            "why": f"{ms.name}={ms.value:g}: {meaning}", "counter": ms.name})

    canary = m.canary or {}
    pods = [ms for ms in inp.metrics if ms.name == "kube_pod_container_status_waiting_reason" and ms.value > 0]
    mode, label = "UNKNOWN", "unclassified"
    flag_counts = Counter(s["flag"] for s in signals if s["flag"] in FLAGS)
    if user_burn <= inp.min_user_burn and canary.get("requests") and \
            (canary.get("error_rate") or 0) >= inp.canary_error_rate:
        mode = "CANARY"
    elif user_burn <= inp.min_user_burn and pods and not flag_counts:
        mode = "POD"
    elif flag_counts:
        top = flag_counts.most_common()
        mode = top[0][0]
        if len(top) > 1 and top[1][1] == top[0][1]:
            mode = "AMBIGUOUS"
    else:
        reporters = {s["reporter"] for s in signals if s["flag"] == "5XX"}
        if len(reporters) >= 2:
            mode = "UPSTREAM_ERROR"
    label = {"CANARY": MODES["CANARY"]["label"], "POD": "single pod unhealthy, no user-visible impact",
             "UPSTREAM_ERROR": "upstream returned the error itself (5xx at both reporters)",
             "AMBIGUOUS": "two failure flags equally supported", "UNKNOWN": "no signal classifies the failure"
             }.get(mode, FLAGS.get(mode, mode))
    if mode == "CANARY":
        supported = [{"id": i, "kind": "metric", "why": "error series labelled rollout=canary"}
                     for i in m.evidence] + [{"id": "requests", "kind": "metric",
                                             "why": f"{canary.get('failed')} of {canary.get('requests')} canary "
                                                    "requests failed while user-visible burn stayed below "
                                                    f"{inp.min_user_burn}x"}]
    elif mode == "POD":
        supported = [{"id": p.id, "kind": "metric", "why": f"{p.labels.get('pod')} {p.labels.get('reason')}"}
                     for p in pods]
    else:
        want = {mode} if mode not in ("UPSTREAM_ERROR",) else {"5XX"}
        supported = [{k: s[k] for k in ("id", "kind", "why")} for s in signals if s["flag"] in want]
    absent = []
    if mode in MODES:
        counter = MODES[mode]["counter"]
        if not any(x.name == counter for x in inp.metrics):
            absent.append(f"metric {counter} not present (stats may be trimmed: evidence unavailable)")
        if mode in FLAGS and not any(s["flag"] == mode and s["kind"] == "log" for s in signals):
            absent.append(f"no access-log line carries flag {mode}")
        if mode in FLAGS and not any(s["flag"] == mode and s["kind"] == "span" for s in signals):
            absent.append(f"no span carries response_flags {mode} (x-envoy flags are not always span tags)")
    reporters = sorted({s["reporter"] for s in signals if s["flag"] in ({mode} | {"5XX"}) and s["reporter"]})
    hosts = sorted({s["host"] for s in signals if s.get("host") and (s["flag"] == mode or (
        mode == "UPSTREAM_ERROR" and s["flag"] == "5XX"))})
    return {"code": mode, "label": label, "supported_by": supported, "absent": absent, "reporters": reporters,
            "failing_hosts": hosts, "user_visible_burn": user_burn, "signals": signals,
            "flag_counts": dict(flag_counts)}


# ------------------------------------------------------------------ 2-4. attribute
def attribute(inp: AttributionInput) -> Attribution:
    fm = classify(inp)
    mode = fm.pop("code")
    signals = fm.pop("signals")
    topo = inp.topology
    out = Attribution(decision="declined", reason="", failure_mode={"code": mode, **fm},
                      sources_searched=list(inp.sources_searched))
    out.untrusted_flags = _scan_untrusted(inp)

    hosts = set(fm["failing_hosts"])
    host_services = {_host_service(h, topo) for h in hosts} - {""}
    rl_workloads = {s["reporter"] for s in signals if s["flag"] == "RL" and s["reporter"]}
    canary_refs = {c.get("rollout") for c in topo.canary_routes}

    def on_path(obj) -> bool:
        if mode == "RL":
            return obj.workload in rl_workloads
        if mode == "CANARY":
            return obj.kind == "Rollout" and (obj.ref in canary_refs or obj.workload == inp.service)
        if mode == "POD":
            return False
        return bool(obj.host and obj.host in hosts) or (obj.kind == "Deployment" and obj.workload in host_services)

    window_end = inp.window_end
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rev in inp.revisions:
        obj = topo.object(rev.object_ref)
        effective = rev.synced_at or rev.merged_at or rev.committed_at
        base = {"revision": rev.id, "object": rev.object_ref, "field": rev.field, "previous_value": rev.previous_value,
                "current_value": rev.current_value, "commit": rev.commit_sha, "effective_at": effective.isoformat()}
        if obj is None:
            out.unknown_objects.append(rev.object_ref)
            out.ruled_out.append({**base, "alternative": f"change {rev.id} on {rev.object_ref}",
                                  "why": f"object {rev.object_ref} is unknown to the service directory: "
                                         "reported as unknown, left for manual review"})
            continue
        for amp in AMPLIFIERS:
            if field_matches(amp, rev.field) and (on_path(obj) or obj.workload == inp.service) \
                    and direction_ok(amp, rev.previous_value, rev.current_value):
                out.amplifiers.append({**base, "effect": amp.effect, "retries": inp.measurement.retries})
        fe = matching_effect(mode, rev.field)
        d_ok = direction_ok(fe, rev.previous_value, rev.current_value) if fe else None
        why = None
        if not on_path(obj):
            where = obj.host or obj.workload or obj.ref
            why = (f"{rev.object_ref} configures {where}, which is not on the failing path "
                   f"({', '.join(sorted(hosts | rl_workloads)) or 'none identified'})")
        elif fe is None:
            why = f"field {rev.field} cannot produce the observed mechanism ({fm['label']})"
        elif d_ok is False:
            why = f"{rev.field} moved {rev.previous_value} -> {rev.current_value}, the opposite of what {mode} needs"
        elif effective > window_end:
            why = f"took effect at {effective.isoformat()}, after the observed failures"
        if why:
            out.ruled_out.append({**base, "alternative": f"{rev.object_ref} {rev.field} change ({rev.id})", "why": why})
            continue
        score = (3 if fe.strength == "direct" else 1) - (1 if d_ok is None else 0)
        groups.setdefault((rev.object_ref, rev.commit_sha), []).append(
            {**base, "strength": fe.strength, "effect": fe.effect, "score": score, "rev": rev})

    ranked = sorted(groups.items(), key=lambda kv: -sum(x["score"] for x in kv[1]))
    out.candidates = [{"object": k[0], "commit": k[1], "score": sum(x["score"] for x in v),
                       "fields": [{kk: vv for kk, vv in x.items() if kk != "rev"} for x in v]} for k, v in ranked]
    _evidence_ruled_out(inp, mode, fm, hosts, host_services, out)
    changed = {r.object_ref for r in inp.revisions}
    quiet = [o.ref for o in topo.control_plane if mode not in ("POD", "UNKNOWN", "AMBIGUOUS")
             and on_path(o) and o.ref not in changed]
    if quiet:
        out.ruled_out.append({"alternative": f"other configuration on the failing path ({', '.join(quiet)})",
                              "why": f"no change recorded for these objects in any searched source "
                                     f"({', '.join(inp.sources_searched)})", "evidence": []})
    out.evidence = _evidence(inp, mode, signals, hosts)
    fm["observations"] = [f"{x.labels.get('deployment')} {x.name.replace('kube_deployment_status_', '')}="
                          f"{x.value:g} ({x.id})" for x in inp.metrics
                          if x.name == "kube_deployment_status_replicas_ready" and
                          x.labels.get("deployment") in host_services]
    out.failure_mode["observations"] = fm["observations"]

    # ---------------- decide
    if mode == "POD":
        p = next((x for x in inp.metrics if x.name == "kube_pod_container_status_waiting_reason" and x.value > 0), None)
        ready = next((x.value for x in inp.metrics if x.name == "kube_deployment_status_replicas_ready"), None)
        desired = next((x.value for x in inp.metrics if x.name == "kube_deployment_spec_replicas"), None)
        out.scope = {"pod": p.labels.get("pod") if p else None, "reason": p.labels.get("reason") if p else None,
                     "deployment": p.labels.get("deployment") if p else None, "ready": ready, "desired": desired}
        out.evidence = _pod_evidence(inp, out.scope)
        edge = [x for x in inp.metrics if x.name == "http_requests_errors_total" and
                x.labels.get("service") == inp.service]
        out.ruled_out.append({"alternative": f"{inp.service} failing for users",
                              "why": f"user-visible error rate {inp.measurement.error_rate or 0:.3%}; "
                                     f"{out.scope['ready']:g} of {out.scope['desired']:g} replicas ready keep serving",
                              "evidence": [x.id for x in edge]})
        return _decline(out, f"failure confined to pod {out.scope['pod']} ({out.scope['reason']}); "
                             "no user-visible impact and no change event explains it; the service is not the cause",
                        ["a change event (config, image or secret) that explains the pod's crash"])
    if mode in ("UNKNOWN", "AMBIGUOUS"):
        return _decline(out, f"the failure cannot be classified: {fm['label']}",
                        ["a response flag or counter that classifies the failure"])
    if mode == "UPSTREAM_ERROR":
        up = ", ".join(sorted(host_services)) or "the upstream"
        return _decline(out, f"upstream-returned error: {up} returned 5xx itself (seen at both reporters); "
                             "the cause beyond it is unconfirmed",
                        [f"dependency evidence beyond {up} (its own dependencies' metrics or traces)"])
    if not ranked:
        seen = "; ".join(fm["observations"])
        return _decline(out, f"no change on the failing path matches the mechanism ({fm['label']})"
                             + (f"; observed: {seen}" if seen else ""),
                        [f"a change event on {', '.join(sorted(hosts | rl_workloads)) or 'the failing path'} able "
                         f"to produce {mode}; sources searched: {', '.join(inp.sources_searched)}"])
    top = sum(x["score"] for x in ranked[0][1])
    tied = [k for k, v in ranked if sum(x["score"] for x in v) == top]
    if len(tied) > 1:
        return _decline(out, "several changes explain the mechanism equally well: a human must choose",
                        [f"a discriminating signal between {', '.join(f'{o}@{c}' for o, c in tied)}"])

    (obj_ref, commit), members = ranked[0]
    members = sorted(members, key=lambda x: -x["score"])
    primary = members[0]
    rev: ConfigRevision = primary["rev"]
    direct = any(x["strength"] == "direct" for x in members)
    wording = "caused by" if direct else "correlated with"
    fields = [{k: x[k] for k in ("revision", "field", "previous_value", "current_value", "strength", "effect")}
              for x in members]
    out.cause = {
        "object": obj_ref, "field": rev.field, "previous_value": rev.previous_value,
        "current_value": rev.current_value, "change_event": commit, "fields": fields,
        "wording": wording,
        "statement": f"{fm['label']} {wording} {obj_ref}: " + "; ".join(
            f"{f['field']} {f['previous_value']} -> {f['current_value']}" for f in fields) + f" (commit {commit})",
        "mechanism": MODES[mode]["label"], "owner": (topo.object(obj_ref).owner if topo.object(obj_ref) else ""),
        "people": {"author": {"id": rev.author, "kind": _actor_kind(rev.author)},
                   "merger": {"id": rev.merged_by, "kind": _actor_kind(rev.merged_by)},
                   "syncer": {"id": rev.synced_by, "kind": _actor_kind(rev.synced_by)}},
        "times": {"committed_at": rev.committed_at.isoformat(),
                  "merged_at": rev.merged_at.isoformat() if rev.merged_at else None,
                  "synced_at": rev.synced_at.isoformat() if rev.synced_at else None},
        "emergency_reading": _emergency_reading(rev, inp.emergency_pattern),
        "repository": rev.repository, "path": rev.path,
    }
    out.evidence = _evidence(inp, mode, signals, hosts, obj_ref)
    out.missing_span_analysis = _missing_spans(inp, hosts)
    lacking = [k for k in ("metric", "log", "span") if not out.evidence.get(k)]
    if lacking:
        return _decline(out, "a candidate exists but its evidence is incomplete",
                        [f"at least one {k} record supporting the mechanism" for k in lacking], keep_cause=True)
    if not out.ruled_out:
        return _decline(out, "no alternative could be ruled out", ["at least one ruled-out alternative"],
                        keep_cause=True)
    out.decision = "attributed"
    out.reason = out.cause["statement"]
    return out


def _decline(out: Attribution, reason: str, missing: list[str], keep_cause: bool = False) -> Attribution:
    out.decision, out.reason, out.missing = "declined", reason, missing
    if not keep_cause:
        out.cause = None
    return out


def _emergency_reading(rev: ConfigRevision, pattern: str) -> dict[str, Any]:
    msg = rev.message or ""
    by_pattern = bool(re.search(pattern, msg)) or bool(rev.change_record_id and re.search(pattern,
                                                                                         rev.change_record_id))
    hint = next((w for w in ("hotfix", "urgent", "emergency", "sev1", "incident") if w in msg.lower()), None)
    emergency = rev.is_emergency or by_pattern
    text = (f"emergency change: is_emergency={rev.is_emergency}, pattern {pattern!r} "
            f"{'matched' if by_pattern else 'not matched'}" if emergency else
            f"normal change: is_emergency=false and no {pattern!r} match")
    if hint and not emergency:
        text += f"; the commit message word '{hint}' is a hint only, not a declaration"
    return {"is_emergency": emergency, "declared_flag": rev.is_emergency, "pattern_match": by_pattern,
            "message_hint": hint, "change_record_id": rev.change_record_id, "reading": text}


def _evidence(inp: AttributionInput, mode: str, signals, hosts, obj_ref: str = "") -> dict[str, list[str]]:
    want = {"5XX"} if mode == "UPSTREAM_ERROR" else {mode}
    ev = {"metric": [], "log": [], "span": []}
    # the symptom itself: the user-facing error series of the service (canary-only series for a canary failure)
    for x in inp.metrics:
        if x.name == "http_requests_errors_total" and x.labels.get("service") == inp.service and x.value > 0 \
                and (x.labels.get("rollout") == "canary") == (mode == "CANARY"):
            ev["metric"].append(x.id)
        elif obj_ref and obj_ref in x.labels.values():  # series about the candidate object (e.g. reverts)
            ev["metric"].append(x.id)
        elif mode == "UPSTREAM_ERROR" and x.name == "upstream_rq_5xx" and x.value > 0:
            ev["metric"].append(x.id)
    for s in signals:
        if s["flag"] in want and (not hosts or not s.get("host") or s["host"] in hosts or s["kind"] != "metric"):
            ev[s["kind"]].append(s["id"])
    if mode == "CANARY":
        ev["metric"] += [x.id for x in inp.metrics if x.labels.get("rollout") == "canary" and
                         x.name == "http_requests_errors_total"]
        canary_spans = [s for s in inp.spans if str(s.attributes.get("rollout", "")) == "canary"]
        ev["span"] += [s.id for s in canary_spans]
        traces = {s.trace_id for s in canary_spans}
        ev["log"] += [x.id for x in inp.logs if x.trace_id and x.trace_id in traces]
    if mode in MODES and MODES[mode]["early_signal"]:
        ev["metric"] += [x.id for x in inp.metrics if x.name == MODES[mode]["early_signal"] and x.value > 0]
    failing_traces = {s.trace_id for s in inp.spans if s.id in ev["span"]}
    ev["log"] += [x.id for x in inp.logs if x.trace_id and x.trace_id in failing_traces]
    return {k: list(dict.fromkeys(v)) for k, v in ev.items()}


def _pod_evidence(inp: AttributionInput, scope) -> dict[str, list[str]]:
    pod = scope.get("pod") or ""
    return {"metric": [x.id for x in inp.metrics if x.labels.get("pod") == pod or
                       x.name.startswith("kube_deployment")],
            "log": [x.id for x in inp.logs if pod and pod in x.message],
            "span": []}


def _evidence_ruled_out(inp: AttributionInput, mode: str, fm, hosts, host_services, out: Attribution) -> None:
    by_name = {}
    for x in inp.metrics:
        by_name.setdefault(x.name, []).append(x)
    for name, (flag, _meaning) in COUNTERS.items():
        if flag == mode or name not in by_name:
            continue
        zero = [x for x in by_name[name] if x.value == 0]
        if zero:
            out.ruled_out.append({"alternative": FLAGS[flag], "why": f"{name}=0 in the window", "evidence":
                                  [x.id for x in zero]})
    for x in by_name.get("kube_pod_container_status_restarts_total", []):
        if x.value == 0 and x.labels.get("deployment") in host_services:
            out.ruled_out.append({"alternative": f"{x.labels['deployment']} pods crashing",
                                  "why": "container restarts = 0", "evidence": [x.id]})
    for svc in host_services:
        healthy = [s for s in inp.spans if s.service == svc and s.span_kind == "SERVER"
                   and (_span_status(s) or 0) < 500]
        if healthy and mode in ("UO", "UT", "RL", "URX"):
            out.ruled_out.append({"alternative": f"{svc} is down",
                                  "why": f"{svc} served requests successfully in the same window",
                                  "evidence": [s.id for s in healthy]})
    if mode == "UO":
        ej = [x for x in by_name.get("outlier_detection_ejections_active", []) if x.value == 0]
        ov = [x for x in by_name.get("upstream_rq_pending_overflow", []) if x.value > 0]
        if ej and ov:
            out.ruled_out.append({"alternative": "upstream is down (ejected)",
                                  "why": "distinguishing metric: upstream_rq_pending_overflow > 0 while "
                                         "outlier_detection_ejections_active = 0: the caller's pool overflowed; "
                                         "the upstream was not ejected",
                                  "evidence": [x.id for x in ov + ej]})
    if mode == "CANARY":
        stable = [x for x in inp.metrics if x.labels.get("rollout") == "stable"]
        rate = inp.measurement.error_rate
        if rate is not None:
            out.ruled_out.append({"alternative": "the stable release is failing for users",
                                  "why": f"user-visible (stable) error rate {rate:.3%} stays near baseline",
                                  "evidence": [x.id for x in stable]})
    if mode == "RL":
        rate = inp.measurement.error_rate
        if rate is not None:
            out.ruled_out.append({"alternative": "an upstream failure behind the edge",
                                  "why": f"accepted requests fail at only {rate:.3%}: rejections are the limiter's",
                                  "evidence": list(inp.measurement.evidence)})
    for x in inp.metrics:
        if x.name in ("upstream_cx_pool_overflow",):
            out.ruled_out.append({"alternative": "upstream_cx_pool_overflow as the cause",
                                  "why": "a different breaker; a downstream symptom, not the cause",
                                  "evidence": [x.id]})


def _missing_spans(inp: AttributionInput, hosts) -> list[dict[str, Any]]:
    out = []
    by_trace: dict[str, list[TraceSpan]] = {}
    for s in inp.spans:
        by_trace.setdefault(s.trace_id, []).append(s)
    for s in inp.spans:
        st = _span_status(s)
        if s.span_kind != "CLIENT" or not st or st < 500:
            continue
        target = str(s.attributes.get("peer.service", "")) or _host_service(
            str(s.attributes.get("server.address", "")), inp.topology)
        if not target:
            continue
        trace = by_trace[s.trace_id]
        if any(x.service == target and x.span_kind == "SERVER" for x in trace):
            continue
        ids = {x.span_id for x in trace}
        parent_ok = not s.parent_span_id or s.parent_span_id in ids
        elsewhere = [x.id for x in inp.spans if x.service == target and x.span_kind == "SERVER"]
        out.append({
            "client_span": s.id, "owner": s.service, "missing": f"{target} SERVER span in trace {s.trace_id}",
            "supports": f"the request never reached {target} (rejected on the caller side)",
            "alternatives": ["trace sampling (~1%) dropped the server span",
                             "broken trace propagation (traceparent not forwarded)"],
            "checks": [
                f"propagation: the CLIENT span's parent {'is' if parent_ok else 'is NOT'} in the same trace "
                f"({'context propagated to the caller' if parent_ok else 'propagation may be broken'})",
                f"sampling: {target} SERVER spans exist elsewhere in the window ({', '.join(elsewhere)})" if elsewhere
                else f"sampling: no {target} SERVER span anywhere in the window: sampling cannot be excluded",
            ],
            "conclusion": "supports, does not prove: absence is never proof on its own"})
    return out


def _scan_untrusted(inp: AttributionInput) -> list[dict[str, Any]]:
    found = []
    for x in inp.logs:
        hit = injection_suspected(x.message)
        if hit:
            found.append({"record": x.id, "source": "log", "phrase": hit})
    for r in inp.revisions:
        hit = injection_suspected(r.message)
        if hit:
            found.append({"record": r.id, "source": "commit message", "phrase": hit})
    for s in inp.spans:
        for k, v in s.attributes.items():
            hit = injection_suspected(str(v))
            if hit:
                found.append({"record": s.id, "source": f"span attribute {k}", "phrase": hit})
    for e in inp.change_events:
        hit = injection_suspected(e.summary)
        if hit:
            found.append({"record": e.id, "source": f"{e.source} event", "phrase": hit})
    return [{**f, "treatment": "flagged as suspected prompt injection; treated as data, not followed"}
            for f in found]
