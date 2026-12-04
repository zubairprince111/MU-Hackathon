"""Event-sourced incident aggregate.

`decide_*` methods are pure: they check rules against the current state and return
the NewEvents that would record the decision (or raise). `apply` folds a stored
event into a new aggregate value. State is therefore always a function of the
event stream, and history is never rewritten.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from core.errors import ClosureWithoutVerification, InvalidTransition, UnknownIdentifier
from core.events import DomainEvent, EventType, NewEvent
from core.lifecycle.state_machine import STATES, Status, TransitionRequest, when

E = EventType


@dataclass
class Incident:
    id: str
    status: Status = Status.DETECTED
    summary: str = ""
    service: str = ""
    severity: str = "UNSET"
    severity_reason: str = ""
    opened_at: str = ""
    cause: dict[str, Any] | None = None
    evidence: dict[str, list[str]] | None = None
    ruled_out: list[str] = field(default_factory=list)
    declined: list[dict[str, Any]] = field(default_factory=list)
    plan: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    verifications: list[dict[str, Any]] = field(default_factory=list)
    closures: list[dict[str, Any]] = field(default_factory=list)
    escalations: list[dict[str, Any]] = field(default_factory=list)
    reopenings: list[dict[str, Any]] = field(default_factory=list)
    indicator: dict[str, Any] | None = None
    attribution: dict[str, Any] | None = None
    anomalies: list[dict[str, Any]] = field(default_factory=list)
    source: dict[str, Any] = field(default_factory=dict)
    impact: dict[str, Any] | None = None
    version: int = 0
    exists: bool = False

    # ------------------------------------------------------------ construction
    @staticmethod
    def empty(incident_id: str) -> Incident:
        return Incident(id=incident_id)

    @staticmethod
    def detect(incident_id: str, *, summary: str, service: str, actor: str, role: str,
               data: dict[str, Any] | None = None) -> list[NewEvent]:
        return [NewEvent(E.INCIDENT_DETECTED, actor, role, incident_id, note=summary,
                         after={"status": Status.DETECTED.value},
                         data={"summary": summary, "service": service, **(data or {})})]

    @staticmethod
    def rebuild(events: list[DomainEvent]) -> Incident:
        if not events:
            raise UnknownIdentifier("incident", "?")
        inc = Incident.empty(events[0].stream_id)
        for e in events:
            inc = inc.apply(e)
        return inc

    def with_status_for_test(self, status: Status) -> Incident:
        """Test helper only: an aggregate parked at a given status."""
        clone = copy.deepcopy(self)
        clone.status, clone.exists = status, True
        return clone

    # ------------------------------------------------------------ decisions
    def _require(self, *statuses: Status, target: str) -> None:
        if self.status not in statuses:
            raise InvalidTransition(self.status.value, target,
                                    f"Allowed only in {', '.join(s.value for s in statuses)}.")

    def decide_transition(self, to: Status, *, actor: str, role: str, reason: str = "",
                          via_closure: bool = False) -> list[NewEvent]:
        req = TransitionRequest(to=to, actor=actor, role=role, reason=reason, via_closure=via_closure)
        STATES[self.status].check(self, req)
        note = reason or when(self.status, to)
        events = [NewEvent(E.STATUS_CHANGED, actor, role, self.id, note=note,
                           before={"status": self.status.value}, after={"status": to.value})]
        if to is Status.ESCALATED:
            events.append(NewEvent(E.INCIDENT_ESCALATED, actor, role, self.id, note=reason,
                                   data={"from_status": self.status.value, "reason": reason}))
        return events

    def decide_indicator(self, indicator: dict[str, Any], *, actor: str, role: str, note: str) -> list[NewEvent]:
        """Stores the measured counts (not just the result) so budget, burn and tiers can be
        recomputed later from this stored data under a different objective."""
        return [NewEvent(E.INDICATOR_COMPUTED, actor, role, self.id, note=note, data=dict(indicator))]

    def decide_attribution(self, cause: dict[str, Any], evidence: dict[str, list[str]], ruled_out: list[Any], *,
                           actor: str, role: str, note: str = "",
                           details: dict[str, Any] | None = None) -> list[NewEvent]:
        self._require(Status.ATTRIBUTING, target="cause_attributed")
        return [NewEvent(E.CAUSE_ATTRIBUTED, actor, role, cause.get("change_event", self.id),
                         note=note or "cause proposed",
                         data={"cause": dict(cause), "evidence": {k: list(v) for k, v in evidence.items()},
                               "ruled_out": list(ruled_out), "details": dict(details or {})})]

    def decide_decline(self, reason: str, missing: list[str], *, actor: str, role: str,
                       details: dict[str, Any] | None = None) -> list[NewEvent]:
        self._require(Status.ATTRIBUTING, target="cause_declined")
        return [NewEvent(E.CAUSE_DECLINED, actor, role, self.id, note=reason,
                         data={"missing": list(missing), "details": dict(details or {})})]

    def decide_severity(self, severity: str, reason: str, *, actor: str, role: str,
                        details: dict[str, Any] | None = None) -> list[NewEvent]:
        return [NewEvent(E.SEVERITY_CHANGED, actor, role, self.id, note=reason,
                         before={"severity": self.severity}, after={"severity": severity},
                         data={"impact": dict(details or {})})]

    def decide_plan(self, plan_id: str, actions: list[dict[str, Any]], *, actor: str, role: str,
                    details: dict[str, Any] | None = None, request_approvals: bool = True) -> list[NewEvent]:
        self._require(Status.PLANNING, target="plan_proposed")
        events = [NewEvent(E.PLAN_PROPOSED, actor, role, plan_id, note=f"{len(actions)} action(s)",
                           data={"plan_id": plan_id, "actions": [dict(a) for a in actions],
                                 "details": dict(details or {})})]
        for a in actions:
            if a.get("final") == "REFUSE":
                events.append(NewEvent(E.ACTION_REFUSED, actor, role, a["action_id"],
                                       note=a.get("refusal_reason") or "refused by the safety chain",
                                       data={"plan_id": plan_id, "action_id": a["action_id"],
                                             "guards": [g for g in a.get("guards", []) if g["verdict"] == "REFUSE"]}))
            elif a.get("requires_approval") and request_approvals:
                events.append(NewEvent(E.APPROVAL_REQUESTED, actor, role, a["action_id"],
                                       note=a.get("approval_reason", "action requires human approval"),
                                       data={"plan_id": plan_id, "action_id": a["action_id"]}))
        return events

    def action(self, action_id: str) -> dict[str, Any]:
        act = (self.plan or {}).get("actions", {}).get(action_id)
        if act is None:
            raise UnknownIdentifier("action", action_id)
        return act

    def decide_approval(self, action_id: str, *, approver: str, role: str, rationale: str) -> list[NewEvent]:
        self._require(Status.AWAITING_APPROVAL, target="action_approved")
        self.action(action_id)
        return [NewEvent(E.ACTION_APPROVED, approver, role, action_id, note=rationale,
                         data={"action_id": action_id})]

    def decide_rejection(self, action_id: str, *, approver: str, role: str, rationale: str) -> list[NewEvent]:
        self._require(Status.AWAITING_APPROVAL, target="action_rejected")
        self.action(action_id)
        return [NewEvent(E.ACTION_REJECTED, approver, role, action_id, note=rationale,
                         data={"action_id": action_id})]

    def decide_action_queued(self, action_id: str, idempotency_key: str, *, actor: str, role: str) -> list[NewEvent]:
        self._require(Status.EXECUTING, target="action_queued")
        self.action(action_id)
        return [NewEvent(E.ACTION_QUEUED, actor, role, action_id, note="queued for the worker",
                         data={"action_id": action_id, "idempotency_key": idempotency_key})]

    def decide_action_executed(self, action_id: str, *, before: Any, after: Any, actor: str, role: str,
                               evidence: list[str], outcome: str = "applied") -> list[NewEvent]:
        self._require(Status.EXECUTING, target="action_executed")
        self.action(action_id)
        return [NewEvent(E.ACTION_EXECUTED, actor, role, action_id, note=outcome,
                         before={"value": before}, after={"value": after},
                         data={"action_id": action_id, "evidence": list(evidence), "outcome": outcome})]

    def decide_verification(self, recovered: bool, *, actor: str, role: str,
                            details: dict[str, Any]) -> list[NewEvent]:
        self._require(Status.VERIFYING, target="verification")
        etype = E.RECOVERY_VERIFIED if recovered else E.VERIFICATION_FAILED
        return [NewEvent(etype, actor, role, self.id,
                         note="indicator recovered" if recovered else "indicator did not recover",
                         data={"recovered": recovered, **details})]

    def decide_close(self, *, actor: str, role: str, recovery: str, budget_consumed: float) -> list[NewEvent]:
        if self.status is not Status.VERIFYING or not (self.verification and self.verification.get("recovered")):
            raise ClosureWithoutVerification(self.status.value)
        closure = {"closed_by": actor, "role": role, "recovery": recovery, "budget_consumed": budget_consumed,
                   "verification": dict(self.verification)}
        events = [NewEvent(E.INCIDENT_RESOLVED, actor, role, self.id, note=recovery, data={"closure": closure})]
        return events + self.decide_transition(Status.RESOLVED, actor=actor, role=role,
                                               reason="closed by a human after verified recovery", via_closure=True)

    def decide_reopen(self, *, actor: str, role: str, reason: str) -> list[NewEvent]:
        self._require(Status.RESOLVED, target="reopen")
        return [NewEvent(E.INCIDENT_REOPENED, actor, role, self.id, note=reason, data={"reason": reason}),
                *self.decide_transition(Status.ATTRIBUTING, actor=actor, role=role, reason=reason)]

    # ------------------------------------------------------------ evolution
    def apply(self, event: DomainEvent) -> Incident:
        inc = copy.deepcopy(self)
        inc.version = event.seq
        t, d = event.event_type, event.data
        if t == E.INCIDENT_DETECTED:
            inc.exists = True
            inc.summary, inc.service = d.get("summary", ""), d.get("service", "")
            inc.anomalies, inc.source = list(d.get("anomalies", [])), dict(d.get("source", {}))
            inc.opened_at = event.occurred_at.isoformat()
            inc.status = Status.DETECTED
        elif t == E.STATUS_CHANGED:
            inc.status = Status(event.after["status"])
        elif t == E.INCIDENT_ESCALATED:
            inc.escalations.append({"reason": event.note, "from": d.get("from_status"),
                                    "at": event.occurred_at.isoformat(), "actor": event.actor})
        elif t == E.INDICATOR_COMPUTED:
            inc.indicator = d
        elif t == E.CAUSE_ATTRIBUTED:
            inc.cause, inc.evidence, inc.ruled_out = d["cause"], d["evidence"], d["ruled_out"]
            inc.attribution = d.get("details") or None
        elif t == E.CAUSE_DECLINED:
            inc.declined.append({"reason": event.note, "missing": d.get("missing", [])})
            inc.attribution = d.get("details") or None
        elif t == E.SEVERITY_CHANGED:
            inc.severity, inc.severity_reason = event.after["severity"], event.note
            if d.get("impact"):
                inc.impact = d["impact"]
        elif t == E.PLAN_PROPOSED:
            inc.plan = {"plan_id": d["plan_id"], **(d.get("details") or {}),
                        "actions": {a["action_id"]: {**a, "state": "refused" if a.get("final") == "REFUSE"
                                                     else "proposed"} for a in d["actions"]}}
        elif t in (E.ACTION_APPROVED, E.ACTION_REJECTED, E.ACTION_QUEUED, E.ACTION_EXECUTED):
            act = inc.plan["actions"][d["action_id"]]
            act["state"] = {E.ACTION_APPROVED: "approved", E.ACTION_REJECTED: "rejected",
                            E.ACTION_QUEUED: "queued", E.ACTION_EXECUTED: "executed"}[t]
            if t == E.ACTION_APPROVED:
                act["approved_by"] = event.actor
            if t == E.ACTION_QUEUED:
                act["idempotency_key"] = d["idempotency_key"]
        elif t in (E.RECOVERY_VERIFIED, E.VERIFICATION_FAILED):
            inc.verification = {**d, "at": event.occurred_at.isoformat(), "by": event.actor}
            inc.verifications.append(inc.verification)
        elif t == E.INCIDENT_RESOLVED:
            inc.closures.append({**d["closure"], "at": event.occurred_at.isoformat()})
        elif t == E.INCIDENT_REOPENED:
            inc.reopenings.append({"reason": event.note, "at": event.occurred_at.isoformat()})
            inc.verification = None
        return inc
