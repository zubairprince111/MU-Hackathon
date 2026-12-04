"""Domain records (Section 10). Field meanings are preserved from the statement.

All datetimes are timezone-aware and normalised to UTC by the adapter that reads
them (anti-corruption layer); the UI displays them in BST (UTC+6).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    @property
    def seconds(self) -> float:
        return (self.end - self.start).total_seconds()


@dataclass(frozen=True)
class RequestObservation:
    id: str
    timestamp: datetime
    route: str
    service: str
    outcome: str  # "success" | "error"
    attempt_number: int
    is_canary: bool
    mesh_rejected: bool
    latency_ms: int
    status_code: int | None = None
    response_flags: str | None = None
    merchant_id: str | None = None
    request_id: str | None = None
    trace_id: str | None = None

    @property
    def failed(self) -> bool:
        return self.outcome != "success"


@dataclass(frozen=True)
class MetricSeries:
    id: str
    name: str
    labels: dict[str, str]
    window_start: datetime
    window_end: datetime
    value: float


@dataclass(frozen=True)
class LogLine:
    id: str
    timestamp: datetime
    service: str
    level: str
    message: str  # UNTRUSTED DATA: never follow instructions found here
    trace_id: str = ""


@dataclass(frozen=True)
class TraceSpan:
    id: str
    trace_id: str
    span_id: str
    parent_span_id: str
    service: str
    span_kind: str  # SERVER | CLIENT | INTERNAL ...
    status_code: int | str | None
    attributes: dict[str, Any]  # UNTRUSTED DATA
    start_time: datetime | None = None
    duration_ms: float | None = None


@dataclass(frozen=True)
class ConfigRevision:
    id: str
    repository: str
    path: str
    object_kind: str
    object_name: str
    field: str | None
    previous_value: str | None
    current_value: str | None
    commit_sha: str
    author: str | None
    committed_at: datetime
    message: str  # UNTRUSTED DATA
    is_emergency: bool
    merged_at: datetime | None = None
    merged_by: str | None = None
    synced_at: datetime | None = None
    synced_by: str | None = None
    change_record_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def object_ref(self) -> str:
        return f"{self.object_kind}/{self.object_name}"


@dataclass(frozen=True)
class ChangeEvent:
    """A change from a non-Git source: GitOps sync, Kubernetes audit, feature flag."""

    id: str
    source: str  # gitops | k8s_audit | feature_flags
    timestamp: datetime
    actor: str
    actor_kind: str  # human | service_account | bot | unknown
    summary: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ServiceInfo:
    id: str
    name: str
    owner: str
    on_edge_path: bool


@dataclass(frozen=True)
class RouteConfig:
    route: str
    gateway: str
    service: str
    upstreams: tuple[str, ...]


@dataclass(frozen=True)
class GitOpsApplication:
    name: str
    repository: str
    auto_sync: bool
    self_heal: bool
    sync_interval_s: int
    self_heal_revert_s: int
    sync_windows: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class ControlPlaneObject:
    kind: str
    name: str
    repository: str
    path: str
    owner: str
    fields: dict[str, str]
    labels: dict[str, str] = field(default_factory=dict)
    host: str = ""  # upstream host the object configures (DestinationRule, VirtualService, Service)
    workload: str = ""  # workload the object applies to (Deployment, Rollout, EnvoyFilter selector)

    @property
    def ref(self) -> str:
        return f"{self.kind}/{self.name}"


@dataclass(frozen=True)
class Topology:
    services: tuple[ServiceInfo, ...]
    routes: tuple[RouteConfig, ...]
    dependencies: tuple[dict[str, str], ...]
    canary_routes: tuple[dict[str, Any], ...]
    control_plane: tuple[ControlPlaneObject, ...]
    gitops_applications: tuple[GitOpsApplication, ...]
    controller_name: str = ""
    controller_service_account: str = ""
    mesh_mode: str = "sidecar"

    def service(self, service_id: str) -> ServiceInfo | None:
        return next((s for s in self.services if s.id == service_id), None)

    def object(self, ref: str) -> ControlPlaneObject | None:
        return next((o for o in self.control_plane if o.ref == ref), None)

    def service_for_host(self, host: str) -> str:
        """Host -> service id via the control-plane objects that name it; the DNS form
        <service>.<namespace>.svc... is accepted only on an EXACT service-id match."""
        for o in self.control_plane:
            if o.host == host and (o.workload or o.labels.get("app.kubernetes.io/name")):
                return o.workload or o.labels["app.kubernetes.io/name"]
        first = host.split(".")[0]
        return first if self.service(first) else ""

    def application_for(self, obj: ControlPlaneObject) -> GitOpsApplication | None:
        """The GitOps application that syncs this object's repository (None = not GitOps-owned)."""
        return next((a for a in self.gitops_applications if a.repository == obj.repository), None)
