"""Ports (hexagonal). The core owns these interfaces; adapters implement them.

Driven ports named by the statement (Section 19):
    MetricsQuery, LogQuery, TraceQuery, ChangeEvents (spec: "ChangeEvent"),
    Remediation, Reasoning, Notification, AuditStore, Clock
Supporting driven ports:
    ServiceDirectory, IdempotencyStore, Outbox, SagaStore, UnitOfWork
Driving port:
    IncidentCommand (implemented by core.application.IncidentService; used by API and UI)
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from core.events import DomainEvent, NewEvent
from core.model import (
    ChangeEvent,
    ConfigRevision,
    LogLine,
    MetricSeries,
    RequestObservation,
    Topology,
    TraceSpan,
    Window,
)


# ------------------------------------------------------------------ time
@runtime_checkable
class Clock(Protocol):
    def now(self) -> datetime: ...


# ------------------------------------------------------------------ telemetry
@runtime_checkable
class MetricsQuery(Protocol):
    def window(self) -> Window: ...

    def request_observations(self, window: Window | None = None) -> Sequence[RequestObservation]: ...

    def series(self, name: str | None = None, labels: Mapping[str, str] | None = None) -> Sequence[MetricSeries]: ...

    def get(self, series_id: str) -> MetricSeries | None: ...


@runtime_checkable
class LogQuery(Protocol):
    def lines(self, service: str | None = None, trace_id: str | None = None) -> Sequence[LogLine]: ...

    def get(self, line_id: str) -> LogLine | None: ...


@runtime_checkable
class TraceQuery(Protocol):
    def spans(self, trace_id: str | None = None, service: str | None = None) -> Sequence[TraceSpan]: ...

    def get(self, span_id: str) -> TraceSpan | None: ...


@runtime_checkable
class ChangeEvents(Protocol):
    def revisions(self, object_ref: str | None = None) -> Sequence[ConfigRevision]: ...

    def events(self, sources: Sequence[str] | None = None) -> Sequence[ChangeEvent]: ...

    def sources(self) -> Sequence[str]:
        """Every change source this adapter searched (listed in attribution output)."""
        ...


@runtime_checkable
class ServiceDirectory(Protocol):
    def topology(self) -> Topology: ...


# ------------------------------------------------------------------ remediation
@dataclass(frozen=True)
class ChangeRequest:
    object_ref: str  # e.g. "DestinationRule/ledger-service"
    field: str
    value: str
    reason: str


@dataclass(frozen=True)
class RemediationOutcome:
    applied: bool
    dry_run: bool
    before: str | None
    after: str | None
    detail: str = ""


@runtime_checkable
class Remediation(Protocol):
    def current_value(self, object_ref: str, field: str) -> str | None: ...

    def apply(self, change: ChangeRequest, *, dry_run: bool, idempotency_key: str) -> RemediationOutcome: ...


# ------------------------------------------------------------------ reasoning
@dataclass(frozen=True)
class ReasoningOutput:
    """Raw model output. It is UNTRUSTED until the output guardrail parses and
    validates it; the core never acts on `raw_text` directly."""

    adapter: str
    model: str
    raw_text: str
    tokens: int = 0
    available: bool = True
    error: str = ""


@runtime_checkable
class Reasoning(Protocol):
    name: str

    def reason(self, task: str, payload: Mapping[str, Any]) -> ReasoningOutput: ...


# ------------------------------------------------------------------ notification
@runtime_checkable
class Notification(Protocol):
    def notify(self, topic: str, payload: Mapping[str, Any]) -> None: ...


# ------------------------------------------------------------------ persistence
class ConcurrencyConflict(Exception):
    """The stream moved on since it was read (optimistic concurrency)."""


@runtime_checkable
class AuditStore(Protocol):
    """Append-only event store (the audit trail)."""

    def append(self, stream_id: str, events: Sequence[NewEvent], expected_version: int,
               occurred_at: datetime) -> list[DomainEvent]: ...

    def read(self, stream_id: str) -> list[DomainEvent]: ...

    def read_all(self) -> Iterator[DomainEvent]: ...

    def streams(self) -> list[str]: ...


@dataclass(frozen=True)
class StoredOutcome:
    key: str
    request_hash: str
    outcome: dict[str, Any]
    recorded_at: datetime


@runtime_checkable
class IdempotencyStore(Protocol):
    def get(self, key: str) -> StoredOutcome | None: ...

    def save(self, key: str, request_hash: str, outcome: dict[str, Any], recorded_at: datetime) -> None: ...


@dataclass(frozen=True)
class OutboxMessage:
    id: int
    topic: str
    payload: dict[str, Any]
    created_at: datetime
    attempts: int = 0


@runtime_checkable
class Outbox(Protocol):
    def add(self, topic: str, payload: dict[str, Any], created_at: datetime) -> None: ...


@dataclass
class SagaState:
    saga_id: str
    steps: list[str]
    completed: list[str] = field(default_factory=list)
    compensated: list[str] = field(default_factory=list)
    status: str = "running"  # running | completed | compensating | compensated | escalated
    data: dict[str, Any] = field(default_factory=dict)
    log: list[dict[str, Any]] = field(default_factory=list)


@runtime_checkable
class SagaStore(Protocol):
    def load(self, saga_id: str) -> SagaState | None: ...

    def save(self, state: SagaState) -> None: ...


class Transaction(Protocol):
    """One atomic unit: events, idempotency record, outbox messages and projections
    commit together or not at all (Transactional Outbox)."""

    events: AuditStore
    idempotency: IdempotencyStore
    outbox: Outbox
    sagas: SagaStore


@runtime_checkable
class UnitOfWork(Protocol):
    def transaction(self) -> AbstractContextManager[Transaction]: ...

    def reader(self) -> AuditStore:
        """Read-only access for queries; works without a write transaction."""
        ...

    def healthy(self) -> tuple[bool, str]:
        """(True, "") when the state store and audit trail are reachable."""
        ...


@runtime_checkable
class WorkQueue(Protocol):
    """Worker side of the transactional outbox, plus the worker heartbeat.
    Worker health is a SEPARATE signal from API readiness."""

    def claim(self, limit: int, now: datetime) -> list[OutboxMessage]: ...

    def mark_dispatched(self, message_id: int, now: datetime) -> None: ...

    def mark_failed(self, message_id: int, error: str, now: datetime) -> None: ...

    def heartbeat(self, worker_id: str, now: datetime) -> None: ...

    def status(self, now: datetime) -> dict[str, Any]:
        """{"last_heartbeat_age_s", "queue_depth", "oldest_queued_age_s", "dispatched", "failed"}"""
        ...


# ------------------------------------------------------------------ driving port
class IncidentCommand(Protocol):
    """What the API and UI may ask of the platform. Implemented by
    core.application.IncidentService."""

    def open_incident(self, *, summary: str, service: str, actor: str, role: str) -> str: ...

    def get_incident(self, incident_id: str) -> dict[str, Any]: ...

    def list_incidents(self) -> list[dict[str, Any]]: ...

    def history(self, incident_id: str) -> list[dict[str, Any]]: ...

    def transition(self, incident_id: str, *, to: str, actor: str, role: str, reason: str) -> dict[str, Any]: ...

    def propose_plan(self, incident_id: str, *, actions: list[dict[str, Any]], actor: str, role: str) -> dict[str, Any]: ...

    def approve_action(self, incident_id: str, *, action_id: str, approver: str, role: str,
                       rationale: str) -> dict[str, Any]: ...

    def execute_action(self, incident_id: str, request: Mapping[str, Any]) -> dict[str, Any]: ...

    def record_verification(self, incident_id: str, *, recovered: bool, actor: str, role: str,
                            details: Mapping[str, Any]) -> dict[str, Any]: ...

    def close(self, incident_id: str, *, actor: str, role: str, recovery: str,
              budget_consumed: float) -> dict[str, Any]: ...
