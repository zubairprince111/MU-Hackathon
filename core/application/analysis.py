"""The analysis pipeline (Pipes and Filters): Collect -> Observe -> Correlate ->
Attribute -> Decide (severity R3, plan + safety chain R4). Remediate/Verify/Learn
extend it in later phases.

Each stage takes typed input from the previous one and may END the chain with a
reason that is returned and, once an incident exists, recorded in its history.
Telemetry and change data arrive only through ports; nothing here knows whether
they came from a fixture or a live backend.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from core.attribution import AttributionInput, attribute
from core.config import Policy, SloConfig, SloSpec
from core.impact import ImpactInput, assess
from core.lifecycle import Status
from core.planning import PlanInput, SafetyContext, plan
from core.ports import ChangeEvents, LogQuery, MetricsQuery, ServiceDirectory, TraceQuery
from core.slo import SliMeasurement, evaluate_budget, measure_from_metrics, measure_from_requests
from core.slo.detect import detect

TOPIC_ANALYSE = "analysis.run"
AGENT, AGENT_ROLE = "sardar", "agent"
SYSTEM, SYSTEM_ROLE = "platform", "system"


@dataclass(frozen=True)
class Sources:
    metrics: MetricsQuery
    logs: LogQuery
    traces: TraceQuery
    changes: ChangeEvents
    directory: ServiceDirectory
    label: dict[str, Any]

    @staticmethod
    def single(adapter: Any, label: dict[str, Any]) -> Sources:
        return Sources(adapter, adapter, adapter, adapter, adapter, label)


def indicator_block(m_req: SliMeasurement, m_met: SliMeasurement, slo: SloConfig, spec: SloSpec) -> dict[str, Any]:
    """Everything needed to recompute budget and burn later WITHOUT re-ingesting:
    the stored counts from both paths plus the config that was in force."""
    report = evaluate_budget(m_req, spec.objective, spec.window_days, slo.burn_ladder,
                             slo.long_window_prior_error_rate, slo.long_window_prior_assumption)
    agree = (m_req.user_visible_total == m_met.user_visible_total and
             m_req.user_visible_failed == m_met.user_visible_failed)
    return {
        "measurements": {"request_observations": m_req.to_dict(), "metric_series": m_met.to_dict()},
        "paths_agree": agree,
        "evaluation": report.to_dict(),
        "config": {"objective": spec.objective, "window_days": spec.window_days, "exclusions": list(spec.exclusions),
                   "ladder": [t.__dict__ for t in slo.burn_ladder],
                   "prior": {"assumption": slo.long_window_prior_assumption,
                             "error_rate": slo.long_window_prior_error_rate}},
    }


def recompute(indicator: dict[str, Any], slo: SloConfig, spec: SloSpec, *, objective: float | None = None,
              window_days: int | None = None) -> dict[str, Any]:
    """Budget, burn and tiers from STORED counts under the current (or given) objective."""
    m = SliMeasurement.from_dict(indicator["measurements"]["request_observations"])
    report = evaluate_budget(m, objective if objective is not None else spec.objective,
                             window_days or spec.window_days, slo.burn_ladder,
                             slo.long_window_prior_error_rate, slo.long_window_prior_assumption)
    return {"measured_sli": m.sli, "stored_counts": {"total": m.user_visible_total, "failed": m.user_visible_failed},
            "evaluation": report.to_dict(), "recomputed_from": "stored indicator_computed event (no re-ingest)"}


class AnalysisService:
    def __init__(self, incidents, slo_provider: Callable[[], SloConfig], policy: Policy,
                 autonomy: Callable[[], str] | None = None):
        self.incidents = incidents  # IncidentService (driving port implementation)
        self.slo_provider = slo_provider
        self.policy = policy
        # current autonomy level (L0 is forced while the kill switch is on); policy default otherwise
        self.autonomy = autonomy or (lambda: policy.default_autonomy)

    def _spec(self, slo: SloConfig, src: Sources) -> SloSpec | None:
        topo = src.directory.topology()
        for spec in slo.slos:
            svc = topo.service(spec.service)
            if svc and svc.on_edge_path:
                return spec
        return None

    def analyse(self, src: Sources) -> dict[str, Any]:
        slo = self.slo_provider()
        spec = self._spec(slo, src)
        if spec is None:
            return {"incident_id": None, "ended_at": "observe",
                    "reason": "no configured SLO targets an edge-path service in this data: off-edge services are "
                              "reported on internal metrics only"}
        # Collect + Observe
        window = src.metrics.window()
        topo = src.directory.topology()
        m_req = measure_from_requests(src.metrics.request_observations(), spec, window, topo.canary_routes)
        m_met = measure_from_metrics(src.metrics.series(), spec, window)
        block = indicator_block(m_req, m_met, slo, spec)
        report = evaluate_budget(m_req, spec.objective, spec.window_days, slo.burn_ladder,
                                 slo.long_window_prior_error_rate, slo.long_window_prior_assumption)
        anomalies, why = detect(m_req, report, src.metrics.series(), slo.detection)
        if not anomalies:
            return {"incident_id": None, "ended_at": "observe", "reason": why, "indicator": block}

        svc = self.incidents
        iid = svc.open_incident(summary=why, service=spec.service, actor=SYSTEM, role=SYSTEM_ROLE,
                                data={"anomalies": anomalies, "source": dict(src.label),
                                      "window": {"start": window.start.isoformat(), "end": window.end.isoformat()}})
        svc.record(iid, lambda inc: inc.decide_indicator(block, actor=SYSTEM, role=SYSTEM_ROLE, note=(
            f"SLI {m_req.sli:.4%} ({m_req.user_visible_failed:,}/{m_req.user_visible_total:,} failed) from request "
            f"rows; metric path {'agrees' if block['paths_agree'] else 'DIFFERS'}; single-window burn "
            f"{report.single_window_burn:.1f}x; " + (f"tier {report.paging_tier} pages" if report.paging_tier
                                                    else "no tier pages under the stated assumption")
            if m_req.sli is not None else "no user-visible traffic")))
        svc.transition(iid, to=Status.ATTRIBUTING.value, actor=SYSTEM, role=SYSTEM_ROLE, reason="always next")

        # Correlate + Attribute
        a = attribute(AttributionInput(
            service=spec.service, objective=spec.objective, window_start=window.start, window_end=window.end,
            measurement=m_req, metrics=src.metrics.series(), logs=src.logs.lines(), spans=src.traces.spans(),
            revisions=src.changes.revisions(), change_events=src.changes.events(),
            sources_searched=src.changes.sources(), topology=topo,
            emergency_pattern=self.policy.emergency_commit_pattern, min_user_burn=slo.detection.min_user_burn,
            canary_error_rate=slo.detection.canary_error_rate))
        details = a.to_dict()
        if a.decision == "attributed":
            svc.record(iid, lambda inc: inc.decide_attribution(a.cause, a.evidence, a.ruled_out, actor=AGENT,
                                                               role=AGENT_ROLE, note=a.reason, details=details))
        else:
            svc.record(iid, lambda inc: inc.decide_decline(a.reason, a.missing, actor=AGENT, role=AGENT_ROLE,
                                                           details=details))

        # R3: blast radius + severity (from measured impact, recorded either way)
        imp = assess(ImpactInput(spec=spec, measurement=m_req, evaluation=report, attribution=details, topology=topo,
                                 metrics=src.metrics.series(), severity=slo.severity, detection=slo.detection),
                     prior_error_rate=slo.long_window_prior_error_rate)
        svc.record(iid, lambda inc: inc.decide_severity(imp.severity["level"], imp.severity["reason"],
                                                        actor=SYSTEM, role=SYSTEM_ROLE, details=imp.to_dict()))
        if a.decision != "attributed":
            svc.transition(iid, to=Status.NEEDS_REVIEW.value, actor=SYSTEM, role=SYSTEM_ROLE,
                           reason="evidence insufficient: " + "; ".join(a.missing))
            return {"incident_id": iid, "ended_at": "attribute", "reason": a.reason, "incident": svc.get_incident(iid)}
        svc.transition(iid, to=Status.ATTRIBUTED.value, actor=SYSTEM, role=SYSTEM_ROLE,
                       reason="object, field and values named with metric, log and span evidence and "
                              f"{len(a.ruled_out)} ruled-out alternative(s)")

        # Decide (R4): recovery ladder + safety chain. Code guards decide; the model never does.
        svc.transition(iid, to=Status.PLANNING.value, actor=SYSTEM, role=SYSTEM_ROLE, reason="always next")
        pol = self.policy
        p = plan(PlanInput(
            incident_id=iid, cause=a.cause, failure_mode=details["failure_mode"]["code"], impact=imp.to_dict(),
            topology=topo, revisions=src.changes.revisions(), change_events=src.changes.events(),
            metrics=src.metrics.series(), evidence=a.evidence,
            ctx=SafetyContext(now=window.end, human_recency_minutes=pol.human_recency_minutes,
                              emergency_pattern=pol.emergency_commit_pattern, autonomy=self.autonomy(),
                              l3_allowlist=pol.l3_allowlist, contention_signals=pol.contention_signals,
                              approver_roles=pol.allowed("approve_action"))))
        meta = {k: v for k, v in p.to_dict().items() if k not in ("actions", "plan_id")}
        meta["clock"] = {"now": window.end.isoformat(), "basis": "end of the observed window (assumption A5)"}
        svc.record(iid, lambda inc: inc.decide_plan(p.plan_id, p.actions, actor=AGENT, role=AGENT_ROLE, details=meta,
                                                    request_approvals=p.next_status == Status.AWAITING_APPROVAL.value))
        svc.transition(iid, to=p.next_status, actor=SYSTEM, role=SYSTEM_ROLE, reason=p.reason)
        ended = "decide" if p.next_status != Status.EXECUTING.value else None
        return {"incident_id": iid, "ended_at": ended, "reason": p.reason, "incident": svc.get_incident(iid)}
