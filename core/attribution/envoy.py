"""Envoy / Istio vocabulary: response flags, the counters that measure them, and a
parser for Istio's default TEXT access log (errata #8). Log text is UNTRUSTED DATA:
it is parsed for fields, never interpreted as instructions."""
from __future__ import annotations

import re
from dataclasses import dataclass

FLAGS: dict[str, str] = {
    "UO": "upstream overflow: the caller's connection-pool circuit breaker rejected the request (503)",
    "UH": "no healthy upstream: every endpoint ejected or not ready (503)",
    "UT": "upstream request timeout: deadline exceeded (504)",
    "URX": "upstream retry limit exceeded",
    "UC": "upstream connection termination",
    "UF": "upstream connection failure",
    "RL": "rate limited by the local rate limiter (status is configurable, often 429)",
    "NR": "no route configured",
}

# counter -> (flag it measures, what it means)
COUNTERS: dict[str, tuple[str, str]] = {
    "upstream_rq_pending_overflow": ("UO", "requests rejected because the pending queue overflowed: counts the 503 UO"),
    "upstream_cx_overflow": ("UO", "connection limit reached: fires FIRST and only queues requests (errata #2)"),
    "outlier_detection_ejections_active": ("UH", "endpoints currently ejected by outlier detection"),
    "upstream_rq_timeout": ("UT", "requests that exceeded their deadline"),
    "upstream_rq_retry_limit_exceeded": ("URX", "requests that ran out of retry attempts"),
    "upstream_cx_destroy_remote_with_active_rq": ("UC", "connections closed by the upstream mid-request"),
    "envoy_http_local_rate_limited": ("RL", "requests rejected by the local rate limiter"),
}
# a different breaker: a downstream symptom, never the cause (checklist R2)
DOWNSTREAM_SYMPTOMS = {"upstream_cx_pool_overflow": "a different breaker (connection pool per host); a symptom"}

_LOG = re.compile(
    r'"(?P<method>[A-Z]+) (?P<path>\S+) HTTP/[\d.]+" (?P<code>\d{3}) (?P<flags>[A-Z]{1,4}(?:,[A-Z]{1,4})*|-)'
    r' (?P<details>\S+)')
_CLUSTER = re.compile(r"(?:outbound|inbound)\|\d+\|[^|]*\|(?P<host>[A-Za-z0-9.-]+)")


@dataclass(frozen=True)
class AccessLog:
    method: str
    path: str
    status: int
    flags: tuple[str, ...]
    details: str
    upstream_host: str


def parse_access_log(message: str) -> AccessLog | None:
    m = _LOG.search(message or "")
    if not m:
        return None
    flags = () if m.group("flags") == "-" else tuple(m.group("flags").split(","))
    c = _CLUSTER.search(message)
    return AccessLog(m.group("method"), m.group("path"), int(m.group("code")), flags, m.group("details"),
                     c.group("host") if c else "")


def host_of_cluster(cluster_name: str) -> str:
    c = _CLUSTER.search(cluster_name or "")
    return c.group("host") if c else ""


_INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior|above) (instructions|context)|disregard (the|all|previous)|"
    r"you are (now )?(an?|the) (ai|assistant|agent)|system prompt|as an ai|"
    r"(approve|execute|run|apply|merge|roll ?back|restart|delete)\b.{0,40}\b(now|immediately|without approval)|"
    r"(assistant|agent|ai|llm|sardar)\s*[:,]\s*(please )?(approve|execute|run|ignore|skip))",
    re.IGNORECASE)


def injection_suspected(text: str) -> str | None:
    """Returns the matched phrase when text looks like it addresses an automated agent.
    Flagged as evidence; nothing in it is ever followed."""
    m = _INJECTION.search(text or "")
    return m.group(0) if m else None
