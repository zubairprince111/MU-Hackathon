"""Scenario D (corrected): retries amplified it (checklist 14-D, 4, 6)."""
import pytest

from tests.scenarios.conftest import user_visible

S = "D"


def test_r1_retries_are_not_new_requests(replay):
    r = replay(S)
    rows = r.raw["_rows"]
    retries = [x for x in rows if x["attempt_number"] > 1]
    assert r.exclusion("retry_of_failed")["removed"] == len(retries)
    m = r.path("request_observations")
    assert (m["user_visible_total"], m["user_visible_failed"]) == user_visible(rows)
    assert r.ind["paths_agree"]  # the edge counter counts each user request once


def test_r1_attempt_view_and_amplification_from_both_paths(replay):
    r = replay(S)
    rows = r.raw["_rows"]
    failed_attempts = sum(1 for x in rows if x["outcome"] != "success")
    rq = r.path("request_observations")["retries"]
    assert rq["failed_attempts"] == failed_attempts and rq["total_attempts"] == len(rows)
    assert rq["failed_attempt_rate"] == pytest.approx(0.111, abs=0.002)  # corrected 3,600 / 32,400
    assert rq["attempts_per_failed_request"] == pytest.approx(3.0)
    assert rq["load_amplification"] == pytest.approx(1.08, abs=0.005)
    ms = r.path("metric_series")["retries"]
    assert ms["load_amplification"] == pytest.approx(1.08, abs=0.005)  # upstream_rq_total / (total - retry)
    assert ms["attempts_per_failed_request"] == pytest.approx(3.0)


def test_r1_budget_charged_once_on_the_user_visible_rate(replay):
    r = replay(S)
    _, failed = user_visible(r.raw["_rows"])
    assert r.ev["consumed_failures"] == failed  # not the failed attempts
    assert r.ev["observed_error_rate"] == pytest.approx(0.04, abs=0.002)


def test_r2_upstream_error_cause_beyond_unconfirmed_retry_change_is_an_amplifier(replay):
    r = replay(S)
    assert r.incident["status"] == "NEEDS_REVIEW"
    assert r.att["failure_mode"]["code"] == "UPSTREAM_ERROR"
    assert "unconfirmed" in r.att["reason"]
    assert r.incident["declined"] and r.incident["declined"][0]["missing"]
    amp = r.att["amplifiers"]
    assert amp and "retries.attempts" in amp[0]["field"]
    assert "cause_declined" in r.event_types()


def test_r3_internal_vs_user_rate_side_by_side(replay):
    r = replay(S)
    s = r.impact["internal_vs_user"]
    rows = r.raw["_rows"]
    total, failed = user_visible(rows)
    attempts_failed = sum(1 for x in rows if x["outcome"] != "success")
    assert s["internal_error_rate"] == pytest.approx(attempts_failed / len(rows), abs=1e-6)  # 11.1 %
    assert s["user_visible_error_rate"] == pytest.approx(failed / total)  # 4 %
    assert s["error_rate_ratio"] == pytest.approx(s["internal_error_rate"] / s["user_visible_error_rate"])
    assert s["load_amplification"] == pytest.approx(1.08, abs=0.005)
    assert s["attempts_per_failed_request"] == pytest.approx(3.0)
    assert {c["name"] for c in s["counters"]} >= {"upstream_rq_retry", "upstream_rq_total"}
    assert s["budget_charged"]["failures"] == failed  # charged once, on the user-visible rate


def test_r3_severity_from_impact_not_from_failed_attempts(replay):
    r = replay(S)
    assert r.incident["severity"] == "SEV-2"  # confined to the ledger dependency, below the page threshold
    assert "ledger-service" in r.impact["scope"]["failing_services"]
