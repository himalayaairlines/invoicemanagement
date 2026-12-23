import logging
import time
import uuid

import redis
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from .config import get_settings
from .db import SessionLocal
from .logging_setup import configure_logging, init_sentry, request_id_var
from .models import JobRun
from .routers import admin, auth, dashboard, discrepancy_record, disputes, flight_logs, focs, home, rates, summary, transit, verified_invoices
from .storage import get_storage

settings = get_settings()  # raises on invalid configuration, so the process refuses to start
configure_logging(settings.log_level)
init_sentry(settings.sentry_dsn, settings.app_env)
log = logging.getLogger("afin.api")

app = FastAPI(title="Station invoice verification", version="1.0.0",
              docs_url=None if settings.is_production else "/api/docs", redoc_url=None,
              openapi_url=None if settings.is_production else "/api/openapi.json")

if settings.origins:
    app.add_middleware(CORSMiddleware, allow_origins=settings.origins, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id", "")[:36] or uuid.uuid4().hex
    token = request_id_var.set(rid)
    started = time.perf_counter()
    try:
        # Cookie sessions: a cross-site form cannot set a custom header, so require one on writes.
        if request.method not in SAFE_METHODS and request.headers.get("x-requested-with") != "afin":
            response = JSONResponse({"detail": "Missing X-Requested-With header"}, status_code=400)
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        if request.url.path.startswith("/api/") and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        if not request.url.path.startswith("/api/health"):
            log.info("request", extra={
                "method": request.method, "path": request.url.path, "status": response.status_code,
                "ms": round((time.perf_counter() - started) * 1000, 1), "user": getattr(request.state, "user_email", None)})
        return response
    finally:
        request_id_var.reset(token)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = []
    for e in exc.errors():
        loc = [str(p) for p in e["loc"] if p not in ("body", "query")]
        msg = e["msg"].removeprefix("Value error, ")
        errors.append({"field": ".".join(loc), "message": msg})
    first = errors[0] if errors else {"field": "", "message": "Invalid request"}
    detail = first["message"] if not first["field"] else f"{first['field']}: {first['message']}"
    return JSONResponse({"detail": detail, "errors": errors}, status_code=422)


@app.exception_handler(IntegrityError)
async def integrity_error(request: Request, exc: IntegrityError):
    log.warning("integrity error", extra={"constraint": str(getattr(exc.orig, "diag", None) and exc.orig.diag.constraint_name)})
    return JSONResponse({"detail": "This conflicts with an existing record or a data rule. Reload and try again."}, status_code=409)


@app.exception_handler(OperationalError)
async def db_unavailable(request: Request, exc: OperationalError):
    log.error("database unavailable", exc_info=exc)
    return JSONResponse({"detail": "The service is temporarily unavailable. Try again shortly."}, status_code=503)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.error("unhandled error", exc_info=exc)
    return JSONResponse({"detail": "Something went wrong on our side. The error has been recorded.",
                         "request_id": request_id_var.get()}, status_code=500)


health = APIRouter(prefix="/health", tags=["health"])


@health.get("/live")
def live():
    return {"status": "ok"}


@health.get("/ready")
def ready():
    checks: dict[str, str] = {}
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            checks["database"] = "ok" if revision else "not migrated"
    except Exception as exc:
        checks["database"] = f"error: {type(exc).__name__}"
    if settings.celery_always_eager:
        checks["redis"] = "skipped (eager mode)"
    else:
        try:
            redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2).ping()
            checks["redis"] = "ok"
        except Exception as exc:
            checks["redis"] = f"error: {type(exc).__name__}"
    try:
        get_storage().check()
        checks["storage"] = "ok"
    except Exception as exc:
        checks["storage"] = f"error: {type(exc).__name__}"
    ok = all(v == "ok" or v.startswith("skipped") for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "degraded", "checks": checks}, status_code=200 if ok else 503)


class ClientError(BaseModel):
    message: str = Field(max_length=500)
    stack: str = Field(default="", max_length=4000)
    url: str = Field(default="", max_length=300)


@health.post("/client-error", status_code=202)
def client_error(body: ClientError):
    """Browser error reports end up in the same structured log and error monitor as API errors."""
    log.error("client error", extra={"client_message": body.message, "client_url": body.url, "client_stack": body.stack})
    return {"ok": True}


api = APIRouter(prefix="/api")
for r in (health, auth.router, home.router, flight_logs.router, rates.router, focs.router, transit.router, summary.router, discrepancy_record.router, verified_invoices.router, disputes.router, dashboard.router, admin.router):
    api.include_router(r)
app.include_router(api)
