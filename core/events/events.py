"""Domain events. The event stream is the source of truth: incident state, history,
audit and (later) agent trajectories are all rebuilt from it. Events are only ever
appended; nothing rewrites or re-timestamps them."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class EventType(StrEnum):
    # The 13 history event types required by Section 9.
    INCIDENT_DETECTED = "incident_detected"
    INDICATOR_COMPUTED = "indicator_computed"
    CAUSE_ATTRIBUTED = "cause_attributed"
    CAUSE_DECLINED = "cause_declined"
    SEVERITY_CHANGED = "severity_changed"
    PLAN_PROPOSED = "plan_proposed"
    APPROVAL_REQUESTED = "approval_requested"
    ACTION_EXECUTED = "action_executed"
    ACTION_REPLAYED = "action_replayed"
    ACTION_REFUSED = "action_refused"
    RECOVERY_VERIFIED = "recovery_verified"
    INCIDENT_RESOLVED = "incident_resolved"
    INCIDENT_ESCALATED = "incident_escalated"
    # Supporting events (also part of the history).
    STATUS_CHANGED = "status_changed"
    ACTION_APPROVED = "action_approved"
    ACTION_REJECTED = "action_rejected"
    ACTION_QUEUED = "action_queued"
    VERIFICATION_FAILED = "verification_failed"
    INCIDENT_REOPENED = "incident_reopened"
    CORRECTION_RECORDED = "correction_recorded"


HISTORY_EVENT_TYPES: frozenset[str] = frozenset(
    t.value for t in list(EventType)[:13]
)


@dataclass(frozen=True)
class NewEvent:
    """An event decided by the domain, not yet stored (no sequence number)."""

    event_type: str
    actor: str
    role: str
    record_id: str
    note: str = ""
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DomainEvent:
    """A stored event: one immutable line of history."""

    stream_id: str
    seq: int
    event_type: str
    occurred_at: datetime
    actor: str
    role: str
    record_id: str
    note: str = ""
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def event_id(self) -> str:
        return f"{self.stream_id}:{self.seq}"

    @staticmethod
    def stored(stream_id: str, seq: int, occurred_at: datetime, new: NewEvent) -> DomainEvent:
        return DomainEvent(stream_id=stream_id, seq=seq, event_type=new.event_type, occurred_at=occurred_at,
                           actor=new.actor, role=new.role, record_id=new.record_id, note=new.note,
                           before=new.before, after=new.after, data=dict(new.data))
