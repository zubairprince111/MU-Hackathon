"""PostgreSQL store: event store, idempotency, outbox, sagas, read models, worker
heartbeat. One database transaction covers the events, the idempotency record, the
outbox messages and the projection update (Transactional Outbox)."""
from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from core.events import DomainEvent, NewEvent
from core.events.projection import incident_view
from core.ports import ConcurrencyConflict, OutboxMessage, SagaState, StoredOutcome

SCHEMA = Path(__file__).with_name("schema.sql")
CLAIM_LEASE = timedelta(seconds=30)


def _row_to_event(r: dict[str, Any]) -> DomainEvent:
    return DomainEvent(stream_id=r["stream_id"], seq=r["seq"], event_type=r["event_type"],
                       occurred_at=r["occurred_at"], actor=r["actor"], role=r["role"], record_id=r["record_id"],
                       note=r["note"], before=r["before"], after=r["after"], data=r["data"] or {})


class _Events:
    def __init__(self, conn: psycopg.Connection, maintain_views: bool):
        self.conn, self.maintain_views = conn, maintain_views

    def append(self, stream_id: str, events: Sequence[NewEvent], expected_version: int,
               occurred_at: datetime) -> list[DomainEvent]:
        stored = [DomainEvent.stored(stream_id, expected_version + i + 1, occurred_at, e) for i, e in enumerate(events)]
        try:
            with self.conn.cursor() as cur:
                for e in stored:
                    cur.execute(
                        "INSERT INTO events (stream_id, seq, event_type, occurred_at, actor, role, record_id, note,"
                        " before, after, data) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (e.stream_id, e.seq, e.event_type, e.occurred_at, e.actor, e.role, e.record_id, e.note,
                         Jsonb(e.before) if e.before is not None else None,
                         Jsonb(e.after) if e.after is not None else None, Jsonb(e.data)))
        except psycopg.errors.UniqueViolation as err:
            raise ConcurrencyConflict(f"{stream_id}: stream moved past v{expected_version}") from err
        if self.maintain_views and stored:
            view = incident_view(self.read(stream_id))
            with self.conn.cursor() as cur:
                cur.execute("INSERT INTO incident_view (id, version, view) VALUES (%s,%s,%s) "
                            "ON CONFLICT (id) DO UPDATE SET version = EXCLUDED.version, view = EXCLUDED.view",
                            (stream_id, view["version"], Jsonb(view)))
        return stored

    def read(self, stream_id: str) -> list[DomainEvent]:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM events WHERE stream_id = %s ORDER BY seq", (stream_id,))
            return [_row_to_event(r) for r in cur.fetchall()]

    def read_all(self) -> Iterator[DomainEvent]:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM events ORDER BY global_pos")
            return iter([_row_to_event(r) for r in cur.fetchall()])

    def streams(self) -> list[str]:
        with self.conn.cursor() as cur:
            cur.execute("SELECT DISTINCT stream_id FROM events ORDER BY stream_id")
            return [r[0] for r in cur.fetchall()]


class _Idem:
    def __init__(self, conn: psycopg.Connection):
        self.conn = conn

    def get(self, key: str) -> StoredOutcome | None:
        with self.conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM idempotency WHERE key = %s FOR UPDATE", (key,))
            r = cur.fetchone()
        return StoredOutcome(r["key"], r["request_hash"], r["outcome"], r["recorded_at"]) if r else None

    def save(self, key: str, request_hash: str, outcome: dict[str, Any], recorded_at: datetime) -> None:
        try:
            with self.conn.cursor() as cur:
                cur.execute("INSERT INTO idempotency (key, request_hash, outcome, recorded_at) VALUES (%s,%s,%s,%s)",
                            (key, request_hash, Jsonb(outcome), recorded_at))
        except psycopg.errors.UniqueViolation as err:  # a concurrent instance won the race
            raise ConcurrencyConflict(f"idempotency key {key} already recorded") from err


class _Outbox:
    def __init__(self, conn: psycopg.Connection):
        self.conn = conn

    def add(self, topic: str, payload: dict[str, Any], created_at: datetime) -> None:
        with self.conn.cursor() as cur:
            cur.execute("INSERT INTO outbox (topic, payload, created_at) VALUES (%s,%s,%s)",
                        (topic, Jsonb(payload), created_at))


class _Sagas:
    def __init__(self, conn: psycopg.Connection):
        self.conn = conn

    def load(self, saga_id: str) -> SagaState | None:
        with self.conn.cursor() as cur:
            cur.execute("SELECT state FROM sagas WHERE saga_id = %s", (saga_id,))
            r = cur.fetchone()
        return SagaState(**r[0]) if r else None

    def save(self, state: SagaState) -> None:
        with self.conn.cursor() as cur:
            cur.execute("INSERT INTO sagas (saga_id, state) VALUES (%s,%s) ON CONFLICT (saga_id) "
                        "DO UPDATE SET state = EXCLUDED.state, updated_at = now()",
                        (state.saga_id, Jsonb(dataclasses.asdict(state))))


