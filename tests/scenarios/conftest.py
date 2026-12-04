"""Scenario harness (the auto-checker). Every scenario is replayed through the
IncidentCommand driving port (the same AnalysisService the API and worker call),
using the CORRECTED fixtures (docs/assumptions.md A2).

Expected answers live ONLY in tests/scenarios. Where a number is checked, it is
recomputed here independently from the raw fixture file, so the tests also hold for
fixtures regenerated with another seed. Stages not built yet are marked xfail.
"""
from __future__ import annotations

import json
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import pytest

from adapters.config.loader import load_platform
from adapters.store.memory import MemoryStore
from adapters.wiring import build

ROOT = Path(__file__).resolve().parents[2]

NOT_BUILT = {
    "R3": "R3 severity / blast radius is not built yet (ROADMAP Phase 2)",
    "R4": "R4 recovery ladder + safety chain is not built yet (ROADMAP Phase 2)",
    "R5": "R5 execution through the Saga is not built yet (ROADMAP Phase 2)",
    "R6": "R6 verification + escalation is not built yet (ROADMAP Phase 3)",
    "UI": "operator UI is not built yet (ROADMAP Phase 1-2)",
}


def not_built(stage: str):
    return pytest.mark.xfail(reason=NOT_BUILT[stage], strict=True)


@lru_cache(maxsize=16)
def raw(fixtures_dir: str, scenario: str, reading: str = "corrected") -> dict[str, Any]:
    idx = json.loads((Path(fixtures_dir) / "index.json").read_text(encoding="utf-8"))
    entry = next(e for e in idx["scenarios"] if e["id"] == scenario and e["reading"] == reading)
    data = json.loads((Path(fixtures_dir) / entry["file"]).read_text(encoding="utf-8"))
    cols = data["request_observations"]["columns"]
    data["_rows"] = [dict(zip(cols, r, strict=True)) for r in data["request_observations"]["rows"]]
    return data


class Replay:
    """One replay of one scenario, plus helpers that read the result by meaning."""

    def __init__(self, fixtures_dir: Path, scenario: str, reading: str = "corrected"):
        settings = replace(load_platform(), fixtures_dir=Path(fixtures_dir), telemetry="fixture")
        self.c = build(settings, store=MemoryStore())
        self.scenario, self.reading = scenario, reading
        self.src = self.c.sources(scenario, reading)
        self.result = self.c.analysis.analyse(self.src)
        self.raw = raw(str(fixtures_dir), scenario, reading)
        self.iid = self.result["incident_id"]
        self.incident = self.c.service.get_incident(self.iid) if self.iid else None
        self.history = self.c.service.history(self.iid) if self.iid else []

    # ---- indicator
    @property
    def ind(self) -> dict[str, Any]:
        return self.incident["indicator"]

    def path(self, name: str) -> dict[str, Any]:
        return self.ind["measurements"][name]

    @property
    def ev(self) -> dict[str, Any]:
        return self.ind["evaluation"]

    def exclusion(self, rule: str, path: str = "request_observations") -> dict[str, Any]:
        return next(e for e in self.path(path)["exclusions"] if e["rule"] == rule)

    def tier(self, n: int) -> dict[str, Any]:
        return next(t for t in self.ev["tiers"] if t["tier"] == n)

    # ---- attribution
    @property
    def att(self) -> dict[str, Any]:
        return self.incident["attribution"]

    def record(self, record_id: str):
        return self.src.metrics.get(record_id)

    def metric_names(self, ids) -> set[str]:
        return {self.record(i).name for i in ids if self.record(i) is not None}

    def event_types(self) -> list[str]:
        return [e["event_type"] for e in self.history]

    def statuses(self) -> list[str]:
        """Every status the incident passed through, in order (history, not just the current one)."""
        return ["DETECTED"] + [e["after"]["status"] for e in self.history if e["event_type"] == "status_changed"]

    # ---- decide
    @property
    def impact(self) -> dict[str, Any]:
        return self.incident["impact"]

    def actions(self, action: str | None = None, path: str | None = None) -> list[dict[str, Any]]:
        acts = list((self.incident["plan"] or {}).get("actions", {}).values())
        return [a for a in acts if (action is None or a["action"] == action) and (path is None or a["path"] == path)]

    @staticmethod
    def guard(action: dict[str, Any], name: str) -> dict[str, Any]:
        return next(v for v in action["guards"] if v["guard"] == name)


@pytest.fixture(scope="module")
def replay(fixtures_dir):
    cache: dict[tuple[str, str], Replay] = {}

    def run(scenario: str, reading: str = "corrected") -> Replay:
        if (scenario, reading) not in cache:
            cache[(scenario, reading)] = Replay(fixtures_dir, scenario, reading)
        return cache[(scenario, reading)]
    return run


# ---- independent ground truth from raw rows (not from the platform's code)
def user_visible(rows: list[dict[str, Any]]) -> tuple[int, int]:
    kept = [r for r in rows if not r["is_canary"] and not r["mesh_rejected"] and r["attempt_number"] == 1]
    return len(kept), sum(1 for r in kept if r["outcome"] != "success")
