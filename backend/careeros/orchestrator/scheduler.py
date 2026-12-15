"""Persistent IST daily scheduler, missed-run recovery, briefing compilation, and duplicate-notification guard."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.orm import Session

from careeros.agents.matching.engine import run_matching_for_active_profile
from careeros.config import get_settings
from careeros.db.base import get_session_factory
from careeros.db.models import (
    DailyBriefing,
    EligibilityAssessment,
    JobCanonical,
    MatchAssessment,
    Source,
    TaskRun,
    utcnow,
)
from careeros.orchestrator.engine import run_discovery_orchestration
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile

IST = ZoneInfo("Asia/Kolkata")
_scheduler: AsyncIOScheduler | None = None


def _ist_date_str(now_ist: datetime) -> str:
    return now_ist.astimezone(IST).strftime("%Y-%m-%d")


async def generate_daily_briefing(
    db: Session,
    *,
    now_ist: datetime | None = None,
    task_run_id: int | None = None,
    partial_warnings: list[str] | None = None,
) -> DailyBriefing:
    """Compile a daily briefing without re-notifying previously notified jobs."""
    ref = (now_ist or datetime.now(timezone.utc)).astimezone(IST)
    date_str = _ist_date_str(ref)
    profile = get_or_create_active_profile(db)

    existing = (
        db.query(DailyBriefing)
        .filter(DailyBriefing.profile_id == profile.id, DailyBriefing.briefing_date == date_str)
        .first()
    )
    if existing is not None:
        return existing

    # Collect previously notified job IDs from earlier briefings to avoid repeated alerts
    prior_briefings = (
        db.query(DailyBriefing)
        .filter(DailyBriefing.profile_id == profile.id, DailyBriefing.briefing_date != date_str)
        .all()
    )
    already_notified: set[int] = set()
    for pb in prior_briefings:
        for jid in pb.notified_job_ids_json or []:
            already_notified.add(int(jid))

    eligs = (
        db.query(EligibilityAssessment)
        .filter(
            EligibilityAssessment.profile_id == profile.id,
            EligibilityAssessment.status.in_(["eligible", "potentially_eligible"]),
        )
        .all()
    )
    elig_map = {e.job_canonical_id: e for e in eligs}
    matches = {
        m.job_canonical_id: m
        for m in db.query(MatchAssessment).filter(MatchAssessment.profile_id == profile.id).all()
    }

    fresh_job_ids: list[int] = []
    top_highlights: list[dict[str, Any]] = []
    for jid, elig in elig_map.items():
        if jid in already_notified:
            continue
        job = db.get(JobCanonical, jid)
        if job is None or job.verification_status in {"expired", "withdrawn"}:
            continue
        m = matches.get(jid)
        fresh_job_ids.append(jid)
        top_highlights.append(
            {
                "job_id": job.id,
                "title": job.canonical_title,
                "employer": job.employer_name,
                "geo_tier": job.geo_tier,
                "eligibility": elig.status,
                "score": m.overall_score if m else 0.0,
                "is_demo": job.is_demo,
            }
        )

    top_highlights.sort(key=lambda h: (h["geo_tier"], -float(h["score"])))

    # Surface partial failures from latest discovery TaskRun if not explicitly passed
    warnings_list = list(partial_warnings or [])
    if not warnings_list:
        latest_disc = (
            db.query(TaskRun)
            .filter(TaskRun.task_type == "discovery_run")
            .order_by(TaskRun.id.desc())
            .first()
        )
        if latest_disc and latest_disc.summary_json:
            for pf in latest_disc.summary_json.get("partial_failures", []):
                warnings_list.append(f"{pf.get('source')}: {pf.get('reason')}")

    status_val = "partial" if warnings_list else "ready"
    summary_text = (
        f"IST {date_str}: Found {len(fresh_job_ids)} new eligible/stretch opportunities "
        f"({len(already_notified)} older jobs excluded from repeat alerts)."
    )
    if warnings_list:
        summary_text += f" Coverage warning: {len(warnings_list)} source(s) had partial issues."

    briefing = DailyBriefing(
        profile_id=profile.id,
        briefing_date=date_str,
        task_run_id=task_run_id,
        status=status_val,
        summary_text=summary_text,
        highlights_json={"top_matches": top_highlights[:10]},
        partial_warnings_json=warnings_list,
        notified_job_ids_json=fresh_job_ids,
    )
    db.add(briefing)
    db.commit()
    db.refresh(briefing)
    return briefing


async def run_scheduled_window(
    db: Session,
    *,
    now_ist: datetime | None = None,
    trigger: str = "scheduled",
    adapters_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one idempotent discovery + matching + briefing cycle for the current IST day window."""
    ref = (now_ist or datetime.now(timezone.utc)).astimezone(IST)
    date_str = _ist_date_str(ref)
    disc_window = f"{date_str}:daily_discovery"

    disc_res = await run_discovery_orchestration(
        db,
        trigger=trigger,
        window_key=disc_window,
        adapters_override=adapters_override,
    )
    match_res = run_matching_for_active_profile(db)
    warnings = [
        f"{pf.get('source')}: {pf.get('reason')}"
        for pf in (disc_res.get("summary") or {}).get("partial_failures", [])
    ]
    briefing = await generate_daily_briefing(
        db,
        now_ist=ref,
        task_run_id=disc_res.get("task_run_id"),
        partial_warnings=warnings,
    )
    return {
        "date": date_str,
        "discovery": disc_res,
        "matching": match_res,
        "briefing_id": briefing.id,
        "briefing_status": briefing.status,
        "notified_count": len(briefing.notified_job_ids_json),
    }