class _Reader:
    """Read-only event access; one short autocommit connection per call."""

    def __init__(self, store: PostgresStore):
        self.store = store

    def _call(self, name: str, *args: Any) -> Any:
        with self.store._connect(autocommit=True) as conn:
            return getattr(_Events(conn, maintain_views=False), name)(*args)

    def read(self, stream_id: str) -> list[DomainEvent]:
        return self._call("read", stream_id)

    def read_all(self) -> Iterator[DomainEvent]:
        return self._call("read_all")

    def streams(self) -> list[str]:
        return self._call("streams")

    def append(self, *_a: Any, **_k: Any) -> list[DomainEvent]:
        raise PermissionError("the reader is read-only; use a transaction")


class _Tx:
    def __init__(self, conn: psycopg.Connection):
        self.events = _Events(conn, maintain_views=True)
        self.idempotency, self.outbox, self.sagas = _Idem(conn), _Outbox(conn), _Sagas(conn)


class PostgresStore:
    """UnitOfWork + WorkQueue + SagaStore over PostgreSQL."""

    def __init__(self, dsn: str, connect_timeout: int = 2):
        self.dsn = dsn
        self.connect_timeout = connect_timeout

    def _connect(self, autocommit: bool = False) -> psycopg.Connection:
        return psycopg.connect(self.dsn, autocommit=autocommit, connect_timeout=self.connect_timeout)

    def migrate(self) -> None:
        with self._connect(autocommit=True) as conn:
            conn.execute(SCHEMA.read_text(encoding="utf-8"))

    def healthy(self) -> tuple[bool, str]:
        try:
            with self._connect(autocommit=True) as conn:
                conn.execute("SELECT 1 FROM events LIMIT 1")
            return True, ""
        except Exception as err:  # noqa: BLE001 - any failure means "not reachable"
            return False, f"state store unreachable: {type(err).__name__}"

    @contextmanager
    def transaction(self):
        with self._connect() as conn:  # commits on clean exit, rolls back on exception
            yield _Tx(conn)

    @contextmanager
    def _auto(self):
        with self._connect(autocommit=True) as conn:
            yield conn

    def reader(self) -> _Reader:
        return _Reader(self)

    def views(self) -> dict[str, dict[str, Any]]:
        with self._auto() as conn, conn.cursor() as cur:
            cur.execute("SELECT id, view FROM incident_view ORDER BY id")
            return {r[0]: r[1] for r in cur.fetchall()}

    # SagaStore
    def load(self, saga_id: str) -> SagaState | None:
        with self._auto() as conn:
            return _Sagas(conn).load(saga_id)

    def save(self, state: SagaState) -> None:
        with self._auto() as conn:
            _Sagas(conn).save(state)

    # WorkQueue
    def claim(self, limit: int, now: datetime) -> list[OutboxMessage]:
        with self._connect() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "UPDATE outbox SET claimed_until = %s, attempts = attempts + 1 WHERE id IN ("
                " SELECT id FROM outbox WHERE dispatched_at IS NULL AND (claimed_until IS NULL OR claimed_until < %s)"
                " ORDER BY id LIMIT %s FOR UPDATE SKIP LOCKED) RETURNING id, topic, payload, created_at, attempts",
                (now + CLAIM_LEASE, now, limit))
            return [OutboxMessage(r["id"], r["topic"], r["payload"], r["created_at"], r["attempts"])
                    for r in cur.fetchall()]

    def mark_dispatched(self, message_id: int, now: datetime) -> None:
        with self._auto() as conn:
            conn.execute("UPDATE outbox SET dispatched_at = %s, claimed_until = NULL WHERE id = %s", (now, message_id))

    def mark_failed(self, message_id: int, error: str, now: datetime) -> None:
        with self._auto() as conn:
            conn.execute("UPDATE outbox SET claimed_until = NULL, last_error = %s WHERE id = %s", (error, message_id))

    def heartbeat(self, worker_id: str, now: datetime) -> None:
        with self._auto() as conn:
            conn.execute("INSERT INTO worker_heartbeats (worker_id, beat_at) VALUES (%s,%s) "
                         "ON CONFLICT (worker_id) DO UPDATE SET beat_at = EXCLUDED.beat_at", (worker_id, now))

    def status(self, now: datetime) -> dict[str, Any]:
        with self._auto() as conn, conn.cursor() as cur:
            cur.execute("SELECT max(beat_at) FROM worker_heartbeats")
            beat = cur.fetchone()[0]
            cur.execute("SELECT count(*), min(created_at) FROM outbox WHERE dispatched_at IS NULL")
            depth, oldest = cur.fetchone()
            cur.execute("SELECT count(*) FILTER (WHERE dispatched_at IS NOT NULL),"
                        " count(*) FILTER (WHERE last_error IS NOT NULL) FROM outbox")
            dispatched, failed = cur.fetchone()
        return {"last_heartbeat_age_s": (now - beat).total_seconds() if beat else None,
                "queue_depth": depth, "oldest_queued_age_s": (now - oldest).total_seconds() if oldest else 0.0,
                "dispatched": dispatched, "failed": failed}
