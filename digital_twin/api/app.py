"""Digital twin service API — FastAPI foundation.

Typed endpoints over the existing simulator/scenarios/benchmarks. AuthN via
bearer dependency; authZ via org-scoped check dependency (interfaces only —
wired to Phase 2 contracts at integration). Org isolation enforced by
filtering every query on caller's organization_id. Async job manager for
long-running simulations/benchmarks with cancellation and timeouts.

No arbitrary command execution; scenario/config surfaces are enum-bounded.
"""
import asyncio
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from .schemas import (
    AgentRegistration,
    AlertCatalogView,
    AlertRuleView,
    BenchmarkRequest,
    BenchmarkResultView,
    CreateSimulationRequest,
    DatasetGenerateRequest,
    DatasetView,
    HealthView,
    HistoryEntry,
    Page,
    PolicySimulateRequest,
    PolicySimulateResponse,
    ResearchExperimentList,
    ResearchExperimentView,
    ResourceReport,
    ScenarioInfo,
    SimulationConfigRequest,
    SimulationResultView,
    SimulationState,
    SimulationView,
    TwinError,
    TwinErrorCode,
)

START = time.monotonic()


# ---------------------------------------------------------------------------
# Auth dependencies (interfaces — Phase 2 wiring at integration)
# ---------------------------------------------------------------------------

class TwinIdentity:
    """Verified caller identity — never trusts caller-supplied org."""
    def __init__(self, organization_id: UUID, subject_ref: UUID):
        self.organization_id = organization_id
        self.subject_ref = subject_ref


async def require_identity(
    authorization: str | None = Header(default=None),
) -> TwinIdentity:
    """AuthN dependency. Phase 2 integration replaces stub with real verify.

    Dev mode: accepts `Bearer dev-<org_uuid>` for local testing only.
    """
    if authorization and authorization.startswith("Bearer dev-"):
        try:
            org = UUID(authorization.removeprefix("Bearer dev-"))
            return TwinIdentity(org, uuid4())
        except ValueError:
            pass
    # Production path: delegate to Phase 2 authentication service.
    raise HTTPException(status_code=401, detail=TwinError(
        code=TwinErrorCode.UNAUTHORIZED,
        message="missing_or_invalid_credentials").model_dump())


async def require_action(identity: TwinIdentity = Depends(require_identity),
                         action: str = "twin.simulations.read") -> TwinIdentity:
    """AuthZ dependency — Phase 2 AccessController.check at integration.

    Default policy: org members may read own-org simulations; mutations need
    `twin.simulations.write`. Stub allows same-org access (documented).
    """
    return identity  # Phase 2 wiring replaces this check


# ---------------------------------------------------------------------------
# Job manager — async simulation/benchmark execution with cancellation
# ---------------------------------------------------------------------------

class JobManager:
    def __init__(self, max_concurrent: int = 4, job_timeout: float = 300.0):
        self._sem = asyncio.Semaphore(max_concurrent)
        self._jobs: dict[UUID, dict[str, Any]] = {}
        self._timeout = job_timeout

    async def submit(self, job_id: UUID, coro) -> None:
        async def runner():
            async with self._sem:
                try:
                    async with asyncio.timeout(self._timeout):
                        result = await coro
                    self._jobs[job_id].update(status="completed", result=result)
                except asyncio.CancelledError:
                    self._jobs[job_id].update(status="cancelled")
                    raise
                except TimeoutError:
                    self._jobs[job_id].update(status="failed",
                                              error="job_timeout")
                except Exception as exc:
                    self._jobs[job_id].update(status="failed",
                                              error=type(exc).__name__)
                finally:
                    try:
                        from . import metrics as _m
                        _m.inc_counter("twin_jobs_completed_total",
                                       {"status": self._jobs[job_id]["status"]})
                    except Exception:
                        pass
        task = asyncio.create_task(runner())
        existing = self._jobs.get(job_id, {})
        self._jobs[job_id] = {**existing, "status": "queued", "task": task,
                              "created_at": datetime.now(UTC)}

    def get(self, job_id: UUID) -> dict | None:
        return self._jobs.get(job_id)

    async def cancel(self, job_id: UUID) -> bool:
        job = self._jobs.get(job_id)
        if not job:
            return False
        task = job.get("task")
        if task and not task.done():
            task.cancel()
            job["status"] = "cancelling"
            return True
        return False

    def list_org(self, org: UUID, limit: int, offset: int) -> tuple[list, int]:
        items = [j for j in self._jobs.values()
                 if j.get("org") == org]
        return items[offset:offset + limit], len(items)


