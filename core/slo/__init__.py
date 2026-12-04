"""R1: SLI with self-explaining exclusions (Strategy + Specification) and the burn ladder."""
from core.slo.burn import BurnReport, TierDecision, evaluate_budget
from core.slo.exclusions import RULES, ExclusionRule, resolve
from core.slo.sli import ExclusionResult, SliMeasurement, measure_from_metrics, measure_from_requests
from core.slo.windows import describe, parse_duration

__all__ = ["RULES", "BurnReport", "ExclusionResult", "ExclusionRule", "SliMeasurement", "TierDecision", "describe",
           "evaluate_budget", "measure_from_metrics", "measure_from_requests", "parse_duration", "resolve"]
