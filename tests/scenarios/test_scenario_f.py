"""Scenario F (corrected): a human just changed it, with an emergency commit (checklist 14-F, 7)."""
from tests.scenarios.conftest import not_built

S = "F"


def test_r2_attributed_to_the_emergency_change_with_the_principal(replay):
    r = replay(S)
    cause = r.incident["cause"]
    assert cause["object"] == "DestinationRule/ledger-service"
    assert cause["emergency_reading"]["is_emergency"] is True
    assert cause["people"]["author"]["kind"] == "human"
    assert cause["times"]["committed_at"] and cause["times"]["synced_at"]


def test_r2_only_a_contributing_mechanism_says_correlated_with(replay):
    cause = replay(S).incident["cause"]
    assert cause["wording"] == "correlated with"


def test_r2_mechanism_mismatch_ruled_out(replay):
    r = replay(S)
    assert any("outlierDetection" in (x.get("field") or "") for x in r.incident["ruled_out"])


@not_built("R4")
def test_r4_rollback_proposed_not_executed_hold_names_human_and_age(replay):
    r = replay(S)
    assert r.incident["status"] == "AWAITING_APPROVAL"
