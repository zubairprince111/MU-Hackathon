"""Scenario G (corrected): a self-healing controller fights back (checklist 14-G)."""
S = "G"


def test_r2_attributed_and_self_heal_reverts_cited_as_evidence(replay):
    r = replay(S)
    assert "ATTRIBUTED" in r.statuses()
    assert r.incident["cause"]["object"] == "DestinationRule/ledger-service"
    names = r.metric_names(r.incident["evidence"]["metric"])
    assert any("selfheal" in n for n in names)  # evidence of a second controller acting on the object


def test_r1_flapping_window_still_measured_honestly(replay):
    r = replay(S)
    m = r.path("request_observations")
    assert r.ind["paths_agree"] and 0.007 < m["error_rate"] < 0.142  # between the two flap states


def test_r4_direct_write_refused_two_controllers_escalated(replay):
    r = replay(S)
    assert r.incident["status"] == "ESCALATED"
    assert r.statuses()[-2:] == ["PLANNING", "ESCALATED"]
    app = next(a for c in r.raw["topology"]["controllers"] for a in c["applications"] if a["self_heal"])
    direct = r.actions("roll_back", "direct")[0]
    own = r.guard(direct, "self_heal_ownership")
    assert own["verdict"] == "REFUSE" and app["name"] in own["reason"] and "self-heal" in own["reason"]
    # the evidence that two controllers contend for the same object
    contention = r.incident["plan"]["contention"]
    assert contention["object"] == r.incident["cause"]["object"]
    assert any("selfheal" in r.record(i).name for i in contention["evidence"])
    esc = r.incident["escalations"][-1]
    assert "two controllers" in esc["reason"]
    # fix through Git, not out of band: the Git revert stays the recommended path for the human
    assert r.actions("roll_back", "git")[0]["final"] != "REFUSE"
    assert "approval_requested" not in r.event_types()  # nothing is queued for approval while escalated
