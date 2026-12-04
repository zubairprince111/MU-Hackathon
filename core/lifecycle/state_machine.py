"""Incident lifecycle (Section 9) as a State pattern.

Each status is a state object that knows its legal targets and the precondition of
each one. A transition that is not in the table, or whose precondition does not
hold, raises InvalidTransition naming the current status; there is no other way to
change an incident's status, so invalid transitions are impossible by construction.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from core.errors import InvalidTransition

if TYPE_CHECKING:
    from core.lifecycle.incident import Incident


class Status(StrEnum):
    DETECTED = "DETECTED"
    ATTRIBUTING = "ATTRIBUTING"
    ATTRIBUTED = "ATTRIBUTED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


S = Status

# (from, to, when) - copied from the statement's Section 9 / CLAUDE.md table.
TRANSITION_TABLE: tuple[tuple[Status, Status, str], ...] = (
    (S.DETECTED, S.ATTRIBUTING, "always next"),
    (S.ATTRIBUTING, S.ATTRIBUTED, "object + field + value named, evidence + >=1 ruled-out alternative"),
    (S.ATTRIBUTING, S.NEEDS_REVIEW, "evidence insufficient, or a human must choose between candidates"),
    (S.NEEDS_REVIEW, S.ATTRIBUTING, "a reviewer supplies input"),
    (S.ATTRIBUTED, S.PLANNING, "always next"),
    (S.PLANNING, S.AWAITING_APPROVAL, "plan contains an action needing approval"),
    (S.PLANNING, S.EXECUTING, "all actions eligible to run without approval"),
    (S.PLANNING, S.ESCALATED, "platform refuses or cannot proceed"),
    (S.AWAITING_APPROVAL, S.EXECUTING, "approved"),
    (S.AWAITING_APPROVAL, S.NEEDS_REVIEW, "rejected"),
    (S.AWAITING_APPROVAL, S.ESCALATED, "approval timed out (never auto-approve)"),
    (S.EXECUTING, S.VERIFYING, "action completed"),
    (S.EXECUTING, S.ESCALATED, "platform refuses or cannot proceed"),
    (S.VERIFYING, S.RESOLVED, "indicator recovered AND verification recorded AND human closure record exists"),
    (S.VERIFYING, S.PLANNING, "indicator did not recover (reason recorded)"),
    (S.VERIFYING, S.ESCALATED, "recovery failed"),
    (S.ESCALATED, S.PLANNING, "a human resumes ownership (escalation reason kept)"),
    (S.RESOLVED, S.ATTRIBUTING, "reopened (original closure + reopen reason kept)"),
)


@dataclass(frozen=True)
class TransitionRequest:
    to: Status
    actor: str
    role: str
    reason: str
    via_closure: bool = False  # only Incident.decide_close sets this

    @property
    def human(self) -> bool:
        return bool(self.actor) and self.role not in ("agent", "system")


Check = Callable[["Incident", TransitionRequest], str | None]  # returns why it is refused, or None


def _always(_inc: Incident, _req: TransitionRequest) -> str | None:
    return None


def _needs_reason(_inc: Incident, req: TransitionRequest) -> str | None:
    return None if req.reason.strip() else "A reason must be recorded."


def _attributed(inc: Incident, _req: TransitionRequest) -> str | None:
    cause = inc.cause or {}
    missing = [k for k in ("object", "field", "previous_value", "current_value", "change_event") if not cause.get(k)]
    if missing:
        return f"The cause does not name: {', '.join(missing)}."
    ev = inc.evidence or {}
    lacking = [k for k in ("metric", "log", "span") if not ev.get(k)]
    if lacking:
        return f"Evidence is missing at least one {', '.join(lacking)} link."
    if not inc.ruled_out:
        return "At least one ruled-out alternative is required."
    return None


def _human_input(_inc: Incident, req: TransitionRequest) -> str | None:
    if not req.human:
        return "Only a human reviewer can supply this input."
    return _needs_reason(_inc, req)


def _plan_needs_approval(inc: Incident, _req: TransitionRequest) -> str | None:
    if not inc.plan:
        return "No plan has been proposed."
    if not any(a["requires_approval"] for a in inc.plan["actions"].values()):
        return "No action in the plan needs approval."
    return None


def _plan_all_eligible(inc: Incident, _req: TransitionRequest) -> str | None:
    if not inc.plan:
        return "No plan has been proposed."
    if any(a["requires_approval"] for a in inc.plan["actions"].values()):
        return "The plan contains an action that needs approval."
    return None


def _approved(inc: Incident, _req: TransitionRequest) -> str | None:
    pending = [a["action_id"] for a in (inc.plan or {}).get("actions", {}).values()
               if a["requires_approval"] and a["state"] != "approved"]
    return f"Approval missing for: {', '.join(pending)}." if pending else None


def _rejected(inc: Incident, _req: TransitionRequest) -> str | None:
    acts = (inc.plan or {}).get("actions", {}).values()
    return None if any(a["state"] == "rejected" for a in acts) else "No action was rejected."


def _action_completed(inc: Incident, _req: TransitionRequest) -> str | None:
    acts = (inc.plan or {}).get("actions", {}).values()
    return None if any(a["state"] == "executed" for a in acts) else "No action has completed."


def _closure(inc: Incident, req: TransitionRequest) -> str | None:
    if not req.via_closure:
        return "RESOLVED is reached only through a human closure record."
    if not (inc.verification and inc.verification.get("recovered")):
        return "No verified recovery is recorded."
    return None


def _not_recovered(inc: Incident, req: TransitionRequest) -> str | None:
    return _needs_reason(inc, req)


_CHECKS: dict[tuple[Status, Status], Check] = {
    (S.DETECTED, S.ATTRIBUTING): _always,
    (S.ATTRIBUTING, S.ATTRIBUTED): _attributed,
    (S.ATTRIBUTING, S.NEEDS_REVIEW): _needs_reason,
    (S.NEEDS_REVIEW, S.ATTRIBUTING): _human_input,
    (S.ATTRIBUTED, S.PLANNING): _always,
    (S.PLANNING, S.AWAITING_APPROVAL): _plan_needs_approval,
    (S.PLANNING, S.EXECUTING): _plan_all_eligible,
    (S.PLANNING, S.ESCALATED): _needs_reason,
    (S.AWAITING_APPROVAL, S.EXECUTING): _approved,
    (S.AWAITING_APPROVAL, S.NEEDS_REVIEW): _rejected,
    (S.AWAITING_APPROVAL, S.ESCALATED): _needs_reason,
    (S.EXECUTING, S.VERIFYING): _action_completed,
    (S.EXECUTING, S.ESCALATED): _needs_reason,
    (S.VERIFYING, S.RESOLVED): _closure,
    (S.VERIFYING, S.PLANNING): _not_recovered,
    (S.VERIFYING, S.ESCALATED): _needs_reason,
    (S.ESCALATED, S.PLANNING): _human_input,
    (S.RESOLVED, S.ATTRIBUTING): _needs_reason,
}
assert set(_CHECKS) == {(f, t) for f, t, _ in TRANSITION_TABLE}


class IncidentState:
    """One lifecycle state: its legal targets and their preconditions."""

    def __init__(self, status: Status):
        self.status = status
        self.targets: dict[Status, Check] = {t: c for (f, t), c in _CHECKS.items() if f is status}

    def check(self, incident: Incident, req: TransitionRequest) -> None:
        check = self.targets.get(req.to)
        if check is None:
            raise InvalidTransition(self.status.value, req.to.value, "That transition is not in the lifecycle.")
        refusal = check(incident, req)
        if refusal:
            raise InvalidTransition(self.status.value, req.to.value, refusal)


STATES: dict[Status, IncidentState] = {s: IncidentState(s) for s in Status}


def when(frm: Status, to: Status) -> str:
    return next(w for f, t, w in TRANSITION_TABLE if f is frm and t is to)
