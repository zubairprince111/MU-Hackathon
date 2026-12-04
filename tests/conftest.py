"""Shared test setup. Fixtures are generated on demand (they are not in git)."""
from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    if not (FIXTURES / "index.json").exists():
        subprocess.run([sys.executable, str(FIXTURES / "make_fixtures.py")], check=True, capture_output=True)
    return FIXTURES


@pytest.fixture
def clock():
    from adapters.clock.clocks import FixedClock
    return FixedClock(datetime(2026, 12, 2, 20, 5, tzinfo=UTC))


@pytest.fixture
def policy():
    from adapters.config.loader import load_policy
    return load_policy()


@pytest.fixture
def store():
    from adapters.store.memory import MemoryStore
    return MemoryStore()


@pytest.fixture
def service(store, clock, policy):
    from core.application import IncidentService
    return IncidentService(store, clock, policy)
