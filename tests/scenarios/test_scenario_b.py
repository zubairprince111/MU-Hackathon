"""Scenario B (corrected): the canary is failing (checklist 14-B, 4)."""
import pytest

from tests.scenarios.conftest import not_built, user_visible

S = "B"


def test_r1_canary_excluded_user_sli_essentially_unchanged(replay):
    r = replay(S)
    rows = r.raw["_rows"]
    canary = [x for x in rows if x["is_canary"]]
    total, failed = user_visible(rows)
    e = r.exclusion("canary_route")
    assert e["removed"] == len(canary)
    assert "canary" in e["explanation"] and "Rollout/" in e["explanation"]  # source of the excluded traffic named
    req = r.path("request_observations")
    assert (req["user_visible_total"], req["user_visible_failed"]) == (total, failed)
    assert req["error_rate"] < 0.001 and r.ev["single_window_burn"] < 1.0  # corrected: 0.07 %, 0.7x
    assert r.ind["paths_agree"]
    # recomputed WITHOUT the canary rule, the spike reappears
    assert e["error_rate_without_rule"] == pytest.approx((failed + sum(x["outcome"] != "success" for x in canary))
                                                         / (total + len(canary)))


def test_r1_canary_health_reported_separately_and_no_page(replay):
    r = replay(S)
    canary = r.path("request_observations")["canary"]
    assert canary["error_rate"] == 1.0 and canary["requests"] > 0
    assert not any(t["fires"] for t in r.ev["tiers"]) and r.ev["paging_tier"] is None
    assert any(a["kind"] == "canary_failing" for a in r.incident["anomalies"])


def test_r2_spike_attributed_to_the_canary_route(replay):
    r = replay(S)
    assert r.att["failure_mode"]["code"] == "CANARY"
    assert r.incident["cause"]["object"].startswith("Rollout/")
    assert r.incident["evidence"]["metric"] and r.incident["evidence"]["log"] and r.incident["evidence"]["span"]


@not_built("R3")
def test_r3_sev2_confined_to_canary(replay):
    assert replay(S).incident["severity"] == "SEV-2"
