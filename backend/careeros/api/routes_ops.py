"""Phase 6 operational endpoints: IST daily briefings, scheduled run triggers, missed-run recovery, backup/restore, and weekly insights."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from careeros.api.deps import verify_api_access
from careeros.db.base import get_db
from careeros.db.models import DailyBriefing
from careeros.orchestrator.scheduler import (
    evaluate_missed_runs_on_startup,
    run_scheduled_window,
    scheduler_runtime_status,
    weekly_source_insights,
)
from careeros.services.backup_service import create_backup_archive, restore_from_snapshot
from careeros.services.profile_service import get_or_create_active_profile

router = APIRouter(prefix="/api/ops", tags=["ops"], dependencies=[Depends(verify_api_access)])


class ScheduleTriggerIn(BaseModel):
    simulated_now_ist_iso: str | None = None
    trigger: str = "manual"


class RestoreIn(BaseModel):
    snapshot: dict[str, Any]


@router.get("/briefings")
def list_briefings(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    profile = get_or_create_active_profile(db)
    rows = (
        db.query(DailyBriefing)
        .filter(DailyBriefing.profile_id == profile.id)
        .order_by(DailyBriefing.briefing_date.desc(), DailyBriefing.id.desc())
        .limit(14)
        .all()
    )
    return [
        {
            "id": r.id,
            "briefing_date": r.briefing_date,
            "status": r.status,
            "summary_text": r.summary_text,
            "highlights": r.highlights_json,
            "partial_warnings": r.partial_warnings_json,
            "notified_job_ids": r.notified_job_ids_json,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/scheduler")
def get_scheduler_status() -> dict[str, Any]:
    return scheduler_runtime_status()


@router.post("/scheduler/run-window")
async def trigger_scheduled_window(payload: ScheduleTriggerIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    ref = datetime.fromisoformat(payload.simulated_now_ist_iso) if payload.simulated_now_ist_iso else None
    return await run_scheduled_window(db, now_ist=ref, trigger=payload.trigger)


@router.post("/scheduler/recover-missed")
async def recover_missed_runs(payload: ScheduleTriggerIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    ref = datetime.fromisoformat(payload.simulated_now_ist_iso) if payload.simulated_now_ist_iso else None
    return await evaluate_missed_runs_on_startup(db, now_ist=ref)


@router.get("/insights/weekly")
def get_weekly_insights(db: Session = Depends(get_db)) -> dict[str, Any]:
    return weekly_source_insights(db)


@router.post("/backup")
def create_backup(db: Session = Depends(get_db)) -> dict[str, Any]:
    return create_backup_archive(db)


@router.post("/restore")
def restore_backup(payload: RestoreIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return restore_from_snapshot(db, payload.snapshot)
    except (ValueError,KeyError,TypeError) as exc:
        raise HTTPException(400,"Invalid or incomplete profile snapshot") from exc


class AutomationSettings(BaseModel):
    enabled: bool
    notifications: bool = True


@router.put("/scheduler")
async def configure_scheduler(payload: AutomationSettings,db: Session=Depends(get_db)):
    from careeros.config import get_settings
    from careeros.orchestrator.scheduler import stop_scheduler,start_scheduler_if_enabled
    if get_settings().careeros_scheduler_enabled and not payload.enabled:
        raise HTTPException(409,"Scheduling is forced by the server launch flag. Restart without that flag to disable it.")
    pref=get_or_create_active_profile(db).preferences
    pref.scheduler_enabled=payload.enabled
    pref.notifications_enabled=payload.notifications
    db.commit()
    stop_scheduler()
    if payload.enabled:
        start_scheduler_if_enabled()
    return scheduler_runtime_status()
