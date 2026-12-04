"""R4: build a recovery plan from the attribution (R2) and blast radius (R3), then run
every proposed action through the safety chain.

Outcome (Section 9): AWAITING_APPROVAL when any action needs approval, EXECUTING when
all are eligible to run, ESCALATED when the platform refuses or cannot proceed, e.g.
when another controller is already fighting over the object (contention).
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from core.model import ChangeEvent, ConfigRevision, ControlPlaneObject, MetricSeries, Topology
from core.planning.guards import ALLOW, HOLD, REFUSE, SafetyChain, default_chain
from core.planning.ladder import LADDER, rungs


@dataclass(frozen=True)
class SafetyContext:
    now: datetime
    human_recency_minutes: int
    emergency_pattern: str
    autonomy: str  # L0 | L1 | L2 | L3 (L0 forced while the kill switch is on)
    l3_allowlist: tuple[str, ...] = ()
    contention_signals: tuple[str, ...] = ()
    approver_roles: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlanInput:
    incident_id: str
    cause: Mapping[str, Any] | None
    failure_mode: str
    impact: Mapping[str, Any]
    topology: Topology
    revisions: Sequence[ConfigRevision]
    change_events: Sequence[ChangeEvent]
    metrics: Sequence[MetricSeries]
    evidence: Mapping[str, Sequence[str]]
    ctx: SafetyContext


@dataclass
class Plan:
    plan_id: str
    ladder: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    next_status: str
    reason: str
    contention: dict[str, Any] | None = None
    autonomy: str = ""
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _blast(obj: ControlPlaneObject | None, inp: PlanInput, routes: Sequence[str] = ()) -> dict[str, Any]:
    affected = set(inp.impact.get("affected", {}).get("services", []))
    topo = inp.topology
    if obj is None:
        return {"scope": "routes", "routes": list(routes), "services": [], "beyond_incident": []}
    svc = topo.service_for_host(obj.host) if obj.host else obj.workload
    callers = sorted({d["from"] for d in topo.dependencies if d.get("to") == svc and d.get("from")})
    services = sorted({svc, *callers} - {""})
    via = [r.route for r in topo.routes if svc in r.upstreams or r.service == svc]
    return {"scope": "object", "object": obj.ref, "services": services, "routes": via,
            "beyond_incident": [s for s in services if s not in affected]}


def _key(incident_id: str, action: str, target: str, changes: Any) -> str:
    digest = hashlib.sha256(json.dumps(changes, sort_keys=True).encode()).hexdigest()[:12]
    return f"{incident_id}:{action}:{target}:{digest}"


def _candidates(inp: PlanInput, ladder: list[dict[str, Any]]) -> list[dict[str, Any]]:
    applicable = {r["level"] for r in ladder if r["applicable"]}
    ev = [i for ids in inp.evidence.values() for i in ids]
    out: list[dict[str, Any]] = []
    cause = inp.cause or {}
    obj = inp.topology.object(cause.get("object", "")) if cause else None
    if "circuit_break" in applicable:
        routes = [r["route"] for r in inp.impact.get("affected", {}).get("routes", [])]
        if routes:
            target = "routes:" + ",".join(routes)
            out.append({"ladder_level": "circuit_break", "action": "circuit_break", "path": "runtime",
                        "target": target, "field": "circuit_breaker", "value": "open",
                        "changes": [{"route": r, "from": "closed", "to": "open"} for r in routes],
                        "idempotency": "idempotent",
                        "reversibility": {"reversible": True, "assessment": "close the breaker; no data changes"},
                        "blast_radius": _blast(None, inp, routes)})
    if "fall_back" in applicable and obj is not None and obj.kind == "Rollout":
        changes = [{"field": f, "from": v, "to": "0"} for f, v in obj.fields.items() if f.endswith("canary.weight")]
        if changes:
            out.append({"ladder_level": "fall_back", "action": "fall_back", "path": "git", "target": obj.ref,
                        "field": changes[0]["field"], "value": "0", "changes": changes, "idempotency": "idempotent",
                        "reversibility": {"reversible": True, "assessment": "restore the canary weight by revert"},
                        "blast_radius": _blast(obj, inp)})
    if "roll_back" in applicable and obj is not None:
        changes = [{"field": f["field"], "from": f["current_value"], "to": f["previous_value"]}
                   for f in cause.get("fields", []) if f.get("previous_value") is not None]
        owned = inp.topology.application_for(obj) is not None
        base = {"ladder_level": "roll_back", "action": "roll_back", "target": obj.ref, "field": changes[0]["field"],
                "value": changes[0]["to"], "changes": changes, "idempotency": "idempotent",
                "blast_radius": _blast(obj, inp), "reverts": cause.get("change_event")}
        if owned:
            out.append({**base, "path": "git",
                        "reversibility": {"reversible": True,
                                          "assessment": f"a revert PR of {cause.get('change_event')}; undone by "
                                                        "reverting the revert"},
                        "how": f"revert PR for commit {cause.get('change_event')} in {obj.repository}"})
        out.append({**base, "path": "direct",
                    "reversibility": {"reversible": True,
                                      "assessment": "set the live field back; the prior value is recorded"},
                    "how": "patch the live object out of band" + (" (GitOps-owned)" if owned else "")})
    for a in out:
        a["evidence"] = ev
        a["dry_run"] = {"target": a["target"], "changes": a["changes"], "path": a["path"]}
        a["idempotency_key"] = _key(inp.incident_id, a["action"], a["target"], a["changes"])
    return out


def _contention(inp: PlanInput, actions: list[dict[str, Any]]) -> dict[str, Any] | None:
    for a in actions:
        obj = inp.topology.object(a["target"])
        app = inp.topology.application_for(obj) if obj else None
        if obj is None or app is None:
            continue
        hits = [m for m in inp.metrics if m.name in inp.ctx.contention_signals and m.value > 0
                and m.labels.get("resource") == obj.ref]
        if hits:
            n = sum(m.value for m in hits)
            ctl = inp.topology.controller_name or "the GitOps controller"
            return {"object": obj.ref, "application": app.name, "controller": ctl, "reverts": n,
                    "evidence": [m.id for m in hits],
                    "reason": f"two controllers contend for {obj.ref}: {app.name} ({ctl}) self-heal reverted "
                              f"{n:g} out-of-band write(s) in the window ({', '.join(m.id for m in hits)}). The "
                              "platform will not add another out-of-band writer and hands over to a human."}
    return None


def plan(inp: PlanInput, chain: SafetyChain | None = None) -> Plan:
    chain = chain or default_chain()
    ladder = rungs(inp.failure_mode, inp.cause)
    actions = _candidates(inp, ladder)
    actions.sort(key=lambda a: (LADDER.index(a["ladder_level"]), a["path"] != "git"))
    for n, a in enumerate(actions, 1):
        a["action_id"] = f"{inp.incident_id}-ACT-{n}"
        final, verdicts = chain.evaluate(a, inp)
        a["guards"], a["final"] = verdicts, final
        a["requires_approval"] = final == HOLD
        holds = [f"{v['guard']}: {v['reason']}" for v in verdicts if v["verdict"] == HOLD]
        refusals = [f"{v['guard']}: {v['reason']}" for v in verdicts if v["verdict"] == REFUSE]
        a["approval_reason"] = "; ".join(holds)
        a["refusal_reason"] = "; ".join(refusals)
    pid = f"PLAN-{inp.incident_id}-{hashlib.sha256(json.dumps([a['idempotency_key'] for a in actions]).encode()).hexdigest()[:8]}"
    contention = _contention(inp, actions)
    runnable = [a for a in actions if a["final"] != REFUSE]
    git = next((a for a in runnable if a["path"] == "git"), None)
    if contention:
        rec = f" Recommended once a human resumes: {git['action_id']} ({git['how']})." if git else ""
        nxt, why = "ESCALATED", contention["reason"] + rec
    elif not runnable:
        nxt = "ESCALATED"
        why = ("every remediation was refused: " + " | ".join(f"{a['action_id']}: {a['refusal_reason']}"
                                                               for a in actions)) if actions \
            else "no rung of the recovery ladder applies to this failure; a human must decide"
    elif all(a["final"] == ALLOW for a in runnable):
        nxt, why = "EXECUTING", "every proposed action is eligible to run without approval"
    else:
        held = [a["action_id"] for a in runnable if a["final"] == HOLD]
        nxt, why = "AWAITING_APPROVAL", f"action(s) {', '.join(held)} need a named human's approval"
    return Plan(plan_id=pid, ladder=ladder, actions=actions, next_status=nxt, reason=why, contention=contention,
                autonomy=inp.ctx.autonomy)
