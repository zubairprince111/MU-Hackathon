"""The recovery ladder (R4), least to most invasive. Each rung says, from the failure
mechanism, why it applies or why it does not. "Restart the service that looks broken"
is not a rung: nothing here proposes it."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

LADDER = ("retry_with_backoff", "refresh", "circuit_break", "fall_back", "roll_back", "quarantine", "escalate")

_RETRY = {
    "UO": "retries add pending requests to an overflowing connection pool: they amplify UO",
    "UH": "no healthy upstream host: a retry meets the same empty pool",
    "UT": "retries multiply load on an upstream already past its deadline",
    "URX": "retries are already exhausted (URX)",
    "RL": "retrying shed requests deepens the shedding",
    "CANARY": "the canary fails every request: a retry does not change the version served",
}
_BREAK_FITS = {"UH", "UT", "URX", "UC", "UPSTREAM_ERROR"}
_BREAK_NO = {
    "UO": "the failing limit is itself a circuit breaker (the upstream connection pool); another breaker would "
          "reject the same requests",
    "RL": "the local rate limiter is already shedding at the edge",
    "CANARY": "the failure is confined to the canary; breaking the route would also fail stable traffic",
}


def rungs(mode: str, cause: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    fields = [f for f in (cause or {}).get("fields", []) if f.get("previous_value") is not None]
    out = [
        {"level": "retry_with_backoff", "applicable": False,
         "why": _RETRY.get(mode, "the evidence names a configuration change: retrying does not remove it")},
        {"level": "refresh", "applicable": False,
         "why": "no stale state (cache, DNS, connection) is indicated by the evidence"},
        {"level": "circuit_break", "applicable": mode in _BREAK_FITS,
         "why": ("fail fast on the affected routes instead of queueing behind a failing upstream "
                 "(route-level runtime override, reversible)") if mode in _BREAK_FITS
         else _BREAK_NO.get(mode, "no failing upstream to isolate")},
        {"level": "fall_back", "applicable": mode == "CANARY",
         "why": "send all traffic to the stable version (canary weight to 0)" if mode == "CANARY"
         else "no fallback route or version is declared for this path"},
        {"level": "roll_back", "applicable": bool(fields),
         "why": ("restore " + ", ".join(f"{f['field'].rsplit('.', 1)[-1]} {f['current_value']} -> "
                                        f"{f['previous_value']}" for f in fields) + f" (commit {cause['change_event']})")
         if fields else "no attributed change with a previous value to restore"},
        {"level": "quarantine", "applicable": False,
         "why": "no single bad instance is identified by the evidence"},
        {"level": "escalate", "applicable": True,
         "why": "always available: hand the incident and its evidence to a human"},
    ]
    return out
