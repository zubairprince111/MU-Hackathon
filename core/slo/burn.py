"""Error budget and the multi-window, multi-burn-rate ladder.

burn = observed error rate / (1 - objective). A tier fires only when its long AND
short windows both exceed the factor. Where a window is longer than the observed
data, the uncovered part uses the configured prior (errata #5) and the assumption
is written into the decision, so it is visible next to every tier.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from core.config import BurnTier
from core.slo.sli import SliMeasurement
from core.slo.windows import describe, parse_duration


@dataclass(frozen=True)
class WindowRate:
    window: str
    error_rate: float | None
    burn: float | None
    basis: str


@dataclass(frozen=True)
class TierDecision:
    tier: int
    long_window: str
    short_window: str
    factor: float
    long_burn: float | None
    short_burn: float | None
    long_basis: str
    short_basis: str
    fires: bool
    reason: str


@dataclass(frozen=True)
class BurnReport:
    objective: float
    budget_window_days: int
    allowed_error_rate: float
    sli: float | None
    observed_error_rate: float | None
    single_window: str
    single_window_burn: float | None
    budget_requests: float | None
    allowed_failures: float | None
    consumed_failures: float
    consumed_fraction: float | None
    remaining_fraction: float | None
    tiers: tuple[TierDecision, ...]
    paging_tier: int | None
    minutes_to_page: float | None
    assumption: str
    traffic_basis: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _fmt(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.1f}x"


def _rel(burn: float | None, factor: float) -> str:
    return ">" if burn is not None and burn > factor else "<="


def _window_rate(m: SliMeasurement, seconds: int, allowed: float, prior: float, prior_assumption: str) -> WindowRate:
    name = describe(seconds)
    observed = m.window_seconds
    if not m.user_visible_total:
        return WindowRate(name, None, None, "no user-visible traffic in the observed window")
    if seconds <= observed:
        start = observed - seconds
        picked = [b for b in m.buckets if b[0] >= start] if len(m.buckets) > 1 else list(m.buckets)
        t, f = sum(b[1] for b in picked), sum(b[2] for b in picked)
        rate = f / t if t else m.error_rate or 0.0
        return WindowRate(name, rate, rate / allowed, f"measured: last {name} of the observed data")
    covered = observed / seconds
    rate = (m.error_rate or 0.0) * covered + prior * (1 - covered)
    return WindowRate(name, rate, rate / allowed,
                      f"measured {describe(observed)} + assumed {prior_assumption} prior "
                      f"{describe(seconds - observed)} at {prior:.4%} error rate")


def evaluate_budget(m: SliMeasurement, objective: float, window_days: int, ladder: Sequence[BurnTier],
                    prior_error_rate: float = 0.0, prior_assumption: str = "clean") -> BurnReport:
    if not 0 < objective < 1:
        raise ValueError("objective must be between 0 and 1")
    allowed = 1 - objective
    err = m.error_rate
    single = describe(m.window_seconds) if m.window_seconds else "n/a"
    tiers = []
    for t in ladder:
        lw = _window_rate(m, parse_duration(t.long), allowed, prior_error_rate, prior_assumption)
        sw = _window_rate(m, parse_duration(t.short), allowed, prior_error_rate, prior_assumption)
        fires = lw.burn is not None and sw.burn is not None and lw.burn > t.factor and sw.burn > t.factor
        reason = (f"tier {t.tier} {'FIRES' if fires else 'does not fire'}: long {t.long} burn {_fmt(lw.burn)} "
                  f"{_rel(lw.burn, t.factor)} {t.factor}x and short {t.short} burn {_fmt(sw.burn)} "
                  f"{_rel(sw.burn, t.factor)} {t.factor}x")
        if lw.burn is None:
            reason = f"tier {t.tier} does not fire: no user-visible traffic, no burn can be computed"
        tiers.append(TierDecision(t.tier, t.long, t.short, t.factor, lw.burn, sw.burn, lw.basis, sw.basis,
                                  fires, reason))
    paging = next((t.tier for t in tiers if t.fires), None)

    # budget: traffic over the budget window projected from the observed user-visible rate
    rps = m.user_visible_total / m.window_seconds if m.window_seconds else 0.0
    budget_requests = rps * window_days * 86400 if rps else None
    allowed_failures = budget_requests * allowed if budget_requests else None
    prior_failures = prior_error_rate * rps * max(window_days * 86400 - m.window_seconds, 0)
    consumed = m.user_visible_failed + prior_failures
    frac = consumed / allowed_failures if allowed_failures else None

    # how long the observed rate must persist before the first tier would page
    minutes = None
    if paging is None and err and err > prior_error_rate and ladder:
        t1 = ladder[0]
        long_s = parse_duration(t1.long)
        need = (t1.factor * allowed - prior_error_rate) * long_s / (err - prior_error_rate)
        if err / allowed > t1.factor and need <= long_s:
            minutes = max(need - m.window_seconds, 0) / 60
    return BurnReport(
        objective=objective, budget_window_days=window_days, allowed_error_rate=allowed, sli=m.sli,
        observed_error_rate=err, single_window=single, single_window_burn=None if err is None else err / allowed,
        budget_requests=budget_requests, allowed_failures=allowed_failures, consumed_failures=consumed,
        consumed_fraction=frac, remaining_fraction=None if frac is None else 1 - frac, tiers=tuple(tiers),
        paging_tier=paging, minutes_to_page=minutes,
        assumption=(f"Observed data covers {describe(m.window_seconds) if m.window_seconds else 'nothing'}; the rest "
                    f"of every longer window is assumed {prior_assumption} ({prior_error_rate:.4%} error rate), "
                    "set in config/slo.yaml long_window_prior (docs/assumptions.md A3)."),
        traffic_basis=f"budget traffic projected from the observed user-visible rate {rps:.1f} req/s")
