"""R1 unit tests (written before core/slo). Synthetic data only: no fixture IDs."""
from datetime import UTC, datetime, timedelta

import pytest

from core.config import BurnTier, SloSpec
from core.model import MetricSeries, RequestObservation, Window
from core.slo import evaluate_budget, measure_from_metrics, measure_from_requests, parse_duration

T0 = datetime(2026, 1, 1, tzinfo=UTC)
WIN = Window(T0, T0 + timedelta(seconds=300))
SPEC = SloSpec("svc", "edge", 0.999, 30, "occurrences", ("canary_route", "mesh_rate_limited", "retry_of_failed"))
LADDER = (BurnTier(1, "1h", "5m", 14.4), BurnTier(2, "6h", "30m", 6.0),
          BurnTier(3, "1d", "2h", 3.0), BurnTier(4, "3d", "6h", 1.0))


def rows(n, *, fail=0, canary=0, canary_fail=0, shed=0, retry_fail=0, service="svc"):
    out, i = [], 0

    def add(outcome, attempt=1, is_canary=False, rejected=False):
        nonlocal i
        i += 1
        out.append(RequestObservation(f"REQ-{i:05d}", T0 + timedelta(seconds=(i * 300) // (n + 1)), "/r", service,
                                      outcome, attempt, is_canary, rejected, 10))
    for k in range(n):
        add("error" if k < fail else "success")
    for k in range(canary):
        add("error" if k < canary_fail else "success", is_canary=True)
    for _ in range(shed):
        add("error", rejected=True)
    for k in range(retry_fail):
        add("error", attempt=2 + k % 2)
    return out


def test_parse_duration():
    assert parse_duration("5m") == 300 and parse_duration("1h") == 3600 and parse_duration("3d") == 259200
    with pytest.raises(ValueError):
        parse_duration("5 minutes")


def test_plain_sli_and_burn():
    m = measure_from_requests(rows(1000, fail=10), SPEC, WIN)
    assert m.user_visible_total == 1000 and m.user_visible_failed == 10
    assert m.sli == pytest.approx(0.99)
    r = evaluate_budget(m, SPEC.objective, SPEC.window_days, LADDER)
    assert r.single_window_burn == pytest.approx(10.0)


def test_each_exclusion_removes_counts_and_recomputes_without_itself():
    m = measure_from_requests(rows(900, fail=9, canary=100, canary_fail=100, shed=50, retry_fail=20), SPEC, WIN)
    by = {e.rule: e for e in m.exclusions}
    assert by["canary_route"].removed == 100
    assert by["mesh_rate_limited"].removed == 50
    assert by["retry_of_failed"].removed == 20
    assert m.user_visible_total == 900 and m.user_visible_failed == 9
    # recomputed WITHOUT the canary rule: canary traffic is counted as user traffic
    assert by["canary_route"].error_rate_without_rule == pytest.approx(109 / 1000)
    assert by["mesh_rate_limited"].error_rate_without_rule == pytest.approx(59 / 950)
    assert "removed 100 requests" in by["canary_route"].explanation
    assert m.canary["requests"] == 100 and m.canary["error_rate"] == 1.0
    assert m.shed["requests"] == 50
    assert m.retries["retry_attempts"] == 20


def test_rate_limit_is_detected_by_flag_not_by_status_429():
    reqs = rows(100)
    from dataclasses import replace
    reqs.append(replace(reqs[0], id="REQ-X1", outcome="error", status_code=429))  # 429 without RL: a real failure
    reqs.append(replace(reqs[0], id="REQ-X2", outcome="error", status_code=503, response_flags="RL"))  # custom status
    m = measure_from_requests(reqs, SPEC, WIN)
    assert {e.rule: e.removed for e in m.exclusions}["mesh_rate_limited"] == 1
    assert m.user_visible_failed == 1


def test_retry_that_fails_is_the_same_single_failure_when_request_ids_exist():
    from dataclasses import replace
    base = rows(10)
    first = replace(base[0], id="REQ-A1", outcome="error", request_id="r1")
    again = replace(base[0], id="REQ-A2", outcome="error", attempt_number=2, request_id="r1")
    saved = replace(base[0], id="REQ-B1", outcome="error", request_id="r2")
    rescue = replace(base[0], id="REQ-B2", outcome="success", attempt_number=2, request_id="r2")
    m = measure_from_requests(base[1:] + [first, again, saved, rescue], SPEC, WIN)
    assert m.user_visible_total == 11 and m.user_visible_failed == 1  # r2 recovered on retry


def test_changing_the_objective_leaves_the_sli_and_recomputes_everything_else():
    m = measure_from_requests(rows(1000, fail=10), SPEC, WIN)
    a = evaluate_budget(m, 0.999, 30, LADDER)
    b = evaluate_budget(m, 0.99, 30, LADDER)
    assert a.sli == b.sli == m.sli
    assert b.allowed_failures == pytest.approx(10 * a.allowed_failures)  # 99 % permits 10x more failures
    assert a.single_window_burn == pytest.approx(10 * b.single_window_burn)
    assert a.consumed_fraction > b.consumed_fraction


def test_multi_window_uses_stated_prior_for_the_uncovered_long_window():
    m = measure_from_requests(rows(1000, fail=142), SPEC, WIN)  # 14.2 % for 5 minutes
    clean = evaluate_budget(m, 0.999, 30, LADDER, prior_error_rate=0.0, prior_assumption="clean")
    t1 = clean.tiers[0]
    assert t1.short_burn == pytest.approx(142, rel=1e-3)
    assert t1.long_burn == pytest.approx(11.83, abs=0.01)
    assert not t1.fires and "11.8x" in t1.reason and "14.4x" in t1.reason
    assert "clean" in t1.long_basis
    assert len(clean.tiers) == 4 and all(t.reason for t in clean.tiers)  # every tier has a recorded decision
    assert clean.minutes_to_page is not None and 1.0 < clean.minutes_to_page < 1.2
    sustained = evaluate_budget(m, 0.999, 30, LADDER, prior_error_rate=0.142, prior_assumption="sustained")
    assert sustained.tiers[0].fires and sustained.paging_tier == 1


def test_budget_math():
    m = measure_from_requests(rows(30000, fail=4260), SPEC, WIN)  # 100 rps
    r = evaluate_budget(m, 0.999, 30, LADDER)
    assert r.budget_requests == pytest.approx(259_200_000)
    assert r.allowed_failures == pytest.approx(259_200)
    assert r.consumed_fraction == pytest.approx(0.01644, abs=1e-4)
    assert r.remaining_fraction == pytest.approx(1 - r.consumed_fraction)


def test_metric_path_matches_request_path_and_reads_raw_series():
    def ms(i, name, value, **labels):
        return MetricSeries(f"M{i}", name, labels, WIN.start, WIN.end, value)
    series = [
        ms(1, "http_requests_total", 1000, service="svc", reporter="edge"),
        ms(2, "http_requests_total", 100, service="svc", reporter="edge", rollout="canary"),
        ms(3, "http_requests_total", 900, service="svc", reporter="edge", rollout="stable"),
        ms(4, "http_requests_errors_total", 100, service="svc", reporter="edge", rollout="canary"),
        ms(5, "http_requests_errors_total", 9, service="svc", reporter="edge", rollout="stable"),
        ms(6, "http_requests_errors_total", 109, service="svc", reporter="edge"),
    ]
    m = measure_from_metrics(series, SPEC, WIN)
    assert m.source == "metric_series"
    assert m.user_visible_total == 900 and m.user_visible_failed == 9
    assert m.canary["requests"] == 100 and m.canary["failed"] == 100
    assert set(m.evidence) >= {"M1", "M2", "M4", "M6"}


def test_unknown_exclusion_rule_is_refused_not_ignored():
    bad = SloSpec("svc", "edge", 0.999, 30, "occurrences", ("canary_route", "no_such_rule"))
    with pytest.raises(ValueError, match="no_such_rule"):
        measure_from_requests(rows(10), bad, WIN)


def test_no_traffic_gives_no_sli_not_a_perfect_one():
    m = measure_from_requests([], SPEC, WIN)
    assert m.sli is None
    r = evaluate_budget(m, 0.999, 30, LADDER)
    assert r.single_window_burn is None and not any(t.fires for t in r.tiers)
