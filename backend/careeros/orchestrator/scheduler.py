"""Persistent IST daily scheduler, missed-run recovery, briefing compilation, and duplicate-notification guard."""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from careeros.db.models import ProviderRun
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
from careeros.orchestrator.engine import reconcile_task_run_funnel, run_discovery_orchestration
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile

IST = ZoneInfo("Asia/Kolkata")
_scheduler: AsyncIOScheduler | None = None
_scheduler_paused: bool = False


def _ist_date_str(now_ist: datetime) -> str:
    return now_ist.astimezone(IST).strftime("%Y-%m-%d")


def _clock(expr: str) -> tuple[int, int]:
    minute, hour, *_ = expr.split()
    return int(hour), int(minute)


def _brief_due(pref, ref: datetime) -> bool:
    return (ref.hour, ref.minute) >= _clock(pref.cron_briefing)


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
        # An eligibility recheck may invalidate a highlight. Never issue a second
        # briefing, re-add a withdrawn row or forget that a job has already been seen.
        shown = existing.highlights_json.get("top_matches", [])
        valid = {
            row[0] for row in db.query(EligibilityAssessment.job_canonical_id).filter(
                EligibilityAssessment.profile_id == profile.id,
                EligibilityAssessment.status.in_(("eligible", "potentially_eligible")),
                EligibilityAssessment.job_canonical_id.in_([item["job_id"] for item in shown]),
            )
        }
        current = [item for item in shown if item["job_id"] in valid]
        if len(current) != len(shown):
            existing.highlights_json = {**existing.highlights_json, "top_matches": current}
            existing.summary_text = (
                f"IST {date_str}: {len(current)} highlights remain after eligibility review. "
                "Check the full feed for additional results."
            )
            db.commit()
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
    jobs = {j.id: j for j in db.query(JobCanonical).filter(JobCanonical.id.in_(elig_map.keys()))}
    for jid, elig in elig_map.items():
        if jid in already_notified:
            continue
        job = jobs.get(jid)
        if (
            job is None
            or job.is_demo
            or job.verification_status in {"expired", "withdrawn", "unknown"}
        ):
            continue
        from careeros.agents.discovery.normalizer import matches_preset_filters

        ok, _ = matches_preset_filters(
            title=job.canonical_title,
            family=job.normalized_role_family,
            employment_type=job.employment_type,
            target_roles=profile.preferences.target_roles_json,
            related_roles=profile.preferences.related_roles_json,
            allowed_employment_types=profile.preferences.employment_types_json,
            excluded_keywords=profile.preferences.excluded_title_keywords_json,
            description=job.description_sanitized,
            skills=job.required_skills_json,
        )
        if not job.is_demo and not ok:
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

    top_highlights.sort(
        key=lambda h: (h["geo_tier"], h["eligibility"] != "eligible", -float(h["score"]))
    )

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
        notified_job_ids_json=fresh_job_ids if profile.preferences.notifications_enabled else [],
    )
    db.add(briefing)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        winner = db.query(DailyBriefing).filter_by(
            profile_id=profile.id, briefing_date=date_str,
        ).first()
        if not winner:
            raise
        return winner
    db.refresh(briefing)
    return briefing


async def run_scheduled_window(
    db: Session,
    *,
    now_ist: datetime | None = None,
    trigger: str = "scheduled",
    adapters_override: dict[str, Any] | None = None,
    respect_briefing_time: bool = False,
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
    if disc_res["status"] in {"busy", "cancelled"}:
        return {
            "date": date_str,
            "discovery": disc_res,
            "briefing_id": None,
            "briefing_status": disc_res["status"],
            "notified_count": 0,
        }
    match_res = run_matching_for_active_profile(db)
    if disc_res.get("task_run_id"):
        reconcile_task_run_funnel(db, disc_res["task_run_id"])
    if respect_briefing_time and not _brief_due(get_or_create_active_profile(db).preferences, ref):
        return {
            "date": date_str, "discovery": disc_res, "matching": match_res,
            "briefing_id": None, "briefing_status": "scheduled", "notified_count": 0,
        }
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
    if existing is not None and existing.status not in {"running", "queued"}:
        if (
            existing.status != "cancelled"
            and _brief_due(pref, ref)
            and not db.query(DailyBriefing)
            .filter_by(profile_id=profile.id, briefing_date=date_str)
            .first()
        ):
            run_matching_for_active_profile(db)
            await generate_daily_briefing(db, now_ist=ref, task_run_id=existing.id)
        return {
            "action": "already_ran_for_window",
            "window_key": window_key,
            "task_run_id": existing.id,
        }

    # Check if we are past the 06:00 IST scheduled discovery time
    if (ref.hour, ref.minute) < _clock(pref.cron_discovery if pref else "0 6 * * *"):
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
        db, now_ist=ref, trigger="recovery", adapters_override=adapters_override,
        respect_briefing_time=True,
    )
    return {"action": "recovered_missed_window", "window_key": window_key, "result": res}


