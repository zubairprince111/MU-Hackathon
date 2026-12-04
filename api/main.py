"""FastAPI driving adapter for the IncidentCommand port.

Health is three SEPARATE signals:
  /health/live    the process is up
  /health/ready   the API can serve reads (state store reachable). Not tied to the worker.
  /health/worker  worker heartbeat age and queue depth/age, reported, never gating readiness
Errors use the body {"error", "message", "detail"} (Section 12).
"""
from __future__ import annotations

import dataclasses
import json
import os
import socket
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from adapters.store.memory import StoreUnavailable
from adapters.wiring import Container, build
from core.application import recompute
from core.application.analysis import TOPIC_ANALYSE
from core.errors import DomainError, UnknownIdentifier, ValidationFailed

STATUS = {
    "VALIDATION_FAILED": 422, "NOT_FOUND": 404, "PERMISSION_DENIED": 403, "APPROVAL_REQUIRED": 409,
    "INVALID_TRANSITION": 409, "RECENT_HUMAN_CHANGE": 409, "VERIFICATION_REQUIRED": 409,
    "READ_ONLY_MODE": 503, "DEPENDENCY_UNAVAILABLE": 503,
}
INSTANCE = os.environ.get("CBO_INSTANCE", socket.gethostname())
WEB_DIR = Path(__file__).resolve().parents[1] / "web"


def error_body(code: str, message: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"error": code, "message": message, "detail": detail, **extra}


