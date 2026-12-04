"""Command + Saga skeleton: resumable after a crash, compensations in reverse, and a
compensation whose precondition fails escalates instead of overwriting."""
import pytest

from core.remediation.saga import SagaOrchestrator, StepFailed


class Crash(Exception):
    """The worker process dying mid-step (not a step failure)."""


class Step:
    def __init__(self, name, log, fail=False, crash_once=False, comp_refusal=None):
        self.name, self.log, self.fail, self.crash_once, self.comp_refusal = name, log, fail, crash_once, comp_refusal

    def idempotency_key(self, state):
        return f"{state.saga_id}:{self.name}"

    def precondition(self, state):
        return None

    def execute(self, state):
        if self.crash_once:
            self.crash_once = False
            raise Crash()
        if self.fail:
            raise StepFailed("CI failed")
        self.log.append(f"exec:{self.name}")
        return {"ok": True}

    def compensation_precondition(self, state):
        return self.comp_refusal

    def compensate(self, state):
        self.log.append(f"undo:{self.name}")
        return {"undone": True}


def test_resumes_after_crash_without_repeating_completed_steps(store):
    log = []
    steps = [Step("open_pr", log), Step("await_approval", log, crash_once=True), Step("sync", log)]
    orch = SagaOrchestrator(store)
    with pytest.raises(Crash):
        orch.run("S-1", steps)
    assert store.load("S-1").completed == ["open_pr"]  # persisted before the crash
    state = orch.run("S-1", steps)  # a restarted worker resumes
    assert state.status == "completed"
    assert log == ["exec:open_pr", "exec:await_approval", "exec:sync"]  # open_pr ran once


def test_failure_compensates_in_reverse(store):
    log = []
    steps = [Step("a", log), Step("b", log), Step("c", log, fail=True)]
    state = SagaOrchestrator(store).run("S-2", steps)
    assert state.status == "compensated"
    assert log == ["exec:a", "exec:b", "undo:b", "undo:a"]


def test_compensation_precondition_failure_escalates_not_overwrites(store):
    log = []
    steps = [Step("a", log, comp_refusal="live revision changed by a human since we applied it"),
             Step("b", log, fail=True)]
    state = SagaOrchestrator(store).run("S-3", steps)
    assert state.status == "escalated"
    assert "undo:a" not in log
    assert state.log[-1]["event"] == "compensation_refused"
