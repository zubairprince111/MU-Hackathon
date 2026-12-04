"""Phase 0 exit evidence: the same command twice with one key -> one business
effect, the original outcome returned, and an `action_replayed` event appended.
Also: validation order, distinct 409s, fail-closed remediation."""
import pytest

from adapters.remediation.simulated_cluster.adapter import SimulatedCluster
from core.errors import (
    ApprovalMissing,
    InvalidTransition,
    PermissionDenied,
    ReadOnlyMode,
    UnknownIdentifier,
    ValidationFailed,
)

ACTION = {"action_id": "ACT-1", "action": "roll_back", "target": "DestinationRule/ledger-service",
          "field": "trafficPolicy.connectionPool.tcp.maxConnections", "value": "200", "requires_approval": True}


def to_awaiting_approval(service):
    iid = service.open_incident(summary="test", service="payments-api", actor="platform", role="system")
    service.transition(iid, to="ATTRIBUTING", actor="platform", role="system", reason="")
    service.record(iid, lambda inc: inc.decide_attribution(
        {"object": "DestinationRule/ledger-service", "field": "f", "previous_value": "200", "current_value": "20",
         "change_event": "abc"}, {"metric": ["MS-1"], "log": ["LOG-1"], "span": ["SPN-1"]}, ["pods healthy"],
        actor="agent", role="agent"))
    service.transition(iid, to="ATTRIBUTED", actor="platform", role="system", reason="")
    service.transition(iid, to="PLANNING", actor="platform", role="system", reason="")
    service.propose_plan(iid, actions=[ACTION], actor="agent", role="agent")
    service.transition(iid, to="AWAITING_APPROVAL", actor="platform", role="system", reason="")
    return iid


def request(**over):
    return {"action_id": "ACT-1", "actor": "sre-demo", "role": "sre_on_call", "idempotency_key": "k-1", **over}


def test_same_key_twice_gives_one_effect_original_outcome_and_a_replay_event(service, store):
    iid = to_awaiting_approval(service)
    service.approve_action(iid, action_id="ACT-1", approver="rafi", role="platform_engineer", rationale="ok")
    service.transition(iid, to="EXECUTING", actor="platform", role="system", reason="")

    first = service.execute_action(iid, request())
    second = service.execute_action(iid, request())

    assert first["replayed"] is False and second["replayed"] is True
    assert {k: v for k, v in second.items() if k != "replayed"} == {k: v for k, v in first.items() if k != "replayed"}
    status = store.status(service.clock.now())
    assert status["queue_depth"] == 1  # one outbox message = one business effect queued
    types = [e["event_type"] for e in service.history(iid)]
    assert types.count("action_queued") == 1 and types.count("action_replayed") == 1

    # the worker applies it once, even if the message is delivered twice
    cluster = SimulatedCluster()
    service.complete_action(iid, "ACT-1", "k-1", cluster)
    service.complete_action(iid, "ACT-1", "k-1", cluster)
    assert cluster.writes == 1
    assert service.get_incident(iid)["status"] == "VERIFYING"

    # replay is answered with the original outcome even after the incident moved on
    third = service.execute_action(iid, request())
    assert third["replayed"] is True and third["status"] == "queued"


def test_validation_order_fields_then_ids_then_idempotency_then_approval_then_state(service):
    iid = to_awaiting_approval(service)
    with pytest.raises(ValidationFailed):
        service.execute_action(iid, request(idempotency_key=""))
    with pytest.raises(UnknownIdentifier):
        service.execute_action("INC-999", request())
    with pytest.raises(UnknownIdentifier):
        service.execute_action(iid, request(action_id="ACT-404"))
    with pytest.raises(PermissionDenied) as denied:
        service.execute_action(iid, request(role="engineering_manager"))
    assert "sre_on_call" in denied.value.detail
    with pytest.raises(ApprovalMissing) as missing:  # 409 #1: names the approver role, keeps state
        service.execute_action(iid, request())
    assert "platform_engineer" in missing.value.detail and service.get_incident(iid)["status"] == "AWAITING_APPROVAL"
    refusals = [e for e in service.history(iid) if e["event_type"] == "action_refused"]
    assert refusals and "APPROVAL_REQUIRED" in refusals[-1]["note"]  # the refusal is recorded
    service.approve_action(iid, action_id="ACT-1", approver="rafi", role="platform_engineer", rationale="ok")
    with pytest.raises(InvalidTransition) as wrong_state:  # 409 #2: names the current status
        service.execute_action(iid, request())
    assert wrong_state.value.context["current_status"] == "AWAITING_APPROVAL"


def test_key_reused_for_a_different_request_is_rejected(service):
    iid = to_awaiting_approval(service)
    service.approve_action(iid, action_id="ACT-1", approver="rafi", role="platform_engineer", rationale="ok")
    service.transition(iid, to="EXECUTING", actor="platform", role="system", reason="")
    service.execute_action(iid, request())
    with pytest.raises(ValidationFailed, match="idempotency_key"):
        service.execute_action(iid, request(actor="someone-else"))


def test_remediation_fails_closed_when_store_is_unreachable(service, store):
    iid = to_awaiting_approval(service)
    store.set_down(True)
    with pytest.raises(ReadOnlyMode):
        service.execute_action(iid, request())


def test_closure_without_verification_is_refused_and_recorded(service):
    iid = to_awaiting_approval(service)
    from core.errors import ClosureWithoutVerification
    with pytest.raises(ClosureWithoutVerification):
        service.close(iid, actor="sre-demo", role="sre_on_call", recovery="", budget_consumed=0)
    last = service.history(iid)[-1]
    assert last["event_type"] == "action_refused" and "VERIFICATION_REQUIRED" in last["note"]
