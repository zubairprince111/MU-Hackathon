"""ChangeEvents fixture adapter. The fixture file carries Git revisions plus the
GitOps, Kubernetes-audit and feature-flag sources, so this re-exports the same
fixture-backed implementation under the changes/ adapter family."""
from adapters.telemetry.fixture.adapter import FixtureTelemetry as FixtureChangeEvents

__all__ = ["FixtureChangeEvents"]
