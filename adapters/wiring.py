"""Composition root: picks one adapter per port from config/platform.yaml.
Swapping an adapter is a config change only (Section 19, "swap live")."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from adapters.clock.clocks import SystemClock
from adapters.config.loader import PlatformSettings, load_agent, load_platform, load_policy, load_slo
from adapters.notification.log import LogNotifier
from adapters.reasoning.fault.adapter import FaultReasoning
from adapters.reasoning.rules.adapter import RulesReasoning
from adapters.remediation.simulated_cluster.adapter import SimulatedCluster
from adapters.store.memory import MemoryStore
from core.application import IncidentService
from core.config import AgentBudgets, Policy, SloConfig
from core.ports import Clock, Reasoning


@dataclass
class Container:
    settings: PlatformSettings
    store: Any  # UnitOfWork + WorkQueue + SagaStore
    clock: Clock
    policy: Policy
    slo: SloConfig
    agent: AgentBudgets
    reasoning: Reasoning
    remediation: SimulatedCluster
    notifier: LogNotifier
    service: IncidentService


def build_store(settings: PlatformSettings):
    if settings.store == "memory":
        return MemoryStore()
    if settings.store == "postgres":
        from adapters.store.postgres.store import PostgresStore  # imported only when selected
        if not settings.database_url:
            raise RuntimeError("DATABASE_URL is not set (see config/.env.example)")
        return PostgresStore(settings.database_url)
    raise ValueError(f"unknown store adapter '{settings.store}'")


def build_reasoning(settings: PlatformSettings) -> Reasoning:
    if settings.reasoning == "rules":
        return RulesReasoning()
    if settings.reasoning == "fault":
        return FaultReasoning(settings.fixtures_dir / "agentic" / "llm-faults.json")
    if settings.reasoning == "gemini":
        raise NotImplementedError("Gemini adapter arrives in Phase 1; use 'rules' for now")
    raise ValueError(f"unknown reasoning adapter '{settings.reasoning}'")


def build(settings: PlatformSettings | None = None, store: Any = None) -> Container:
    settings = settings or load_platform()
    store = store if store is not None else build_store(settings)
    clock = SystemClock()
    policy = load_policy()
    return Container(settings=settings, store=store, clock=clock, policy=policy, slo=load_slo(),
                     agent=load_agent(), reasoning=build_reasoning(settings), remediation=SimulatedCluster(),
                     notifier=LogNotifier(), service=IncidentService(store, clock, policy))
