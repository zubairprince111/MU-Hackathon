"""Scenario E (corrected): one pod crashed (checklist 14-E, 6)."""
S = "E"


def test_incident_opened_for_the_pod_with_no_budget_burn(replay):
    r = replay(S)
    assert r.iid is not None
    assert any(a["kind"] == "pod_unhealthy" for a in r.incident["anomalies"])
    assert r.ev["consumed_failures"] == 0 and r.ev["paging_tier"] is None


def test_pod_named_service_not_named_as_cause(replay):
    r = replay(S)
    crashing = next(m for m in r.raw["metric_series"] if m["name"] == "kube_pod_container_status_waiting_reason")
    assert r.att["scope"]["pod"] == crashing["labels"]["pod"]
    assert r.incident["cause"] is None and r.incident["status"] == "NEEDS_REVIEW"
    assert "not the cause" in r.att["reason"]
    assert any("failing for users" in x["alternative"] for x in r.att["ruled_out"])


def test_r3_sev2_pod_named_blast_radius_one_replica(replay):
    r = replay(S)
    pod = r.att["scope"]["pod"]
    assert r.incident["severity"] == "SEV-2" and pod in r.incident["severity_reason"]
    assert r.impact["scope"]["kind"] == "pod" and r.impact["affected"]["services"] == []
    assert not any(t["fires"] for t in r.ev["tiers"])  # a SEV-2 that does not page
