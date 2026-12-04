"""Scenario A (corrected): the connection pool collapsed (checklist 14-A, 4, 5)."""
import pytest

from core.application import recompute
from tests.scenarios.conftest import user_visible

S = "A"


def test_r1_edge_sli_from_both_paths(replay):
    r = replay(S)
    total, failed = user_visible(r.raw["_rows"])
    req, met = r.path("request_observations"), r.path("metric_series")
    assert (req["user_visible_total"], req["user_visible_failed"]) == (total, failed)
    assert (met["user_visible_total"], met["user_visible_failed"]) == (total, failed)
    assert r.ind["paths_agree"]
    assert req["error_rate"] == pytest.approx(0.142, abs=0.002)
    for rule in ("canary_route", "mesh_rate_limited", "retry_of_failed"):
        e = r.exclusion(rule)
        assert e["removed"] == 0 and e["explanation"]  # every rule shows itself, even at zero


def test_r1_two_window_burn_with_stated_assumption(replay):
    r = replay(S)
    assert r.ev["single_window_burn"] == pytest.approx(142, rel=0.02)
    t1 = r.tier(1)
    assert t1["short_burn"] == pytest.approx(142, rel=0.02)
    assert t1["long_burn"] == pytest.approx(11.8, abs=0.2) and not t1["fires"]
    assert "clean" in t1["long_basis"] and "clean" in r.ev["assumption"]
    assert [t["tier"] for t in r.ev["tiers"]] == [1, 2, 3, 4] and all(t["reason"] for t in r.ev["tiers"])
    assert r.ev["minutes_to_page"] == pytest.approx(1.1, abs=0.2)
    assert r.ev["consumed_fraction"] == pytest.approx(0.0164, abs=0.0005)
    assert r.ev["allowed_failures"] == pytest.approx(259_200, rel=0.01)


def test_r1_objective_change_recomputes_from_stored_data(replay):
    r = replay(S)
    slo = r.c.current_slo()
    spec = slo.for_service(r.incident["service"])
    a = recompute(r.ind, slo, spec, objective=0.999)
    b = recompute(r.ind, slo, spec, objective=0.99)
    assert a["measured_sli"] == b["measured_sli"]
    assert a["evaluation"]["single_window_burn"] == pytest.approx(10 * b["evaluation"]["single_window_burn"])
    assert b["evaluation"]["allowed_failures"] == pytest.approx(10 * a["evaluation"]["allowed_failures"])
    assert b["recomputed_from"].startswith("stored")


def test_r2_cause_is_both_fields_of_one_commit_with_uo_mechanism(replay):
    r = replay(S)
    assert "ATTRIBUTED" in r.statuses()
    cause = r.incident["cause"]
    assert cause["object"] == "DestinationRule/ledger-service"
    fields = {f["field"].rsplit(".", 1)[-1]: f for f in cause["fields"]}
    assert set(fields) == {"maxConnections", "http1MaxPendingRequests"}
    assert fields["maxConnections"]["previous_value"] == "200" and fields["maxConnections"]["current_value"] == "20"
    assert float(fields["http1MaxPendingRequests"]["current_value"]) < float(
        fields["http1MaxPendingRequests"]["previous_value"])
    assert fields["http1MaxPendingRequests"]["strength"] == "direct"  # produces the fast 503s
    assert fields["maxConnections"]["strength"] == "contributing"  # queues first
    revs = {x.id: x for x in r.src.changes.revisions()}
    assert len({revs[f["revision"]].commit_sha for f in cause["fields"]}) == 1  # same commit
    assert r.att["failure_mode"]["code"] == "UO"


def test_r2_evidence_metric_log_span_and_distinguishing_counters(replay):
    r = replay(S)
    ev = r.incident["evidence"]
    names = r.metric_names(ev["metric"])
    assert {"upstream_rq_pending_overflow", "upstream_cx_overflow"} <= names
    assert ev["log"] and ev["span"]
    assert all(r.src.metrics.get(i) is not None for k in ev for i in ev[k])  # every cited ID exists
    why = " ".join(x["why"] for x in r.incident["ruled_out"])
    assert "outlier_detection_ejections_active" in why  # pool overflow vs upstream down


