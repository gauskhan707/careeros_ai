"""Central orchestrator: task leases, checkpoints, budgets, concurrency limits, kill switch, and partial-failure visibility."""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import replace
from time import perf_counter
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from careeros.db.models import RequestLog, RunLease
from careeros.security.url_guard import before_request
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy.orm import Session

from careeros.agents.discovery.adapters import build_adapter_registry, matches_search_city
from careeros.agents.discovery.base import AdapterResult, DiscoveryQuery
from careeros.agents.discovery.normalizer import matches_preset_filters, normalize_candidate
from careeros.agents.discovery.persistence import upsert_normalized_job
from careeros.agents.discovery.workers import (
    discover_new_sources_quarantined,
    ensure_default_sources,
)
from careeros.config import get_settings
from careeros.db.models import (
    Budget,
    EligibilityAssessment,
    JobCanonical,
    ProviderRun,
    Source,
    TaskRun,
    utcnow,
)
from careeros.orchestrator.ledger import (
    BudgetReservation,
    ensure_ledger_scopes,
    record_request_attempt,
    settle_batch_budget,
)
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_geo_overrides, get_or_create_active_profile

from careeros.orchestrator.workflows import WORKFLOW_SOURCE_PLANS, city_rotation, select_sources


def get_or_create_budgets(db: Session) -> tuple[Budget, Budget]:
    """Return (monthly_usd_budget, daily_calls_budget) rows via shared ledger."""
    scopes = ensure_ledger_scopes(db)
    return scopes["global_monthly"], scopes["daily_provider_calls"]


def renew_discovery_lease(
    db: Session,
    *,
    owner: str,
    task_run_id: int | None = None,
    extend_minutes: int = 15,
) -> bool:
    """Renew RunLease & TaskRun expiration so long runs do not lose exclusivity."""
    new_exp = utcnow() + timedelta(minutes=extend_minutes)
    updated = (
        db.query(RunLease)
        .filter(RunLease.name == "discovery", RunLease.owner == owner)
        .update({"expires_at": new_exp}, synchronize_session=False)
    )
    if task_run_id is not None:
        db.query(TaskRun).filter(TaskRun.id == task_run_id, TaskRun.status == "running").update(
            {"lease_expires_at": new_exp}, synchronize_session=False
        )
    db.commit()
    return updated == 1


def parse_retry_after_seconds(
    header_value: str | None, *, default_delay: float = 0.2, max_delay: float = 5.0
) -> float:
    """Parse HTTP Retry-After header conservatively inside bounded backoff cap."""
    if header_value and str(header_value).strip().isdigit():
        return min(max_delay, max(0.0, float(int(str(header_value).strip()))))
    return min(max_delay, default_delay)


async def execute_with_retry_backoff(
    fn,
    *,
    max_attempts: int = 3,
    base_delay: float = 0.05,
    max_delay: float = 2.0,
):
    """Execute async HTTP callable with bounded Retry-After and exponential backoff."""
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            resp = await fn()
            code = getattr(resp, "status_code", 200)
            if code in {429, 502, 503, 504} and attempt < max_attempts - 1:
                hdrs = getattr(resp, "headers", {}) or {}
                delay = parse_retry_after_seconds(
                    hdrs.get("Retry-After") or hdrs.get("retry-after"),
                    default_delay=min(max_delay, base_delay * (2**attempt)),
                    max_delay=max_delay,
                )
                await asyncio.sleep(delay)
                continue
            return resp
        except (httpx.TimeoutException, httpx.ConnectError) as exc:
            last_exc = exc
            if attempt < max_attempts - 1:
                await asyncio.sleep(min(max_delay, base_delay * (2**attempt)))
                continue
            raise
    if last_exc is not None:
        raise last_exc


def cancel_all_running_discovery(db: Session) -> dict[str, Any]:
    """Global kill switch cancelling running tasks and releasing active discovery leases."""
    now = utcnow()
    cancelled_ids: list[int] = []
    for tr in db.query(TaskRun).filter(TaskRun.status.in_(["queued", "running"])).all():
        tr.cancel_requested = True
        tr.status = "cancelled"
        tr.finished_at = now
        cancelled_ids.append(tr.id)
    cleared_leases = db.query(RunLease).delete()
    db.commit()
    log_audit_event(
        db,
        event_type="orchestrator_kill_switch",
        actor="user",
        action="cancel_all_running_discovery",
        outcome="allowed",
        details={"cancelled_task_runs": cancelled_ids, "cleared_leases": cleared_leases},
    )
    return {"cancelled_task_runs": cancelled_ids, "cleared_leases": cleared_leases}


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
        return await _discover(db, _lease_owner=owner, **kwargs)
    finally:
        db.rollback()
        db.query(RunLease).filter_by(name="discovery", owner=owner).delete()
        db.commit()


