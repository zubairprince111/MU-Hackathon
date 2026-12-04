"""Typed configuration the core consumes. Parsing YAML/env happens in an adapter
(adapters/config); the core only sees these frozen dataclasses."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class BurnTier:
    tier: int
    long: str  # "1h", "6h", "1d", "3d"
    short: str  # "5m", "30m", "2h", "6h"
    factor: float


@dataclass(frozen=True)
class SloSpec:
    service: str
    measured_at: str
    objective: float
    window_days: int
    budgeting: str
    exclusions: tuple[str, ...]


@dataclass(frozen=True)
class DetectionConfig:
    min_user_burn: float = 1.0
    canary_error_rate: float = 0.05
    shed_rate: float = 0.05
    pod_not_ready: bool = True


@dataclass(frozen=True)
class SeverityConfig:
    """Which ladder tiers page (errata #11: tiers 3-4 usually ticket) and whether a page
    that WILL fire within the tier's own short window at the observed rate counts as
    "burning above the page threshold" (docs/assumptions.md A12)."""
    page_tiers: tuple[int, ...] = (1, 2)
    sev1_on_projected_page: bool = True


@dataclass(frozen=True)
class SloConfig:
    slos: tuple[SloSpec, ...]
    burn_ladder: tuple[BurnTier, ...]
    long_window_prior_error_rate: float = 0.0
    long_window_prior_assumption: str = "clean"
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    severity: SeverityConfig = field(default_factory=SeverityConfig)

    def for_service(self, service: str) -> SloSpec | None:
        return next((s for s in self.slos if s.service == service), None)


@dataclass(frozen=True)
class Policy:
    emergency_commit_pattern: str
    emergency_change_record_types: tuple[str, ...]
    human_recency_minutes: int
    default_autonomy: str
    approval_timeout_minutes: int
    roles: dict[str, str]
    permissions: dict[str, tuple[str, ...]]
    l3_allowlist: tuple[str, ...] = ()
    contention_signals: tuple[str, ...] = ()

    def allowed(self, action: str) -> tuple[str, ...]:
        return self.permissions.get(action, ())


@dataclass(frozen=True)
class AgentBudgets:
    max_steps: int
    max_tool_calls: int
    max_tokens: int
    max_wall_clock_s: int
    max_executed_actions_per_hour: int
    max_identical_plans: int
    tools_allowlist: tuple[str, ...] = field(default_factory=tuple)
