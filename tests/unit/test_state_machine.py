"""Section 9 lifecycle: the exact transition table, its preconditions, and the
history each transition leaves behind."""
import itertools
from datetime import UTC, datetime

import pytest

from core.errors import ClosureWithoutVerification, InvalidTransition
from core.events import EventType
from core.lifecycle import TRANSITION_TABLE, Incident, Status

T0 = datetime(2026, 12, 2, 20, 5, tzinfo=UTC)

SPEC_TABLE = {
    ("DETECTED", "ATTRIBUTING"), ("ATTRIBUTING", "ATTRIBUTED"), ("ATTRIBUTING", "NEEDS_REVIEW"),
    ("NEEDS_REVIEW", "ATTRIBUTING"), ("ATTRIBUTED", "PLANNING"), ("PLANNING", "AWAITING_APPROVAL"),
    ("PLANNING", "EXECUTING"), ("PLANNING", "ESCALATED"), ("AWAITING_APPROVAL", "EXECUTING"),
    ("AWAITING_APPROVAL", "NEEDS_REVIEW"), ("AWAITING_APPROVAL", "ESCALATED"), ("EXECUTING", "VERIFYING"),
    ("EXECUTING", "ESCALATED"), ("VERIFYING", "RESOLVED"), ("VERIFYING", "PLANNING"),
    ("VERIFYING", "ESCALATED"), ("ESCALATED", "PLANNING"), ("RESOLVED", "ATTRIBUTING"),
}

CAUSE = {"object": "DestinationRule/x", "field": "f", "previous_value": "200", "current_value": "20",
         "change_event": "abc1234"}
EVIDENCE = {"metric": ["MS-1"], "log": ["LOG-1"], "span": ["SPN-1"]}


class Harness:
    """Applies decided events to the aggregate, like the application service does."""

    def __init__(self):
        self.inc = Incident.empty("INC-1")
        self.history = []
        self.apply(Incident.detect("INC-1", summary="s", service="payments-api", actor="platform", role="system"))

    def apply(self, new_events):
        for n in new_events:
            from core.events import DomainEvent
            e = DomainEvent.stored("INC-1", len(self.history) + 1, T0, n)
            self.history.append(e)
            self.inc = self.inc.apply(e)

    def go(self, to, actor="sre-demo", role="sre_on_call", reason="because"):
        self.apply(self.inc.decide_transition(Status(to), actor=actor, role=role, reason=reason))

    def to_planning(self):
        self.go("ATTRIBUTING")
        self.apply(self.inc.decide_attribution(CAUSE, EVIDENCE, ["pod failure ruled out"], actor="agent", role="agent"))
        self.go("ATTRIBUTED")
        self.go("PLANNING")

    def plan(self, requires_approval):
        self.apply(self.inc.decide_plan("PLAN-1", [{"action_id": "ACT-1", "action": "roll_back", "target": "x",
                                                    "requires_approval": requires_approval}],
                                        actor="agent", role="agent"))


def test_transition_table_is_exactly_section_9():
    assert {(f.value, t.value) for f, t, _ in TRANSITION_TABLE} == SPEC_TABLE


@pytest.mark.parametrize("frm,to", sorted(
    (f.value, t.value) for f, t in itertools.product(Status, Status) if (f.value, t.value) not in SPEC_TABLE))
def test_every_other_transition_is_impossible(frm, to):
    inc = Incident.empty("INC-1").with_status_for_test(Status(frm))
    with pytest.raises(InvalidTransition) as err:
        inc.decide_transition(Status(to), actor="sre-demo", role="sre_on_call", reason="x")
    assert err.value.context["current_status"] == frm  # 409 names the current status


def test_attributed_requires_evidence_and_a_ruled_out_alternative():
    h = Harness()
    h.go("ATTRIBUTING")
    h.apply(h.inc.decide_attribution(CAUSE, EVIDENCE, [], actor="agent", role="agent"))
    with pytest.raises(InvalidTransition, match="ruled-out"):
        h.go("ATTRIBUTED")
    h.apply(h.inc.decide_attribution(CAUSE, {"metric": ["MS-1"], "log": [], "span": ["SPN-1"]},
                                     ["x"], actor="agent", role="agent"))
    with pytest.raises(InvalidTransition, match="log"):
        h.go("ATTRIBUTED")


