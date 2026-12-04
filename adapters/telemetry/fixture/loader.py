"""Fixture file reader: the anti-corruption layer between fixture JSON and the core.

Translates, at the boundary only:
- key aliases (metric_series|metrics, log_lines|logs, trace_spans|spans, config_revisions|revisions)
- the compact request format (columns once, rows as arrays; derived REQ-nnnnn ids;
  integer-second timestamps relative to window.start) and the verbose form
- OpenTelemetry attribute names, old -> new semconv (http.status_code -> http.response.status_code ...)
- Kubernetes label keys (app -> app.kubernetes.io/name), so fx-rates-service and
  fx-rates-cache are told apart by normalised labels, never by name similarity
- timestamps with any UTC offset -> timezone-aware UTC
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from core.model import (
    ChangeEvent,
    ConfigRevision,
    ControlPlaneObject,
    GitOpsApplication,
    LogLine,
    MetricSeries,
    RequestObservation,
    RouteConfig,
    ServiceInfo,
    Topology,
    TraceSpan,
    Window,
)

ALIASES = {
    "metric_series": ("metric_series", "metrics", "metricSeries"),
    "log_lines": ("log_lines", "logs", "logLines"),
    "trace_spans": ("trace_spans", "spans", "traces"),
    "config_revisions": ("config_revisions", "revisions", "configRevisions"),
}
SEMCONV = {  # old name -> current name
    "http.status_code": "http.response.status_code",
    "http.method": "http.request.method",
    "net.peer.name": "server.address",
    "http.target": "url.path",
}
APP_LABEL = "app.kubernetes.io/name"
LABEL_KEYS = {"app": APP_LABEL, "k8s-app": APP_LABEL}


class FixtureFormatError(ValueError):
    pass


def parse_ts(value: Any) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:  # an offset-free timestamp is ambiguous: refuse it
        raise FixtureFormatError(f"timestamp without UTC offset: {value!r}")
    return dt.astimezone(UTC)


def opt_ts(value: Any) -> datetime | None:
    return parse_ts(value) if value else None


def normalise_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    return {SEMCONV.get(k, k): v for k, v in (attrs or {}).items()}


def normalise_labels(labels: dict[str, Any]) -> dict[str, str]:
    out = {LABEL_KEYS.get(k, k): str(v) for k, v in (labels or {}).items()}
    return out


def _pick(raw: dict[str, Any], canonical: str) -> list[dict[str, Any]]:
    for key in ALIASES[canonical]:
        if key in raw:
            return list(raw[key] or [])
    return []


class FixtureFile:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        try:
            self.raw: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            raise FixtureFormatError(f"{self.path}: {err}") from err
        w = self.raw.get("window") or {}
        if "start" not in w or "end" not in w:
            raise FixtureFormatError(f"{self.path}: window.start/end missing")
        self.window = Window(parse_ts(w["start"]), parse_ts(w["end"]))
        self.requests = self._requests()
        self.metrics = [self._metric(m) for m in _pick(self.raw, "metric_series")]
        self.logs = [self._log(x) for x in _pick(self.raw, "log_lines")]
        self.spans = [self._span(x) for x in _pick(self.raw, "trace_spans")]
        self.revisions = [self._revision(x) for x in _pick(self.raw, "config_revisions")]
        self.change_events = self._change_events()
        self.topology = self._topology(self.raw.get("topology") or {})

    # ------------------------------------------------------------ records
    def _requests(self) -> list[RequestObservation]:
        block = self.raw.get("request_observations")
        if block is None:
            return []
        if isinstance(block, dict):  # compact form
            cols = block["columns"]
            records = [dict(zip(cols, row, strict=True), id=f"REQ-{n:05d}")
                       for n, row in enumerate(block["rows"], start=1)]
        else:  # verbose form
            records = [dict(r) for r in block]
        out = []
        for r in records:
            ts = r["timestamp"]
            when = self.window.start + timedelta(seconds=ts) if isinstance(ts, int | float) else parse_ts(ts)
            out.append(RequestObservation(
                id=r["id"], timestamp=when, route=r["route"], service=r["service"], outcome=r["outcome"],
                attempt_number=int(r["attempt_number"]), is_canary=bool(r["is_canary"]),
                mesh_rejected=bool(r["mesh_rejected"]), latency_ms=int(r["latency_ms"]),
                status_code=r.get("status_code"), response_flags=r.get("response_flags") or None,
                merchant_id=r.get("merchant_id"), request_id=r.get("request_id") or None,
                trace_id=r.get("trace_id") or None))
        return out

    def _metric(self, m: dict[str, Any]) -> MetricSeries:
        return MetricSeries(id=m["id"], name=m["name"], labels=normalise_labels(m.get("labels", {})),
                            window_start=parse_ts(m["window_start"]), window_end=parse_ts(m["window_end"]),
                            value=float(m["value"]))

    def _log(self, x: dict[str, Any]) -> LogLine:
        return LogLine(id=x["id"], timestamp=parse_ts(x["timestamp"]), service=x["service"], level=x.get("level", ""),
                       message=x.get("message", ""), trace_id=x.get("trace_id") or "")

    def _span(self, x: dict[str, Any]) -> TraceSpan:
        return TraceSpan(id=x["id"], trace_id=x["trace_id"], span_id=x["span_id"],
                         parent_span_id=x.get("parent_span_id") or "", service=x["service"],
                         span_kind=str(x.get("span_kind", "")).upper(), status_code=x.get("status_code"),
                         attributes=normalise_attributes(x.get("attributes", {})),
                         start_time=opt_ts(x.get("start_time")), duration_ms=x.get("duration_ms"))

    def _revision(self, x: dict[str, Any]) -> ConfigRevision:
        known = {"id", "repository", "path", "object_kind", "object_name", "field", "previous_value", "current_value",
                 "commit_sha", "author", "committed_at", "message", "is_emergency", "merged_at", "merged_by",
                 "synced_at", "synced_by", "change_record_id"}
        return ConfigRevision(
            id=x["id"], repository=x["repository"], path=x["path"], object_kind=x["object_kind"],
            object_name=x["object_name"], field=x.get("field"), previous_value=x.get("previous_value"),
            current_value=x.get("current_value"), commit_sha=x.get("commit_sha", ""), author=x.get("author"),
            committed_at=parse_ts(x["committed_at"]), message=x.get("message", ""),
            is_emergency=bool(x.get("is_emergency", False)), merged_at=opt_ts(x.get("merged_at")),
            merged_by=x.get("merged_by"), synced_at=opt_ts(x.get("synced_at")), synced_by=x.get("synced_by"),
            change_record_id=x.get("change_record_id"), extra={k: v for k, v in x.items() if k not in known})

    def _change_events(self) -> list[ChangeEvent]:
        out = []
        for source, items in (self.raw.get("change_events") or {}).items():
            for x in items or []:
                when = x.get("timestamp") or x.get("synced_at")
                actor = x.get("actor") or x.get("user") or "unknown"
                kind = x.get("actor_kind") or x.get("user_kind") or ("service_account" if "serviceaccount" in actor
                                                                       else "unknown")
                summary = (f"{x.get('verb', '')} {x.get('resource', '')}/{x.get('name', '')}".strip()
                           if source == "k8s_audit" else
                           f"{x.get('flag')} {x.get('previous')} -> {x.get('current')}" if source == "feature_flags"
                           else f"sync {x.get('application')} to {x.get('revision')}")
                out.append(ChangeEvent(id=x["id"], source=source, timestamp=parse_ts(when), actor=actor,
                                       actor_kind=kind, summary=summary, details=dict(x)))
        return out

    @staticmethod
    def _topology(t: dict[str, Any]) -> Topology:
        ctrl = (t.get("controllers") or [{}])[0]
        return Topology(
            services=tuple(ServiceInfo(s["id"], s.get("name", s["id"]), s.get("owner", ""),
                                       bool(s.get("on_edge_path", False))) for s in t.get("services", [])),
            routes=tuple(RouteConfig(r["route"], r.get("gateway", ""), r["service"], tuple(r.get("upstreams", [])))
                         for r in t.get("routes", [])),
            dependencies=tuple(dict(d) for d in t.get("dependencies", [])),
            canary_routes=tuple(dict(c) for c in t.get("canary_routes", [])),
            control_plane=tuple(ControlPlaneObject(o["kind"], o["name"], o.get("repository", ""), o.get("path", ""),
                                                   o.get("owner", ""), {k: str(v) for k, v in o.get("fields", {}).items()},
                                                   normalise_labels(o.get("labels", {})), str(o.get("host", "")),
                                                   str(o.get("workload") or normalise_labels(
                                                       o.get("workload_selector", {})).get(APP_LABEL, "")))
                                for o in t.get("control_plane", [])),
            gitops_applications=tuple(GitOpsApplication(a["name"], a["repository"], bool(a.get("auto_sync")),
                                                        bool(a.get("self_heal")), int(a.get("sync_interval_s", 0)),
                                                        int(a.get("self_heal_revert_s", 30)),
                                                        tuple(a.get("sync_windows", [])))
                                      for a in ctrl.get("applications", [])),
            controller_name=ctrl.get("name", ""), controller_service_account=ctrl.get("service_account", ""),
            mesh_mode=t.get("mesh_mode", "sidecar"))

    # ------------------------------------------------------------ metadata
    @property
    def scenario(self) -> dict[str, Any]:
        return dict(self.raw.get("scenario") or {})

    @property
    def simulation(self) -> dict[str, Any]:
        return dict(self.raw.get("simulation") or {})

    def extra(self, key: str, default: Any = None) -> Any:
        return self.raw.get(key, default)
