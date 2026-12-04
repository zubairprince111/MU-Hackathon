"""Contract tests for the telemetry, change and directory ports.

Template: every adapter of a port must pass the same contract. Today only the fixture
adapter exists; the live adapters (Prometheus, Loki, Tempo) join the ADAPTERS list in
Phase 5 and must pass unchanged."""
from datetime import UTC

import pytest

from adapters.telemetry.fixture.adapter import FixtureCatalog
from core.ports import ChangeEvents, LogQuery, MetricsQuery, ServiceDirectory, TraceQuery


@pytest.fixture(params=["fixture"])
def telemetry(request, fixtures_dir):
    if request.param == "fixture":
        return FixtureCatalog(fixtures_dir, "corrected").telemetry("A")
    raise NotImplementedError(request.param)


def test_implements_ports(telemetry):
    for port in (MetricsQuery, LogQuery, TraceQuery, ChangeEvents, ServiceDirectory):
        assert isinstance(telemetry, port), port.__name__


def test_requests_are_utc_within_window_with_derived_ids(telemetry):
    w = telemetry.window()
    reqs = telemetry.request_observations()
    assert reqs and all(r.timestamp.tzinfo is not None and r.timestamp.utcoffset().total_seconds() == 0 for r in reqs)
    assert all(w.start <= r.timestamp < w.end for r in reqs)
    assert reqs[0].id == "REQ-00001" and len({r.id for r in reqs}) == len(reqs)
    assert w.start.tzinfo == UTC


def test_lookup_by_id_and_unknown_ids_are_not_substituted(telemetry):
    m = telemetry.series()[0]
    assert telemetry.get(m.id) == m
    assert telemetry.get("MS-DOES-NOT-EXIST") is None


def test_logs_and_spans_join_by_trace_id(telemetry):
    linked = [x for x in telemetry.lines() if x.trace_id]
    assert linked
    assert telemetry.spans(trace_id=linked[0].trace_id)


def test_attribute_names_are_normalised(telemetry):
    for s in telemetry.spans():
        assert "http.status_code" not in s.attributes  # old semconv translated at the boundary


def test_changes_and_topology(telemetry):
    assert telemetry.revisions() and "git" in telemetry.sources()
    topo = telemetry.topology()
    assert topo.service("gateway-edge").on_edge_path
    assert telemetry.revisions("DestinationRule/does-not-exist") == []


def test_part1_and_corrected_readings_both_load(fixtures_dir):
    cat = FixtureCatalog(fixtures_dir)
    for reading in ("part1", "corrected"):
        for sid in "ABCDEFGH":
            t = cat.telemetry(sid, reading)
            assert t.request_observations()
    with pytest.raises(KeyError):
        cat.path_for("Z")