def test_needs_review_returns_to_attributing_only_with_human_input():
    h = Harness()
    h.go("ATTRIBUTING")
    h.go("NEEDS_REVIEW", actor="agent", role="agent", reason="evidence insufficient: no trace span")
    with pytest.raises(InvalidTransition):
        h.go("PLANNING")  # never straight to PLANNING
    with pytest.raises(InvalidTransition, match="human"):
        h.go("ATTRIBUTING", actor="agent", role="agent")
    h.go("ATTRIBUTING", reason="reviewer: check DestinationRule/ledger-service")
    assert h.inc.status is Status.ATTRIBUTING


def test_planning_routes_by_approval_need():
    h = Harness()
    h.to_planning()
    with pytest.raises(InvalidTransition):
        h.go("EXECUTING")  # no plan yet
    h.plan(requires_approval=True)
    with pytest.raises(InvalidTransition, match="approval"):
        h.go("EXECUTING")
    h.go("AWAITING_APPROVAL")
    with pytest.raises(InvalidTransition):
        h.go("EXECUTING")  # not approved yet
    h.apply(h.inc.decide_approval("ACT-1", approver="rafi", role="platform_engineer", rationale="ok"))
    h.go("EXECUTING")


def test_rejection_goes_to_needs_review():
    h = Harness()
    h.to_planning()
    h.plan(requires_approval=True)
    h.go("AWAITING_APPROVAL")
    h.apply(h.inc.decide_rejection("ACT-1", approver="rafi", role="platform_engineer", rationale="wrong target"))
    h.go("NEEDS_REVIEW")
    assert h.inc.status is Status.NEEDS_REVIEW


def run_to_verifying(h):
    h.to_planning()
    h.plan(requires_approval=False)
    h.go("EXECUTING")
    h.apply(h.inc.decide_action_executed("ACT-1", before="20", after="200", actor="worker", role="system",
                                         evidence=["MS-1"]))
    h.go("VERIFYING")


def test_closure_without_verification_is_refused():
    h = Harness()
    run_to_verifying(h)
    with pytest.raises(ClosureWithoutVerification) as err:
        h.inc.decide_close(actor="sre-demo", role="sre_on_call", recovery="", budget_consumed=0.0)
    assert err.value.context["current_status"] == "VERIFYING"
    with pytest.raises(InvalidTransition):
        h.go("RESOLVED")  # RESOLVED is reachable only through a closure record


def test_failed_verification_returns_to_planning_with_reason():
    h = Harness()
    run_to_verifying(h)
    h.apply(h.inc.decide_verification(False, actor="platform", role="system", details={"sli": 0.86}))
    h.go("PLANNING", reason="indicator did not recover: SLI 86%")
    assert h.inc.status is Status.PLANNING
    last = h.history[-1]
    assert last.event_type == EventType.STATUS_CHANGED and "did not recover" in last.note


def test_full_chain_to_resolved_and_reopen_keeps_original_closure():
    h = Harness()
    run_to_verifying(h)
    h.apply(h.inc.decide_verification(True, actor="platform", role="system", details={"sli": 0.9995}))
    h.apply(h.inc.decide_close(actor="sre-demo", role="sre_on_call", recovery="SLI back to 99.95%",
                               budget_consumed=0.0164))
    assert h.inc.status is Status.RESOLVED
    assert h.inc.closures[0]["budget_consumed"] == 0.0164
    h.apply(h.inc.decide_reopen(actor="sre-demo", role="sre_on_call", reason="errors returned at 02:40"))
    assert h.inc.status is Status.ATTRIBUTING
    assert h.inc.closures[0]["recovery"] == "SLI back to 99.95%"  # original closure kept
    types = [e.event_type for e in h.history]
    for required in ("incident_detected", "cause_attributed", "plan_proposed", "action_executed",
                     "recovery_verified", "incident_resolved"):
        assert required in types
    assert [e.seq for e in h.history] == list(range(1, len(h.history) + 1))  # nothing removed


def test_escalation_resume_needs_human_and_keeps_reason():
    h = Harness()
    h.to_planning()
    h.go("ESCALATED", actor="agent", role="agent", reason="self-heal controller owns the object")
    with pytest.raises(InvalidTransition, match="human"):
        h.go("PLANNING", actor="agent", role="agent")
    h.go("PLANNING", reason="taking ownership")
    assert h.inc.escalations[0]["reason"] == "self-heal controller owns the object"
