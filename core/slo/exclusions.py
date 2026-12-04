"""The three SLI exclusions as self-explaining Specification rules (Strategy).

Each rule decides on ONE request observation whether it leaves the user-visible
indicator, and explains its count in words. Rules are looked up by the names listed
in config/slo.yaml; an unknown name is refused, never ignored.

Excluded traffic is real user pain: canary health and shed rate are reported
separately by the calculator (errata #9).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from core.model import RequestObservation


@dataclass(frozen=True)
class RuleContext:
    canary_routes: Sequence[Mapping[str, Any]] = ()
    rate_limit_flag: str = "RL"
    extra: dict[str, Any] = field(default_factory=dict)


class ExclusionRule:
    name: str = ""
    description: str = ""

    def matches(self, r: RequestObservation, ctx: RuleContext) -> bool:  # pragma: no cover - interface
        raise NotImplementedError

    def explain(self, removed: int, ctx: RuleContext) -> str:  # pragma: no cover - interface
        raise NotImplementedError


class CanaryRoute(ExclusionRule):
    name = "canary_route"
    description = "traffic matched by an active canary route"

    def matches(self, r: RequestObservation, ctx: RuleContext) -> bool:
        return bool(r.is_canary)

    def explain(self, removed: int, ctx: RuleContext) -> str:
        active = [c for c in ctx.canary_routes if c.get("active", True)]
        src = ", ".join(f"{c.get('rollout', '?')} at {c.get('weight_percent', '?')}% weight" for c in active)
        return f"removed {removed:,} requests: rollout = canary" + (f" ({src})" if src else "")


class MeshRateLimited(ExclusionRule):
    name = "mesh_rate_limited"
    description = "requests rejected by the mesh local rate limiter (response flag RL)"

    def matches(self, r: RequestObservation, ctx: RuleContext) -> bool:
        # Detected by the mesh-rejection flag / RL response flag, never by HTTP 429 alone:
        # the limiter's status code is configurable.
        flags = (r.response_flags or "").split(",")
        return bool(r.mesh_rejected) or ctx.rate_limit_flag in flags

    def explain(self, removed: int, ctx: RuleContext) -> str:
        return f"removed {removed:,} requests: shed by the mesh local rate limiter (flag {ctx.rate_limit_flag})"


class RetryOfFailed(ExclusionRule):
    name = "retry_of_failed"
    description = "retried attempts of a request that already counts as failed"

    def matches(self, r: RequestObservation, ctx: RuleContext) -> bool:
        return r.attempt_number > 1

    def explain(self, removed: int, ctx: RuleContext) -> str:
        return (f"removed {removed:,} requests: retry attempts (attempt_number > 1) of a request already "
                "counted once at its first attempt")


RULES: dict[str, ExclusionRule] = {rule.name: rule for rule in (CanaryRoute(), MeshRateLimited(), RetryOfFailed())}


def resolve(names: Sequence[str]) -> list[ExclusionRule]:
    unknown = [n for n in names if n not in RULES]
    if unknown:
        raise ValueError(f"unknown exclusion rule(s) in config: {', '.join(unknown)}; known: {', '.join(RULES)}")
    return [RULES[n] for n in names]