def test_r2_ruled_out_includes_the_look_alike_object(replay):
    r = replay(S)
    alts = " ".join(x["alternative"] for x in r.incident["ruled_out"])
    assert "fx-rates-cache" in alts and "not on the failing path" in " ".join(
        x["why"] for x in r.incident["ruled_out"])


def test_r2_missing_server_span_recorded_with_competing_explanations(replay):
    r = replay(S)
    gaps = r.att["missing_span_analysis"]
    assert gaps and gaps[0]["owner"] == "payments-api"
    alts = " ".join(gaps[0]["alternatives"])
    assert "sampling" in alts and "propagation" in alts
    assert "does not prove" in gaps[0]["conclusion"]


def test_r2_hotfix_is_a_hint_not_an_emergency(replay):
    reading = replay(S).incident["cause"]["emergency_reading"]
    assert reading["is_emergency"] is False and reading["message_hint"] == "hotfix"


def test_history_records_the_pipeline(replay):
    types = replay(S).event_types()
    for t in ("incident_detected", "indicator_computed", "cause_attributed"):
        assert t in types


def test_r3_sev1_with_threshold_shown(replay):
    r = replay(S)
    assert r.incident["severity"] == "SEV-1"
    sev = r.impact["severity"]
    t1 = r.tier(1)
    assert sev["threshold"]["factor"] == t1["factor"] and str(t1["factor"]) in r.incident["severity_reason"]
    # under the stated clean prior no tier fires yet: SEV-1 is the explicit, configurable "projected page"
    assert sev["rule"] == "projected_page" and sev["threshold"]["minutes_to_page"] == pytest.approx(
        r.ev["minutes_to_page"], abs=0.05)


def test_r3_blast_radius_follows_the_dependency_path_only(replay):
    r = replay(S)
    aff = r.impact["affected"]
    assert aff["services"][0] == "gateway-edge" and aff["services"][-1] == "ledger-service"
    topo = r.raw["topology"]
    ledger_routes = {x["route"] for x in topo["routes"] if "ledger-service" in x["upstreams"]}
    assert {x["route"] for x in aff["routes"]} == ledger_routes
    assert sum(x["failed"] for x in aff["routes"]) == aff["user_visible"]["failed"]
    reverse = {d["from"] for d in topo["dependencies"] if d["to"] == "ledger-service"} - set(aff["services"])
    assert reverse and reverse <= {x["service"] for x in r.impact["not_widened"]}  # never widened


def test_r4_plan_rolls_back_through_git_held_for_approval(replay):
    r = replay(S)
    assert r.incident["status"] == "AWAITING_APPROVAL"
    plan = r.incident["plan"]
    assert [x["level"] for x in plan["ladder"]][0] == "retry_with_backoff" and plan["ladder"][-1]["level"] == "escalate"
    git = r.actions("roll_back", "git")[0]
    cause = {f["field"]: f for f in r.incident["cause"]["fields"]}
    assert {c["field"]: (c["from"], c["to"]) for c in git["changes"]} == {
        k: (v["current_value"], v["previous_value"]) for k, v in cause.items()}
    assert git["requires_approval"] and r.guard(git, "approval")["verdict"] == "HOLD_FOR_APPROVAL"
    for a in r.actions():
        assert a["idempotency"] and a["reversibility"]["assessment"] and "services" in a["blast_radius"]
    direct = r.actions("roll_back", "direct")[0]
    assert direct["state"] == "refused" and r.guard(direct, "self_heal_ownership")["verdict"] == "REFUSE"
    assert {"plan_proposed", "approval_requested", "action_refused"} <= set(r.event_types())
