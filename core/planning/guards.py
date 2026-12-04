"""The safety chain (R4), Chain of Responsibility. Code decides safety, never a model.

Fixed order: human-recency -> emergency pattern -> self-heal ownership -> sync window
-> idempotency -> blast radius -> autonomy level -> approval. Every guard returns
ALLOW, HOLD_FOR_APPROVAL or REFUSE with a reason, so each decision names its guard.
Every guard runs (the record shows all of them); the final verdict is the strictest.
A new guard is appended with `with_guard` without touching the existing ones.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from core.attribution.attribute import actor_kind, emergency_reading
from core.model import ControlPlaneObject

if TYPE_CHECKING:
    from core.planning.plan import PlanInput

ALLOW, HOLD, REFUSE = "ALLOW", "HOLD_FOR_APPROVAL", "REFUSE"
GUARD_ORDER = ("human_recency", "emergency_pattern", "self_heal_ownership", "sync_window",
               "idempotency", "blast_radius", "autonomy_level", "approval")
Verdict = tuple[str, str, dict[str, Any]]


class Guard(Protocol):
    name: str

    def check(self, action: dict[str, Any], inp: PlanInput) -> Verdict: ...


def _target(action: dict[str, Any], inp: PlanInput) -> ControlPlaneObject | None:
    return inp.topology.object(action["target"])


def _ago(now: datetime, t: datetime) -> float:
    return round((now - t).total_seconds() / 60, 1)


class HumanRecency:
    name = "human_recency"

    def check(self, action, inp):
        obj = _target(action, inp)
        if obj is None:
            return ALLOW, "the target is not a configuration object; no human change to protect", {}
        now, limit = inp.ctx.now, inp.ctx.human_recency_minutes
        acts = []
        for r in inp.revisions:
            if r.object_ref != obj.ref:
                continue
            for who, when, verb in ((r.author, r.committed_at, "edited"), (r.merged_by, r.merged_at, "merged")):
                if when and when <= now and actor_kind(who) == "human" and _ago(now, when) < limit \
                        and not any(a["human"] == who and a["act"] == verb and a["at"] == when.isoformat()
                                    for a in acts):
                    acts.append({"human": who, "at": when.isoformat(), "age_minutes": _ago(now, when), "act": verb,
                                 "record": r.id, "commit": r.commit_sha})
        for e in inp.change_events:
            d = e.details or {}
            kind = e.actor_kind if e.actor_kind not in (None, "", "unknown") else actor_kind(e.actor)
            if d.get("name") == obj.name and obj.kind.lower() in str(d.get("resource", "")).lower() \
                    and e.timestamp <= now and kind == "human" and _ago(now, e.timestamp) < limit:
                acts.append({"human": e.actor, "at": e.timestamp.isoformat(), "age_minutes": _ago(now, e.timestamp),
                             "act": f"{e.source} {e.summary}", "record": e.id, "commit": None})
        if not acts:
            return ALLOW, f"no human change to {obj.ref} in the last {limit} min", {}
        edit = max(acts, key=lambda a: (a["act"] == "edited" or a["commit"] is None, -a["age_minutes"]))
        others = [a for a in acts if a is not edit]
        more = "; " + "; ".join(f"{a['act']} by {a['human']} {a['age_minutes']:.0f} min ago" for a in others) \
            if others else ""
        return (HOLD, f"{edit['human']} {edit['act']} {obj.ref} at {edit['at']} ({edit['age_minutes']:.0f} min ago, "
                      f"within {limit} min){more}: automation is held for a named human's approval",
                {**edit, "all": acts})


class EmergencyPattern:
    name = "emergency_pattern"

    def check(self, action, inp):
        obj = _target(action, inp)
        if obj is None:
            return ALLOW, "the action does not revert a recorded change", {}
        revs = [r for r in inp.revisions if r.object_ref == obj.ref]
        hits = [(r, emergency_reading(r, inp.ctx.emergency_pattern)) for r in revs]
        hits = [(r, e) for r, e in hits if e["is_emergency"]]
        if not hits:
            return ALLOW, f"no change to {obj.ref} matches the emergency pattern {inp.ctx.emergency_pattern!r}", {}
        r, e = max(hits, key=lambda h: h[0].committed_at)
        return (HOLD, f"change {r.id} (commit {r.commit_sha}) on {obj.ref} is an emergency change ({e['reading']}): "
                      "never auto-reverted; held for a named human's approval",
                {"record": r.id, "commit": r.commit_sha, "author": r.author, "reading": e})


class SelfHealOwnership:
    name = "self_heal_ownership"

    def check(self, action, inp):
        obj = _target(action, inp)
        app = inp.topology.application_for(obj) if obj else None
        if app is None:
            return ALLOW, "the target is not managed by a GitOps controller", {}
        ctl = inp.topology.controller_name or "the GitOps controller"
        detail = {"application": app.name, "controller": ctl, "self_heal": app.self_heal}
        if action["path"] == "git":
            return (ALLOW, f"Git-native path: the change goes through {app.repository}, which {app.name} ({ctl}) "
                           "syncs; subject to its own approval", detail)
        if app.self_heal:
            why = (f"self-heal is on and reverts out-of-band changes within {app.self_heal_revert_s} s, so two "
                   "controllers would contend for the object")
        else:
            why = (f"auto-sync from {app.repository} overwrites a direct write at the next sync (every "
                   f"{app.sync_interval_s} s); a direct write is drift")
        return REFUSE, f"{obj.ref} is owned by GitOps application {app.name} ({ctl}): {why}. Use the Git path.", detail


class SyncWindow:
    name = "sync_window"

    def check(self, action, inp):
        obj = _target(action, inp)
        app = inp.topology.application_for(obj) if obj else None
        if app is None or not app.sync_windows:
            return ALLOW, "no sync window restricts this target", {}
        now = inp.ctx.now
        wins = [(w.get("kind", "deny"), datetime.fromisoformat(w["start"]), datetime.fromisoformat(w["end"]))
                for w in app.sync_windows if w.get("start") and w.get("end")]
        deny = [w for w in wins if w[0] == "deny" and w[1] <= now < w[2]]
        if deny:
            end = max(w[2] for w in deny)
            return HOLD, f"sync window (deny) on {app.name} in force until {end.isoformat()}", {"until": end.isoformat()}
        allow = [w for w in wins if w[0] == "allow"]
        if allow and not any(w[1] <= now < w[2] for w in allow):
            nxt = min((w[1] for w in allow if w[1] > now), default=None)
            return (HOLD, f"outside every allow window of {app.name}; held until "
                          f"{nxt.isoformat() if nxt else 'a window is declared'}", {"until": nxt and nxt.isoformat()})
        return ALLOW, f"sync windows of {app.name} allow the change now", {}


class Idempotency:
    name = "idempotency"

    def check(self, action, inp):
        cls, rev = action["idempotency"], action["reversibility"]
        if cls == "idempotent" and rev["reversible"]:
            return ALLOW, f"idempotent and reversible ({rev['assessment']})", {}
        return HOLD, f"{cls}, {'reversible' if rev['reversible'] else 'NOT reversible'}: needs approval", {}


class BlastRadius:
    name = "blast_radius"

    def check(self, action, inp):
        beyond = action["blast_radius"].get("beyond_incident", [])
        if beyond:
            return (HOLD, f"the change also reaches {', '.join(beyond)}, outside the incident's affected set",
                    {"beyond_incident": beyond})
        return ALLOW, "the change stays inside the incident's affected set", {}


class AutonomyLevel:
    name = "autonomy_level"

    def check(self, action, inp):
        lvl = inp.ctx.autonomy
        if lvl == "L0":
            return REFUSE, "L0 observe (kill switch or policy): the platform executes nothing", {"level": lvl}
        if lvl == "L1":
            return HOLD, "L1 suggest: a human confirms every action", {"level": lvl}
        if lvl == "L2":
            return HOLD, "L2: a named human approves the exact action and arguments", {"level": lvl}
        ok = (action["ladder_level"] in inp.ctx.l3_allowlist and action["idempotency"] == "idempotent"
              and action["reversibility"]["reversible"])
        if ok:
            return ALLOW, f"L3: {action['ladder_level']} is allowlisted, idempotent and reversible", {"level": lvl}
        return HOLD, f"L3, but {action['ladder_level']} is not an allowlisted idempotent, reversible action", \
            {"level": lvl}


class Approval:
    name = "approval"

    def check(self, action, inp):
        if action["path"] == "git":
            return (HOLD, "R11: every Git remediation needs explicit human approval of the exact PR, at every "
                          "autonomy level", {"approver_roles": list(inp.ctx.approver_roles)})
        return ALLOW, "policy requires no approval beyond the guards above", {}


@dataclass(frozen=True)
class SafetyChain:
    guards: tuple[Guard, ...]

    def with_guard(self, guard: Guard) -> SafetyChain:
        return SafetyChain((*self.guards, guard))

    def evaluate(self, action: dict[str, Any], inp: PlanInput) -> tuple[str, list[dict[str, Any]]]:
        verdicts = []
        for g in self.guards:
            v, reason, detail = g.check(action, inp)
            verdicts.append({"guard": g.name, "verdict": v, "reason": reason, "detail": detail})
        found = {v["verdict"] for v in verdicts}
        final = REFUSE if REFUSE in found else HOLD if HOLD in found else ALLOW
        return final, verdicts


def default_chain(extra: Sequence[Guard] = ()) -> SafetyChain:
    return SafetyChain((HumanRecency(), EmergencyPattern(), SelfHealOwnership(), SyncWindow(), Idempotency(),
                        BlastRadius(), AutonomyLevel(), Approval(), *extra))
