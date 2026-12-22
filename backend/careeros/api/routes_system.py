"""System health, operational status, and redacted audit endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from careeros import __version__
from careeros.api.deps import verify_api_access
from careeros.config import get_settings
from careeros.db.base import get_db
from careeros.db.models import Application, AuditEvent, JobCanonical, OAuthConnection, Profile, Source, TaskRun
from careeros.schemas import SystemStatusOut
from careeros.services.profile_service import get_or_create_active_profile

router = APIRouter(prefix="/api/system", tags=["system"], dependencies=[Depends(verify_api_access)])


@router.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.get("/status", response_model=SystemStatusOut)
def system_status(db: Session = Depends(get_db)) -> SystemStatusOut:
    settings = get_settings()
    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    if settings.careeros_jobs_only:
        return SystemStatusOut(
            jobs_only=True, status="ok", version=__version__, environment=settings.careeros_env,
            database_dialect=db.get_bind().dialect.name, dry_run_default=True,
            scheduler_enabled=False, timezone=settings.careeros_timezone,
            monthly_budget_usd=0, capabilities={}, active_profile_id=None, active_profile_mode=None,
            counts={
                "sources": db.query(Source).count(),
                "jobs_live": db.query(JobCanonical).filter(
                    JobCanonical.is_demo.is_(False),
                    JobCanonical.verification_status.notin_(["expired", "withdrawn"]),
                ).count(),
            },
        )
    capabilities = settings.capability_flags()
    for (service,) in db.query(OAuthConnection.service).filter(
        OAuthConnection.profile_id == profile.id,
        OAuthConnection.provider == "google",
        OAuthConnection.service.in_(("gmail", "calendar")),
        OAuthConnection.status == "connected",
        OAuthConnection.sync_paused.is_(False),
        OAuthConnection.access_token_enc != "",
    ).distinct():
        capabilities[service] = True
    return SystemStatusOut(
        status="ok",
        version=__version__,
        environment=settings.careeros_env,
        database_dialect=db.bind.dialect.name if db.bind else "unknown",
        dry_run_default=pref.dry_run_default if pref else settings.careeros_dry_run_default,
        scheduler_enabled=bool(
            (pref and pref.scheduler_enabled) or settings.careeros_scheduler_enabled
        ),
        timezone=pref.timezone if pref else settings.careeros_timezone,
        monthly_budget_usd=settings.careeros_max_monthly_usd_budget,
        capabilities=capabilities,
        active_profile_id=profile.id,
        active_profile_mode=profile.source_mode,
        counts={
            "profiles": db.query(Profile).count(),
            "sources": db.query(Source).count(),
            "jobs_canonical": db.query(JobCanonical).count(),
            "jobs_demo": db.query(JobCanonical).filter(JobCanonical.is_demo.is_(True)).count(),
            "jobs_live": db.query(JobCanonical).filter(JobCanonical.is_demo.is_(False)).count(),
            "applications": db.query(Application).count(),
            "task_runs": db.query(TaskRun).count(),
        },
    )


@router.get("/audit")
def list_audit_events(limit: int = 50, db: Session = Depends(get_db)) -> list[dict]:
    limit = max(1, min(limit, 200))
    rows = db.query(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "event_type": r.event_type,
            "actor": r.actor,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "action": r.action,
            "outcome": r.outcome,
            "details": r.details_json,
            "created_at": r.created_at,
        }
        for r in rows
    ]