async def _discover(
    db: Session,
    *,
    workflow_scope: str = "all",
    source_keys: list[str] | None = None,
    max_per_source: int = 15,
    trigger: str = "manual",
    window_key: str | None = None,
    adapters_override: dict[str, Any] | None = None,
    max_requests: int | None = None,
    _lease_owner: str | None = None,
) -> dict[str, Any]:
    """Run Agent 1 discovery across permitted active sources with partial-failure visibility and budgets."""
    settings = get_settings()
    if (
        workflow_scope == "international"
        and not settings.international_discovery_enabled
    ):
        return {
            "task_run_id": None,
            "status": "disabled",
            "workflow_scope": "international",
            "summary": {
                "coverage_complete": False,
                "reason": "International Discovery starts disabled until its sources pass verification checks (D05).",
                "sources_attempted": 0,
                "total_fetched": 0,
                "total_new_canonical": 0,
                "total_deduped": 0,
                "providers": [],
                "partial_failures": [
                    {
                        "source": "international",
                        "reason": "International Discovery disabled until verified",
                    }
                ],
            },
        }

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
            "workflow_scope": task_run.workflow_scope,
            "summary": task_run.summary_json,
        }
    if task_run and task_run.workflow_scope != workflow_scope:
        raise ValueError("Discovery checkpoint belongs to another workflow")
    if not task_run:
        task_run = TaskRun(
            task_type="discovery_run",
            trigger=trigger,
            window_key=window_key,
            workflow_scope=workflow_scope,
            checkpoint_json={"completed_sources": [], "workflow_scope": workflow_scope},
            started_at=now,
        )
        db.add(task_run)
    geo_ovr = get_geo_overrides(profile.id, db)
    rotation = (task_run.checkpoint_json or {}).get("rotation") or city_rotation(
        db,
        workflow_scope,
        pref.search_cities_json if pref else [],
        paused_cities=geo_ovr["paused_search_cities"],
    )
    task_run.checkpoint_json = {**task_run.checkpoint_json, "rotation": rotation}
    task_run.status = "running"
    task_run.lease_owner = "local-orchestrator"
    task_run.lease_expires_at = now + timedelta(minutes=15)
    db.commit()
    db.refresh(task_run)
    completed_keys = task_run.checkpoint_json.get("completed_sources", [])
    registry = build_adapter_registry() if adapters_override is None else adapters_override
    selected_sources, skipped = select_sources(db, sources, registry, workflow_scope, source_keys)
    selected_sources = [s for s in selected_sources if s.adapter_key not in completed_keys]

    from careeros.agents.discovery.workers import active_boards

    active_roles = list(pref.target_roles_json if pref else ["Data Scientist", "ML Engineer"]) + list(
        (pref.related_roles_json if pref else []) or []
    )
    aliases_tuple = {k: tuple(v) for k, v in geo_ovr["city_aliases"].items() if v}
    query = DiscoveryQuery(
        watchlist=active_boards(sources),
        target_roles=active_roles,
        role_synonyms=pref.role_synonyms_json if pref else [],
        city_aliases=aliases_tuple,
        employment_types=tuple(pref.employment_types_json) if pref else ("full_time",),
        excluded_title_keywords=tuple(pref.excluded_title_keywords_json) if pref else (),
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
        for item in skipped:
            if item["adapter_key"] not in completed_keys:
                partial_failures.append({"source": item["adapter_key"], "reason": item["reason"]})
    total_fetched = previous.get("total_fetched", 0)
    total_new = previous.get("total_new_canonical", 0)
    total_deduped = previous.get("total_deduped", 0)
    total_raw = sum(int(p.get("funnel", {}).get("raw_returned", 0)) for p in provider_summaries)
    total_invalid = sum(int(p.get("invalid", 0)) for p in provider_summaries)
    touched_job_ids: set[int] = set(task_run.checkpoint_json.get("touched_job_ids", []) or [])
    new_job_ids: set[int] = set(task_run.checkpoint_json.get("new_job_ids", []) or [])
    db.query(RequestLog).filter(RequestLog.requested_at < now - timedelta(days=8)).delete()
    db.commit()

    run_requests = 0

    async def _run_one(src: Source, client: httpx.AsyncClient):
        cities = ()
        if rotation["city_mode"] == "local_priority" and src.adapter_key not in WORKFLOW_SOURCE_PLANS["remote_worldwide"]:
            cities = tuple(rotation["selected_cities"])
        source_query = replace(query, search_cities=cities)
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
                nonlocal counter, refusal, run_requests
                db.refresh(task_run)
                t = utcnow()
                since = t - timedelta(seconds=60)
                history = db.query(RequestLog).filter_by(provider=key)
                if task_run.cancel_requested:
                    refusal = "cancelled"
                elif daily_budget.used_calls >= daily_budget.limit_calls or (
                    max_requests is not None and run_requests >= max_requests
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
                # The metered shortlist can reserve a batch in a separate session.
                # Never overwrite its reservation with a stale in-memory counter.
                for budget in (daily_budget, monthly_budget):
                    claimed = db.execute(
                        update(Budget)
                        .where(Budget.id == budget.id, Budget.used_calls < Budget.limit_calls)
                        .values(used_calls=Budget.used_calls + 1)
                    )
                    if claimed.rowcount != 1:
                        db.rollback()
                        refusal = "skipped_budget"
                        raise ValueError(refusal)
                record_request_attempt(
                    db,
                    provider=key,
                    status="attempted",
                    cost_usd=0.0,
                    credits_used=0.0,
                    workflow_scope=workflow_scope,
                    task_run_id=task_run.id,
                )
                counter += 1
                run_requests += 1
                if _lease_owner and counter % 5 == 0:
                    renew_discovery_lease(db, owner=_lease_owner, task_run_id=task_run.id)
                else:
                    db.commit()

            token = before_request.set(reserve)
            result = AdapterResult(src.adapter_key, "failed")
            try:
                async with asyncio.timeout(75):
                    for attempt in range(2):
                        if adapters_override is not None:
                            await reserve()
                        try:
                            result = await registry[src.adapter_key].fetch_jobs(client, source_query)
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
            return src, result, counter, cities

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

        src, res, counter, cities = item
        pr = ProviderRun(
            task_run_id=task_run.id,
            source_id=src.id,
            query_json={"roles": query.target_roles, "requests": counter, "local_city_priority": cities},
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
        invalid_count = 0
        if res.status in {"success", "partial"}:
            for cand in res.candidates:
                try:
                    with db.begin_nested():
                        norm = normalize_candidate(cand)
                        job_row, created = upsert_normalized_job(
                            db, source=src, provider_run_id=pr.id, cand=cand, norm=norm
                        )
                except (ValueError, TypeError, AttributeError, SQLAlchemyError, OverflowError):
                    res.status = "partial"
                    res.error_message = "Invalid listing rejected"
                    invalid_count += 1
                    continue
                all_raw_candidates.append(cand)
                touched_job_ids.add(job_row.id)
                if created:
                    new_count += 1
                    new_job_ids.add(job_row.id)
                else:
                    dedup_count += 1
        total_raw += len(res.candidates)
        total_invalid += invalid_count
        pr.status, pr.error_message = res.status, res.error_message[:1000]
        status_label = (
            "completed_with_jobs"
            if res.status == "success" and (new_count + dedup_count) > 0
            else ("completed_empty" if res.status == "success" else res.status)
        )
        pr.funnel_json = {
            "source_key": src.adapter_key,
            "workflow_scope": workflow_scope,
            "status_label": status_label,
            "local_city_priority": cities,
            "city_hits": {
                target: sum(
                    matches_search_city(row, target, custom_aliases=aliases_tuple)
                    for row in res.candidates
                )
                for target in cities
            } if res.status in {"success", "partial"} else None,
            "requests": counter,
            "raw_returned": len(res.candidates),
            "invalid_rejected": invalid_count,
            "duplicates_merged": dedup_count,
            "new_created": new_count,
            "existing_updated": dedup_count,
        }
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
        checkpoint["touched_job_ids"] = sorted(touched_job_ids)
        checkpoint["new_job_ids"] = sorted(new_job_ids)
        task_run.checkpoint_json = checkpoint

        provider_summaries.append(
            {
                "source": src.adapter_key,
                "status": res.status,
                "status_label": (pr.funnel_json or {}).get("status_label", res.status),
                "requests": counter,
                "fetched": new_count + dedup_count,
                "invalid": invalid_count,
                "new": new_count,
                "deduped": dedup_count,
                "funnel": pr.funnel_json,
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
        "sources_attempted": sum(1 for p in provider_summaries if p["requests"]),
        "rotation": rotation,
        "skipped_sources": skipped,
        "total_fetched": total_fetched,
        "total_new_canonical": total_new,
        "total_deduped": total_deduped,
        "reconciliation": {
            "raw_fetched": total_raw,
            "invalid_rejected": total_invalid,
            "duplicates_merged": total_deduped,
            "unique_canonical_touched": len(touched_job_ids),
            "new_created": len(new_job_ids),
            "existing_updated": max(0, len(touched_job_ids) - len(new_job_ids)),
            "expired_or_stale": 0,
            "preset_excluded": 0,
            "eligible": 0,
            "potentially_eligible": 0,
            "unknown_eligibility": 0,
            "ineligible": 0,
            "unassessed": len(touched_job_ids),
            "accounted_total": len(touched_job_ids),
            "disqualifier_breakdown": {},
        },
        "partial_failures": partial_failures,
        "quarantined_new_sources": quarantined,
        "providers": provider_summaries,
        "coverage_complete": len(partial_failures) == 0 and not task_run.cancel_requested,
    }
    task_run.status = final_status
    task_run.finished_at = utcnow()
    task_run.summary_json = summary
    db.commit()
    summary["reconciliation"] = reconcile_task_run_funnel(db, task_run.id)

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
        "workflow_scope": workflow_scope,
        "summary": summary,
    }


def reconcile_task_run_funnel(db: Session, task_run_id: int | None) -> dict[str, Any]:
    """Reconcile discovery funnel end-to-end across canonical persistence, expiry, preset, and eligibility (S09)."""
    if not task_run_id:
        return {}
    tr = db.get(TaskRun, task_run_id)
    if tr is None:
        return {}
    cp = tr.checkpoint_json or {}
    summary = dict(tr.summary_json or {})
    base_rec = dict(summary.get("reconciliation") or {})
    touched_ids = [int(x) for x in (cp.get("touched_job_ids") or [])]
    new_ids = set(int(x) for x in (cp.get("new_job_ids") or []))
    if not touched_ids:
        rec = {
            "raw_fetched": int(base_rec.get("raw_fetched", 0)),
            "invalid_rejected": int(base_rec.get("invalid_rejected", 0)),
            "duplicates_merged": int(base_rec.get("duplicates_merged", summary.get("total_deduped", 0))),
            "unique_canonical_touched": 0,
            "new_created": 0,
            "existing_updated": 0,
            "expired_or_stale": 0,
            "preset_excluded": 0,
            "eligible": 0,
            "potentially_eligible": 0,
            "unknown_eligibility": 0,
            "ineligible": 0,
            "unassessed": 0,
            "accounted_total": 0,
            "disqualifier_breakdown": {},
        }
        summary["reconciliation"] = rec
        tr.summary_json = summary
        db.commit()
        return rec

    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    jobs = db.query(JobCanonical).filter(JobCanonical.id.in_(touched_ids)).all()
    elig_map = {
        e.job_canonical_id: e
        for e in db.query(EligibilityAssessment)
        .filter(
            EligibilityAssessment.profile_id == profile.id,
            EligibilityAssessment.profile_version == profile.version,
            EligibilityAssessment.job_canonical_id.in_(touched_ids),
        )
        .all()
    }
    now = utcnow()
    counts = {
        "expired_or_stale": 0,
        "preset_excluded": 0,
        "eligible": 0,
        "potentially_eligible": 0,
        "unknown_eligibility": 0,
        "ineligible": 0,
        "unassessed": 0,
    }
    disqualifiers: dict[str, int] = {}
    for job in jobs:
        exp = job.expires_at.replace(tzinfo=None) if job.expires_at and job.expires_at.tzinfo else job.expires_at
        now_naive = now.replace(tzinfo=None)
        if job.verification_status == "expired" or (exp is not None and exp < now_naive):
            counts["expired_or_stale"] += 1
            disqualifiers["expired_or_stale"] = disqualifiers.get("expired_or_stale", 0) + 1
            continue
        in_preset, reason = matches_preset_filters(
            title=job.canonical_title,
            family=job.normalized_role_family,
            employment_type=job.employment_type,
            target_roles=pref.target_roles_json if pref else [],
            related_roles=pref.related_roles_json if pref else [],
            allowed_employment_types=pref.employment_types_json if pref else [],
            excluded_keywords=pref.excluded_title_keywords_json if pref else [],
            description=job.description_sanitized,
            skills=job.required_skills_json or [],
        )
        elig = None if get_settings().careeros_jobs_only else elig_map.get(job.id)
        if not in_preset and (elig is None or elig.status == "ineligible"):
            counts["preset_excluded"] += 1
            key = reason or "preset_excluded"
            disqualifiers[key] = disqualifiers.get(key, 0) + 1
            continue
        if elig is None:
            counts["unassessed"] += 1
        elif elig.status == "eligible":
            counts["eligible"] += 1
        elif elig.status == "potentially_eligible":
            counts["potentially_eligible"] += 1
        elif elig.status == "unknown":
            counts["unknown_eligibility"] += 1
        else:
            counts["ineligible"] += 1
            for r in (elig.missing_requirements_json or ["ineligible"])[:2]:
                label = str(r).split(":")[0][:60]
                disqualifiers[label] = disqualifiers.get(label, 0) + 1

    accounted = sum(counts.values())
    rec = {
        "raw_fetched": int(base_rec.get("raw_fetched", summary.get("total_fetched", 0) + base_rec.get("invalid_rejected", 0))),
        "invalid_rejected": int(base_rec.get("invalid_rejected", 0)),
        "duplicates_merged": int(base_rec.get("duplicates_merged", summary.get("total_deduped", 0))),
        "unique_canonical_touched": len(jobs),
        "new_created": len(new_ids),
        "existing_updated": max(0, len(jobs) - len(new_ids)),
        **counts,
        "accounted_total": accounted,
        "disqualifier_breakdown": disqualifiers,
    }
    summary["reconciliation"] = rec
    tr.summary_json = summary
    db.commit()
    return rec


async def run_india_shortlist_orchestration(
    db: Session,
    *,
    provider: str,
    search_fn: Any,
    key: str,
    role: str,
    location: str,
    max_results: int,
    page: int,
    reservation: BudgetReservation,
    transient_only: bool = False,
) -> dict[str, Any]:
    """Run the 15-board + public web shortlist through TaskRun, ProviderRun, RequestLog, and lead persistence."""
    from careeros.agents.discovery.india_shortlist import (
        ensure_shortlist_source,
        persist_shortlist_leads,
    )

    now = utcnow()
    src = ensure_shortlist_source(db, provider)
    task_run = TaskRun(
        task_type="discovery_run",
        trigger="manual",
        workflow_scope="india_shortlist",
        checkpoint_json={"provider": provider, "role": role, "location": location},
        started_at=now,
        status="running",
        lease_owner="local-orchestrator",
        lease_expires_at=now + timedelta(minutes=15),
    )
    db.add(task_run)
    db.flush()

    pr = ProviderRun(
        task_run_id=task_run.id,
        source_id=src.id,
        query_json={
            "role": role,
            "location": location,
            "max_results": max_results,
            "page": page,
            "provider": provider,
        },
        status="running",
        started_at=now,
    )
    db.add(pr)
    # Make this run visible and cancellable before any metered request.
    db.commit()

    def cancelled() -> bool:
        db.refresh(task_run, ["cancel_requested"])
        return task_run.cancel_requested

    started = perf_counter()
    boards: list[dict[str, Any]] = []
    search_error = ""
    try:
        async with httpx.AsyncClient(timeout=7, follow_redirects=False, trust_env=False) as client:
            # A provider exception could occur after billing. Never repeat the batch.
            boards = await search_fn(
                client, key, role, location, max_results=max_results, page=page, cancelled=cancelled
            )
    except Exception as exc:
        search_error = type(exc).__name__

    duration_ms = int((perf_counter() - started) * 1000)

    # Compute honest attempted vs uncertain vs skipped counts for settlement
    if search_error:
        attempted_count = 0
        uncertain_count = reservation.planned_requests
    elif boards:
        has_attempt_flags = any("attempted" in b for b in boards)
        if has_attempt_flags:
            attempted_count = sum(
                1 for b in boards if b.get("attempted", True) and not b.get("uncertain", False)
            )
            uncertain_count = sum(1 for b in boards if b.get("uncertain", False))
        else:
            attempted_count = len(boards)
            uncertain_count = 0
    else:
        attempted_count = reservation.planned_requests
        uncertain_count = 0

    provider_key = "tavily" if provider.lower() == "tavily" else "brave_search"
    for _ in range(attempted_count):
        record_request_attempt(
            db,
            provider=provider_key,
            status="attempted",
            cost_usd=reservation.unit_cost_usd,
            credits_used=reservation.credits_per_request,
            workflow_scope="india_shortlist",
            task_run_id=task_run.id,
        )
    for _ in range(uncertain_count):
        record_request_attempt(
            db,
            provider=provider_key,
            status="uncertain",
            cost_usd=reservation.unit_cost_usd,
            credits_used=reservation.credits_per_request,
            workflow_scope="india_shortlist",
            task_run_id=task_run.id,
        )

    settlement = settle_batch_budget(
        db,
        reservation=reservation,
        attempted_count=attempted_count,
        uncertain_count=uncertain_count,
    )

    was_cancelled = cancelled()
    persist_summary = persist_shortlist_leads(
        db,
        provider=provider,
        role=role,
        location=location,
        boards=boards,
        provider_run_id=pr.id,
        transient_only=transient_only or was_cancelled,
    )

    total_leads = sum(len(b.get("leads", [])) for b in boards)
    diag_agg = {
        "raw_returned": sum(int((b.get("diagnostics") or {}).get("raw_count", len(b.get("leads", [])))) for b in boards),
        "rejected_host_count": sum(int((b.get("diagnostics") or {}).get("rejected_host_count", 0)) for b in boards),
        "invalid_url_count": sum(int((b.get("diagnostics") or {}).get("invalid_url_count", 0)) for b in boards),
        "duplicate_crosspost_count": sum(int((b.get("diagnostics") or {}).get("duplicate_crosspost_count", 0)) for b in boards),
        "generic_page_count": sum(int((b.get("diagnostics") or {}).get("generic_page_count", 0)) for b in boards),
        "leads_returned": total_leads,
        "persisted_created": persist_summary["created_count"],
        "persisted_deduped": persist_summary["deduped_count"],
        "skipped_generic_pages": persist_summary["skipped_generic_pages"],
        "attempted_queries": attempted_count,
        "uncertain_queries": uncertain_count,
        "skipped_queries": settlement["released_requests"],
        "board_statuses": [
            {"name": b.get("name"), "status": b.get("status"), "kept": len(b.get("leads", []))}
            for b in boards
        ],
    }
    if was_cancelled:
        pr.status = "cancelled"
    elif search_error or not boards:
        pr.status = "failed"
        pr.error_message = search_error
    elif not any(b.get("status") in {"ok", "no_public_results"} for b in boards):
        pr.status = "failed"
    elif settlement["released_requests"] > 0 or uncertain_count > 0 or any(
        b.get("status") not in {"ok", "no_public_results"} for b in boards
    ):
        pr.status = "partial"
    else:
        pr.status = "success"
    pr.finished_at = utcnow()
    pr.duration_ms = duration_ms
    pr.items_fetched = total_leads
    pr.items_new = persist_summary["created_count"]
    pr.items_deduped = persist_summary["deduped_count"]
    pr.cost_usd = settlement["charged_usd"]
    pr.funnel_json = diag_agg

    task_run.status = "completed" if pr.status == "success" else pr.status
    task_run.finished_at = utcnow()
    task_run.summary_json = {
        "workflow_scope": "india_shortlist",
        "provider": provider,
        "funnel": diag_agg,
        "settlement": settlement,
        "persisted_lead_ids": persist_summary["persisted_lead_ids"],
    }
    db.commit()

    return {
        "task_run_id": task_run.id,
        "provider_run_id": pr.id,
        "status": task_run.status,
        "boards": boards,
        "reserved_usd": settlement["charged_usd"],
        "settlement": settlement,
        "funnel": diag_agg,
        "persisted": persist_summary,
    }
