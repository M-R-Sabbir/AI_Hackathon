"""FastAPI service: ranked queue, evidence, cases, scenario replay, ingest, health and metrics."""
from __future__ import annotations

import hmac
import logging
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from .. import __version__
from ..ingest import Ingestor, RunReport, load_baseline, run_invalid_ingest_test
from ..ingest.config import PROJECT_ROOT, default_data_dir
from ..ingest.pipeline import apply_scenario
from ..ingest.sources import SCENARIO_DESCRIPTIONS, SCENARIOS
from ..ingest.store import jsonable
from ..intel import Engine
from ..intel.common import MODEL_VERSIONS, POLICY_VERSION, ROLES
from .cases import RESOLUTION_CODES, TRANSITIONS, CaseError, CaseStore, StorageUnavailable
from .obs import Metrics, log_event, setup_service_logging

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
UPLOAD_TABLES = ("dma_metrics", "citizen_reports", "work_orders", "pressure_events")
MAX_UPLOAD_BYTES = 1_000_000


def _run_summary(run: RunReport) -> dict:
    d = run.to_dict()
    return {"run": d["run"], "status": d["status"], "totals": d["totals"],
            "all_rows_accounted_for": d["all_rows_accounted_for"], "sources": d["sources"],
            "checks": {k: v for k, v in d["checks"].items() if k != "coverage"},
            "rejections": run.rejections, "events": d["events"]}


class AppState:
    def __init__(self, data_dir: Path, db_path: Path):
        self.lock = threading.RLock()
        self.data_dir = data_dir
        self.metrics = Metrics()
        self.engine = Engine()
        self.cases = CaseStore(db_path)
        base, run = load_baseline(data_dir)
        self.base = base
        self.baseline_report = run.to_dict()
        self.store = base.copy()
        self.applied: list[dict] = []
        self.runs: list[dict] = [_run_summary(run)]
        self._count_ingest(run)
        self.version = 0
        self._snap: dict | None = None
        self._snap_key: tuple | None = None

    def _count_ingest(self, run: RunReport) -> None:
        for s in run.sources:
            for outcome in ("accepted", "updated", "rejected", "duplicates_identical"):
                n = getattr(s, outcome)
                if n:
                    self.metrics.ingest_rows.labels(source=s.table, outcome=outcome).inc(n)

    def bump(self) -> None:
        self.version += 1

    def crew_index(self) -> dict:
        return {c["crew_id"]: c for c in self.store.table("crews").values()}

    def snapshot(self) -> dict:
        with self.lock:
            db_ok = self.cases.ping()
            self.metrics.case_db_up.set(1 if db_ok else 0)
            key = (self.version, frozenset(self.engine.disabled_roles), self.engine.fusion_available, db_ok)
            if self._snap is not None and key == self._snap_key:
                return self._snap
            start = time.perf_counter()
            load = self.cases.crew_load() if db_ok else {}
            held = {d: c["sent_to_crew"] for d, c in self.cases.active_for_dma().items() if c["sent_to_crew"]} if db_ok else {}
            snap = self.engine.compute(self.store, load, held)
            self.metrics.snapshot_seconds.observe(time.perf_counter() - start)
            active = self.cases.active_for_dma() if db_ok else {}
            for it in snap["items"]:
                c = active.get(it["dma_id"])
                it["active_case"] = ({k: c[k] for k in ("case_id", "status", "owner", "sent_to_crew", "next_step")}
                                     if c else None)
                self.metrics.fusion_decisions.labels(mode=it["mode"], next_step=it["next_step"]["code"],
                                                     review_required=str(it["review_required"]).lower()).inc()
            for role, h in snap["role_health"].items():
                self.metrics.role_runs.labels(role=role, status=h["status"]).inc()
                if "latency_ms" in h:
                    self.metrics.role_latency.labels(role=role).observe(h["latency_ms"] / 1000)
            self.metrics.review_required.set(snap["review_required_count"])
            self.metrics.degraded_dmas.set(len(snap["degraded_dmas"]))
            self.metrics.fallback_active.set(1 if snap["mode"] == "fallback" else 0)
            if snap["as_of"]:
                from ..ingest.timeutil import parse_ts
                self.metrics.data_clock.set(parse_ts(snap["as_of"]).timestamp())
            snap["applied_scenarios"] = [a["scenario"] for a in self.applied]
            snap["case_db"] = "ok" if db_ok else "unavailable - cases read-only/unavailable; queue served from memory"
            snap["state_version"] = self.version
            log_event("queue_recomputed", mode=snap["mode"], as_of=snap["as_of"], version=self.version,
                      top=[(it["dma_id"], it["priority_score"], it["confidence"], it["review_required"])
                           for it in snap["items"][:3]],
                      degraded=snap["degraded_dmas"], role_health={k: v["status"] for k, v in snap["role_health"].items()})
            self._snap, self._snap_key = snap, key
            return snap

    def item(self, dma_id: str) -> dict:
        for it in self.snapshot()["items"]:
            if it["dma_id"] == dma_id:
                return it
        raise HTTPException(404, f"unknown DMA {dma_id}")


