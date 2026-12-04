"""Scenario H (corrected): the remediation fails, the service is fully down (checklist 14-H)."""
from tests.scenarios.conftest import not_built

S = "H"


def test_r1_full_outage_pages(replay):
    r = replay(S)
    assert r.ev["paging_tier"] == 1 and r.tier(1)["fires"]


def test_r2_declines_with_missing_evidence_named(replay):
    r = replay(S)
    assert r.incident["status"] == "NEEDS_REVIEW"
    assert r.att["failure_mode"]["code"] == "UH"
    assert "replicas_ready=0" in r.att["reason"]
    assert r.incident["declined"][0]["missing"]
    assert any("maxConnections" in (x.get("field") or "") for x in r.att["ruled_out"])


def test_platform_still_readable(replay):
    r = replay(S)
    assert r.c.service.list_incidents() and r.c.service.history(r.iid)


@not_built("R6")
def test_r6_escalation_with_full_evidence_bundle(replay):
    assert replay(S).incident["status"] == "ESCALATED"