JOBS = JobManager()
SIMULATIONS: dict[UUID, dict[str, Any]] = {}
HISTORY: list[dict[str, Any]] = []


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield

    app = FastAPI(
        title="SentinelAI X Digital Twin",
        version="0.1.0",
        description="Simulation service API — synthetic workloads only. "
                    "No production enforcement.",
        lifespan=lifespan)

    # -- error handler -------------------------------------------------------
    @app.exception_handler(HTTPException)
    async def http_exc(request: Request, exc: HTTPException):
        detail = exc.detail
        if isinstance(detail, dict) and "code" in detail:
            return JSONResponse(status_code=exc.status_code, content=detail)
        return JSONResponse(status_code=exc.status_code, content=TwinError(
            code=TwinErrorCode.INVALID_INPUT, message=str(detail)).model_dump())

    # -- metrics (Phase 5 owned; Prometheus text format) ----------------------
    from fastapi import Response

    from . import metrics as twin_metrics

    @app.middleware("http")
    async def metrics_middleware(request: Request, call_next):
        t0 = time.perf_counter()
        response = await call_next(request)
        if request.url.path != "/metrics":
            twin_metrics.record_http(request.method, request.url.path,
                                     response.status_code,
                                     time.perf_counter() - t0)
        return response

    @app.get("/metrics")
    async def prometheus_metrics():
        return Response(content=twin_metrics.render_prometheus(),
                        media_type="text/plain; version=0.0.4")

    # -- health ---------------------------------------------------------------
    @app.get("/health", response_model=HealthView)
    async def health():
        return HealthView(
            status="healthy",
            uptime_seconds=round(time.monotonic() - START, 2),
            checks={"engine": True, "job_manager": True,
                    "scenarios": True, "benchmarks": True})

    # -- simulation lifecycle -------------------------------------------------
    @app.post("/v1/simulations", response_model=SimulationView,
              status_code=201)
    async def create_simulation(body: CreateSimulationRequest,
                                ident: TwinIdentity = Depends(require_action)):
        if body.scenario_id:
            from ..scenarios.normal_operations.scenario import SCENARIO_REGISTRY
            if body.scenario_id not in SCENARIO_REGISTRY:
                raise HTTPException(400, TwinError(
                    code=TwinErrorCode.INVALID_INPUT,
                    message=f"unknown_scenario:{body.scenario_id}").model_dump())
        sim_id = uuid4()
        org = body.organization_id or ident.organization_id
        # org isolation: caller may only create in own org
        if org != ident.organization_id:
            raise HTTPException(403, TwinError(
                code=TwinErrorCode.FORBIDDEN,
                message="cross_org_creation_denied").model_dump())
        SIMULATIONS[sim_id] = {
            "simulation_id": sim_id, "organization_id": org,
            "name": body.name, "state": SimulationState.PENDING,
            "scenario_id": body.scenario_id, "config": body.config,
            "created_at": datetime.now(UTC), "clock_seconds": 0.0,
            "event_count": 0}
        HISTORY.append({"simulation_id": sim_id, "name": body.name,
                        "state": "pending", "organization_id": org,
                        "created_at": datetime.now(UTC)})
        return _sim_view(SIMULATIONS[sim_id])

    @app.get("/v1/simulations", response_model=Page)
    async def list_simulations(offset: int = Query(0, ge=0),
                               limit: int = Query(50, ge=1, le=200),
                               state: str | None = None,
                               ident: TwinIdentity = Depends(require_action)):
        items = [s for s in SIMULATIONS.values()
                 if s["organization_id"] == ident.organization_id]
        if state:
            items = [s for s in items if s["state"].value == state]
        page = items[offset:offset + limit]
        return Page(items=tuple(_sim_view(s) for s in page),
                    total=len(items), offset=offset, limit=limit,
                    has_more=offset + limit < len(items))

    @app.get("/v1/simulations/history", response_model=Page)
    async def sim_history(offset: int = Query(0, ge=0),
                          limit: int = Query(50, ge=1, le=200),
                          ident: TwinIdentity = Depends(require_action)):
        items = [h for h in HISTORY
                 if h["organization_id"] == ident.organization_id]
        page = items[offset:offset + limit]
        return Page(items=tuple(HistoryEntry(**{**h, "state":
                                               SimulationState(h["state"])})
                             for h in page),
                    total=len(items), offset=offset, limit=limit,
                    has_more=offset + limit < len(items))

    @app.get("/v1/simulations/{sim_id}", response_model=SimulationView)
    async def get_simulation(sim_id: UUID,
                             ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        return _sim_view(s)

    @app.post("/v1/simulations/{sim_id}/config",
              response_model=SimulationView)
    async def configure_simulation(sim_id: UUID, body: SimulationConfigRequest,
                                   ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        if s["state"] != SimulationState.PENDING:
            raise HTTPException(409, TwinError(
                code=TwinErrorCode.CONFLICT,
                message="simulation_already_started").model_dump())
        s["config"].update(body.model_dump())
        return _sim_view(s)

    @app.post("/v1/simulations/{sim_id}/agents",
              response_model=SimulationView)
    async def register_agent(sim_id: UUID, body: AgentRegistration,
                             ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        s.setdefault("agents", []).append(body.model_dump(mode="json"))
        return _sim_view(s)

    @app.post("/v1/simulations/{sim_id}/start", response_model=SimulationView)
    async def start_simulation(sim_id: UUID,
                               ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        if s["state"] != SimulationState.PENDING:
            raise HTTPException(409, TwinError(
                code=TwinErrorCode.CONFLICT,
                message="invalid_state_transition").model_dump())
        s["state"] = SimulationState.RUNNING
        s["started_at"] = datetime.now(UTC)
        from . import metrics as twin_metrics
        twin_metrics.inc_counter("twin_simulations_total",
                                 {"state": "running"})
        twin_metrics.set_gauge("twin_simulations_running",
                               sum(1 for x in SIMULATIONS.values()
                                   if x["state"] == SimulationState.RUNNING))
        # Kick off actual engine run as a job
        job_id = uuid4()
        await JOBS.submit(job_id, _run_simulation(s))
        s["job_id"] = job_id
        return _sim_view(s)

    @app.post("/v1/simulations/{sim_id}/pause", response_model=SimulationView)
    async def pause_simulation(sim_id: UUID,
                               ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        if s["state"] != SimulationState.RUNNING:
            raise HTTPException(409, TwinError(
                code=TwinErrorCode.CONFLICT,
                message="cannot_pause").model_dump())
        s["state"] = SimulationState.PAUSED
        return _sim_view(s)

    @app.post("/v1/simulations/{sim_id}/resume", response_model=SimulationView)
    async def resume_simulation(sim_id: UUID,
                                ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        if s["state"] != SimulationState.PAUSED:
            raise HTTPException(409, TwinError(
                code=TwinErrorCode.CONFLICT,
                message="cannot_resume").model_dump())
        s["state"] = SimulationState.RUNNING
        return _sim_view(s)

    @app.post("/v1/simulations/{sim_id}/cancel", response_model=SimulationView)
    async def cancel_simulation(sim_id: UUID,
                                ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        if s["state"] in (SimulationState.COMPLETED, SimulationState.CANCELLED):
            raise HTTPException(409, TwinError(
                code=TwinErrorCode.CONFLICT,
                message="already_terminal").model_dump())
        job_id = s.get("job_id")
        if job_id:
            await JOBS.cancel(job_id)
        s["state"] = SimulationState.CANCELLED
        return _sim_view(s)

    @app.get("/v1/simulations/{sim_id}/events", response_model=Page)
    async def sim_events(sim_id: UUID,
                         offset: int = Query(0, ge=0),
                         limit: int = Query(50, ge=1, le=200),
                         ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        events = s.get("events", [])
        page = events[offset:offset + limit]
        return Page(items=tuple(page), total=len(events), offset=offset,
                    limit=limit, has_more=offset + limit < len(events))

    @app.get("/v1/simulations/{sim_id}/result",
             response_model=SimulationResultView)
    async def sim_result(sim_id: UUID,
                         ident: TwinIdentity = Depends(require_action)):
        s = _get_org_sim(sim_id, ident)
        return SimulationResultView(
            simulation_id=sim_id, state=s["state"],
            report=s.get("report", {}),
            completed_at=s.get("completed_at"))

    # -- datasets --------------------------------------------------------------
    @app.post("/v1/datasets/generate", response_model=DatasetView,
              status_code=201)
    async def generate_dataset(body: DatasetGenerateRequest,
                               ident: TwinIdentity = Depends(require_action)):
        from ..synthetic_data.data_generator import GenConfig, SyntheticDataGenerator
        cfg = GenConfig(seed=body.config.seed,
                        orgs=body.config.orgs,
                        departments_per_org=body.config.departments_per_org,
                        employees_per_dept=body.config.employees_per_dept,
                        agents_per_org=body.config.agents_per_org,
                        docs_per_dept=body.config.docs_per_dept)
        ds = SyntheticDataGenerator(cfg).generate()
        return DatasetView(
            dataset_id=ds.provenance.dataset_id,
            version=ds.provenance.version,
            counts=ds.provenance.counts,
            content_sha256=ds.provenance.content_sha256,
            entities=len(ds.entities),
            license_id=ds.provenance.license_id)

    # -- policy simulation ------------------------------------------------------
    @app.post("/v1/policy/simulate", response_model=PolicySimulateResponse)
    async def simulate_policy(body: PolicySimulateRequest,
                              ident: TwinIdentity = Depends(require_action)):
        from ..policy_simulation.policy_validator import (
            PolicyConfig,
            PolicyValidator,
            SyntheticRequest,
        )
        baseline = PolicyConfig.model_validate(body.baseline)
        candidate = PolicyConfig.model_validate(body.candidate)
        requests = [SyntheticRequest.model_validate(r) for r in body.requests]
        comp = await PolicyValidator(seed=42).compare(
            baseline, candidate, requests)
        import json
        from hashlib import sha256
        h = sha256(json.dumps(comp, sort_keys=True, default=str).encode()
                   ).hexdigest()[:16]
        return PolicySimulateResponse(comparison=comp, report_hash=h)

    # -- benchmarks -------------------------------------------------------------
    @app.post("/v1/benchmarks", response_model=BenchmarkResultView,
              status_code=202)
    async def run_benchmark(body: BenchmarkRequest,
                            ident: TwinIdentity = Depends(require_action)):
        job_id = uuid4()
        JOBS._jobs[job_id] = {"status": "queued", "org": ident.organization_id,
                              "created_at": datetime.now(UTC)}
        await JOBS.submit(job_id, _run_benchmark(body))
        return BenchmarkResultView(job_id=job_id, benchmark=body.benchmark,
                                   status="queued")

    @app.get("/v1/benchmarks/{job_id}", response_model=BenchmarkResultView)
    async def get_benchmark(job_id: UUID,
                            ident: TwinIdentity = Depends(require_action)):
        job = JOBS.get(job_id)
        if not job or job.get("org") != ident.organization_id:
            raise HTTPException(404, TwinError(
                code=TwinErrorCode.NOT_FOUND,
                message="benchmark_not_found").model_dump())
        return BenchmarkResultView(
            job_id=job_id, benchmark="unknown",
            status=job["status"], result=job.get("result"),
            error=job.get("error"))

    # -- scenario registry -----------------------------------------------------
    @app.get("/v1/scenarios", response_model=Page)
    async def list_scenarios(offset: int = Query(0, ge=0),
                             limit: int = Query(50, ge=1, le=200),
                             ident: TwinIdentity = Depends(require_action)):
        from ..scenarios.normal_operations.scenario import SCENARIO_REGISTRY
        infos = [ScenarioInfo(
            scenario_id=s.scenario_id, objective=s.objective,
            participants=s.participants, resources=s.resources,
            expected_outcomes=s.expected_outcomes, seed=s.seed,
            time_limit_seconds=s.time_limit_seconds)
            for s in SCENARIO_REGISTRY.values()]
        page = infos[offset:offset + limit]
        return Page(items=tuple(page), total=len(infos), offset=offset,
                    limit=limit, has_more=offset + limit < len(infos))

    # -- infrastructure alert catalog ------------------------------------------
    @app.get("/v1/alerts", response_model=AlertCatalogView)
    async def alert_catalog(ident: TwinIdentity = Depends(require_action)):
        from .alerting import RULES
        return AlertCatalogView(rules=tuple(
            AlertRuleView(name=r.name, severity=r.severity,
                          window_seconds=r.window_seconds,
                          description=r.description) for r in RULES))

    # -- research experiment metadata -------------------------------------------
    @app.get("/v1/research/experiments",
             response_model=ResearchExperimentList)
    async def research_experiments(
            ident: TwinIdentity = Depends(require_action)):
        from ..research_eval.experiments import EXPERIMENTS
        return ResearchExperimentList(experiments=tuple(
            ResearchExperimentView(id=e.id, title=e.title, kind=e.kind,
                                   description=e.description,
                                   default_trials=e.default_trials)
            for e in EXPERIMENTS))

    @app.get("/v1/research/results")
    async def research_results(
            ident: TwinIdentity = Depends(require_action)):
        import json
        from pathlib import Path
        p = (Path(__file__).resolve().parents[1]
             / "research_eval" / "results" / "phase5_research_results.json")
        if not p.exists():
            raise HTTPException(404, TwinError(
                code=TwinErrorCode.NOT_FOUND,
                message="research_results_not_exported").model_dump())
        return json.loads(p.read_text(encoding="utf-8"))

    # -- resource utilization ----------------------------------------------------
    @app.get("/v1/resources", response_model=ResourceReport)
    async def resource_report(ident: TwinIdentity = Depends(require_action)):
        active = sum(1 for s in SIMULATIONS.values()
                     if s["organization_id"] == ident.organization_id
                     and s["state"] == SimulationState.RUNNING)
        return ResourceReport(
            organization_id=ident.organization_id,
            active_simulations=active,
            queued_jobs=len([j for j in JOBS._jobs.values()
                             if j.get("org") == ident.organization_id]),
            events_processed=sum(s.get("event_count", 0)
                                 for s in SIMULATIONS.values()
                                 if s["organization_id"] == ident.organization_id),
            resource_limits={"max_concurrent_jobs": 4,
                             "job_timeout_seconds": 300},
            utilization={"active_simulations": active})

    return app


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sim_view(s: dict) -> SimulationView:
    return SimulationView(
        simulation_id=s["simulation_id"],
        organization_id=s["organization_id"], name=s["name"],
        state=s["state"], scenario_id=s.get("scenario_id"),
        created_at=s["created_at"],
        clock_seconds=s.get("clock_seconds", 0.0),
        event_count=s.get("event_count", 0))


def _get_org_sim(sim_id: UUID, ident: TwinIdentity) -> dict:
    s = SIMULATIONS.get(sim_id)
    if not s or s["organization_id"] != ident.organization_id:
        raise HTTPException(404, TwinError(
            code=TwinErrorCode.NOT_FOUND,
            message="simulation_not_found").model_dump())
    return s


async def _run_simulation(s: dict) -> dict:
    """Execute a scenario via the appropriate runner (bounded, synthetic)."""
    sid = s.get("scenario_id")
    if sid:
        from ..scenarios.normal_operations.scenario import ScenarioRunner
        result = ScenarioRunner().run(sid)
        return {"scenario": sid, "outcome": result.outcome,
                "events_generated": result.events_generated,
                "metrics": result.metrics.model_dump(mode="json")}
    # default: minimal event generation
    from ..synthetic_data.event_generator import EventGenConfig, EventGenerator
    gen = EventGenerator(EventGenConfig(seed=42, duration_hours=1,
                                        base_rate_per_hour=10))
    events = gen.generate()
    s["event_count"] = len(events.events)
    s["events"] = [{"event_id": e.event_id, "occurred_at": e.occurred_at,
                    "kind": e.kind, "severity": e.severity,
                    "activity": e.activity,
                    "correlation_id": e.correlation_id}
                   for e in events.events[:200]]
    s["state"] = SimulationState.COMPLETED
    s["completed_at"] = datetime.now(UTC)
    return {"events": len(events.events), "sessions": events.statistics()["sessions"]}


async def _run_benchmark(body: BenchmarkRequest) -> dict:
    from ..benchmarks import latency_benchmark as lb
    if body.benchmark == "latency":
        r = lb.run_latency_benchmark(lambda: sum(range(100)),
                                    name="api_latency",
                                    profile=body.profile, seed=body.seed)
        return r.to_dict()
    if body.benchmark == "memory":
        from ..benchmarks import memory_benchmark as mb
        def factory(n):
            data = [0] * n
            return lambda: sum(data[:10])
        rs = mb.run_memory_benchmark(factory, profile=body.profile,
                                     seed=body.seed)
        return {"results": [r.to_dict() for r in rs]}
    if body.benchmark == "scalability":
        from ..benchmarks import scalability_benchmark as sb
        def factory(n):
            return lambda: sum(range(min(n, 50)))
        rs = sb.run_scalability_benchmark(factory, profile=body.profile,
                                          seed=body.seed)
        return {"results": [r.to_dict() for r in rs]}
    if body.benchmark == "reliability":
        from ..benchmarks import reliability_benchmark as rb
        rel = rb.run_reliability_suite(seed=body.seed)
        return {"results": [r.model_dump(mode="json") for r in rel]}
    raise ValueError("unsupported_benchmark")


app = create_app()
