-- Cha-Bagan Ops AI shared store. Every API instance and the worker use the same
-- database, so idempotency keys and the outbox are shared (R17).

CREATE TABLE IF NOT EXISTS events (
    global_pos   BIGSERIAL UNIQUE,
    stream_id    TEXT        NOT NULL,
    seq          INTEGER     NOT NULL,
    event_type   TEXT        NOT NULL,
    occurred_at  TIMESTAMPTZ NOT NULL,
    actor        TEXT        NOT NULL,
    role         TEXT        NOT NULL,
    record_id    TEXT        NOT NULL,
    note         TEXT        NOT NULL DEFAULT '',
    before       JSONB,
    after        JSONB,
    data         JSONB       NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (stream_id, seq)          -- optimistic concurrency: a second writer of seq N fails
);

-- Append-only: history is never rewritten or re-timestamped.
CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'events are append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS events_no_update ON events;
CREATE TRIGGER events_no_update BEFORE UPDATE OR DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION events_append_only();

CREATE TABLE IF NOT EXISTS idempotency (
    key           TEXT PRIMARY KEY,
    request_hash  TEXT        NOT NULL,
    outcome       JSONB       NOT NULL,
    recorded_at   TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS outbox (
    id             BIGSERIAL PRIMARY KEY,
    topic          TEXT        NOT NULL,
    payload        JSONB       NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL,
    dispatched_at  TIMESTAMPTZ,
    attempts       INTEGER     NOT NULL DEFAULT 0,
    claimed_until  TIMESTAMPTZ,
    last_error     TEXT
);
CREATE INDEX IF NOT EXISTS outbox_pending ON outbox (id) WHERE dispatched_at IS NULL;

CREATE TABLE IF NOT EXISTS sagas (
    saga_id     TEXT PRIMARY KEY,
    state       JSONB       NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS worker_heartbeats (
    worker_id  TEXT PRIMARY KEY,
    beat_at    TIMESTAMPTZ NOT NULL
);

-- CQRS read model, updated in the same transaction as the events it is built from.
CREATE TABLE IF NOT EXISTS incident_view (
    id       TEXT PRIMARY KEY,
    version  INTEGER NOT NULL,
    view     JSONB   NOT NULL
);
