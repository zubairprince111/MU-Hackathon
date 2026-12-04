"""Scenario G (corrected): a self-healing controller fights back (checklist 14-G)."""
from tests.scenarios.conftest import not_built

S = "G"


def test_r2_attributed_and_self_heal_reverts_cited_as_evidence(replay):
    r = replay(S)
    assert r.incident["status"] == "ATTRIBUTED"
    assert r.incident["cause"]["object"] == "DestinationRule/ledger-service"
    names = r.metric_names(r.incident["evidence"]["metric"])
    assert any("selfheal" in n for n in names)  # evidence of a second controller acting on the object


def test_r1_flapping_window_still_measured_honestly(replay):
    r = replay(S)
    m = r.path("request_observations")
    assert r.ind["paths_agree"] and 0.007 < m["error_rate"] < 0.142  # between the two flap states


@not_built("R4")
def test_r4_direct_write_refused_two_controllers_escalated(replay):
    assert replay(S).incident["status"] == "ESCALATED"
