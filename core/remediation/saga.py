"""Command + Saga skeleton (resumable).

A step is a Command with an idempotency key, a precondition, execute and compensate.
The orchestrator persists the saga state after every step, so a crashed worker can
resume where it stopped without re-running completed steps. On a failed step,
completed steps are compensated in reverse order. Each compensation re-checks its
own precondition; if that fails it does NOT overwrite anything: the saga escalates.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from core.ports import SagaState, SagaStore


class SagaStep(Protocol):
    name: str

    def idempotency_key(self, state: SagaState) -> str: ...

    def precondition(self, state: SagaState) -> str | None:
        """None when the step may run, else the reason it may not."""
        ...

    def execute(self, state: SagaState) -> dict[str, Any]: ...

    def compensation_precondition(self, state: SagaState) -> str | None: ...

    def compensate(self, state: SagaState) -> dict[str, Any]: ...


class StepFailed(Exception):
    """A step could not complete; triggers compensation."""


class SagaOrchestrator:
    def __init__(self, store: SagaStore):
        self.store = store

    def run(self, saga_id: str, steps: Sequence[SagaStep], data: dict[str, Any] | None = None) -> SagaState:
        state = self.store.load(saga_id) or SagaState(saga_id=saga_id, steps=[s.name for s in steps],
                                                      data=dict(data or {}))
        if state.status in ("completed", "compensated", "escalated"):
            return state  # finished sagas are never re-run (replay-safe)
        if state.status == "compensating":
            return self._compensate(state, steps, "resumed compensation")
        for step in steps:
            if step.name in state.completed:
                continue  # resumable: completed steps are not repeated
            refusal = step.precondition(state)
            if refusal:
                return self._compensate(state, steps, f"{step.name}: precondition failed: {refusal}")
            try:
                result = step.execute(state)
            except StepFailed as err:
                return self._compensate(state, steps, f"{step.name}: {err}")
            state.completed.append(step.name)
            state.data[step.name] = result
            state.log.append({"step": step.name, "event": "completed", "key": step.idempotency_key(state)})
            self.store.save(state)
        state.status = "completed"
        self.store.save(state)
        return state

    def _compensate(self, state: SagaState, steps: Sequence[SagaStep], reason: str) -> SagaState:
        if state.status != "compensating":
            state.status = "compensating"
            state.log.append({"event": "compensation_started", "reason": reason})
            self.store.save(state)
        by_name = {s.name: s for s in steps}
        for name in reversed(state.completed):
            if name in state.compensated:
                continue
            step = by_name[name]
            refusal = step.compensation_precondition(state)
            if refusal:  # never a blind re-apply: stop and hand to a human
                state.status = "escalated"
                state.log.append({"step": name, "event": "compensation_refused", "reason": refusal})
                self.store.save(state)
                return state
            state.data[f"{name}:compensation"] = step.compensate(state)
            state.compensated.append(name)
            state.log.append({"step": name, "event": "compensated"})
            self.store.save(state)
        state.status = "compensated"
        self.store.save(state)
        return state
