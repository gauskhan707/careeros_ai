"""Central orchestrator: task leases, checkpoints, budgets, concurrency limits, kill switch, and partial-failure visibility."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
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
    now = datetime.now(timezone.utc)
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


async def run_discovery_orchestration(
    db: Session,
    *,
    source_keys: list[str] | None = None,
    max_per_source: int = 15,
    trigger: str = "manual",
    window_key: str | None = None,
    adapters_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run Agent 1 discovery across permitted active sources with partial-failure visibility and budgets."""
    sources = ensure_default_sources(db)
    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    monthly_budget, daily_budget = get_or_create_budgets(db)

    # Idempotent window lock check for scheduled runs
    if window_key:
        existing_window = (
            db.query(TaskRun)
            .filter(
                TaskRun.window_key == window_key,
                TaskRun.status.in_(["running", "completed", "partial"]),
            )
            .first()
        )
        if existing_window is not None:
            return {
                "task_run_id": existing_window.id,
                "status": "skipped_duplicate_window",
                "window_key": window_key,
                "summary": existing_window.summary_json,
            }

    now = utcnow()
    task_run = TaskRun(
        task_type="discovery_run",
        trigger=trigger,
        window_key=window_key,
        status="running",
        lease_owner="local-orchestrator",
        lease_expires_at=now + timedelta(minutes=15),
        checkpoint_json={"completed_sources": []},
        started_at=now,
    )
    db.add(task_run)
    db.commit()
    db.refresh(task_run)

    registry = adapters_override or build_adapter_registry()
    selected_sources: list[Source] = []
    for src in sources:
        if source_keys and src.adapter_key not in source_keys:
            continue
        if src.adapter_key not in registry:
            continue
        if src.status in {"quarantined", "disabled"} or not src.approved_by_user:
            continue
        selected_sources.append(src)

    query = DiscoveryQuery(
        target_roles=pref.target_roles_json if pref else ["Data Scientist", "AI Engineer"],
        role_synonyms=pref.role_synonyms_json if pref else [],
        max_per_source=max_per_source,
    )

    sem = asyncio.Semaphore(4)
    all_raw_candidates = []
    provider_summaries: list[dict[str, Any]] = []
    partial_failures: list[dict[str, str]] = []
    total_fetched = 0
    total_new = 0
    total_deduped = 0

    async def _run_one(src: Source, client: httpx.AsyncClient) -> tuple[Source, AdapterResult]:
        async with sem:
            adapter = registry[src.adapter_key]
            # Retry once on transient timeout/network error
            res = await adapter.fetch_jobs(client, query)
            if res.status == "failed" and ("timeout" in res.error_message.lower() or "connect" in res.error_message.lower()):
                await asyncio.sleep(0.3)
                res = await adapter.fetch_jobs(client, query)
            return src, res

    # Pre-check & reserve budget slots before launching concurrent external calls
    runnable_sources: list[Source] = []
    reserved_calls = daily_budget.used_calls
    reserved_usd = monthly_budget.spent_usd
    for src in selected_sources:
        if reserved_calls >= daily_budget.limit_calls:
            pr = ProviderRun(
                task_run_id=task_run.id,
                source_id=src.id,
                query_json={"roles": query.target_roles},
                status="skipped_budget",
                finished_at=utcnow(),
                error_message="Daily provider call budget exhausted",
            )
            db.add(pr)
            partial_failures.append({"source": src.adapter_key, "reason": "daily_budget_exhausted"})
            provider_summaries.append({"source": src.adapter_key, "status": "skipped_budget", "fetched": 0, "new": 0})
            continue
        if src.cost_per_call_usd > 0 and (reserved_usd + src.cost_per_call_usd) > monthly_budget.limit_usd:
            pr = ProviderRun(
                task_run_id=task_run.id,
                source_id=src.id,
                query_json={"roles": query.target_roles},
                status="skipped_budget",
                finished_at=utcnow(),
                error_message="Monthly USD spend limit prevents paid provider call",
            )
            db.add(pr)
            partial_failures.append({"source": src.adapter_key, "reason": "monthly_usd_budget_limit"})
            provider_summaries.append({"source": src.adapter_key, "status": "skipped_budget", "fetched": 0, "new": 0})
            continue
        reserved_calls += 1
        reserved_usd += src.cost_per_call_usd
        runnable_sources.append(src)

    db.commit()

    async with httpx.AsyncClient() as client:
        tasks = [_run_one(src, client) for src in runnable_sources]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    for item in results:
        db.refresh(task_run)
        if task_run.cancel_requested:
            break
        if isinstance(item, Exception):
            partial_failures.append({"source": "unknown", "reason": str(item)})
            continue

        src, res = item
        pr = ProviderRun(
            task_run_id=task_run.id,
            source_id=src.id,
            query_json={"roles": query.target_roles},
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

        daily_budget.used_calls += 1
        monthly_budget.used_calls += 1
        monthly_budget.spent_usd += res.cost_usd

        new_count = 0
        dedup_count = 0
        if res.status == "success":
            for cand in res.candidates:
                all_raw_candidates.append(cand)
                norm = normalize_candidate(cand)
                _, created = upsert_normalized_job(
                    db, source=src, provider_run_id=pr.id, cand=cand, norm=norm
                )
                if created:
                    new_count += 1
                else:
                    dedup_count += 1
            src.last_successful_run_at = utcnow()
            src.last_error = ""
            src.avg_latency_ms = res.duration_ms
            src.yield_count += new_count
            src.health_score = min(1.0, round(src.health_score * 0.7 + 0.3, 2))
        else:
            src.last_error = res.error_message[:500]
            src.health_score = max(0.0, round(src.health_score * 0.7, 2))
            partial_failures.append({"source": src.adapter_key, "reason": res.error_message or res.status})

        pr.items_new = new_count
        pr.items_deduped = dedup_count
        total_fetched += len(res.candidates)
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
                "fetched": len(res.candidates),
                "new": new_count,
                "deduped": dedup_count,
                "duration_ms": res.duration_ms,
                "error": res.error_message,
            }
        )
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
