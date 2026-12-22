"""FastAPI application entrypoint for CareerOS AI."""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from urllib.parse import urlparse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from careeros import __version__
from careeros.api.routes_applications import router as applications_router
from careeros.api.routes_discovery import router as discovery_router
from careeros.api.routes_integrations import router as integrations_router
from careeros.api.routes_jobs import router as jobs_router
from careeros.api.routes_matching import router as matching_router
from careeros.api.routes_ops import router as ops_router
from careeros.api.routes_profile import router as profile_router
from careeros.api.routes_system import router as system_router
from careeros.config import ROOT_DIR, get_settings
from careeros.db.base import Base, get_engine
from careeros.db.models import Profile
from careeros.orchestrator.scheduler import start_scheduler_if_enabled, stop_scheduler
from careeros.security.redaction import SecretRedactingFilter
from careeros.services.product_improvements import load_persisted_feature_flags


def _configure_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.careeros_log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    redactor = SecretRedactingFilter()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    root_logger = logging.getLogger()
    # Uvicorn formats access records separately. Remove query parameters before formatting.
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _AccessPathFilter) for f in access.filters):
        access.addFilter(_AccessPathFilter())
    root_logger.addFilter(redactor)
    for handler in root_logger.handlers:
        handler.addFilter(redactor)


class _AccessPathFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) == 5:
            client, method, path, protocol, status = record.args
            record.args = (client, method, str(path).partition("?")[0], protocol, status)
        return True


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _configure_logging()
    settings = get_settings()
    settings.ensure_directories()
    # Ensure schema exists when started without manual migration step (Alembic remains canonical)
    Base.metadata.create_all(bind=get_engine())
    load_persisted_feature_flags()
    if not settings.careeros_jobs_only:
        start_scheduler_if_enabled()
    try:
        yield
    finally:
        stop_scheduler()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="CareerOS AI",
        description="India-first personal career intelligence, global job discovery, matching, and application management.",
        version=__version__,
        lifespan=lifespan,
        openapi_url=None if settings.careeros_env == "production" else "/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    local = {"localhost", "127.0.0.1", "testserver"}
    if settings.careeros_host not in local or settings.careeros_env == "production":
        if len(
            settings.careeros_auth_token.strip()
        ) < 32 or settings.careeros_auth_token.startswith("change-"):
            raise RuntimeError("Set a private CAREEROS_AUTH_TOKEN with at least 32 characters")
    if settings.careeros_env == "production" and (
        len(settings.careeros_secret_key.strip()) < 32
        or settings.careeros_secret_key.startswith(("dev-local-", "replace-with-", "change-"))
        or settings.careeros_secret_key == settings.careeros_auth_token
    ):
        raise RuntimeError("Set a separate random CAREEROS_SECRET_KEY of at least 32 characters")
    allowed_origins = settings.cors_origins_list
    trusted_hosts = local | {urlparse(x).hostname for x in allowed_origins if urlparse(x).hostname}
    render_host = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
    if render_host:
        trusted_hosts.add(render_host)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=list(trusted_hosts),
    )

    @app.middleware("http")
    async def protect_private_api(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/") and origin not in allowed_origins:
            return JSONResponse({"detail": "Untrusted browser origin"}, status_code=403)
        if (
            not settings.careeros_auth_token
            and request.client
            and request.client.host not in {"127.0.0.1", "::1", "testclient"}
        ):
            return JSONResponse({"detail": "Local access only"}, status_code=403)
        length = request.headers.get("content-length", "0")
        if not length.isascii() or not length.isdecimal() or len(length) > 10:
            return JSONResponse({"detail": "Invalid length"}, status_code=400)
        if request.method in {"POST", "PUT", "PATCH"} and "transfer-encoding" in request.headers:
            return JSONResponse({"detail": "Send a body with a known size"}, status_code=411)
        # The multipart envelope adds a small overhead to the 50 MiB restore limit.
        limit_mib = 51 if request.url.path == "/api/ops/restore-full" else 12
        if int(length) > limit_mib * 1024 * 1024:
            return JSONResponse({"detail": "Request too large"}, status_code=413)
        response = await call_next(request)
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        return response

    @app.get("/readyz", include_in_schema=False)
    def readiness() -> JSONResponse:
        # Render must be able to probe database readiness without a private token.
        try:
            with get_engine().connect() as connection:
                connection.execute(select(Profile.id).limit(0))
        except SQLAlchemyError:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ready"})

    app.include_router(system_router)
    app.include_router(integrations_router)
    app.include_router(profile_router)
    app.include_router(discovery_router)
    app.include_router(matching_router)
    app.include_router(applications_router)
    app.include_router(ops_router)
    app.include_router(jobs_router)

    frontend_dist = Path(ROOT_DIR) / "frontend" / "dist"
    if frontend_dist.exists() and frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")

    return app


app = create_app()