class CaseCreate(BaseModel):
    dma_id: str = Field(pattern=r"^DMA-[A-Z]{3}-[0-9]{3}$")
    actor: str = Field(min_length=1, max_length=80)


class CaseAction(BaseModel):
    action: Literal["assign", "acknowledge", "start", "escalate", "resolve", "close", "reopen", "note"]
    actor: str = Field(min_length=1, max_length=80)
    owner: str | None = Field(default=None, max_length=80)
    crew_id: str | None = Field(default=None, pattern=r"^CREW-[A-Z0-9]{1,10}$")
    note: str | None = Field(default=None, max_length=1000)
    review_note: str | None = Field(default=None, max_length=1000)
    resolution_code: str | None = Field(default=None, max_length=60)
    next_step: str | None = Field(default=None, max_length=300)


class RoleToggle(BaseModel):
    enabled: bool


class FusionToggle(BaseModel):
    available: bool


class DbToggle(BaseModel):
    available: bool


def create_app(data_dir: Path | None = None, db_path: Path | None = None) -> FastAPI:
    setup_service_logging()
    data_dir = data_dir or default_data_dir()
    db_path = db_path or Path(os.environ.get("NEURAHACK_DB_PATH", PROJECT_ROOT / "var" / "cases.sqlite3"))
    state = AppState(data_dir, db_path)
    log_event("service_started", version=__version__, data_dir=str(data_dir), db_path=str(db_path),
              baseline_status=state.baseline_report["status"])

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        log_event("service_stopped")

    app = FastAPI(title="NeuraHack 2026 - Water Loss & Leak Prioritization Command Platform", version=__version__,
                  lifespan=lifespan)
    app.state.nh = state

    def require_admin(token: str | None) -> None:
        expected = os.environ.get("NEURAHACK_ADMIN_TOKEN")
        if not expected:
            raise HTTPException(503, "admin actions disabled: NEURAHACK_ADMIN_TOKEN is not configured")
        if not token or not hmac.compare_digest(token, expected):
            raise HTTPException(401, "missing or invalid X-Admin-Token")

    @app.middleware("http")
    async def observe(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logging.getLogger("neurahack.api").exception("unhandled_error")
            response = JSONResponse({"detail": "internal error", "request_id": rid}, status_code=500)
        dur = time.perf_counter() - start
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        state.metrics.http_requests.labels(method=request.method, route=path, status=str(response.status_code)).inc()
        state.metrics.http_latency.labels(route=path).observe(dur)
        response.headers["x-request-id"] = rid
        if not path.startswith(("/metrics", "/static")) and path != "/health":
            log_event("http_request", method=request.method, route=path, status=response.status_code,
                      duration_ms=round(dur * 1000, 2), request_id=rid)
        return response

    @app.exception_handler(CaseError)
    async def case_error(_r: Request, e: CaseError):
        return JSONResponse({"detail": e.message}, status_code=e.status)

    @app.exception_handler(StorageUnavailable)
    async def storage_error(_r: Request, e: StorageUnavailable):
        log_event("case_db_unavailable", logging.ERROR, detail=str(e))
        return JSONResponse({"detail": f"{e}. Queue and evidence remain available read-only.", "degraded": True},
                            status_code=503)

    # -- health / observability ---------------------------------------------------------------
    # Hot read endpoints are async: they serve a cached snapshot (cheap, CPU-bound), so they skip the threadpool.
    # Measured effect was negligible (see docs/LOAD_TEST_REPORT.md); kept because it is simpler at runtime.
    @app.get("/health")
    async def health():
        return {"status": "ok", "version": __version__}

    @app.get("/ready")
    def ready():
        checks = {"data_loaded": bool(state.store.table("dma_master")), "case_db": state.cases.ping()}
        try:
            snap = state.snapshot()
            checks["queue"] = snap["mode"]
        except Exception as e:  # pragma: no cover - defensive
            checks["queue"] = f"error: {e}"
        ok = checks["data_loaded"] and checks["queue"] != "empty" and not str(checks["queue"]).startswith("error")
        body = {"ready": ok, "checks": checks,
                "note": None if checks["case_db"] else "case DB unavailable: degraded read-only operation"}
        return JSONResponse(body, status_code=200 if ok else 503)

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(state.metrics.registry), media_type=CONTENT_TYPE_LATEST)

    @app.get("/api/status")
    async def status():
        snap = state.snapshot()
        return {
            "version": __version__, "policy_version": snap["policy_version"], "model_versions": MODEL_VERSIONS,
            "data_clock": snap["as_of"], "mode": snap["mode"], "global_ingest_status": snap["global_ingest_status"],
            "role_health": snap["role_health"], "degraded_dmas": snap["degraded_dmas"],
            "review_required_count": snap["review_required_count"], "applied_scenarios": snap["applied_scenarios"],
            "case_db": snap["case_db"], "disabled_roles": sorted(state.engine.disabled_roles),
            "fusion_available": state.engine.fusion_available,
            "sensor_feeds": jsonable(sorted(state.store.table("sensor_feed_status").values(), key=lambda s: s["sensor_id"])),
            "admin_enabled": bool(os.environ.get("NEURAHACK_ADMIN_TOKEN")),
        }

    # -- queue and context --------------------------------------------------------------------
    @app.get("/api/queue")
    async def queue(include_monitor: bool = True):
        snap = state.snapshot()
        items = snap["items"] if include_monitor else [i for i in snap["items"] if i["next_step"]["code"] != "monitor"]
        slim = [{k: it[k] for k in ("rank", "dma_id", "dma_name", "zone_code", "priority_score", "suspicion", "impact",
                                    "confidence", "confidence_band", "review_required", "auto_dispatch", "mode",
                                    "status_label", "primary_hypothesis", "patterns", "next_step", "crew_suggestion",
                                    "factors", "conflicts", "gaps", "data_freshness", "active_case")} for it in items]
        return {"as_of": snap["as_of"], "mode": snap["mode"], "policy_version": snap["policy_version"],
                "model_versions": snap["model_versions"], "role_health": snap["role_health"],
                "degraded_dmas": snap["degraded_dmas"], "applied_scenarios": snap["applied_scenarios"],
                "crew_plan": snap["crew_plan"], "case_db": snap["case_db"], "items": slim}

    @app.get("/api/queue/{dma_id}")
    async def queue_item(dma_id: str):
        return state.item(dma_id)

    @app.get("/api/dmas")
    def dmas():
        out = []
        for (dma_id,), d in sorted(state.store.table("dma_master").items()):
            b = state.store.get("dma_boundaries", (dma_id,))
            out.append({**jsonable(d), "boundary": b["geometry"] if b else None,
                        "latest_metrics": jsonable(state.store.effective_metric_state(dma_id))})
        return out

    @app.get("/api/dmas/{dma_id}/metrics")
    def dma_metrics(dma_id: str):
        if (dma_id,) not in state.store.table("dma_master"):
            raise HTTPException(404, f"unknown DMA {dma_id}")
        lin = state.store.lineage.get("dma_metrics", {})
        rows = sorted(((k, r) for k, r in state.store.table("dma_metrics").items() if k[0] == dma_id), key=lambda kr: kr[0][1])
        return [{**jsonable(r), "origin": lin.get(k, {}).get("origin")} for k, r in rows]

    @app.get("/api/context")
    def context():
        s = state.store
        return jsonable({
            "critical_sites": sorted(s.table("critical_sites").values(), key=lambda x: x["site_id"]),
            "crews": sorted(s.table("crews").values(), key=lambda x: x["crew_id"]),
            "work_orders": sorted(s.table("work_orders").values(), key=lambda x: x["wo_id"]),
            "work_order_audit": s.work_order_audit,
            "pressure_events": sorted(s.table("pressure_events").values(), key=lambda x: x["event_id"]),
        })

    @app.get("/api/reports")
    def reports():
        snap = state.snapshot()
        return {"as_of": snap["as_of"], "reports": snap["reports"], "needs_review": snap["unmapped_reports"]}

    # -- cases --------------------------------------------------------------------------------
    @app.get("/api/cases")
    def list_cases():
        return state.cases.list()

    @app.get("/api/cases/meta")
    def case_meta():
        return {"actions": {k: sorted(v[0]) for k, v in TRANSITIONS.items()}, "resolution_codes": sorted(RESOLUTION_CODES)}

    @app.post("/api/cases", status_code=201)
    def create_case(body: CaseCreate):
        with state.lock:
            item = state.item(body.dma_id)
            wos = sorted(w["wo_id"] for w in state.store.table("work_orders").values()
                         if w["dma_id"] == body.dma_id and w["status"] != "closed")
            case = state.cases.create(item, body.actor, wos, item["data_freshness"].get("data_clock"))
            state.metrics.case_transitions.labels(action="create").inc()
            log_event("case_created", case_id=case["case_id"], dma_id=body.dma_id, actor=body.actor,
                      priority=item["priority_score"], review_required=item["review_required"])
            state.bump()
            return case

    @app.get("/api/cases/{case_id}")
    def get_case(case_id: str):
        return state.cases.get(case_id)

    @app.post("/api/cases/{case_id}/actions")
    def case_action(case_id: str, body: CaseAction):
        with state.lock:
            snap = state.snapshot()
            case = state.cases.act(case_id, body.action, body.actor, snap["as_of"], owner=body.owner,
                                   crew_id=body.crew_id, note=body.note, review_note=body.review_note,
                                   resolution_code=body.resolution_code, next_step=body.next_step,
                                   crews=state.crew_index())
            state.metrics.case_transitions.labels(action=body.action).inc()
            log_event("case_transition", case_id=case_id, action=body.action, actor=body.actor, status=case["status"],
                      owner=case["owner"], crew=case["sent_to_crew"])
            state.bump()
            return case

    @app.get("/api/audit/export.csv")
    def audit_export():
        return PlainTextResponse(state.cases.export_csv(), media_type="text/csv",
                                 headers={"Content-Disposition": "attachment; filename=case_audit.csv"})

    # -- data quality, ingest and scenarios ---------------------------------------------------
    @app.get("/api/data-quality")
    def data_quality():
        return {"baseline_coverage": state.baseline_report["checks"].get("coverage"),
                "generated_history": state.baseline_report["checks"].get("generated_history"),
                "runs": state.runs, "global_ingest_status": state.store.ingest_status}

    @app.get("/api/scenarios")
    def scenarios():
        return {"available": [{"id": k, "description": SCENARIO_DESCRIPTIONS[k], "files": [f[2] for f in v]}
                              for k, v in SCENARIOS.items()],
                "applied": state.applied}

    @app.post("/api/scenarios/{scenario_id}/apply")
    def apply(scenario_id: str, x_admin_token: str | None = Header(default=None)):
        require_admin(x_admin_token)
        sid = scenario_id.upper()
        if sid not in SCENARIOS:
            raise HTTPException(404, f"unknown scenario {scenario_id}")
        with state.lock:
            run = RunReport(f"scenario_{sid}", state.data_dir)
            ing = Ingestor(state.data_dir, run, state.store)
            summary = apply_scenario(ing, sid)
            state._count_ingest(run)
            state.applied.append(summary)
            state.runs.append(_run_summary(run))
            closed = []
            if state.cases.ping():
                closed = state.cases.sync_work_order_closures(state.store.work_order_audit, None)
            state.bump()
            snap = state.snapshot()
            if closed:
                for c in closed:
                    state.metrics.case_transitions.labels(action="work_order_closed").inc()
            log_event("scenario_applied", scenario=sid, affected=summary["affected_dmas"], cases_closed=closed,
                      rejected=summary["rejected"])
            return {"scenario": summary, "cases_closed_by_work_order": closed, "data_clock": snap["as_of"],
                    "mode": snap["mode"], "top": [{"rank": i["rank"], "dma_id": i["dma_id"],
                                                    "priority_score": i["priority_score"], "confidence": i["confidence"],
                                                    "review_required": i["review_required"]} for i in snap["items"][:5]]}

    @app.post("/api/scenarios/reset")
    def reset(reset_cases: bool = False, x_admin_token: str | None = Header(default=None)):
        require_admin(x_admin_token)
        with state.lock:
            state.store = state.base.copy()
            state.applied = []
            state.runs = state.runs[:1]
            if reset_cases:
                state.cases.reset()
            state.bump()
            log_event("state_reset", reset_cases=reset_cases)
            return {"status": "reset to baseline", "cases_reset": reset_cases}

    @app.post("/api/ingest/{table}")
    async def ingest_upload(table: str, request: Request, x_admin_token: str | None = Header(default=None)):
        require_admin(x_admin_token)
        if table not in UPLOAD_TABLES:
            raise HTTPException(404, f"upload supported for {UPLOAD_TABLES}")
        raw = await request.body()
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"upload larger than {MAX_UPLOAD_BYTES} bytes")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(400, "body must be UTF-8 CSV") from None
        with state.lock:
            run = RunReport(f"upload_{table}", state.data_dir)
            ing = Ingestor(state.data_dir, run, state.store)
            rep = ing.ingest_csv_text(table, text, f"api-upload:{table}", "api_upload")
            state._count_ingest(run)
            state.runs.append(_run_summary(run))
            if rep.accepted or rep.updated:
                state.bump()
            return {"table": table, "rows_read": rep.rows_read, "accepted": rep.accepted, "rejected": rep.rejected,
                    "duplicates_identical": rep.duplicates_identical, "file_errors": rep.file_errors,
                    "rejections": run.rejections, "warnings": run.warnings}

    @app.post("/api/ingest-test/invalid")
    def invalid_test():
        """Runs the official samples/invalid_ingest.csv against a copy of the current store."""
        _, run = run_invalid_ingest_test(state.data_dir, state.store)
        state._count_ingest(run)
        return {"check": run.checks["invalid_ingest_test"], "rejections": run.rejections}

    # -- resilience toggles (admin) ------------------------------------------------------------
    @app.post("/api/admin/roles/{role}")
    def toggle_role(role: str, body: RoleToggle, x_admin_token: str | None = Header(default=None)):
        require_admin(x_admin_token)
        if role not in ROLES:
            raise HTTPException(404, f"unknown role; expected one of {ROLES}")
        with state.lock:
            (state.engine.disabled_roles.discard if body.enabled else state.engine.disabled_roles.add)(role)
            state.bump()
        log_event("role_toggled", logging.WARNING, role=role, enabled=body.enabled)
        return {"disabled_roles": sorted(state.engine.disabled_roles)}

    @app.post("/api/admin/fusion")
    def toggle_fusion(body: FusionToggle, x_admin_token: str | None = Header(default=None)):
        require_admin(x_admin_token)
        with state.lock:
            state.engine.fusion_available = body.available
            state.bump()
        log_event("fusion_toggled", logging.WARNING, available=body.available)
        return {"fusion_available": state.engine.fusion_available}

    @app.post("/api/admin/case-db")
    def toggle_db(body: DbToggle, x_admin_token: str | None = Header(default=None)):
        require_admin(x_admin_token)
        state.cases.simulate_outage = not body.available
        state.bump()
        log_event("case_db_toggled", logging.WARNING, available=body.available)
        return {"case_db_available": body.available}

    # -- operator UI --------------------------------------------------------------------------
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    return app
