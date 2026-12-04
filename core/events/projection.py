"""CQRS read models. Views are pure functions of the event stream, so a full
rebuild always equals the incrementally maintained view."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from core.events.events import DomainEvent
from core.lifecycle.incident import Incident


def event_to_dict(e: DomainEvent) -> dict[str, Any]:
    return {"event_id": e.event_id, "seq": e.seq, "event_type": e.event_type,
            "timestamp": e.occurred_at.isoformat(), "actor": e.actor, "role": e.role,
            "record_id": e.record_id, "note": e.note, "before": e.before, "after": e.after, "data": e.data}


def incident_view(events: list[DomainEvent]) -> dict[str, Any]:
    inc = Incident.rebuild(events)
    return {
        "id": inc.id, "status": inc.status.value, "summary": inc.summary, "service": inc.service,
        "severity": inc.severity, "severity_reason": inc.severity_reason, "opened_at": inc.opened_at,
        "cause": inc.cause, "evidence": inc.evidence, "ruled_out": inc.ruled_out, "declined": inc.declined,
        "plan": inc.plan, "verification": inc.verification, "verifications": inc.verifications,
        "closures": inc.closures, "escalations": inc.escalations, "reopenings": inc.reopenings,
        "anomalies": inc.anomalies, "source": inc.source, "indicator": inc.indicator,
        "attribution": inc.attribution, "impact": inc.impact,
        "version": inc.version, "updated_at": events[-1].occurred_at.isoformat(),
    }


def summary_row(view: dict[str, Any]) -> dict[str, Any]:
    return {k: view[k] for k in ("id", "status", "summary", "service", "severity", "opened_at", "updated_at")}


def rebuild_all(events: Iterable[DomainEvent]) -> dict[str, dict[str, Any]]:
    streams: dict[str, list[DomainEvent]] = {}
    for e in events:
        streams.setdefault(e.stream_id, []).append(e)
    return {sid: incident_view(sorted(evs, key=lambda x: x.seq)) for sid, evs in streams.items()}