def weekly_source_insights(db: Session) -> dict[str, Any]:
    """Generate weekly source performance and career pipeline insights without fake metrics."""
    today = datetime.now(IST).date()
    dates = [(today - timedelta(days=i)).isoformat() for i in range(7)]
    profile = get_or_create_active_profile(db)
    reports = dict(db.query(DailyBriefing.briefing_date, DailyBriefing.status).filter(
        DailyBriefing.profile_id == profile.id, DailyBriefing.briefing_date.in_(dates),
    ).all())
    windows = db.query(TaskRun).filter(
        TaskRun.task_type == "discovery_run",
        TaskRun.window_key.in_([day + ":daily_discovery" for day in dates]),
    ).order_by(TaskRun.id.desc()).all()
    daily_history = []
    for day in dates:
        rows = [row for row in windows if row.window_key == day + ":daily_discovery"]
        summary = (rows[0].summary_json or {}) if rows else {}
        reads = [p for p in summary.get("providers", []) if p.get("requests", 0)]
        daily_history.append({
            "day": day, "windows": len(rows),
            "status": rows[0].status if rows else "no record",
            "trigger": rows[0].trigger if rows else None,
            "sources_read": len(reads),
            "sources_successful": sum(p["status"] == "success" for p in reads),
            "new_listings": summary.get("total_new_canonical") if reads else None,
            "briefing": reports.get(day),
        })
    sources = db.query(Source).all()
    active = [
        s for s in sources if s.status == "active" and s.access_method in {"rss", "public_api"}
    ]
    low_health = [
        {"adapter_key": s.adapter_key, "health_score": s.health_score, "last_error": s.last_error}
        for s in active
        if s.health_score < 0.5
    ]
    totals = dict(
        db.query(ProviderRun.source_id, func.sum(ProviderRun.items_new))
        .filter(ProviderRun.started_at >= utcnow() - timedelta(days=7))
        .group_by(ProviderRun.source_id)
        .all()
    )
    top_yield = sorted(
        [
            {"adapter_key": s.adapter_key, "name": s.name, "yield_count": totals.get(s.id, 0)}
            for s in active if s.id in totals
        ],
        key=lambda x: -x["yield_count"],
    )[:5]
    return {
        "generated_at": utcnow().isoformat(),
        "active_sources": len(active),
        "daily_history": daily_history,
        "top_yield_sources": top_yield,
        "recommended_disable_candidates": low_health,
    }


async def _scheduled_discovery_job() -> None:
    if _scheduler_paused:
        return
    factory = get_session_factory()
    with factory() as db:
        await run_scheduled_window(db, trigger="scheduled", respect_briefing_time=True)


async def _recover():
    if _scheduler_paused:
        return
    with get_session_factory()() as db:
        await evaluate_missed_runs_on_startup(db)


async def _wake_check():
    """A resumed laptop may be past every cron job's misfire grace period."""
    if _scheduler_paused:
        return
    with get_session_factory()() as db:
        pref = get_or_create_active_profile(db).preferences
        if pref.missed_run_policy == "run_once_on_startup":
            await evaluate_missed_runs_on_startup(db)


async def _refresh():
    if _scheduler_paused:
        return
    with get_session_factory()() as db:
        ref = datetime.now(IST)
        result = await run_discovery_orchestration(
            db,
            trigger="incremental",
            source_keys=["freehire", "himalayas", "jobsforce_india"],
            max_per_source=10,
            window_key=ref.strftime("%Y-%m-%d:%H:incremental"),
        )
        if result["status"] in {"completed", "partial"}:
            run_matching_for_active_profile(db)
            reconcile_task_run_funnel(db, result.get("task_run_id"))


async def _scheduled_intl_rotation_job() -> None:
    if _scheduler_paused or not get_settings().international_discovery_enabled:
        return
    factory = get_session_factory()
    with factory() as db:
        ref = datetime.now(IST)
        result = await run_discovery_orchestration(
            db,
            workflow_scope="international",
            trigger="scheduled_intl_rotation",
            window_key=f"{_ist_date_str(ref)}:intl_rotation",
        )
        if result["status"] in {"completed", "partial"}:
            run_matching_for_active_profile(db)
            reconcile_task_run_funnel(db, result.get("task_run_id"))


async def _scheduled_verification_check() -> None:
    if _scheduler_paused:
        return
    from careeros.agents.discovery.persistence import refresh_expiry

    with get_session_factory()() as db:
        expired = refresh_expiry(db)
        ref = datetime.now(IST)
        if get_settings().careeros_incremental_enabled:
            result = await run_discovery_orchestration(
                db,
                trigger="verification_refresh",
                source_keys=["freehire", "himalayas", "jobsforce_india"],
                max_per_source=10,
                window_key=ref.strftime("%Y-%m-%d:%H:verify_refresh"),
            )
            if result["status"] in {"completed", "partial"}:
                run_matching_for_active_profile(db)
                reconcile_task_run_funnel(db, result.get("task_run_id"))
        log_audit_event(
            db,
            event_type="scheduler_verification_check",
            actor="scheduler",
            action="verification_check_18h",
            outcome="info",
            details={"expired_count": expired},
        )


