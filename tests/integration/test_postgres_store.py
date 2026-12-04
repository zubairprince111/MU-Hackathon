"""Phase 0 exit evidence on a real PostgreSQL (not the in-memory store)."""
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from core.events.projection import rebuild_all
from tests.unit.test_idempotency_and_outbox import request, to_awaiting_approval
from worker.main import dispatch_once

pytestmark = pytest.mark.integration


def test_scenario_a_persists_and_survives_a_restart(pg_container):
    c = pg_container()
    out = c.analysis.analyse(c.sources("A"))
    before = c.service.get_incident(out["incident_id"])
    assert before["status"] == "AWAITING_APPROVAL" and before["plan"] and before["severity"] == "SEV-1"
    restarted = pg_container()  # a new process: new store object, same database
    after = restarted.service.get_incident(out["incident_id"])
    assert after == before
    assert after["indicator"]["evaluation"]["consumed_failures"] == before["indicator"]["evaluation"][
        "consumed_failures"]  # budget consumption survives restart


def test_projection_table_equals_a_rebuild_from_events(pg_container):
    c = pg_container()
    for s in "ABE":
        c.analysis.analyse(c.sources(s))
    stored = c.store.views()
    rebuilt = rebuild_all(c.store.reader().read_all())
    assert stored == {k: {**v} for k, v in rebuilt.items()}


def test_events_are_append_only(pg_container):
    import psycopg
    c = pg_container()
    c.analysis.analyse(c.sources("E"))
    with psycopg.connect(c.store.dsn, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("UPDATE events SET note = 'rewritten'")
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("DELETE FROM events")


def test_same_key_on_two_api_instances_is_one_business_effect(pg_container):
    api1, api2 = pg_container(), pg_container()  # two instances, one shared store
    iid = to_awaiting_approval(api1.service)
    api1.service.approve_action(iid, action_id="ACT-1", approver="rafi", role="platform_engineer", rationale="ok")
    api1.service.transition(iid, to="EXECUTING", actor="platform", role="system", reason="")
    first = api1.service.execute_action(iid, request())
    second = api2.service.execute_action(iid, request())
    assert first["replayed"] is False and second["replayed"] is True
    assert second["queued_at"] == first["queued_at"]  # the ORIGINAL outcome
    assert api1.store.status(api1.clock.now())["queue_depth"] == 1
    types = [e["event_type"] for e in api2.service.history(iid)]
    assert types.count("action_queued") == 1 and types.count("action_replayed") == 1
    assert dispatch_once(api2) == 1 and api1.remediation.writes + api2.remediation.writes == 1


def test_worker_down_api_ready_and_work_queued(pg_container):
    c = pg_container()
    client = TestClient(create_app(c))
    assert client.get("/health/ready").status_code == 200
    assert client.post("/analyses", json={"scenario": "A", "idempotency_key": "pg-a"}).status_code == 202
    w = client.get("/health/worker").json()
    assert w["message"] == "worker down, work queued" and w["queue_depth"] == 1
    assert client.get("/incidents").status_code == 200
    c.store.heartbeat("worker-test", c.clock.now())
    assert dispatch_once(c) == 1 and dispatch_once(c) == 0
    assert client.get("/incidents").json()["incidents"][0]["status"] == "AWAITING_APPROVAL"


def test_postgres_unreachable_readiness_red_and_remediation_refused(pg_container):
    from adapters.store.postgres.store import PostgresStore
    c = pg_container()
    iid = to_awaiting_approval(c.service)
    dead = PostgresStore("postgresql://cbo:x@127.0.0.1:1/cbo", connect_timeout=1)
    c.store = dead
    c.service.uow = dead
    client = TestClient(create_app(c))
    assert client.get("/health/live").status_code == 200
    ready = client.get("/health/ready")
    assert ready.status_code == 503 and ready.json()["remediation"] == "refused (fail-closed)"
    resp = client.post(f"/incidents/{iid}/actions", json=request())
    assert resp.status_code == 503 and resp.json()["error"] == "READ_ONLY_MODE"
