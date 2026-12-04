"""Integration tests against a REAL PostgreSQL 16.

Uses $CBO_TEST_DATABASE_URL if set (e.g. the docker-compose Postgres), otherwise an
embedded PostgreSQL started by the `pgserver` dev dependency (no Docker, no admin).
Each test gets its own fresh database."""
from __future__ import annotations

import os
import uuid
from dataclasses import replace
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture(scope="session")
def pg_admin_url(tmp_path_factory):
    url = os.environ.get("CBO_TEST_DATABASE_URL")
    if url:
        yield url
        return
    pgserver = pytest.importorskip("pgserver", reason="set CBO_TEST_DATABASE_URL or install the dev group")
    srv = pgserver.get_server(str(tmp_path_factory.mktemp("pg") / "data"), cleanup_mode="stop")
    yield srv.get_uri()
    srv.cleanup()


@pytest.fixture
def pg_url(pg_admin_url):
    name = f"cbo_test_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(pg_admin_url, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    base, _, query = pg_admin_url.partition("?")
    url = base.rsplit("/", 1)[0] + f"/{name}" + (f"?{query}" if query else "")
    yield url
    with psycopg.connect(pg_admin_url, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def pg_container(pg_url, fixtures_dir):
    from adapters.config.loader import load_platform
    from adapters.store.postgres.store import PostgresStore
    from adapters.wiring import build

    def make():
        store = PostgresStore(pg_url)
        store.migrate()
        return build(replace(load_platform(), fixtures_dir=Path(fixtures_dir), telemetry="fixture"), store=store)
    return make