async def _scheduled_weekly_insights_job() -> None:
    if _scheduler_paused:
        return
    with get_session_factory()() as db:
        ins = weekly_source_insights(db)
        log_audit_event(
            db,
            event_type="weekly_insights_generated",
            actor="scheduler",
            action="weekly_source_insights",
            outcome="info",
            details={"active_sources": ins.get("active_sources", 0)},
        )


def start_scheduler_if_enabled() -> bool:
    """Start APScheduler only when explicitly enabled in settings/preferences."""
    global _scheduler, _scheduler_paused
    settings = get_settings()
    factory = get_session_factory()
    with factory() as db:
        prof = get_or_create_active_profile(db)
        pref = prof.preferences
        enabled = (pref.scheduler_enabled if pref else False) or settings.careeros_scheduler_enabled
        cron_expr = (
            pref.cron_discovery if pref else settings.careeros_discovery_cron
        ) or "0 6 * * *"
        briefing_expr = pref.cron_briefing if pref else settings.careeros_briefing_cron
        tz_name = "Asia/Kolkata"

    if not enabled:
        return False

    _scheduler_paused = False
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
            misfire_grace_time=7200,
            coalesce=True,
        )
        _scheduler.add_job(
            _scheduled_intl_rotation_job,
            CronTrigger(minute=0, hour=7, timezone=tz_name),
            id="intl_rotation_daily",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        _scheduler.add_job(_recover, "date", id="startup_recovery", misfire_grace_time=3600)
        _scheduler.add_job(
            _wake_check, "interval", minutes=15, id="wake_recovery",
            max_instances=1, coalesce=True, misfire_grace_time=900,
        )
        _scheduler.add_job(
            _recover,
            CronTrigger.from_crontab(briefing_expr, timezone=IST),
            id="briefing_check",
            replace_existing=True,
            misfire_grace_time=3600,
        )
        _scheduler.add_job(
            _scheduled_verification_check,
            CronTrigger(hour=18, minute=0, timezone=IST),
            id="verification_check_18h",
            replace_existing=True,
            coalesce=True,
            misfire_grace_time=3600,
        )
        _scheduler.add_job(
            _scheduled_weekly_insights_job,
            CronTrigger(day_of_week="sun", hour=9, minute=0, timezone=IST),
            id="weekly_source_insights",
            replace_existing=True,
            coalesce=True,
            misfire_grace_time=3600,
        )
        if settings.careeros_incremental_enabled:
            _scheduler.add_job(
                _refresh,
                CronTrigger(hour=12, minute=0, timezone=IST),
                id="incremental",
                replace_existing=True,
                coalesce=True,
                misfire_grace_time=3600,
            )
        _scheduler.start()
    return True


def pause_scheduler_runtime(db: Session) -> dict[str, Any]:
    global _scheduler_paused
    _scheduler_paused = True
    if _scheduler is not None and _scheduler.running:
        _scheduler.pause()
    pref = get_or_create_active_profile(db).preferences
    if pref:
        pref.scheduler_enabled = False
        db.commit()
    return scheduler_runtime_status()


def resume_scheduler_runtime(db: Session) -> dict[str, Any]:
    global _scheduler_paused
    _scheduler_paused = False
    pref = get_or_create_active_profile(db).preferences
    if pref:
        pref.scheduler_enabled = True
        db.commit()
    if _scheduler is not None and _scheduler.running:
        _scheduler.resume()
        _scheduler.add_job(_recover, "date", id="resume_recovery", replace_existing=True)
    else:
        start_scheduler_if_enabled()
    return scheduler_runtime_status()


def stop_scheduler() -> None:
    global _scheduler, _scheduler_paused
    _scheduler_paused = False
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
    upcoming = {
        j.id: j.next_run_time.astimezone(IST).isoformat()
        for j in (_scheduler.get_jobs() if running else [])
        if j.next_run_time and not _scheduler_paused
        and (j.id != "intl_rotation_daily" or get_settings().international_discovery_enabled)
    }
    labels = {
        "daily_careeros_discovery": "India and remote discovery",
        "intl_rotation_daily": "International rotation",
        "briefing_check": "Daily briefing",
        "incremental": "Incremental refresh",
        "verification_check_18h": "Verification and expiry",
        "weekly_source_insights": "Sunday source insights",
    }
    return {
        "scheduler_running": running,
        "scheduler_paused": _scheduler_paused,
        "jobs": [job.id for job in _scheduler.get_jobs()] if running else [],
        "windows_ist": [f"{upcoming[k][11:16]} {v}" for k, v in labels.items() if k in upcoming],
        "next_runs_ist": upcoming,
        "next_run_time": None if _scheduler_paused else next_run,
        "local_runtime_notice": "Local scheduling runs only while this computer is awake and the CareerOS server is running.",
    }
