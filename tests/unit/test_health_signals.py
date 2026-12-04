"""Phase 0 exit evidence (in-process): liveness, readiness and worker health are
separate signals. Worker down -> API ready, incident list readable, work queued.
State store down -> readiness red and remediation refused (fail-closed).
The same checks against the real docker-compose stack are in docs/rules-of-evidence.md."""
from fastapi.testclient import TestClient

from adapters.config.loader import load_platform
from adapters.wiring import build
from tests.unit.test_idempotency_and_outbox import to_awaiting_approval
from worker.main import dispatch_once


def make_client(store):
    c = build(load_platform(), store=store)
    from api.main import create_app
    return c, TestClient(create_app(c))


def test_worker_down_api_stays_ready_and_work_is_queued(store):
    c, client = make_client(store)
    iid = to_awaiting_approval(c.service)
    c.service.approve_action(iid, action_id="ACT-1", approver="rafi", role="platform_engineer", rationale="ok")
    c.service.transition(iid, to="EXECUTING", actor="platform", role="system", reason="")

    # no worker has ever run
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    r = client.post(f"/incidents/{iid}/actions", json={"action_id": "ACT-1", "actor": "sre-demo",
                                                       "role": "sre_on_call", "idempotency_key": "k-9"})
    assert r.status_code == 202
    w = client.get("/health/worker").json()
    assert w["worker"] == "down" and w["queue_depth"] == 1 and w["message"] == "worker down, work queued"
    assert client.get("/incidents").json()["incidents"][0]["id"] == iid

    # the worker returns and drains the queue
    c.store.heartbeat("worker-test", c.clock.now())
    assert dispatch_once(c) == 1
    assert client.get("/health/worker").json()["queue_depth"] == 0
    assert client.get(f"/incidents/{iid}").json()["status"] == "VERIFYING"


def test_store_down_readiness_red_and_remediation_refused(store):
    c, client = make_client(store)
    iid = to_awaiting_approval(c.service)
    store.set_down(True)
    assert client.get("/health/live").status_code == 200
    ready = client.get("/health/ready")
    assert ready.status_code == 503 and ready.json()["remediation"] == "refused (fail-closed)"
    r = client.post(f"/incidents/{iid}/actions", json={"action_id": "ACT-1", "actor": "sre-demo",
                                                       "role": "sre_on_call", "idempotency_key": "k-1"})
    assert r.status_code == 503 and r.json()["error"] == "READ_ONLY_MODE"


def test_error_body_shape_and_distinct_409s(store):
    c, client = make_client(store)
    iid = to_awaiting_approval(c.service)
    missing = client.post(f"/incidents/{iid}/actions", json={"action_id": "ACT-1", "actor": "sre-demo",
                                                             "role": "sre_on_call", "idempotency_key": "k-2"})
    closure = client.post(f"/incidents/{iid}/closure", json={"actor": "sre-demo", "role": "sre_on_call"})
    invalid = client.patch(f"/incidents/{iid}", json={"status": "RESOLVED", "actor": "sre-demo", "role": "sre_on_call"})
    unknown = client.get("/incidents/INC-404")
    for r in (missing, closure, invalid):
        assert r.status_code == 409 and set(r.json()) >= {"error", "message", "detail"}
    assert {missing.json()["error"], closure.json()["error"], invalid.json()["error"]} == {
        "APPROVAL_REQUIRED", "VERIFICATION_REQUIRED", "INVALID_TRANSITION"}
    assert unknown.status_code == 404 and unknown.json()["error"] == "NOT_FOUND"