async def evaluate_missed_runs_on_startup(
    db: Session,
    *,
    now_ist: datetime | None = None,
    adapters_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recover missed daily discovery/briefing windows according to user missed_run_policy."""
    ref = (now_ist or datetime.now(timezone.utc)).astimezone(IST)
    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    policy = pref.missed_run_policy if pref else "run_once_on_startup"
    date_str = _ist_date_str(ref)
    window_key = f"{date_str}:daily_discovery"

    existing = db.query(TaskRun).filter(TaskRun.window_key == window_key).first()
    if existing is not None:
        return {"action": "already_ran_for_window", "window_key": window_key, "task_run_id": existing.id}

    # Check if we are past the 06:00 IST scheduled discovery time
    if ref.hour < 6:
        return {"action": "before_scheduled_window", "window_key": window_key}

    if policy == "skip_until_next_window":
        log_audit_event(
            db,
            event_type="scheduler_missed_run_skipped",
            actor="scheduler",
            action="evaluate_missed_runs",
            outcome="info",
            details={"window_key": window_key, "policy": policy},
        )
        return {"action": "skipped_per_policy", "window_key": window_key}

    res = await run_scheduled_window(
        db, now_ist=ref, trigger="recovery", adapters_override=adapters_override
    )
    return {"action": "recovered_missed_window", "window_key": window_key, "result": res}


def weekly_source_insights(db: Session) -> dict[str, Any]:
    """Generate weekly source performance and career pipeline insights without fake metrics."""
    sources = db.query(Source).all()
    active = [s for s in sources if s.status == "active"]
    low_health = [
        {"adapter_key": s.adapter_key, "health_score": s.health_score, "last_error": s.last_error}
        for s in active
        if s.health_score < 0.5
    ]
    top_yield = sorted(
        [{"adapter_key": s.adapter_key, "name": s.name, "yield_count": s.yield_count} for s in active],
        key=lambda x: -x["yield_count"],
    )[:5]
    return {
        "generated_at": utcnow().isoformat(),
        "active_sources": len(active),
        "top_yield_sources": top_yield,
        "recommended_disable_candidates": low_health,
    }


async def _scheduled_discovery_job() -> None:
    factory = get_session_factory()
    with factory() as db:
        await run_scheduled_window(db, trigger="scheduled")


def start_scheduler_if_enabled() -> bool:
    """Start APScheduler only when explicitly enabled in settings/preferences."""
    global _scheduler
    settings = get_settings()
    factory = get_session_factory()
    with factory() as db:
        prof = get_or_create_active_profile(db)
        pref = prof.preferences
        enabled = (pref.scheduler_enabled if pref else False) or settings.careeros_scheduler_enabled
        cron_expr = (pref.cron_discovery if pref else settings.careeros_discovery_cron) or "0 6 * * *"
        tz_name = (pref.timezone if pref else settings.careeros_timezone) or "Asia/Kolkata"

    if not enabled:
        return False

    if _scheduler is None:
        _scheduler = AsyncIOScheduler(timezone=tz_name)
    if not _scheduler.running:
        parts = cron_expr.split()
        minute, hour = (parts[0], parts[1]) if len(parts) >= 2 else ("0", "6")
        _scheduler.add_job(
            _scheduled_discovery_job,
            CronTrigger(minute=minute, hour=hour, timezone=tz_name),
            id="daily_careeros_discovery",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        _scheduler.start()
    return True


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None


def scheduler_runtime_status() -> dict[str, Any]:
    running = bool(_scheduler is not None and _scheduler.running)
    next_run = None
    if running and _scheduler is not None:
        job = _scheduler.get_job("daily_careeros_discovery")
        if job and job.next_run_time:
            next_run = job.next_run_time.isoformat()
    return {
        "scheduler_running": running,
        "next_run_time": next_run,
        "local_runtime_notice": "Local scheduling runs only while this computer is awake and the CareerOS server is running.",
    }
