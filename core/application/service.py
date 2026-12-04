"""IncidentService: the IncidentCommand driving port.

Every state change is: load the stream -> aggregate decides events -> append events,
idempotency record and outbox messages in ONE transaction. Side effects never run
inline in a request; they are dispatched from the outbox by the worker.

Action validation order (Section 12): field presence/type -> identifier resolution
-> idempotency -> authorisation/approval -> state preconditions. Idempotency comes
before state, so a replay of an applied action returns its original outcome even if
the incident has moved on.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from core.config import Policy
from core.errors import (
    ApprovalMissing,
    DomainError,
    InvalidTransition,
    PermissionDenied,
    ReadOnlyMode,
    UnknownIdentifier,
    ValidationFailed,
)
from core.events import EventType, NewEvent
from core.events.projection import event_to_dict, incident_view, summary_row
from core.lifecycle import Incident, Status
from core.ports import AuditStore, ChangeRequest, Clock, Remediation, Transaction, UnitOfWork

TOPIC_EXECUTE = "action.execute"


def request_hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _require_str(req: Mapping[str, Any], name: str) -> str:
    value = req.get(name)
    if value is None or value == "":
        raise ValidationFailed(name, "is required")
    if not isinstance(value, str):
        raise ValidationFailed(name, "must be a string")
    return value


class IncidentService:
    def __init__(self, uow: UnitOfWork, clock: Clock, policy: Policy):
        self.uow = uow
        self.clock = clock
        self.policy = policy

    # ------------------------------------------------------------ helpers
    def _load(self, store: AuditStore, incident_id: str) -> Incident:
        events = store.read(incident_id)
        if not events:
            raise UnknownIdentifier("incident", incident_id)
        return Incident.rebuild(events)

    def _append(self, tx: Transaction, inc: Incident, new: list[NewEvent]) -> Incident:
        stored = tx.events.append(inc.id, new, expected_version=inc.version, occurred_at=self.clock.now())
        for e in stored:
            inc = inc.apply(e)
        return inc

    def _authorise(self, permission: str, role: str) -> None:
        allowed = list(self.policy.allowed(permission))
        if role not in allowed:
            raise PermissionDenied(permission.replace("_", " "), role, allowed)

    def _record_refusal(self, incident_id: str, record_id: str, err: DomainError, actor: str, role: str) -> None:
        """Refusals are history too: record them in their own transaction."""
        with self.uow.transaction() as tx:
            inc = self._load(tx.events, incident_id)
            self._append(tx, inc, [NewEvent(EventType.ACTION_REFUSED, actor, role, record_id,
                                            note=f"{err.code}: {err.message}",
                                            data={"error": err.code, "detail": err.detail, **_jsonable(err.context)})])

    def _new_id(self, store: AuditStore) -> str:
        return f"INC-{len(store.streams()) + 1:03d}"

    def _view(self, store: AuditStore, incident_id: str) -> dict[str, Any]:
        events = store.read(incident_id)
        if not events:
            raise UnknownIdentifier("incident", incident_id)
        return incident_view(events)

    # ------------------------------------------------------------ queries (read side)
    def get_incident(self, incident_id: str) -> dict[str, Any]:
        return self._view(self.uow.reader(), incident_id)

    def list_incidents(self) -> list[dict[str, Any]]:
        reader = self.uow.reader()
        return [summary_row(incident_view(reader.read(s))) for s in reader.streams()]

    def history(self, incident_id: str) -> list[dict[str, Any]]:
        events = self.uow.reader().read(incident_id)
        if not events:
            raise UnknownIdentifier("incident", incident_id)
        return [event_to_dict(e) for e in events]

    # ------------------------------------------------------------ commands
    def open_incident(self, *, summary: str, service: str, actor: str, role: str,
                      data: dict[str, Any] | None = None) -> str:
        with self.uow.transaction() as tx:
            incident_id = self._new_id(tx.events)
            tx.events.append(incident_id, Incident.detect(incident_id, summary=summary, service=service,
                                                          actor=actor, role=role, data=data),
                             expected_version=0, occurred_at=self.clock.now())
        return incident_id

    def record(self, incident_id: str, decide) -> dict[str, Any]:
        """Run one aggregate decision in a transaction. `decide(inc) -> list[NewEvent]`."""
        with self.uow.transaction() as tx:
            inc = self._load(tx.events, incident_id)
            self._append(tx, inc, decide(inc))
        return self.get_incident(incident_id)

    def transition(self, incident_id: str, *, to: str, actor: str, role: str, reason: str) -> dict[str, Any]:
        try:
            target = Status(to)
        except ValueError:
            raise ValidationFailed("to", f"must be one of {', '.join(s.value for s in Status)}") from None
        if target is Status.PLANNING and self._load(self.uow.reader(), incident_id).status is Status.ESCALATED:
            self._authorise("resume_escalation", role)
        return self.record(incident_id, lambda inc: inc.decide_transition(target, actor=actor, role=role,
                                                                           reason=reason))

    def propose_plan(self, incident_id: str, *, actions: list[dict[str, Any]], actor: str, role: str,
                     plan_id: str | None = None) -> dict[str, Any]:
        for i, a in enumerate(actions):
            for name in ("action_id", "action", "target"):
                if not isinstance(a.get(name), str) or not a.get(name):
                    raise ValidationFailed(f"actions[{i}].{name}", "is required")
            if "requires_approval" not in a:
                raise ValidationFailed(f"actions[{i}].requires_approval", "is required")
        pid = plan_id or f"PLAN-{incident_id}"
        return self.record(incident_id, lambda inc: inc.decide_plan(pid, actions, actor=actor, role=role))

    def approve_action(self, incident_id: str, *, action_id: str, approver: str, role: str,
                       rationale: str) -> dict[str, Any]:
        self._authorise("approve_action", role)
        return self.record(incident_id, lambda inc: inc.decide_approval(action_id, approver=approver, role=role,
                                                                         rationale=rationale))

    def reject_action(self, incident_id: str, *, action_id: str, approver: str, role: str,
                      rationale: str) -> dict[str, Any]:
        self._authorise("approve_action", role)
        return self.record(incident_id, lambda inc: inc.decide_rejection(action_id, approver=approver, role=role,
                                                                          rationale=rationale))

    def execute_action(self, incident_id: str, request: Mapping[str, Any]) -> dict[str, Any]:
        ok, why = self.uow.healthy()
        if not ok:  # fail closed: no remediation without state store + audit trail
            raise ReadOnlyMode(why)
        # 1. field presence and type
        action_id = _require_str(request, "action_id")
        actor = _require_str(request, "actor")
        role = _require_str(request, "role")
        key = _require_str(request, "idempotency_key")
        rhash = request_hash({k: request[k] for k in sorted(request) if k != "requested_at"})
        try:
            with self.uow.transaction() as tx:
                # 2. identifier resolution (never substitute)
                inc = self._load(tx.events, incident_id)
                act = inc.action(action_id)
                if request.get("plan_id") and inc.plan and request["plan_id"] != inc.plan["plan_id"]:
                    raise UnknownIdentifier("plan", str(request["plan_id"]))
                # 3. idempotency: one business effect, original outcome, replay recorded
                stored = tx.idempotency.get(key)
                if stored is not None:
                    if stored.request_hash != rhash:
                        raise ValidationFailed("idempotency_key", "was already used for a different request")
                    self._append(tx, inc, [NewEvent(EventType.ACTION_REPLAYED, actor, role, action_id,
                                                    note="duplicate submission suppressed; original outcome returned",
                                                    data={"idempotency_key": key, "original": stored.outcome})])
                    return {**stored.outcome, "replayed": True}
                # 4. authorisation and approval
                self._authorise("execute_action", role)
                if act["requires_approval"] and act["state"] != "approved":
                    raise ApprovalMissing(action_id, list(self.policy.allowed("approve_action")), inc.status.value)
                # 5. state preconditions
                if inc.status is not Status.EXECUTING or act["state"] in ("queued", "executed", "rejected", "refused"):
                    raise InvalidTransition(inc.status.value, "EXECUTING",
                                            f"Action '{action_id}' is {act['state']}; it cannot be executed now.")
                inc = self._append(tx, inc, inc.decide_action_queued(action_id, key, actor=actor, role=role))
                outcome = {"status": "queued", "incident_id": incident_id, "action_id": action_id,
                           "idempotency_key": key, "queued_at": self.clock.now().isoformat()}
                tx.outbox.add(TOPIC_EXECUTE, {"incident_id": incident_id, "action_id": action_id,
                                              "idempotency_key": key}, created_at=self.clock.now())
                tx.idempotency.save(key, rhash, outcome, recorded_at=self.clock.now())
                return {**outcome, "replayed": False}
        except (ApprovalMissing, PermissionDenied) as err:
            self._record_refusal(incident_id, action_id, err, actor, role)
            raise

    def complete_action(self, incident_id: str, action_id: str, idempotency_key: str,
                        remediation: Remediation, *, actor: str = "worker") -> dict[str, Any]:
        """Called by the worker for an outbox message. Safe to call twice: the
        remediation adapter deduplicates by key and an executed action is skipped."""
        inc = self._load(self.uow.reader(), incident_id)
        act = inc.action(action_id)
        if act["state"] == "executed":
            return {"status": "already_executed", "action_id": action_id}
        field, value = act.get("field", ""), act.get("value", "")
        outcome = remediation.apply(ChangeRequest(act["target"], field, value, reason=f"{incident_id}/{action_id}"),
                                    dry_run=False, idempotency_key=idempotency_key)
        with self.uow.transaction() as tx:
            inc = self._load(tx.events, incident_id)
            if inc.action(action_id)["state"] == "executed":
                return {"status": "already_executed", "action_id": action_id}
            inc = self._append(tx, inc, inc.decide_action_executed(
                action_id, before=outcome.before, after=outcome.after, actor=actor, role="system",
                evidence=list(act.get("evidence", [])), outcome="applied" if outcome.applied else outcome.detail))
            self._append(tx, inc, inc.decide_transition(Status.VERIFYING, actor=actor, role="system",
                                                        reason="action completed"))
        return {"status": "executed", "action_id": action_id, "before": outcome.before, "after": outcome.after}

    def record_verification(self, incident_id: str, *, recovered: bool, actor: str, role: str,
                            details: Mapping[str, Any]) -> dict[str, Any]:
        return self.record(incident_id, lambda inc: inc.decide_verification(recovered, actor=actor, role=role,
                                                                             details=dict(details)))

    def close(self, incident_id: str, *, actor: str, role: str, recovery: str,
              budget_consumed: float) -> dict[str, Any]:
        self._authorise("close_incident", role)
        try:
            return self.record(incident_id, lambda inc: inc.decide_close(actor=actor, role=role, recovery=recovery,
                                                                          budget_consumed=budget_consumed))
        except DomainError as err:
            if err.code != "VERIFICATION_REQUIRED":
                raise
            self._record_refusal(incident_id, incident_id, err, actor, role)  # the refusal is recorded
            raise

    def reopen(self, incident_id: str, *, actor: str, role: str, reason: str) -> dict[str, Any]:
        self._authorise("reopen_incident", role)
        return self.record(incident_id, lambda inc: inc.decide_reopen(actor=actor, role=role, reason=reason))


def _jsonable(ctx: dict[str, Any]) -> dict[str, Any]:
    return {k: (v if isinstance(v, str | int | float | bool | list | type(None)) else str(v)) for k, v in ctx.items()}