def create_app(container: Container | None = None) -> FastAPI:
    c = container or build()
    app = FastAPI(title="Cha-Bagan Ops AI", version="0.1.0")
    app.state.container = c

    @app.middleware("http")
    async def instance_header(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-CBO-Instance"] = INSTANCE
        return response

    @app.exception_handler(DomainError)
    async def domain_error(_req: Request, err: DomainError):
        context = {k: v for k, v in err.context.items() if isinstance(v, str | int | float | bool | list)}
        return JSONResponse(status_code=STATUS.get(err.code, 400),
                            content=error_body(err.code, err.message, err.detail, context=context))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_req: Request, err: RequestValidationError):
        first = err.errors()[0] if err.errors() else {}
        field = ".".join(str(p) for p in first.get("loc", []) if p != "body")
        return JSONResponse(status_code=422, content=error_body(
            "VALIDATION_FAILED", f"Field '{field}' {first.get('msg', 'is invalid')}.",
            f"Correct the field '{field}' and resubmit."))

    @app.exception_handler(StoreUnavailable)
    async def store_down(_req: Request, err: StoreUnavailable):
        return JSONResponse(status_code=503, content=error_body(
            "READ_ONLY_MODE", "The state store is unreachable.", str(err)))

    # ------------------------------------------------------------------ health
    @app.get("/health/live")
    def live():
        return {"status": "live", "instance": INSTANCE}

    @app.get("/health/ready")
    def ready():
        ok, why = c.store.healthy()
        body = {"status": "ready" if ok else "not_ready", "instance": INSTANCE,
                "state_store": "reachable" if ok else why, "remediation": "enabled" if ok else "refused (fail-closed)"}
        return JSONResponse(status_code=200 if ok else 503, content=body)

    @app.get("/health/worker")
    def worker():
        now = c.clock.now()
        try:
            st = c.store.status(now)
        except StoreUnavailable as err:
            return JSONResponse(status_code=503, content=error_body("READ_ONLY_MODE", "State store unreachable.",
                                                                    str(err)))
        age = st["last_heartbeat_age_s"]
        down = age is None or age > c.settings.worker_stale_after_s
        return {**st, "worker": "down" if down else "up",
                "message": "worker down, work queued" if down else "worker healthy",
                "stale_after_s": c.settings.worker_stale_after_s}

    # ------------------------------------------------------------------ operator UI (static, same origin)
    if WEB_DIR.is_dir():
        app.mount("/ui", StaticFiles(directory=WEB_DIR, html=True), name="ui")

        @app.get("/", include_in_schema=False)
        def root():
            return RedirectResponse("/ui/")

    @app.get("/config/view")
    def config_view():
        """What the UI needs to label decisions: roles, permissions, autonomy, display timezone."""
        p = c.policy
        return {"roles": p.roles, "permissions": {k: list(v) for k, v in p.permissions.items()},
                "autonomy": {"default_level": p.default_autonomy, "l3_allowlist": list(p.l3_allowlist),
                             "approval_timeout_minutes": p.approval_timeout_minutes},
                "human_recency_minutes": p.human_recency_minutes, "emergency_pattern": p.emergency_commit_pattern,
                "display_timezone": {"name": "BST", "utc_offset_minutes": 360},
                "fixtures": {"reading": c.settings.fixtures_reading, "label": "simulated"}}

    # ------------------------------------------------------------------ read side
    @app.get("/slo")
    def slo():
        return {"slos": [s.__dict__ for s in c.slo.slos], "burn_ladder": [t.__dict__ for t in c.slo.burn_ladder],
                "long_window_prior": {"assumption": c.slo.long_window_prior_assumption,
                                      "error_rate": c.slo.long_window_prior_error_rate}}

    @app.get("/incidents")
    def incidents():
        return {"incidents": c.service.list_incidents()}

    @app.get("/scenarios")
    def scenarios():
        from adapters.telemetry.fixture.adapter import FixtureCatalog
        cat = FixtureCatalog(c.settings.fixtures_dir, c.settings.fixtures_reading)
        return {"reading": c.settings.fixtures_reading, "label": "simulated", "scenarios": cat.entries()}

    @app.post("/analyses")
    def analyses(body: dict = Body(...)):
        """Replay a scenario through the pipeline. Queued for the worker by default
        (the API stays responsive while the worker is down); mode=inline runs it now."""
        scenario = str(body.get("scenario", "")).strip()
        if not scenario:
            raise ValidationFailed("scenario", "is required")
        reading = body.get("reading") or c.settings.fixtures_reading
        try:
            c.sources(scenario, reading)  # identifier resolution: unknown scenarios are refused, never substituted
        except KeyError:
            raise UnknownIdentifier("scenario", scenario) from None
        if body.get("mode") == "inline":
            return c.analysis.analyse(c.sources(scenario, reading))
        key = str(body.get("idempotency_key") or f"analysis:{scenario}:{reading}:{c.clock.now().isoformat()}")
        with c.store.transaction() as tx:
            tx.outbox.add(TOPIC_ANALYSE, {"scenario": scenario, "reading": reading, "key": key},
                          created_at=c.clock.now())
        return JSONResponse(status_code=202, content={"status": "queued", "scenario": scenario, "reading": reading,
                                                      "key": key})

    @app.get("/incidents/{incident_id}/evidence/{record_id}")
    def evidence(incident_id: str, record_id: str):
        """Opens the specific metric series, log line, trace span or change cited by an incident."""
        view = c.service.get_incident(incident_id)
        src = view.get("source") or {}
        if src.get("kind") != "fixture":
            raise UnknownIdentifier("evidence source for incident", incident_id)
        sources = c.sources(src["scenario"], src.get("reading"))
        rec = sources.metrics.get(record_id) or next(
            (r for r in sources.changes.revisions() if record_id in (r.id, r.commit_sha)), None)
        if rec is None:
            raise UnknownIdentifier("evidence record", record_id)
        body = dataclasses.asdict(rec)
        return {"incident_id": incident_id, "record_id": record_id, "type": type(rec).__name__,
                "source": src, "record": json.loads(json.dumps(body, default=str))}

    @app.get("/incidents/{incident_id}/topology")
    def topology(incident_id: str):
        """The dependency map behind an incident, from the same source its analysis read, marked
        with what the stored impact assessment found. Nothing here is inferred by the UI."""
        view = c.service.get_incident(incident_id)
        src = view.get("source") or {}
        if src.get("kind") != "fixture":
            return {"incident_id": incident_id, "available": False,
                    "reason": f"no topology source for incident source kind {src.get('kind') or 'unknown'}"}
        topo = c.sources(src["scenario"], src.get("reading")).directory.topology()
        impact = view.get("impact") or {}
        scope = impact.get("scope") or {}
        affected = list((impact.get("affected") or {}).get("services") or [])
        failing = list(scope.get("failing_services") or [])
        return {"incident_id": incident_id, "available": True, "source": src, "measured_at": view.get("service"),
                "entry": next((d["from"] for d in topo.dependencies if d.get("path") == "edge"
                               and not any(x.get("to") == d["from"] for x in topo.dependencies)), None),
                "services": [{"id": s.id, "name": s.name, "owner": s.owner, "on_edge_path": s.on_edge_path}
                             for s in topo.services],
                "dependencies": [dict(d) for d in topo.dependencies],
                "routes": [{"route": r.route, "service": r.service, "upstreams": list(r.upstreams)} for r in topo.routes],
                "marks": {"affected": affected, "failing": failing, "scope": scope.get("kind"),
                          "assessed": bool(impact)}}

    @app.get("/incidents/{incident_id}/indicator")
    def indicator(incident_id: str, objective: float | None = None, window_days: int | None = None):
        """Budget, burn and tier decisions recomputed from the STORED counts under the current
        config/slo.yaml (or ?objective=0.99): the measured SLI does not change."""
        view = c.service.get_incident(incident_id)
        if not view.get("indicator"):
            raise UnknownIdentifier("indicator for incident", incident_id)
        slo = c.current_slo()
        spec = slo.for_service(view["service"])
        if spec is None:
            raise UnknownIdentifier("SLO for service", view["service"])
        if objective is not None and not 0 < objective < 1:
            raise ValidationFailed("objective", "must be between 0 and 1, e.g. 0.999")
        return {"incident_id": incident_id, "stored": view["indicator"]["config"],
                **recompute(view["indicator"], slo, spec, objective=objective, window_days=window_days)}

    @app.get("/incidents/{incident_id}")
    def incident(incident_id: str):
        return c.service.get_incident(incident_id)

    @app.get("/history/{entity_id}")
    def history(entity_id: str):
        return {"entity_id": entity_id, "events": c.service.history(entity_id)}

    # ------------------------------------------------------------------ commands
    @app.patch("/incidents/{incident_id}")
    def patch_incident(incident_id: str, body: dict = Body(...)):
        return c.service.transition(incident_id, to=str(body.get("status", "")), actor=str(body.get("actor", "")),
                                    role=str(body.get("role", "")), reason=str(body.get("reason", "")))

    @app.post("/incidents/{incident_id}/plans")
    def plans(incident_id: str, body: dict = Body(...)):
        return c.service.propose_plan(incident_id, actions=list(body.get("actions", [])),
                                      actor=str(body.get("actor", "")), role=str(body.get("role", "")))

    @app.post("/incidents/{incident_id}/approvals")
    def approvals(incident_id: str, body: dict = Body(...)):
        fn = c.service.approve_action if body.get("decision", "approve") == "approve" else c.service.reject_action
        return fn(incident_id, action_id=str(body.get("action_id", "")), approver=str(body.get("approver", "")),
                  role=str(body.get("role", "")), rationale=str(body.get("rationale", "")))

    @app.post("/incidents/{incident_id}/actions")
    def actions(incident_id: str, body: dict = Body(...)):
        result = c.service.execute_action(incident_id, body)
        return JSONResponse(status_code=200 if result.get("replayed") else 202, content=result)

    @app.post("/incidents/{incident_id}/verification")
    def verification(incident_id: str, body: dict = Body(...)):
        return c.service.record_verification(incident_id, recovered=bool(body.get("recovered")),
                                             actor=str(body.get("actor", "")), role=str(body.get("role", "")),
                                             details=dict(body.get("details", {})))

    @app.post("/incidents/{incident_id}/closure")
    def closure(incident_id: str, body: dict = Body(...)):
        return c.service.close(incident_id, actor=str(body.get("actor", "")), role=str(body.get("role", "")),
                               recovery=str(body.get("recovery", "")),
                               budget_consumed=float(body.get("budget_consumed", 0.0)))

    return app


def app_factory() -> FastAPI:  # uvicorn --factory api.main:app_factory
    c = build()
    if hasattr(c.store, "migrate"):
        c.store.migrate()
    return create_app(c)
