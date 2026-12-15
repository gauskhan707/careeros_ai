"""FastAPI application entrypoint for CareerOS AI."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from careeros import __version__
from careeros.api.routes_applications import router as applications_router
from careeros.api.routes_discovery import router as discovery_router
from careeros.api.routes_jobs import router as jobs_router
from careeros.api.routes_matching import router as matching_router
from careeros.api.routes_ops import router as ops_router
from careeros.api.routes_profile import router as profile_router
from careeros.api.routes_system import router as system_router
from careeros.config import ROOT_DIR, get_settings
from careeros.db.base import Base, get_engine
from careeros.orchestrator.scheduler import start_scheduler_if_enabled, stop_scheduler
from careeros.security.redaction import SecretRedactingFilter


def _configure_logging() -> None:
    settings = get_settings()
    level = getattr(logging, settings.careeros_log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    redactor = SecretRedactingFilter()
    root_logger = logging.getLogger()
    root_logger.addFilter(redactor)
    for handler in root_logger.handlers:
        handler.addFilter(redactor)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _configure_logging()
    settings = get_settings()
    settings.ensure_directories()
    # Ensure schema exists when started without manual migration step (Alembic remains canonical)
    Base.metadata.create_all(bind=get_engine())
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
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(system_router)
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
