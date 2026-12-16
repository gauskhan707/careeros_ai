"""Central orchestrator: task leases, checkpoints, budgets, concurrency limits, kill switch, and partial-failure visibility."""

from __future__ import annotations

import asyncio
import secrets
from time import perf_counter
from zoneinfo import ZoneInfo
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from careeros.db.models import RequestLog, RunLease
from careeros.security.url_guard import before_request
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy.orm import Session

from careeros.agents.discovery.adapters import build_adapter_registry
from careeros.agents.discovery.base import AdapterResult, DiscoveryQuery
from careeros.agents.discovery.normalizer import normalize_candidate
from careeros.agents.discovery.persistence import upsert_normalized_job
from careeros.agents.discovery.workers import (
    discover_new_sources_quarantined,
    ensure_default_sources,
)
from careeros.config import get_settings
from careeros.db.models import Budget, ProviderRun, Source, TaskRun, utcnow
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile


def get_or_create_budgets(db: Session) -> tuple[Budget, Budget]:
    """Return (monthly_usd_budget, daily_calls_budget) rows."""
    settings = get_settings()
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    month_key = now.strftime("%Y-%m")
    day_key = now.strftime("%Y-%m-%d")

    monthly = (
        db.query(Budget)
        .filter(Budget.period_key == month_key, Budget.scope == "global_monthly")
        .first()
    )
    if monthly is None:
        monthly = Budget(
            period_key=month_key,
            scope="global_monthly",
            limit_usd=settings.careeros_max_monthly_usd_budget,
            spent_usd=0.0,
            limit_calls=10000,
            used_calls=0,
        )
        db.add(monthly)

    daily = (
        db.query(Budget)
        .filter(Budget.period_key == day_key, Budget.scope == "daily_provider_calls")
        .first()
    )
    if daily is None:
        daily = Budget(
            period_key=day_key,
            scope="daily_provider_calls",
            limit_usd=settings.careeros_max_monthly_usd_budget,
            spent_usd=0.0,
            limit_calls=settings.careeros_max_daily_provider_calls,
            used_calls=0,
        )
        db.add(daily)
    daily.limit_calls = settings.careeros_max_daily_provider_calls
    monthly.limit_usd = settings.careeros_max_monthly_usd_budget
    db.commit()
    return monthly, daily


def request_task_cancel(db: Session, task_run_id: int) -> TaskRun | None:
    tr = db.get(TaskRun, task_run_id)
    if tr is None:
        return None
    tr.cancel_requested = True
    if tr.status in {"queued", "running"}:
        tr.status = "cancelled"
        tr.finished_at = utcnow()
    db.commit()
    log_audit_event(
        db,
        event_type="orchestrator_kill_switch",
        actor="user",
        action="cancel_task_run",
        outcome="allowed",
        entity_type="task_run",
        entity_id=str(task_run_id),
    )
    return tr


async def run_discovery_orchestration(db: Session, **kwargs) -> dict[str, Any]:
    """Use a DB unique key for mutual exclusion even across separate workers."""
    owner = secrets.token_hex(16)
    db.query(RunLease).filter(
        RunLease.name == "discovery", RunLease.expires_at <= utcnow()
    ).delete()
    db.add(RunLease(name="discovery", owner=owner, expires_at=utcnow() + timedelta(minutes=15)))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {
            "status": "busy",
            "summary": {
                "coverage_complete": False,
                "partial_failures": [
                    {"source": "scheduler", "reason": "Another discovery run is active"}
                ],
            },
        }
    try:
        return await _discover(db, **kwargs)
    finally:
        db.rollback()
        db.query(RunLease).filter_by(name="discovery", owner=owner).delete()
        db.commit()


