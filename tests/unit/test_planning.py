"""R4 unit tests (written before core/planning). Synthetic objects, people and times: no fixture IDs."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from core.model import (
    ChangeEvent,
    ConfigRevision,
    ControlPlaneObject,
    GitOpsApplication,
    MetricSeries,
    RouteConfig,
    ServiceInfo,
    Topology,
)
from core.planning import GUARD_ORDER, LADDER, PlanInput, SafetyContext, default_chain, plan

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
HOST = "db.data.svc.cluster.local"
DR = ControlPlaneObject("DestinationRule", "db", "infra/mesh", "dr/db.yaml", "T-DATA",
                        {"trafficPolicy.connectionPool.tcp.maxConnections": "5"},
                        {"app.kubernetes.io/name": "db"}, host=HOST)
APP = GitOpsApplication("mesh-app", "infra/mesh", auto_sync=True, self_heal=False, sync_interval_s=180,
                        self_heal_revert_s=30)
TOPO = Topology(
    services=(ServiceInfo("gw", "gw", "T-EDGE", True), ServiceInfo("api", "api", "T-PAY", True),
              ServiceInfo("db", "db", "T-DATA", True), ServiceInfo("batch", "batch", "T-DATA", False)),
    routes=(RouteConfig("/pay", "gw", "api", ("db",)),),
    dependencies=({"from": "gw", "to": "api"}, {"from": "api", "to": "db"}, {"from": "batch", "to": "db"}),
    canary_routes=(), control_plane=(DR,), gitops_applications=(APP,), controller_name="argo")


def rev(minutes_ago, *, author="someone@example.com", message="cap pool", emergency=False, field=None,
        prev="50", cur="5", sha="c0ffee1"):
    t = NOW - timedelta(minutes=minutes_ago)
    return ConfigRevision(f"R-{minutes_ago}", "infra/mesh", "dr/db.yaml", "DestinationRule", "db",
                          field or "trafficPolicy.connectionPool.tcp.maxConnections", prev, cur, sha, author, t,
                          message, emergency, merged_at=t + timedelta(seconds=30), merged_by=author,
                          synced_at=t + timedelta(minutes=1), synced_by="system:serviceaccount:argo:ctrl")


def cause_of(r: ConfigRevision):
    return {"object": r.object_ref, "change_event": r.commit_sha, "repository": r.repository, "path": r.path,
            "fields": [{"field": r.field, "previous_value": r.previous_value, "current_value": r.current_value,
                        "revision": r.id}],
            "field": r.field, "previous_value": r.previous_value, "current_value": r.current_value}


IMPACT = {"affected": {"services": ["gw", "api", "db"], "routes": [{"route": "/pay"}]}, "scope": {"kind": "dependency"}}


def inp(r, *, mode="UO", topo=TOPO, metrics=(), events=(), autonomy="L2", allow=("circuit_break",), extra_revs=()):
    return PlanInput(incident_id="INC-T", cause=cause_of(r), failure_mode=mode, impact=IMPACT, topology=topo,
                     revisions=(r, *extra_revs), change_events=tuple(events), metrics=tuple(metrics),
                     evidence={"metric": ["M1"], "log": ["L1"], "span": ["S1"]},
                     ctx=SafetyContext(now=NOW, human_recency_minutes=30, emergency_pattern=r"^EMERGENCY-",
                                       autonomy=autonomy, l3_allowlist=allow,
                                       contention_signals=("argocd_app_selfheal_reverts_total",)))


def by_action(p, name, path=None):
    return next(a for a in p.actions if a["action"] == name and (path is None or a["path"] == path))


def verdict(a, guard):
    return next(v for v in a["guards"] if v["guard"] == guard)


def test_chain_order_is_fixed_and_every_decision_names_its_guard():
    assert GUARD_ORDER == ("human_recency", "emergency_pattern", "self_heal_ownership", "sync_window",
                           "idempotency", "blast_radius", "autonomy_level", "approval")
    assert [g.name for g in default_chain().guards] == list(GUARD_ORDER)
    p = plan(inp(rev(120)))
    for a in p.actions:
        assert [v["guard"] for v in a["guards"]] == list(GUARD_ORDER)
        assert all(v["verdict"] in ("ALLOW", "HOLD_FOR_APPROVAL", "REFUSE") and v["reason"] for v in a["guards"])


def test_ladder_is_ordered_least_to_most_invasive_and_never_starts_with_restart():
    assert [x for x in LADDER] == ["retry_with_backoff", "refresh", "circuit_break", "fall_back", "roll_back",
                                   "quarantine", "escalate"]
    p = plan(inp(rev(120)))
    assert [x["level"] for x in p.ladder] == list(LADDER)
    assert all(x["why"] for x in p.ladder)  # every rung says why it applies or not
    assert "restart" not in " ".join(a["action"] for a in p.actions)
    levels = [LADDER.index(a["ladder_level"]) for a in p.actions]
    assert levels == sorted(levels)


def test_every_action_carries_idempotency_reversibility_and_blast_radius():
    for a in plan(inp(rev(120))).actions:
        assert a["idempotency"] in ("idempotent", "non-idempotent", "irreversible")
        assert a["reversibility"]["assessment"] and isinstance(a["reversibility"]["reversible"], bool)
        assert "services" in a["blast_radius"]


def test_git_rollback_always_needs_approval_even_at_l3():
    p = plan(inp(rev(120), autonomy="L3", allow=("roll_back", "circuit_break")))
    git = by_action(p, "roll_back", "git")
    assert git["requires_approval"] and verdict(git, "approval")["verdict"] == "HOLD_FOR_APPROVAL"
    assert git["changes"] == [{"field": "trafficPolicy.connectionPool.tcp.maxConnections", "from": "5", "to": "50"}]
    assert p.next_status == "AWAITING_APPROVAL"


def test_direct_write_to_a_gitops_owned_object_is_refused_naming_the_controller():
    p = plan(inp(rev(120)))
    direct = by_action(p, "roll_back", "direct")
    v = verdict(direct, "self_heal_ownership")
    assert v["verdict"] == "REFUSE" and "mesh-app" in v["reason"] and direct["final"] == "REFUSE"
    assert verdict(by_action(p, "roll_back", "git"), "self_heal_ownership")["verdict"] == "ALLOW"


def test_recent_human_change_holds_and_names_the_human_and_age():
    p = plan(inp(rev(22, author="mitu@example.com")))
    v = verdict(by_action(p, "roll_back", "git"), "human_recency")
    assert v["verdict"] == "HOLD_FOR_APPROVAL"
    assert "mitu@example.com" in v["reason"] and "22 min" in v["reason"]
    assert v["detail"]["human"] == "mitu@example.com" and v["detail"]["age_minutes"] == 22
    old = plan(inp(rev(45)))
    assert verdict(by_action(old, "roll_back", "git"), "human_recency")["verdict"] == "ALLOW"


def test_bot_and_service_account_changes_are_not_human():
    p = plan(inp(rev(5, author="renovate[bot]")))
    assert verdict(by_action(p, "roll_back", "git"), "human_recency")["verdict"] == "ALLOW"


def test_emergency_pattern_holds_but_hotfix_word_does_not():
    p = plan(inp(rev(200, message="EMERGENCY-7: cap pool")))
    assert verdict(by_action(p, "roll_back", "git"), "emergency_pattern")["verdict"] == "HOLD_FOR_APPROVAL"
    p = plan(inp(rev(200, message="hotfix: cap pool")))
    assert verdict(by_action(p, "roll_back", "git"), "emergency_pattern")["verdict"] == "ALLOW"


def test_human_audit_event_on_the_object_also_counts():
    ev = ChangeEvent("AUD-1", "k8s_audit", NOW - timedelta(minutes=3), "ops@example.com", "human", "patch",
                     {"resource": "destinationrules", "name": "db"})
    p = plan(inp(rev(300), events=[ev]))
    v = verdict(by_action(p, "roll_back", "git"), "human_recency")
    assert v["verdict"] == "HOLD_FOR_APPROVAL" and "ops@example.com" in v["reason"]


def test_blast_radius_beyond_the_incident_holds_with_the_services_named():
    a = by_action(plan(inp(rev(300))), "roll_back", "git")
    v = verdict(a, "blast_radius")
    assert v["verdict"] == "HOLD_FOR_APPROVAL" and "batch" in v["reason"]


def test_autonomy_levels():
    r = rev(300)
    assert verdict(by_action(plan(inp(r, autonomy="L0")), "roll_back", "git"), "autonomy_level")["verdict"] == "REFUSE"
    assert verdict(by_action(plan(inp(r, autonomy="L1")), "roll_back", "git"),
                   "autonomy_level")["verdict"] == "HOLD_FOR_APPROVAL"
    assert verdict(by_action(plan(inp(r, autonomy="L2")), "roll_back", "git"),
                   "autonomy_level")["verdict"] == "HOLD_FOR_APPROVAL"


def test_l2_vs_l3_on_an_allowlisted_route_circuit_breaker():
    r = rev(300)
    l3 = by_action(plan(inp(r, mode="UH", autonomy="L3")), "circuit_break")
    assert l3["idempotency"] == "idempotent" and l3["reversibility"]["reversible"]
    assert verdict(l3, "autonomy_level")["verdict"] == "ALLOW" and l3["final"] == "ALLOW"
    l2 = by_action(plan(inp(r, mode="UH", autonomy="L2")), "circuit_break")
    assert l2["final"] == "HOLD_FOR_APPROVAL" and l2["requires_approval"]
    not_listed = by_action(plan(inp(r, mode="UH", autonomy="L3", allow=())), "circuit_break")
    assert verdict(not_listed, "autonomy_level")["verdict"] == "HOLD_FOR_APPROVAL"


def test_circuit_break_is_not_offered_for_pool_overflow():
    p = plan(inp(rev(300), mode="UO"))
    rung = next(x for x in p.ladder if x["level"] == "circuit_break")
    assert not rung["applicable"] and "circuit breaker" in rung["why"]


def test_self_heal_contention_escalates_with_the_evidence():
    topo = replace(TOPO, gitops_applications=(replace(APP, self_heal=True),))
    reverts = MetricSeries("M-SH", "argocd_app_selfheal_reverts_total", {"resource": DR.ref, "name": "mesh-app"},
                           NOW - timedelta(minutes=5), NOW, 4)
    p = plan(inp(rev(300), topo=topo, metrics=[reverts]))
    assert p.next_status == "ESCALATED"
    assert p.contention and p.contention["evidence"] == ["M-SH"] and "mesh-app" in p.contention["reason"]
    assert by_action(p, "roll_back", "git")["final"] != "REFUSE"  # the Git path stays the recommended route
    direct = by_action(p, "roll_back", "direct")
    assert "30 s" in verdict(direct, "self_heal_ownership")["reason"]


def test_sync_window_holds_until_it_opens():
    win = {"kind": "deny", "start": (NOW - timedelta(minutes=10)).isoformat(),
           "end": (NOW + timedelta(minutes=50)).isoformat()}
    topo = replace(TOPO, gitops_applications=(replace(APP, sync_windows=(win,)),))
    v = verdict(by_action(plan(inp(rev(300), topo=topo)), "roll_back", "git"), "sync_window")
    assert v["verdict"] == "HOLD_FOR_APPROVAL" and "until" in v["reason"]


def test_non_idempotent_or_irreversible_is_held_with_the_reason():
    from core.planning.guards import Idempotency
    g = Idempotency()
    v, reason, _ = g.check({"idempotency": "non-idempotent",
                            "reversibility": {"reversible": True, "assessment": "x"}}, None)
    assert v == "HOLD_FOR_APPROVAL" and "non-idempotent" in reason and "approval" in reason
    v, reason, _ = g.check({"idempotency": "idempotent", "reversibility": {"reversible": False, "assessment": "x"}},
                           None)
    assert v == "HOLD_FOR_APPROVAL" and "NOT reversible" in reason


def test_a_new_guard_is_added_without_changing_existing_ones():
    class FreezeGuard:
        name = "change_freeze"

        def check(self, action, inp):
            return ("HOLD_FOR_APPROVAL", "change freeze in force", {})
    chain = default_chain()
    extended = chain.with_guard(FreezeGuard())
    assert [g.name for g in extended.guards] == [*GUARD_ORDER, "change_freeze"]
    assert [g.name for g in chain.guards] == list(GUARD_ORDER)  # original untouched
