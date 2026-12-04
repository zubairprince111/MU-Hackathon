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
from adapters.telemetry.fixture.adapter import FixtureCatalog
from core.application import AnalysisService, IncidentService, Sources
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
    analysis: AnalysisService

    def current_slo(self) -> SloConfig:
        """config/slo.yaml as it is NOW: editing the objective needs no restart or re-ingest."""
        try:
            return load_slo()
        except Exception:  # noqa: BLE001 - a broken edit must not take the API down
            return self.slo

    def sources(self, scenario: str, reading: str | None = None) -> Sources:
        """Telemetry for a replay, chosen by config (settings.telemetry). Unknown scenarios raise KeyError."""
        if self.settings.telemetry != "fixture":
            raise NotImplementedError(f"telemetry adapter '{self.settings.telemetry}' arrives in Phase 5")
        catalog = FixtureCatalog(self.settings.fixtures_dir, self.settings.fixtures_reading)
        reading = reading or self.settings.fixtures_reading
        adapter = catalog.telemetry(scenario, reading)
        return Sources.single(adapter, {"kind": "fixture", "scenario": scenario, "reading": reading,
                                        "file": str(catalog.path_for(scenario, reading).name), "label": "simulated"})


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
    service = IncidentService(store, clock, policy)
    c = Container(settings=settings, store=store, clock=clock, policy=policy, slo=load_slo(),
                  agent=load_agent(), reasoning=build_reasoning(settings), remediation=SimulatedCluster(),
                  notifier=LogNotifier(), service=service, analysis=None)  # type: ignore[arg-type]
    c.analysis = AnalysisService(service, c.current_slo, policy)
    return c
