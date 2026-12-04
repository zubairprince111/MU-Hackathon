"""Fixture adapter for the telemetry ports (MetricsQuery, LogQuery, TraceQuery),
the ChangeEvents port and the ServiceDirectory port, backed by one fixture file."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from functools import lru_cache
from pathlib import Path

from adapters.telemetry.fixture.loader import FixtureFile, FixtureFormatError
from core.model import (
    ChangeEvent,
    ConfigRevision,
    LogLine,
    MetricSeries,
    RequestObservation,
    Topology,
    TraceSpan,
    Window,
)


class FixtureTelemetry:
    def __init__(self, fixture: FixtureFile):
        self.f = fixture
        self._metrics = {m.id: m for m in fixture.metrics}
        self._logs = {x.id: x for x in fixture.logs}
        self._spans = {x.id: x for x in fixture.spans}

    @classmethod
    def from_path(cls, path: str | Path) -> FixtureTelemetry:
        return cls(_load(str(Path(path).resolve())))

    # MetricsQuery
    def window(self) -> Window:
        return self.f.window

    def request_observations(self, window: Window | None = None) -> Sequence[RequestObservation]:
        if window is None:
            return self.f.requests
        return [r for r in self.f.requests if window.start <= r.timestamp < window.end]

    def series(self, name: str | None = None, labels: Mapping[str, str] | None = None) -> Sequence[MetricSeries]:
        out = self.f.metrics
        if name is not None:
            out = [m for m in out if m.name == name]
        if labels:
            out = [m for m in out if all(m.labels.get(k) == v for k, v in labels.items())]
        return out

    def get(self, record_id: str) -> MetricSeries | LogLine | TraceSpan | None:
        return self._metrics.get(record_id) or self._logs.get(record_id) or self._spans.get(record_id)

    # LogQuery
    def lines(self, service: str | None = None, trace_id: str | None = None) -> Sequence[LogLine]:
        return [x for x in self.f.logs
                if (service is None or x.service == service) and (trace_id is None or x.trace_id == trace_id)]

    # TraceQuery
    def spans(self, trace_id: str | None = None, service: str | None = None) -> Sequence[TraceSpan]:
        return [x for x in self.f.spans
                if (trace_id is None or x.trace_id == trace_id) and (service is None or x.service == service)]

    # ChangeEvents
    def revisions(self, object_ref: str | None = None) -> Sequence[ConfigRevision]:
        return [r for r in self.f.revisions if object_ref is None or r.object_ref == object_ref]

    def events(self, sources: Sequence[str] | None = None) -> Sequence[ChangeEvent]:
        return [e for e in self.f.change_events if sources is None or e.source in sources]

    def sources(self) -> Sequence[str]:
        found = ["git"] + sorted({*(self.f.extra("change_events") or {}).keys()})
        return found

    # ServiceDirectory
    def topology(self) -> Topology:
        return self.f.topology


@lru_cache(maxsize=8)
def _load(path: str) -> FixtureFile:
    return FixtureFile(path)


class FixtureCatalog:
    """Finds scenario files through fixtures/index.json. Unknown scenario IDs are
    reported, never substituted."""

    def __init__(self, root: str | Path, reading: str = "corrected"):
        self.root = Path(root)
        self.reading = reading
        index = self.root / "index.json"
        if not index.exists():
            raise FixtureFormatError(f"{index} not found: run `python fixtures/make_fixtures.py`")
        self.index = json.loads(index.read_text(encoding="utf-8"))

    def entries(self) -> list[dict]:
        return list(self.index.get("scenarios", []))

    def path_for(self, scenario_id: str, reading: str | None = None) -> Path:
        want = reading or self.reading
        matches = [e for e in self.entries() if e["id"] == scenario_id]
        if not matches:
            raise KeyError(f"unknown scenario '{scenario_id}'")
        exact = [e for e in matches if e["reading"] == want]
        return self.root / (exact or matches)[0]["file"]

    def telemetry(self, scenario_id: str, reading: str | None = None) -> FixtureTelemetry:
        return FixtureTelemetry.from_path(self.path_for(scenario_id, reading))