async def _discover(
    db: Session,
    *,
    source_keys: list[str] | None = None,
    max_per_source: int = 15,
    trigger: str = "manual",
    window_key: str | None = None,
    adapters_override: dict[str, Any] | None = None,
    max_requests: int | None = None,
) -> dict[str, Any]:
    """Run Agent 1 discovery across permitted active sources with partial-failure visibility and budgets."""
    sources = ensure_default_sources(db)
    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    monthly_budget, daily_budget = get_or_create_budgets(db)

    # Idempotent window lock check for scheduled runs
    now = utcnow()
    task_run = db.query(TaskRun).filter_by(window_key=window_key).first() if window_key else None
    if task_run and task_run.status not in {"running", "queued"}:
        return {
            "task_run_id": task_run.id,
            "status": "skipped_duplicate_window",
            "window_key": window_key,
            "summary": task_run.summary_json,
        }
    if not task_run:
        task_run = TaskRun(
            task_type="discovery_run",
            trigger=trigger,
            window_key=window_key,
            checkpoint_json={"completed_sources": []},
            started_at=now,
        )
        db.add(task_run)
    task_run.status = "running"
    task_run.lease_owner = "local-orchestrator"
    task_run.lease_expires_at = now + timedelta(minutes=15)
    db.commit()
    db.refresh(task_run)
    completed_keys = task_run.checkpoint_json.get("completed_sources", [])
    registry = adapters_override or build_adapter_registry()
    selected_sources: list[Source] = []
    for src in sources:
        if source_keys and src.adapter_key not in source_keys:
            continue
        if src.adapter_key in completed_keys or src.requires_credentials or src.cost_per_call_usd:
            continue
        if src.adapter_key not in registry:
            continue
        if src.status in {"quarantined", "disabled"} or not src.approved_by_user:
            continue
        selected_sources.append(src)

    from careeros.agents.discovery.workers import active_boards

    query = DiscoveryQuery(
        watchlist=active_boards(sources),
        target_roles=pref.target_roles_json if pref else ["Data Scientist", "AI Engineer"],
        role_synonyms=pref.role_synonyms_json if pref else [],
        max_per_source=max_per_source,
    )

    sem = asyncio.Semaphore(4)
    all_raw_candidates = []
    previous = task_run.summary_json or {}
    provider_summaries = list(previous.get("providers", []))
    partial_failures = list(previous.get("partial_failures", []))
    if not selected_sources and not completed_keys:
        partial_failures.append(
            {"source": "registry", "reason": "No permitted active sources selected"}
        )
    if source_keys:
        for key in (
            set(source_keys) - set(completed_keys) - {s.adapter_key for s in selected_sources}
        ):
            partial_failures.append({"source": key, "reason": "Source disabled or unavailable"})
    total_fetched = previous.get("total_fetched", 0)
    total_new = previous.get("total_new_canonical", 0)
    total_deduped = previous.get("total_deduped", 0)
    db.query(RequestLog).filter(RequestLog.requested_at < now - timedelta(days=8)).delete()
    db.commit()

    async def _run_one(src: Source, client: httpx.AsyncClient):
        async with sem:
            started = perf_counter()
            counter = 0
            refusal = ""
            key = (
                src.adapter_key.removesuffix("_remote")
                if src.adapter_key == "freehire_remote"
                else src.adapter_key
            )

            async def reserve():
                nonlocal counter, refusal
                db.refresh(task_run)
                t = utcnow()
                since = t - timedelta(seconds=60)
                history = db.query(RequestLog).filter_by(provider=key)
                if task_run.cancel_requested:
                    refusal = "cancelled"
                elif daily_budget.used_calls >= daily_budget.limit_calls or (
                    max_requests and counter >= max_requests
                ):
                    refusal = "skipped_budget"
                elif history.filter(RequestLog.requested_at >= since).count() >= src.rate_limit_rpm:
                    refusal = "rate_limited"
                elif (
                    key == "remotive"
                    and history.filter(RequestLog.requested_at >= t - timedelta(hours=6)).first()
                ):
                    refusal = "rate_limited"
                if refusal:
                    db.rollback()
                    raise ValueError(refusal)
                db.add(RequestLog(provider=key, requested_at=t))
                daily_budget.used_calls += 1
                monthly_budget.used_calls += 1
                counter += 1
                db.commit()

            token = before_request.set(reserve)
            result = AdapterResult(src.adapter_key, "failed")
            try:
                async with asyncio.timeout(75):
                    for attempt in range(2):
                        if adapters_override is not None:
                            await reserve()
                        try:
                            result = await registry[src.adapter_key].fetch_jobs(client, query)
                        except (httpx.TimeoutException, httpx.ConnectError) as exc:
                            result = AdapterResult(
                                src.adapter_key, "failed", error_message=type(exc).__name__
                            )
                        if (
                            refusal
                            or result.status != "failed"
                            or not any(
                                k in result.error_message.lower() for k in ("timeout", "connect")
                            )
                        ):
                            break
                        if not attempt:
                            await asyncio.sleep(0.5)
            except Exception as exc:
                result = AdapterResult(src.adapter_key, "failed", error_message=type(exc).__name__)
            finally:
                before_request.reset(token)
            if refusal:
                result.status = "partial" if result.candidates else refusal
                result.error_message = refusal
            if result.http_status == 429 and not result.candidates:
                result.status = "rate_limited"
            result.duration_ms = int((perf_counter() - started) * 1000)
            return src, result, counter

    async with httpx.AsyncClient() as client:
        tasks = [_run_one(src, client) for src in selected_sources]
        results = await asyncio.gather(*tasks)
    for item in results:
        db.refresh(task_run)
        if task_run.cancel_requested:
            break
        if isinstance(item, Exception):
            partial_failures.append({"source": "unknown", "reason": str(item)})
            continue

        src, res, counter = item
        pr = ProviderRun(
            task_run_id=task_run.id,
            source_id=src.id,
            query_json={"roles": query.target_roles, "requests": counter},
            status=res.status,
            started_at=now,
            finished_at=utcnow(),
            duration_ms=res.duration_ms,
            items_fetched=len(res.candidates),
            http_status=res.http_status,
            cost_usd=res.cost_usd,
            error_message=res.error_message[:1000],
        )
        db.add(pr)
        db.flush()

        monthly_budget.spent_usd += res.cost_usd

        new_count = 0
        dedup_count = 0
        if res.status in {"success", "partial"}:
            for cand in res.candidates:
                try:
                    with db.begin_nested():
                        norm = normalize_candidate(cand)
                        _, created = upsert_normalized_job(
                            db, source=src, provider_run_id=pr.id, cand=cand, norm=norm
                        )
                except (ValueError, TypeError, AttributeError, SQLAlchemyError, OverflowError):
                    res.status = "partial"
                    res.error_message = "Invalid listing rejected"
                    continue
                all_raw_candidates.append(cand)
                if created:
                    new_count += 1
                else:
                    dedup_count += 1
        pr.status, pr.error_message = res.status, res.error_message[:1000]
        if res.status == "success":
            src.last_successful_run_at = utcnow()
            src.last_error = ""
            src.avg_latency_ms = res.duration_ms
            src.yield_count += new_count
            src.health_score = min(1.0, round(src.health_score * 0.7 + 0.3, 2))
        else:
            src.last_error = res.error_message[:500]
            src.health_score = max(0.0, round(src.health_score * 0.7, 2))
            partial_failures.append(
                {"source": src.adapter_key, "reason": res.error_message or res.status}
            )

        pr.items_new = new_count
        pr.items_deduped = dedup_count
        total_fetched += new_count + dedup_count
        total_new += new_count
        total_deduped += dedup_count

        checkpoint = dict(task_run.checkpoint_json or {})
        completed = list(checkpoint.get("completed_sources", []))
        completed.append(src.adapter_key)
        checkpoint["completed_sources"] = completed
        task_run.checkpoint_json = checkpoint

        provider_summaries.append(
            {
                "source": src.adapter_key,
                "status": res.status,
                "requests": counter,
                "fetched": new_count + dedup_count,
                "new": new_count,
                "deduped": dedup_count,
                "duration_ms": res.duration_ms,
                "error": res.error_message,
            }
        )
        task_run.summary_json = {
            "providers": provider_summaries,
            "partial_failures": partial_failures,
            "total_fetched": total_fetched,
            "total_new_canonical": total_new,
            "total_deduped": total_deduped,
        }
        db.commit()

    quarantined = discover_new_sources_quarantined(db, all_raw_candidates)

    if task_run.cancel_requested:
        final_status = "cancelled"
    elif partial_failures and total_fetched > 0:
        final_status = "partial"
    elif partial_failures and total_fetched == 0:
        final_status = "failed"
    else:
        final_status = "completed"

    summary = {
        "sources_attempted": len(selected_sources),
        "total_fetched": total_fetched,
        "total_new_canonical": total_new,
        "total_deduped": total_deduped,
        "partial_failures": partial_failures,
        "quarantined_new_sources": quarantined,
        "providers": provider_summaries,
        "coverage_complete": len(partial_failures) == 0 and not task_run.cancel_requested,
    }
    task_run.status = final_status
    task_run.finished_at = utcnow()
    task_run.summary_json = summary
    db.commit()

    log_audit_event(
        db,
        event_type="discovery_run_finished",
        actor="orchestrator",
        action="run_discovery_orchestration",
        outcome="info" if final_status in {"completed", "partial"} else "failed",
        entity_type="task_run",
        entity_id=str(task_run.id),
        details={
            "status": final_status,
            "total_new": total_new,
            "total_deduped": total_deduped,
            "partial_failure_count": len(partial_failures),
        },
    )
    return {
        "task_run_id": task_run.id,
        "status": final_status,
        "summary": summary,
    }
