"""Mechanism knowledge: which configuration fields can produce which failure mode.

This is general Envoy/Istio/Kubernetes behaviour, not an answer key: no record IDs,
commits or scenario names appear here. Candidates are ranked by whether their
change can produce the OBSERVED mechanism, never by how recent they are.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FieldEffect:
    suffix: str  # matched against the END of the changed field path
    direction: str  # tighten (value lowered) | loosen (value raised) | any
    strength: str  # direct: produces the failure itself | contributing: shapes or amplifies it
    effect: str


MODES: dict[str, dict] = {
    "UO": {
        "label": "upstream overflowing its connection pool (503 UO)",
        "counter": "upstream_rq_pending_overflow", "early_signal": "upstream_cx_overflow",
        "fields": (
            FieldEffect("connectionPool.http.http1MaxPendingRequests", "tighten", "direct",
                        "a smaller pending queue overflows: excess requests are rejected at once with 503 UO, "
                        "counted by upstream_rq_pending_overflow"),
            FieldEffect("connectionPool.http.http2MaxRequests", "tighten", "direct",
                        "fewer concurrent requests allowed: excess requests are rejected with 503 UO"),
            FieldEffect("connectionPool.tcp.maxConnections", "tighten", "contributing",
                        "fewer connections: excess requests queue first (upstream_cx_overflow); they fail with "
                        "503 UO only when the pending queue also overflows"),
        )},
    "UH": {
        "label": "no healthy upstream (503 UH)", "counter": "outlier_detection_ejections_active", "early_signal": "",
        "fields": (
            FieldEffect("outlierDetection.consecutive5xxErrors", "tighten", "direct",
                        "endpoints are ejected after fewer errors"),
            FieldEffect("outlierDetection.maxEjectionPercent", "loosen", "direct",
                        "a larger share of endpoints may be ejected at once"),
            FieldEffect("outlierDetection.baseEjectionTime", "loosen", "contributing",
                        "ejected endpoints stay out longer"),
            FieldEffect("subsets", "any", "direct", "traffic routed to a subset with no endpoints"),
            FieldEffect("spec.replicas", "tighten", "contributing", "fewer endpoints to serve traffic"),
        )},
    "UT": {
        "label": "deadline exceeded (504 UT)", "counter": "upstream_rq_timeout", "early_signal": "",
        "fields": (
            FieldEffect("timeout", "tighten", "direct", "a shorter deadline cuts slow requests off with 504 UT"),
            FieldEffect("retries.perTryTimeout", "tighten", "contributing", "each attempt gets less time"),
        )},
    "URX": {
        "label": "retries exhausted (URX)", "counter": "upstream_rq_retry_limit_exceeded", "early_signal": "",
        "fields": (FieldEffect("retries.attempts", "any", "contributing", "changes how many attempts are made"),)},
    "RL": {
        "label": "local rate limiting (RL)", "counter": "envoy_http_local_rate_limited", "early_signal": "",
        "fields": (
            FieldEffect("token_bucket.max_tokens", "tighten", "direct", "a smaller bucket sheds more requests"),
            FieldEffect("token_bucket.tokens_per_fill", "tighten", "direct", "a slower refill sheds more requests"),
            FieldEffect("token_bucket.fill_interval", "loosen", "direct", "a longer refill interval sheds more"),
        )},
    "CANARY": {
        "label": "failures confined to canary traffic", "counter": "http_requests_errors_total", "early_signal": "",
        "fields": (
            FieldEffect("containers[0].image", "any", "direct", "a new build is serving the canary traffic"),
            FieldEffect("canary.weight", "loosen", "contributing", "more traffic sent to the canary"),
        )},
}

# Changes that do not cause failures but multiply load (reported as amplifiers).
AMPLIFIERS = (FieldEffect("retries.attempts", "loosen", "contributing",
                          "each failed request is retried, multiplying upstream load"),)

_NUM = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*(ms|s|m|h)?\s*$")
_UNIT = {None: 1.0, "ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}


def as_number(value: str | None) -> float | None:
    m = _NUM.match(str(value)) if value is not None else None
    return float(m.group(1)) * _UNIT[m.group(2)] if m else None


def direction_ok(effect: FieldEffect, previous: str | None, current: str | None) -> bool | None:
    """True/False when the change moves the field the way the mechanism needs;
    None when the values cannot be compared."""
    if effect.direction == "any":
        return previous != current
    p, c = as_number(previous), as_number(current)
    if p is None or c is None:
        return None
    return c < p if effect.direction == "tighten" else c > p


def matching_effect(mode: str, field: str | None) -> FieldEffect | None:
    for fe in MODES.get(mode, {}).get("fields", ()):
        if field_matches(fe, field):
            return fe
    return None


def field_matches(fe: FieldEffect, field: str | None) -> bool:
    """Exact path-suffix match (never fuzzy): 'a.b.timeout' matches 'timeout';
    'spec.subsets[1].labels' matches 'subsets'."""
    if not field:
        return False
    return field.endswith(fe.suffix) and (field == fe.suffix or field[-len(fe.suffix) - 1] in ".]") \
        or f".{fe.suffix}[" in f".{field}" or f".{fe.suffix}." in f".{field}"
