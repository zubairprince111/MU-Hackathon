"""Checklist 14 "Additional" items and the no-hard-coding guarantee."""
import subprocess
import sys

import pytest

from tests.scenarios.conftest import ROOT, Replay


def test_unknown_scenario_is_refused_not_substituted(replay, fixtures_dir):
    from fastapi.testclient import TestClient

    from api.main import create_app
    r = replay("A")
    client = TestClient(create_app(r.c))
    resp = client.post("/analyses", json={"scenario": "Z", "mode": "inline"})
    assert resp.status_code == 404 and resp.json()["error"] == "NOT_FOUND"


def test_topology_endpoint_comes_from_the_incident_source(replay):
    """The overview's dependency map is the analysed source's topology plus the stored impact marks."""
    from fastapi.testclient import TestClient

    from api.main import create_app
    r = replay("A")
    client = TestClient(create_app(r.c))
    iid = r.c.service.list_incidents()[-1]["id"]
    body = client.get(f"/incidents/{iid}/topology").json()
    view = client.get(f"/incidents/{iid}").json()
    assert body["available"] is True
    ids = {s["id"] for s in body["services"]}
    for d in body["dependencies"]:
        assert d["from"] in ids and d["to"] in ids  # every edge joins known services
    assert body["entry"] in ids and not any(d["to"] == body["entry"] for d in body["dependencies"])
    assert body["marks"]["affected"] == view["impact"]["affected"]["services"]
    assert set(body["marks"]["failing"]) <= ids
    assert client.get("/incidents/INC-999/topology").status_code == 404


def test_api_replay_queued_then_worker_runs_it(fixtures_dir):
    from fastapi.testclient import TestClient

    from api.main import create_app
    from worker.main import dispatch_once
    r = Replay(fixtures_dir, "E")
    client = TestClient(create_app(r.c))
    before = len(r.c.service.list_incidents())
    resp = client.post("/analyses", json={"scenario": "B", "idempotency_key": "replay-b-1"})
    assert resp.status_code == 202
    assert client.get("/health/worker").json()["queue_depth"] == 1
    assert dispatch_once(r.c) == 1
    assert len(r.c.service.list_incidents()) == before + 1
    ind = client.get(f"/incidents/{r.c.service.list_incidents()[-1]['id']}/indicator", params={"objective": 0.99})
    assert ind.status_code == 200 and ind.json()["evaluation"]["objective"] == 0.99


def test_evidence_links_open_the_specific_records(replay):
    from fastapi.testclient import TestClient

    from api.main import create_app
    r = replay("A")
    client = TestClient(create_app(r.c))
    ev = r.incident["evidence"]
    for kind, expected in (("metric", "MetricSeries"), ("log", "LogLine"), ("span", "TraceSpan")):
        resp = client.get(f"/incidents/{r.iid}/evidence/{ev[kind][0]}")
        assert resp.status_code == 200 and resp.json()["type"] == expected
    commit = r.incident["cause"]["change_event"]
    assert client.get(f"/incidents/{r.iid}/evidence/{commit}").json()["type"] == "ConfigRevision"
    assert client.get(f"/incidents/{r.iid}/evidence/NOPE-1").status_code == 404


def test_every_cited_evidence_id_exists(replay):
    for s in "ABCDEFGH":
        r = replay(s)
        for kind, ids in (r.att or {}).get("evidence", {}).items():
            for i in ids:
                assert r.src.metrics.get(i) is not None, (s, kind, i)


def test_evidence_counts_cover_metric_and_span_for_every_cause(replay):
    for s in "ABCFG":
        r = replay(s)
        assert r.incident["evidence"]["metric"] and r.incident["evidence"]["span"], s


def test_part1_reading_also_runs(replay):
    r = replay("B", "part1")
    assert r.path("request_observations")["error_rate"] > 0.005  # Part I's 0.7 % stable error rate


@pytest.mark.slow
def test_another_seed_reaches_the_same_answers(tmp_path_factory):
    """Judges regenerate fixtures: IDs change, meaning must not."""
    out = tmp_path_factory.mktemp("seed7")
    subprocess.run([sys.executable, str(ROOT / "fixtures" / "make_fixtures.py"), "--seed", "7", "--out", str(out)],
                   check=True, capture_output=True)
    a = Replay(out, "A")
    assert "ATTRIBUTED" in a.statuses() and a.incident["status"] == "AWAITING_APPROVAL"
    assert a.incident["severity"] == "SEV-1"
    assert a.incident["cause"]["object"] == "DestinationRule/ledger-service"
    assert {f["field"].rsplit(".", 1)[-1] for f in a.incident["cause"]["fields"]} == {
        "maxConnections", "http1MaxPendingRequests"}
    b = Replay(out, "B")
    assert b.att["failure_mode"]["code"] == "CANARY" and b.ev["paging_tier"] is None
    assert b.incident["severity"] == "SEV-2"
    g = Replay(out, "G")
    assert g.incident["status"] == "ESCALATED" and g.incident["plan"]["contention"]
