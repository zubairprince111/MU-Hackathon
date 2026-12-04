"""R3 unit tests (written before core/impact). Synthetic topology and rows: no fixture IDs."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from core.config import BurnTier, DetectionConfig, SeverityConfig, SloSpec
from core.impact import ImpactInput, assess
from core.model import ControlPlaneObject, MetricSeries, RequestObservation, RouteConfig, ServiceInfo, Topology, Window
from core.slo import evaluate_budget, measure_from_requests

T0 = datetime(2026, 1, 1, tzinfo=UTC)
WIN = Window(T0, T0 + timedelta(seconds=300))
SPEC = SloSpec("api", "gw", 0.999, 30, "occurrences", ("canary_route", "mesh_rate_limited", "retry_of_failed"))
LADDER = (BurnTier(1, "1h", "5m", 14.4), BurnTier(2, "6h", "30m", 6.0),
          BurnTier(3, "1d", "2h", 3.0), BurnTier(4, "3d", "6h", 1.0))
DB_HOST = "db.data.svc.cluster.local"
TOPO = Topology(
    services=(ServiceInfo("gw", "gw", "T-EDGE", True), ServiceInfo("api", "api", "T-PAY", True),
              ServiceInfo("db", "db", "T-DATA", True), ServiceInfo("fx", "fx", "T-DATA", True),
              ServiceInfo("batch", "batch", "T-DATA", False)),
    routes=(RouteConfig("/pay", "gw", "api", ("db",)), RouteConfig("/status", "gw", "api", ()),
            RouteConfig("/quote", "gw", "api", ("fx",))),
    dependencies=({"from": "gw", "to": "api", "path": "edge"}, {"from": "api", "to": "db", "path": "edge"},
                  {"from": "api", "to": "fx", "path": "edge"},
                  {"from": "batch", "to": "db", "path": "internal"}),  # reverse direction + same team as db
    canary_routes=(), gitops_applications=(),
    control_plane=(ControlPlaneObject("DestinationRule", "db", "infra/mesh", "dr/db.yaml", "T-DATA", {},
                                      {"app.kubernetes.io/name": "db"}, host=DB_HOST),))
SEV = SeverityConfig(page_tiers=(1, 2), sev1_on_projected_page=True)
DET = DetectionConfig()


def rows(per_route: dict[str, tuple[int, int]], *, canary=(0, 0), shed=0):
    out, i = [], 0
    total = sum(n for n, _ in per_route.values()) + canary[0] + shed

    def add(route, outcome, is_canary=False, rejected=False):
        nonlocal i
        i += 1
        out.append(RequestObservation(f"R{i}", T0 + timedelta(seconds=(i * 299) // total), route, "api", outcome, 1,
                                      is_canary, rejected, 10))
    for route, (n, failed) in per_route.items():
        for k in range(n):
            add(route, "error" if k < failed else "success")
    for k in range(canary[0]):
        add("/pay", "error" if k < canary[1] else "success", is_canary=True)
    for _ in range(shed):
        add("/pay", "error", rejected=True)
    return out


def run(per_route, mode="UPSTREAM_ERROR", hosts=(DB_HOST,), *, decision="declined", scope=None, metrics=(),
        canary=(0, 0), shed=0, sev=SEV, canary_routes=()):
    m = measure_from_requests(rows(per_route, canary=canary, shed=shed), SPEC, WIN, canary_routes)
    ev = evaluate_budget(m, SPEC.objective, SPEC.window_days, LADDER)
    att = {"decision": decision, "failure_mode": {"code": mode, "failing_hosts": list(hosts)}, "scope": scope or {}}
    return assess(ImpactInput(spec=SPEC, measurement=m, evaluation=ev, attribution=att, topology=TOPO,
                              metrics=tuple(metrics), severity=sev, detection=DET))


def test_by_route_counts_come_from_the_request_rows():
    m = measure_from_requests(rows({"/pay": (100, 10), "/status": (50, 0)}), SPEC, WIN)
    assert m.extra["by_route"]["/pay"] == {"requests": 100, "failed": 10, "error_rate": 0.1}
    assert m.extra["by_route"]["/status"]["failed"] == 0


def test_blast_radius_follows_the_dependency_path_only():
    im = run({"/pay": (1000, 3), "/status": (1000, 0), "/quote": (1000, 0)})
    assert im.affected["services"] == ["gw", "api", "db"]
    assert [r["route"] for r in im.affected["routes"]] == ["/pay"]
    assert im.affected["routes"][0]["requests"] == 1000 and im.affected["routes"][0]["failed"] == 3
    assert im.affected["user_visible"] == {"requests": 3000, "failed": 3, "error_rate": pytest.approx(0.001)}
    # batch shares db's team and calls db (dependency in the other direction): never widened into the radius
    assert "batch" not in im.affected["services"] and "fx" not in im.affected["services"]
    assert any(x["service"] == "batch" for x in im.not_widened)


def test_sev2_for_user_impact_confined_to_one_dependency_below_page():
    im = run({"/pay": (1000, 30), "/status": (1000, 0), "/quote": (1000, 0)})  # 1 % -> 10x, below 14.4x
    assert im.severity["level"] == "SEV-2"
    assert "db" in im.severity["reason"] and "/pay" in im.severity["reason"]


def test_sev1_when_a_paging_tier_fires_with_the_threshold_shown():
    im = run({"/pay": (1000, 900), "/status": (1000, 900), "/quote": (1000, 900)}, sev=replace(
        SEV, sev1_on_projected_page=False))
    # 90 % failing for 5 min: 1h burn under a clean prior = 900 * 5/60 = 75x > 14.4x
    assert im.severity["level"] == "SEV-1"
    assert im.severity["threshold"]["tier"] == 1 and im.severity["threshold"]["factor"] == 14.4
    assert "14.4" in im.severity["reason"]


def test_sev1_on_projected_page_is_explicit_and_configurable():
    heavy = {"/pay": (1000, 426), "/status": (1000, 0), "/quote": (1000, 0)}  # 14.2 %: short 142x, long 11.8x
    im = run(heavy)
    assert im.severity["level"] == "SEV-1" and im.severity["rule"] == "projected_page"
    assert im.severity["threshold"]["minutes_to_page"] == pytest.approx(1.08, abs=0.01)
    off = run(heavy, sev=replace(SEV, sev1_on_projected_page=False))
    assert off.severity["level"] != "SEV-1"


def test_canary_failure_is_sev2_confined_to_the_canary():
    im = run({"/pay": (900, 0), "/status": (900, 1), "/quote": (900, 0)}, mode="CANARY", hosts=(),
             canary=(300, 300), canary_routes=({"rollout": "Rollout/api", "active": True},))
    assert im.severity["level"] == "SEV-2" and im.scope["kind"] == "canary"
    assert im.affected["canary"]["failed"] == 300


def test_one_crashed_pod_is_sev2_with_the_pod_named_not_the_service():
    im = run({"/pay": (1000, 0), "/status": (1000, 0)}, mode="POD", hosts=(),
             scope={"pod": "api-7f-x2", "reason": "CrashLoopBackOff", "deployment": "api", "ready": 5, "desired": 6})
    assert im.severity["level"] == "SEV-2"
    assert "api-7f-x2" in im.severity["reason"] and im.scope == {**im.scope, "kind": "pod", "pod": "api-7f-x2"}
    assert im.affected["services"] == [] and im.affected["routes"] == []


def test_shedding_without_user_visible_failures_is_sev3_with_the_shed_rate_shown():
    im = run({"/pay": (700, 0), "/status": (700, 1)}, mode="RL", hosts=(), decision="attributed", shed=600)
    assert im.severity["level"] == "SEV-3"
    assert "shed" in im.severity["reason"] and "30.0%" in im.severity["reason"]


def test_user_impact_without_any_classification_is_unattributed():
    im = run({"/pay": (1000, 30), "/status": (1000, 30)}, mode="UNKNOWN", hosts=())
    assert im.severity["level"] == "UNATTRIBUTED"


def test_internal_vs_user_side_by_side_with_amplification_from_counters():
    def ms(i, name, v):
        return MetricSeries(i, name, {"source_workload": "api"}, WIN.start, WIN.end, v)
    counters = (ms("M1", "upstream_rq_total", 32400), ms("M2", "upstream_rq_retry", 2400),
                ms("M3", "upstream_rq_5xx", 3600))
    im = run({"/pay": (30000, 1200)}, metrics=counters)
    s = im.internal_vs_user
    assert s["internal_error_rate"] == pytest.approx(3600 / 32400)
    assert s["user_visible_error_rate"] == pytest.approx(0.04)
    assert s["error_rate_ratio"] == pytest.approx((3600 / 32400) / 0.04)
    assert s["load_amplification"] == pytest.approx(32400 / 30000)
    assert s["attempts_per_failed_request"] == pytest.approx(3.0)
    assert {c["id"] for c in s["counters"]} == {"M1", "M2", "M3"}
    assert s["budget_charged"]["failures"] == 1200  # once, on the user-visible rate


def test_loud_internal_service_never_raises_severity():
    noisy = tuple(MetricSeries(f"L{i}", "http_requests_errors_total", {"service": "batch", "reporter": "batch"},
                               WIN.start, WIN.end, 300) for i in range(3))
    im = run({"/pay": (1000, 0), "/status": (1000, 0)}, mode="UNKNOWN", hosts=(), metrics=noisy)
    assert im.severity["level"] == "SEV-3"
