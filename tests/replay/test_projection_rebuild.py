"""Phase 0 exit evidence: replaying the event store rebuilds the incident
projection identically (Event Sourcing + CQRS)."""
from core.events.projection import incident_view, rebuild_all
from tests.unit.test_idempotency_and_outbox import to_awaiting_approval


def test_rebuild_from_events_equals_live_view(service, store):
    ids = [to_awaiting_approval(service) for _ in range(3)]
    service.approve_action(ids[0], action_id="ACT-1", approver="rafi", role="platform_engineer", rationale="ok")
    live = {i: service.get_incident(i) for i in ids}
    rebuilt = rebuild_all(store.reader().read_all())
    assert rebuilt == live


def test_history_is_append_only_and_ordered(service, store):
    iid = to_awaiting_approval(service)
    before = [e.event_id for e in store.reader().read(iid)]
    service.approve_action(iid, action_id="ACT-1", approver="rafi", role="platform_engineer", rationale="ok")
    after = [e.event_id for e in store.reader().read(iid)]
    assert after[: len(before)] == before  # nothing removed or rewritten
    events = store.reader().read(iid)
    assert incident_view(events)["version"] == len(events)
