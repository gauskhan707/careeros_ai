"""Phase 6 operational endpoints: IST daily briefings, scheduled run triggers, missed-run recovery, backup/restore, and weekly insights."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from pathlib import Path
from zipfile import BadZipFile
from zlib import error as zlib_error

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from typing import Literal
from sqlalchemy.orm import Session

from careeros.api.deps import verify_api_access
from careeros.config import get_settings
from careeros.db.base import get_db
from careeros.db.models import DailyBriefing
from careeros.orchestrator.engine import cancel_all_running_discovery
from careeros.orchestrator.scheduler import (
    evaluate_missed_runs_on_startup,
    pause_scheduler_runtime,
    resume_scheduler_runtime,
    run_scheduled_window,
    scheduler_runtime_status,
    weekly_source_insights,
)
from careeros.services.backup_service import (
    ArchiveCompressionError,
    create_backup_archive,
    create_full_encrypted_backup,
    restore_from_snapshot,
    restore_full_encrypted_backup,
)
from careeros.services.product_improvements import (
    build_daily_decision_brief,
    get_feature_flags,
    record_decision_brief_action,
    set_feature_flags,
)
from careeros.services.profile_service import get_or_create_active_profile

router = APIRouter(prefix="/api/ops", tags=["ops"], dependencies=[Depends(verify_api_access)])


class ScheduleTriggerIn(BaseModel):
    simulated_now_ist_iso: str | None = None
    trigger: str = "manual"


class RestoreIn(BaseModel):
    snapshot: dict[str, Any]


@router.get("/briefings")
def list_briefings(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    from careeros.agents.discovery.persistence import refresh_expiry

    refresh_expiry(db)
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
def get_scheduler_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    from careeros.orchestrator.engine import get_or_create_budgets

    monthly, daily = get_or_create_budgets(db)
    return {
        **scheduler_runtime_status(),
        "requests_today": daily.used_calls,
        "request_cap": daily.limit_calls,
        "monthly_spend": monthly.spent_usd,
    }


@router.post("/scheduler/run-window")
async def trigger_scheduled_window(
    payload: ScheduleTriggerIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    ref = (
        datetime.fromisoformat(payload.simulated_now_ist_iso)
        if payload.simulated_now_ist_iso
        else None
    )
    return await run_scheduled_window(db, now_ist=ref, trigger=payload.trigger)


@router.post("/scheduler/recover-missed")
async def recover_missed_runs(
    payload: ScheduleTriggerIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    ref = (
        datetime.fromisoformat(payload.simulated_now_ist_iso)
        if payload.simulated_now_ist_iso
        else None
    )
    return await evaluate_missed_runs_on_startup(db, now_ist=ref)


@router.get("/insights/weekly")
def get_weekly_insights(db: Session = Depends(get_db)) -> dict[str, Any]:
    return weekly_source_insights(db)


@router.post("/backup")
def create_backup(db: Session = Depends(get_db)) -> dict[str, Any]:
    return create_backup_archive(db)


@router.post("/backup/full")
def create_full_backup(db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return create_full_encrypted_backup(db)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/backup/full/{filename}/download")
def download_full_backup(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    if safe_name != filename or not re.fullmatch(r"careeros_(?:full_)?backup_\d{8}_\d{6}_\d{6}\.zip", safe_name):
        raise HTTPException(400, "Invalid backup filename")
    settings = get_settings()
    path = (settings.backups_dir / safe_name).resolve()
    if not path.is_relative_to(settings.backups_dir.resolve()) or not path.is_file():
        raise HTTPException(404, "Backup archive not found")
    return FileResponse(path=str(path), filename=safe_name, media_type="application/zip")


@router.post("/restore-full")
async def restore_full_backup(file: UploadFile, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        raw = await file.read(50 * 1024**2 + 1)
        if len(raw) > 50 * 1024**2:
            raise ValueError("Archive exceeds maximum size")
        return restore_full_encrypted_backup(db, raw)
    except ArchiveCompressionError as exc:
        raise HTTPException(400, "Archive blocked due to an unsafe compression ratio.") from exc
    except (BadZipFile, ValueError, TypeError, KeyError, RuntimeError, zlib_error) as exc:
        raise HTTPException(
            400,
            "Restore failed. Check the archive, encryption key and profile mode, then wait for active work to finish.",
        ) from exc


@router.post("/restore-archive")
async def restore_encrypted(file: UploadFile, db: Session = Depends(get_db)):
    from careeros.services.backup_service import read_archive

    try:
        raw = await file.read(10 * 1024**2 + 1)
        if len(raw) > 10 * 1024**2:
            raise ValueError("Archive too large")
        snapshot = read_archive(raw)
        return restore_from_snapshot(db, snapshot)
    except (BadZipFile, ValueError, TypeError, KeyError, RuntimeError, zlib_error) as exc:
        raise HTTPException(
            400, "Invalid archive, incompatible profile or wrong local encryption key"
        ) from exc


@router.post("/restore")
def restore_backup(payload: RestoreIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return restore_from_snapshot(db, payload.snapshot)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, "Invalid or incomplete profile snapshot") from exc


class AutomationSettings(BaseModel):
    enabled: bool
    notifications: bool = True
    discovery: str | None = Field(None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    briefing: str | None = Field(None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    missed: Literal["run_once_on_startup", "skip_until_next_window"] | None = None


@router.put("/scheduler")
async def configure_scheduler(payload: AutomationSettings, db: Session = Depends(get_db)):
    from careeros.config import get_settings
    from careeros.orchestrator.scheduler import stop_scheduler, start_scheduler_if_enabled

    if get_settings().careeros_scheduler_enabled and not payload.enabled:
        raise HTTPException(
            409,
            "Scheduling is forced by the server launch flag. Restart without that flag to disable it.",
        )
    pref = get_or_create_active_profile(db).preferences
    pref.scheduler_enabled = payload.enabled
    pref.notifications_enabled = payload.notifications
    if payload.missed:
        pref.missed_run_policy = payload.missed
    for field, value in (
        ("cron_discovery", payload.discovery),
        ("cron_briefing", payload.briefing),
    ):
        if value:
            hour, minute = map(int, value.split(":"))
            setattr(pref, field, f"{minute} {hour} * * *")
    db.commit()
    stop_scheduler()
    if payload.enabled:
        start_scheduler_if_enabled()
    return scheduler_runtime_status()


@router.post("/scheduler/pause")
def pause_scheduler(db: Session = Depends(get_db)) -> dict[str, Any]:
    return pause_scheduler_runtime(db)


@router.post("/scheduler/resume")
async def resume_scheduler(db: Session = Depends(get_db)) -> dict[str, Any]:
    return resume_scheduler_runtime(db)


@router.post("/scheduler/kill-switch")
def trigger_kill_switch(db: Session = Depends(get_db)) -> dict[str, Any]:
    res = cancel_all_running_discovery(db)
    return {**res, **scheduler_runtime_status()}


class FeatureFlagsIn(BaseModel):
    daily_decision_brief: bool | None = None
    learning_loop: bool | None = None
    interview_brief: bool | None = None


class DecisionBriefActionIn(BaseModel):
    job_canonical_id: int
    action: Literal["snooze", "reject", "undo"]


@router.get("/features")
def read_features() -> dict[str, bool]:
    return get_feature_flags()


@router.put("/features")
def update_features(payload: FeatureFlagsIn) -> dict[str, bool]:
    return set_feature_flags(
        daily_decision_brief=payload.daily_decision_brief,
        learning_loop=payload.learning_loop,
        interview_brief=payload.interview_brief,
    )


@router.get("/decision-brief")
def get_decision_brief(
    limit: int = 10, force: bool = False, db: Session = Depends(get_db)
) -> dict[str, Any]:
    return build_daily_decision_brief(db, limit=limit, force=force)


@router.post("/decision-brief/action")
def act_decision_brief(
    payload: DecisionBriefActionIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        return record_decision_brief_action(
            db, job_canonical_id=payload.job_canonical_id, action=payload.action
        )
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
