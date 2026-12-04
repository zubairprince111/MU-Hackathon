"""Observe stage, detection part: decides whether the measured window is an
incident. Each anomaly names its kind, scope and the numbers behind it; with no
anomaly the pipeline ENDS here with that reason recorded."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from core.config import DetectionConfig
from core.model import MetricSeries
from core.slo.burn import BurnReport
from core.slo.sli import SliMeasurement


def detect(m: SliMeasurement, report: BurnReport, metrics: Sequence[MetricSeries],
           cfg: DetectionConfig) -> tuple[list[dict[str, Any]], str]:
    found: list[dict[str, Any]] = []
    burn = report.single_window_burn
    if burn is not None and burn > cfg.min_user_burn:
        found.append({"kind": "user_visible_burn", "scope": m.service,
                      "detail": f"user-visible error rate {m.error_rate:.3%} = {burn:.1f}x burn over "
                                f"{report.single_window} (threshold {cfg.min_user_burn}x)"})
    c = m.canary or {}
    if c.get("requests") and (c.get("error_rate") or 0) > cfg.canary_error_rate:
        found.append({"kind": "canary_failing", "scope": "canary",
                      "detail": f"{c['failed']:,} of {c['requests']:,} canary requests failed "
                                f"({c['error_rate']:.1%}); excluded from the user SLI but real user pain"})
    s = m.shed or {}
    if s.get("requests") and (s.get("rate") or 0) > cfg.shed_rate:
        found.append({"kind": "load_shedding", "scope": m.measured_at,
                      "detail": f"{s['requests']:,} requests shed by the limiter ({s['rate']:.1%} of edge traffic)"})
    if cfg.pod_not_ready:
        for x in metrics:
            if x.name == "kube_pod_container_status_waiting_reason" and x.value > 0:
                found.append({"kind": "pod_unhealthy", "scope": x.labels.get("pod", "?"),
                              "detail": f"pod {x.labels.get('pod')} {x.labels.get('reason')}", "evidence": [x.id]})
    if found:
        return found, "; ".join(a["detail"] for a in found)
    why = (f"no anomaly: user-visible burn {burn if burn is not None else 0:.2f}x <= {cfg.min_user_burn}x, "
           f"canary and limiter within thresholds, all pods ready")
    return [], why
