"""Scenario F (corrected): a human just changed it, with an emergency commit (checklist 14-F, 7)."""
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


def test_r4_rollback_proposed_not_executed_hold_names_human_and_age(replay):
    r = replay(S)
    assert r.incident["status"] == "AWAITING_APPROVAL"
    assert "action_executed" not in r.event_types()
    emergency = next(x for x in r.raw["config_revisions"] if x.get("is_emergency"))
    git = r.actions("roll_back", "git")[0]
    recency = r.guard(git, "human_recency")
    assert recency["verdict"] == "HOLD_FOR_APPROVAL"
    assert recency["detail"]["human"] == emergency["author"] and round(recency["detail"]["age_minutes"]) == 22
    assert r.guard(git, "emergency_pattern")["verdict"] == "HOLD_FOR_APPROVAL"
    # the audit trail carries the principal, the age and the reason for not acting automatically
    asked = next(e for e in r.history if e["event_type"] == "approval_requested")
    assert emergency["author"] in asked["note"] and "22 min" in asked["note"]


def test_r4_held_actions_never_run_without_approval(replay):
    r = replay(S)
    assert all(a["requires_approval"] or a["final"] == "REFUSE" for a in r.actions())
