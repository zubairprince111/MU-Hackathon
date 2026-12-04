"""Simulated-cluster Remediation adapter (Section 3: configuration changes are
simulated; nothing touches a real cluster). Holds the live field values of the
control-plane objects and applies changes idempotently by key."""
from __future__ import annotations

from core.model import Topology
from core.ports import ChangeRequest, RemediationOutcome


class SimulatedCluster:
    def __init__(self, topology: Topology | None = None):
        self.live: dict[tuple[str, str], str] = {}
        self.applied: dict[str, RemediationOutcome] = {}  # idempotency key -> original outcome
        self.writes = 0  # business effects actually applied
        if topology:
            for obj in topology.control_plane:
                for field, value in obj.fields.items():
                    self.live[(obj.ref, field)] = value

    def current_value(self, object_ref: str, field: str) -> str | None:
        return self.live.get((object_ref, field))

    def apply(self, change: ChangeRequest, *, dry_run: bool, idempotency_key: str) -> RemediationOutcome:
        if idempotency_key in self.applied:
            return self.applied[idempotency_key]  # replay: no second effect
        before = self.current_value(change.object_ref, change.field)
        if dry_run:
            return RemediationOutcome(applied=False, dry_run=True, before=before, after=change.value,
                                      detail="dry run: no change applied")
        self.live[(change.object_ref, change.field)] = change.value
        self.writes += 1
        outcome = RemediationOutcome(applied=True, dry_run=False, before=before, after=change.value,
                                     detail="simulated apply")
        self.applied[idempotency_key] = outcome
        return outcome
