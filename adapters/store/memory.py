"""In-memory store: event store + idempotency + outbox + sagas + work queue.

Used by unit tests and by `adapters.store: memory`. A transaction works on a copy
and swaps it in only on success, so events, idempotency records and outbox
messages commit together or not at all (same guarantee as the Postgres adapter).
`set_down(True)` simulates an unreachable store for fail-closed tests.
"""
from __future__ import annotations

import copy
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from core.events import DomainEvent, NewEvent
from core.ports import ConcurrencyConflict, OutboxMessage, SagaState, StoredOutcome


class StoreUnavailable(Exception):
    pass


@dataclass
class _Data:
    events: dict[str, list[DomainEvent]] = field(default_factory=dict)
    idem: dict[str, StoredOutcome] = field(default_factory=dict)
    outbox: list[dict[str, Any]] = field(default_factory=list)
    sagas: dict[str, SagaState] = field(default_factory=dict)
    heartbeats: dict[str, datetime] = field(default_factory=dict)
    next_outbox_id: int = 1


class _Events:
    def __init__(self, data: _Data):
        self.d = data

    def append(self, stream_id: str, events: Sequence[NewEvent], expected_version: int,
               occurred_at: datetime) -> list[DomainEvent]:
        stream = self.d.events.setdefault(stream_id, [])
        if len(stream) != expected_version:
            raise ConcurrencyConflict(f"{stream_id}: expected v{expected_version}, found v{len(stream)}")
        stored = [DomainEvent.stored(stream_id, expected_version + i + 1, occurred_at, e) for i, e in enumerate(events)]
        stream.extend(stored)
        return stored

    def read(self, stream_id: str) -> list[DomainEvent]:
        return list(self.d.events.get(stream_id, []))

    def read_all(self) -> Iterator[DomainEvent]:
        all_events = [e for s in self.d.events.values() for e in s]
        return iter(sorted(all_events, key=lambda e: (e.occurred_at, e.stream_id, e.seq)))

    def streams(self) -> list[str]:
        return sorted(s for s, evs in self.d.events.items() if evs)


class _Idem:
    def __init__(self, data: _Data):
        self.d = data

    def get(self, key: str) -> StoredOutcome | None:
        return self.d.idem.get(key)

    def save(self, key: str, request_hash: str, outcome: dict[str, Any], recorded_at: datetime) -> None:
        if key in self.d.idem:
            raise ConcurrencyConflict(f"idempotency key {key} already recorded")
        self.d.idem[key] = StoredOutcome(key, request_hash, dict(outcome), recorded_at)


class _Outbox:
    def __init__(self, data: _Data):
        self.d = data

    def add(self, topic: str, payload: dict[str, Any], created_at: datetime) -> None:
        self.d.outbox.append({"id": self.d.next_outbox_id, "topic": topic, "payload": dict(payload),
                              "created_at": created_at, "dispatched_at": None, "attempts": 0,
                              "claimed": False, "last_error": None})
        self.d.next_outbox_id += 1


class _Sagas:
    def __init__(self, data: _Data):
        self.d = data

    def load(self, saga_id: str) -> SagaState | None:
        s = self.d.sagas.get(saga_id)
        return copy.deepcopy(s) if s else None

    def save(self, state: SagaState) -> None:
        self.d.sagas[state.saga_id] = copy.deepcopy(state)


class _Tx:
    def __init__(self, data: _Data):
        self.events, self.idempotency = _Events(data), _Idem(data)
        self.outbox, self.sagas = _Outbox(data), _Sagas(data)


class MemoryStore:
    """UnitOfWork + WorkQueue + SagaStore over process memory."""

    def __init__(self) -> None:
        self._data = _Data()
        self._lock = threading.RLock()
        self._down = False

    # ---------------------------------------------------------- health
    def set_down(self, down: bool) -> None:
        self._down = down

    def healthy(self) -> tuple[bool, str]:
        return (False, "state store unreachable") if self._down else (True, "")

    def _check(self) -> None:
        if self._down:
            raise StoreUnavailable("state store unreachable")

    # ---------------------------------------------------------- UnitOfWork
    @contextmanager
    def transaction(self):
        self._check()
        with self._lock:
            work = copy.deepcopy(self._data)
            yield _Tx(work)
            self._data = work  # commit only if the block did not raise

    def reader(self) -> _Events:
        self._check()
        return _Events(self._data)

    # ---------------------------------------------------------- SagaStore (outside a tx)
    def load(self, saga_id: str) -> SagaState | None:
        self._check()
        return _Sagas(self._data).load(saga_id)

    def save(self, state: SagaState) -> None:
        self._check()
        with self._lock:
            _Sagas(self._data).save(state)

    # ---------------------------------------------------------- WorkQueue
    def claim(self, limit: int, now: datetime) -> list[OutboxMessage]:
        self._check()
        with self._lock:
            out = []
            for m in self._data.outbox:
                if m["dispatched_at"] is None and not m["claimed"] and len(out) < limit:
                    m["claimed"] = True
                    m["attempts"] += 1
                    out.append(OutboxMessage(m["id"], m["topic"], dict(m["payload"]), m["created_at"], m["attempts"]))
            return out

    def mark_dispatched(self, message_id: int, now: datetime) -> None:
        with self._lock:
            m = next(m for m in self._data.outbox if m["id"] == message_id)
            m["dispatched_at"], m["claimed"] = now, False

    def mark_failed(self, message_id: int, error: str, now: datetime) -> None:
        with self._lock:
            m = next(m for m in self._data.outbox if m["id"] == message_id)
            m["claimed"], m["last_error"] = False, error

    def heartbeat(self, worker_id: str, now: datetime) -> None:
        self._check()
        with self._lock:
            self._data.heartbeats[worker_id] = now

    def status(self, now: datetime) -> dict[str, Any]:
        self._check()
        pending = [m for m in self._data.outbox if m["dispatched_at"] is None]
        beats = list(self._data.heartbeats.values())
        return {
            "last_heartbeat_age_s": (now - max(beats)).total_seconds() if beats else None,
            "queue_depth": len(pending),
            "oldest_queued_age_s": (now - min(m["created_at"] for m in pending)).total_seconds() if pending else 0.0,
            "dispatched": sum(1 for m in self._data.outbox if m["dispatched_at"] is not None),
            "failed": sum(1 for m in self._data.outbox if m["last_error"]),
        }
