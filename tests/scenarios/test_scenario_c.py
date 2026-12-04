"""Scenario C (corrected): the mesh is shedding (checklist 14-C, 4, 5)."""
import pytest

from tests.scenarios.conftest import user_visible

S = "C"


def test_r1_shed_requests_excluded_counted_and_rate_shown(replay):
    r = replay(S)
    rows = r.raw["_rows"]
    shed = sum(1 for x in rows if x["mesh_rejected"])
    e = r.exclusion("mesh_rate_limited")
    assert e["removed"] == shed and shed == pytest.approx(0.3 * len(rows), rel=0.05)
    m = r.path("request_observations")
    assert m["shed"]["requests"] == shed and m["shed"]["rate"] == pytest.approx(shed / len(rows))
    assert (m["user_visible_total"], m["user_visible_failed"]) == user_visible(rows)
    assert m["error_rate"] < 0.001  # user error rate reported separately from shedding


def test_r1_metric_path_uses_the_limiter_counter_not_429(replay):
    r = replay(S)
    e = r.exclusion("mesh_rate_limited", "metric_series")
    assert "envoy_http_local_rate_limited" in e["explanation"]
    assert r.ind["paths_agree"]


def test_r2_attributed_to_the_rate_limit_change(replay):
    r = replay(S)
    assert r.att["failure_mode"]["code"] == "RL"
    cause = r.incident["cause"]
    assert cause["object"].startswith("EnvoyFilter/") and "token_bucket" in cause["field"]
    assert float(cause["current_value"]) < float(cause["previous_value"])
    assert "envoy_http_local_rate_limited" in r.metric_names(r.incident["evidence"]["metric"])
    assert any(a["kind"] == "load_shedding" for a in r.incident["anomalies"])


def test_r3_severity_not_from_shed_volume(replay):
    r = replay(S)
    assert r.incident["severity"] in ("SEV-2", "SEV-3")
    shed = r.path("request_observations")["shed"]
    assert f"{shed['rate']:.1%}" in r.incident["severity_reason"]  # shed pain still stated, not hidden
