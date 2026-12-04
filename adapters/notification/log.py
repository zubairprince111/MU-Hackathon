"""Notification adapter that writes to the process log (no external service)."""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Any

log = logging.getLogger("cbo.notify")


class LogNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []

    def notify(self, topic: str, payload: Mapping[str, Any]) -> None:
        self.sent.append((topic, dict(payload)))
        log.info("notify %s %s", topic, json.dumps(dict(payload), default=str))
