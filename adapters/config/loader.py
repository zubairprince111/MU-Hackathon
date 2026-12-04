"""Reads config/*.yaml (+ CBO_* environment overrides) into the core's typed config.
YAML parsing lives here, at the edge; the core never imports a YAML library."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from core.config import AgentBudgets, BurnTier, DetectionConfig, Policy, SeverityConfig, SloConfig, SloSpec

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = Path(os.environ.get("CBO_CONFIG_DIR", ROOT / "config"))


def _yaml(name: str, config_dir: Path) -> dict[str, Any]:
    return yaml.safe_load((config_dir / name).read_text(encoding="utf-8")) or {}


def load_slo(config_dir: Path = CONFIG_DIR, overrides: dict[str, Any] | None = None) -> SloConfig:
    raw = _yaml("slo.yaml", config_dir)
    if overrides:
        raw = {**raw, **overrides}
    prior = raw.get("long_window_prior") or {}
    return SloConfig(
        slos=tuple(SloSpec(service=s["service"], measured_at=s["measured_at"], objective=float(s["objective"]),
                           window_days=int(s["window_days"]), budgeting=s.get("budgeting", "occurrences"),
                           exclusions=tuple(s.get("exclusions", []))) for s in raw["slos"]),
        burn_ladder=tuple(BurnTier(int(t["tier"]), str(t["long"]), str(t["short"]), float(t["factor"]))
                          for t in raw["burn_ladder"]),
        long_window_prior_error_rate=float(prior.get("error_rate", 0.0)),
        long_window_prior_assumption=str(prior.get("assumption", "clean")),
        detection=DetectionConfig(**{k: v for k, v in (raw.get("detection") or {}).items()}),
        severity=SeverityConfig(
            page_tiers=tuple(int(t) for t in (raw.get("severity") or {}).get("page_tiers", (1, 2))),
            sev1_on_projected_page=bool((raw.get("severity") or {}).get("sev1_on_projected_page", True))))


def load_policy(config_dir: Path = CONFIG_DIR) -> Policy:
    raw = _yaml("policy.yaml", config_dir)
    return Policy(
        emergency_commit_pattern=raw["emergency"]["commit_message_pattern"],
        emergency_change_record_types=tuple(raw["emergency"].get("change_record_types", [])),
        human_recency_minutes=int(raw["human_recency_minutes"]),
        default_autonomy=raw["autonomy"]["default_level"],
        approval_timeout_minutes=int(raw["autonomy"]["approval_timeout_minutes"]),
        roles=dict(raw["roles"]),
        permissions={k: tuple(v) for k, v in raw["permissions"].items()},
        l3_allowlist=tuple((raw.get("autonomy") or {}).get("l3_allowlist", [])),
        contention_signals=tuple((raw.get("safety") or {}).get("contention_signals", [])))


def load_agent(config_dir: Path = CONFIG_DIR) -> AgentBudgets:
    raw = _yaml("agent.yaml", config_dir)
    b = raw["budgets"]
    return AgentBudgets(
        max_steps=b["per_incident"]["max_steps"], max_tool_calls=b["per_incident"]["max_tool_calls"],
        max_tokens=b["per_incident"]["max_tokens"], max_wall_clock_s=b["per_incident"]["max_wall_clock_s"],
        max_executed_actions_per_hour=b["per_hour"]["max_executed_actions"],
        max_identical_plans=b["loop_detection"]["max_identical_plans"],
        tools_allowlist=tuple(raw.get("tools_allowlist", [])))


@dataclass(frozen=True)
class PlatformSettings:
    store: str
    telemetry: str
    changes: str
    reasoning: str
    remediation: str
    clock: str
    fixtures_dir: Path
    fixtures_reading: str
    database_url: str
    worker_poll_interval_s: float
    worker_heartbeat_interval_s: float
    worker_stale_after_s: float
    worker_max_attempts: int


def load_platform(config_dir: Path = CONFIG_DIR) -> PlatformSettings:
    raw = _yaml("platform.yaml", config_dir)

    def env(section: str, key: str, default: Any) -> Any:
        return os.environ.get(f"CBO_{section.upper()}_{key.upper()}", default)

    a, f, w = raw["adapters"], raw["fixtures"], raw["worker"]
    fixtures_dir = Path(env("fixtures", "dir", f["dir"]))
    if not fixtures_dir.is_absolute():
        fixtures_dir = ROOT / fixtures_dir
    return PlatformSettings(
        store=env("adapters", "store", a["store"]), telemetry=env("adapters", "telemetry", a["telemetry"]),
        changes=env("adapters", "changes", a["changes"]), reasoning=env("adapters", "reasoning", a["reasoning"]),
        remediation=env("adapters", "remediation", a["remediation"]), clock=env("adapters", "clock", a["clock"]),
        fixtures_dir=fixtures_dir, fixtures_reading=env("fixtures", "reading", f["reading"]),
        database_url=os.environ.get("DATABASE_URL", ""),
        worker_poll_interval_s=float(w["poll_interval_s"]), worker_heartbeat_interval_s=float(w["heartbeat_interval_s"]),
        worker_stale_after_s=float(w["stale_after_s"]), worker_max_attempts=int(w["max_attempts"]))
