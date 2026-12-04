"""Worker: runs separately from the API. Dispatches the transactional outbox and
writes a heartbeat. If it stops, the API stays ready and work stays queued; when it
returns it resumes from the outbox (at-least-once delivery, idempotent handlers)."""
from __future__ import annotations

import logging
import os
import socket
import time
from collections.abc import Callable
from typing import Any

from adapters.wiring import Container, build
from core.application.analysis import TOPIC_ANALYSE
from core.application.service import TOPIC_EXECUTE
from core.ports import OutboxMessage

log = logging.getLogger("cbo.worker")
WORKER_ID = os.environ.get("CBO_WORKER_ID", f"worker-{socket.gethostname()}")


def handlers(c: Container) -> dict[str, Callable[[dict[str, Any]], Any]]:
    return {
        TOPIC_EXECUTE: lambda p: c.service.complete_action(p["incident_id"], p["action_id"], p["idempotency_key"],
                                                           c.remediation),
        TOPIC_ANALYSE: lambda p: run_analysis(c, p),
    }


def run_analysis(c: Container, p: dict[str, Any]) -> dict[str, Any]:
    """At-least-once delivery: a key that already has a result is not analysed again."""
    key = p["key"]
    with c.store.transaction() as tx:
        done = tx.idempotency.get(key)
    if done is not None:
        return done.outcome
    result = c.analysis.analyse(c.sources(p["scenario"], p.get("reading")))
    outcome = {"incident_id": result.get("incident_id"), "ended_at": result.get("ended_at"),
               "reason": result.get("reason")}
    with c.store.transaction() as tx:
        tx.idempotency.save(key, key, outcome, recorded_at=c.clock.now())
    return outcome


def dispatch_once(c: Container, limit: int = 10) -> int:
    """Claim and handle up to `limit` outbox messages. Returns how many were handled."""
    table = handlers(c)
    done = 0
    for msg in c.store.claim(limit, c.clock.now()):
        done += _handle(c, table, msg)
    return done


def _handle(c: Container, table: dict, msg: OutboxMessage) -> int:
    handler = table.get(msg.topic)
    if handler is None:
        c.store.mark_failed(msg.id, f"no handler for topic {msg.topic}", c.clock.now())
        return 0
    try:
        handler(msg.payload)
    except Exception as err:  # noqa: BLE001 - keep the message, record why, retry later
        log.exception("outbox message %s failed", msg.id)
        c.store.mark_failed(msg.id, f"{type(err).__name__}: {err}", c.clock.now())
        return 0
    c.store.mark_dispatched(msg.id, c.clock.now())
    return 1


def run(c: Container) -> None:
    s = c.settings
    last_beat = 0.0
    log.info("worker %s started (store=%s)", WORKER_ID, s.store)
    while True:
        now = time.monotonic()
        try:
            if now - last_beat >= s.worker_heartbeat_interval_s:
                c.store.heartbeat(WORKER_ID, c.clock.now())
                last_beat = now
            dispatch_once(c)
        except Exception:  # noqa: BLE001 - store down: keep running, try again
            log.exception("worker cycle failed; retrying")
        time.sleep(s.worker_poll_interval_s)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    container = build()
    if hasattr(container.store, "migrate"):
        container.store.migrate()
    run(container)
