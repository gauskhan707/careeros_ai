"""Discovery, source registry, manual URL inspection, and orchestrator run API routes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from careeros.agents.discovery.workers import ensure_default_sources, inspect_public_job_url
from careeros.agents.matching.engine import run_matching_for_active_profile
from careeros.api.deps import verify_api_access
from careeros.config import get_settings
from careeros.db.base import get_db
from careeros.db.models import ProviderRun, Source, TaskRun
from careeros.orchestrator.engine import (
    reconcile_task_run_funnel,
    request_task_cancel,
    run_discovery_orchestration,
)
from careeros.security.approval_gate import (
    ApprovalError,
    compute_payload_hash,
    create_approval_request,
    decide_approval,
    verify_and_consume_approval,
)

router = APIRouter(
    prefix="/api/discovery", tags=["discovery"], dependencies=[Depends(verify_api_access)]
)


class DiscoveryRunRequest(BaseModel):
    workflow_scope: str = Field(
        default="all", pattern="^(all|india|international|remote_worldwide)$"
    )
    source_keys: list[str] | None = None
    max_per_source: int = Field(default=12, ge=1, le=50)


class SourceToggleRequest(BaseModel):
    action: str = Field(pattern="^(enable|disable|approve_quarantined)$")
    approval_id: int | None = None


class InspectUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=1000)
    title_override: str = Field(default="", max_length=240)
    employer_override: str = Field(default="", max_length=240)
    location_override: str = Field(default="", max_length=240)
    manual_description: str = Field(default="", max_length=40000)


@router.post("/boards")
def add_board(payload: InspectUrlRequest, db: Session = Depends(get_db)):
    from careeros.agents.discovery.workers import propose_board

    board = propose_board(db, payload.url)
    if not board:
        raise HTTPException(
            422,
            "Use a new public job board URL from Greenhouse, Ashby, Lever, SmartRecruiters, Workable or Workday",
        )
    db.commit()
    return {"id": board.id, "status": board.status}


@router.get("/inventory")
def read_source_inventory(
    role: str = "Data Scientist",
    city: str = "Mumbai",
) -> dict[str, Any]:
    from careeros.agents.discovery.inventory import get_full_inventory

    items = get_full_inventory(role=role, city=city)
    return {"total": len(items), "role": role, "city": city, "items": items}


class InventoryImportItem(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=1000)
    regions: list[str] = Field(default_factory=lambda: ["UNKNOWN"])
    notes: str = Field(default="", max_length=400)


@router.post("/inventory/import")
def import_inventory_source(
    payload: InventoryImportItem, db: Session = Depends(get_db)
) -> dict[str, Any]:
    import hashlib
    from careeros.agents.discovery.inventory import validate_imported_inventory_entry

    try:
        clean = validate_imported_inventory_entry(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    key = "imported_" + hashlib.sha256(clean["base_url"].encode()).hexdigest()[:24]
    existing = db.query(Source).filter_by(adapter_key=key).first()
    if existing:
        return {"id": existing.id, "status": existing.status, "created": False}
    src = Source(
        name=clean["name"],
        adapter_key=key,
        category="imported",
        base_url=clean["base_url"],
        regions_json=clean["regions_json"],
        capabilities_json=["manual_only", "imported_inventory"],
        access_method="quarantined",
        status="quarantined",
        approved_by_user=False,
        requires_credentials=False,
        credentials_configured=False,
        cost_per_call_usd=0.0,
        rate_limit_rpm=5,
        attribution_required=True,
        terms_notes=clean["terms_notes"],
    )
    db.add(src)
    db.commit()
    return {"id": src.id, "status": src.status, "created": True}


@router.get("/plan/preview")
def preview_rotation_plan(
    workflow_scope: Literal["all", "india", "international", "remote_worldwide"] = "india",
    max_cities: int = Query(default=3, ge=1, le=50),
    batch_index: int | None = Query(default=None, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from careeros.orchestrator.planner import build_rotation_plan

    return build_rotation_plan(
        db,
        workflow_scope=workflow_scope,
        max_cities_per_batch=max_cities,
        batch_index=batch_index,
    )


@router.get("/geography/presets")
def read_geography_presets(city: str = "") -> dict[str, Any]:
    from careeros.agents.discovery.inventory import (
        MARKET_CITY_PRESETS,
        compute_city_distance_from_mumbai,
    )

    dist, note = compute_city_distance_from_mumbai(city) if city else (None, "Provide ?city= to check Mumbai distance")
    return {
        "markets": MARKET_CITY_PRESETS,
        "distance_check": {"city": city, "distance_km": dist, "note": note},
    }


@router.get("/ambiguous-merges")
def list_ambiguous_merges(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    from careeros.agents.discovery.workers import find_ambiguous_job_merges

    return find_ambiguous_job_merges(db)


@router.get("/sources")
def list_sources(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = ensure_default_sources(db)
    return [
        {
            "id": s.id,
            "name": s.name,
            "adapter_key": s.adapter_key,
            "category": s.category,
            "base_url": s.base_url,
            "regions": s.regions_json,
            "capabilities": s.capabilities_json,
            "access_method": s.access_method,
            "status": s.status,
            "requires_credentials": s.requires_credentials,
            "credentials_configured": s.credentials_configured,
            "cost_per_call_usd": s.cost_per_call_usd,
            "rate_limit_rpm": s.rate_limit_rpm,
            "attribution_required": s.attribution_required,
            "terms_notes": s.terms_notes,
            "last_successful_run_at": s.last_successful_run_at,
            "last_error": s.last_error,
            "health_score": s.health_score,
            "avg_latency_ms": s.avg_latency_ms,
            "yield_count": s.yield_count,
            "approved_by_user": s.approved_by_user,
        }
        for s in rows
    ]


@router.post("/sources/{source_id}/status")
def update_source_status(
    source_id: int, payload: SourceToggleRequest, db: Session = Depends(get_db)
) -> dict[str, Any]:
    src = db.get(Source, source_id)
    if src is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")

    if payload.action == "disable":
        if not src.approved_by_user:
            raise HTTPException(403, "This source has not passed review")
        src.status = "disabled"
        db.commit()
        return {"id": src.id, "status": src.status}

    if (
        src.access_method == "disabled_restricted"
        or src.requires_credentials
        or src.cost_per_call_usd
    ):
        raise HTTPException(403, "Restricted or metered sources cannot be enabled here")
    if payload.action == "approve_quarantined":
        if get_settings().careeros_jobs_only:
            raise HTTPException(403, "Only previously approved free feeds are available.")
        if src.status != "quarantined":
            raise HTTPException(403, "Expected quarantined source")
        if payload.approval_id is None:
            # Create an explicit approval record requiring user confirmation before promoting quarantined source
            from careeros.services.profile_service import get_or_create_active_profile

            prof = get_or_create_active_profile(db)
            req = create_approval_request(
                db,
                profile_id=prof.id,
                application_id=None,
                action_type="approve_discovered_source",
                target_destination=src.base_url,
                dry_run=False,
                extra={"source_id": src.id, "adapter_key": src.adapter_key},
            )
            return {"requires_approval": True, "approval_id": req.id, "status": src.status}

        try:
            verify_and_consume_approval(
                db,
                approval_id=payload.approval_id,
                expected_action_type="approve_discovered_source",
                expected_destination=src.base_url,
                expected_dry_run=False,
                extra={"source_id": src.id, "adapter_key": src.adapter_key},
            )
        except ApprovalError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        src.approved_by_user = True
        src.status = "active"
        db.commit()
        return {"id": src.id, "status": src.status, "approved_by_user": True}

    # Enable existing user-approved source
    if src.access_method == "disabled_restricted":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Restricted scraping sources cannot be enabled",
        )
    if src.status == "quarantined" or not src.approved_by_user:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Quarantined sources require approve_quarantined with approval",
        )
    src.status = "active"
    db.commit()
    return {"id": src.id, "status": src.status}


@router.post("/sources/approvals/{approval_id}/decide")
def decide_source_approval(
    approval_id: int, approve: bool, db: Session = Depends(get_db)
) -> dict[str, Any]:
    from careeros.db.models import Approval

    record = db.get(Approval, approval_id)
    if not record or record.action_type != "approve_discovered_source":
        raise HTTPException(403, "Not a source approval")
    try:
        app = decide_approval(db, approval_id=approval_id, approve=approve)
        return {"approval_id": app.id, "status": app.status}
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/run")
async def trigger_discovery(
    payload: DiscoveryRunRequest, db: Session = Depends(get_db)
) -> dict[str, Any]:
    res = await run_discovery_orchestration(
        db,
        workflow_scope=payload.workflow_scope,
        source_keys=payload.source_keys,
        max_per_source=payload.max_per_source,
        trigger="manual",
    )
    if get_settings().careeros_jobs_only or res["status"] in {"busy", "cancelled", "disabled"}:
        return res
    match_res = run_matching_for_active_profile(db)
    res["matching"] = match_res
    if res.get("task_run_id"):
        res["summary"] = {
            **res["summary"],
            "reconciliation": reconcile_task_run_funnel(db, res["task_run_id"]),
        }
    return res


@router.get("/budgets")
def read_budgets(db: Session = Depends(get_db)) -> dict[str, Any]:
    from careeros.orchestrator.ledger import get_budget_snapshot

    return get_budget_snapshot(db)


@router.get("/runs")
def list_discovery_runs(limit: int = 10, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    runs = (
        db.query(TaskRun)
        .filter(TaskRun.task_type == "discovery_run")
        .order_by(TaskRun.id.desc())
        .limit(max(1, min(25, limit)))
        .all()
    )
    source_map = {s.id: s for s in db.query(Source).all()}
    out: list[dict[str, Any]] = []
    for r in runs:
        prs = (
            db.query(ProviderRun)
            .filter(ProviderRun.task_run_id == r.id)
            .order_by(ProviderRun.id.asc())
            .all()
        )
        out.append(
            {
                "id": r.id,
                "task_type": r.task_type,
                "workflow_scope": r.workflow_scope,
                "trigger": r.trigger,
                "window_key": r.window_key,
                "status": r.status,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "summary": r.summary_json,
                "provider_runs_count": len(prs),
                "provider_runs": [
                    {
                        "id": pr.id,
                        "source_key": source_map[pr.source_id].adapter_key
                        if pr.source_id in source_map
                        else str(pr.source_id),
                        "source_name": source_map[pr.source_id].name
                        if pr.source_id in source_map
                        else "Unknown",
                        "status": pr.status,
                        "items_fetched": pr.items_fetched,
                        "items_new": pr.items_new,
                        "items_deduped": pr.items_deduped,
                        "cost_usd": pr.cost_usd,
                        "duration_ms": pr.duration_ms,
                        "funnel": pr.funnel_json,
                        "error_message": pr.error_message,
                    }
                    for pr in prs
                ],
            }
        )
    return out


class IndiaSearchRequest(BaseModel):
    role: str = Field(min_length=1, max_length=80, pattern=r"^[\w .#+/-]+$")
    location: str = Field(min_length=1, max_length=80, pattern=r"^[\w .,+/-]+$")
    approval_id: int | None = None
    max_results: int | None = Field(default=None, ge=1, le=20)
    page: int = Field(default=1, ge=1, le=5)
    transient_only: bool = False


@router.post("/india-shortlist/search")
async def run_india_shortlist(payload: IndiaSearchRequest, db: Session = Depends(get_db)):
    from careeros.agents.discovery.india_shortlist import (
        ACTION,
        BOARDS,
        SEARCH_URL,
        TAVILY_URL,
        search_shortlist,
        search_tavily,
    )
    from careeros.config import get_settings
    from careeros.db.models import Approval, utcnow
    from careeros.orchestrator.engine import run_india_shortlist_orchestration
    from careeros.orchestrator.ledger import (
        get_budget_snapshot,
        reserve_batch_budget,
        settle_batch_budget,
    )
    from careeros.services.profile_service import get_or_create_active_profile

    settings = get_settings()
    use_tavily = bool(settings.tavily_api_key.strip())
    if use_tavily:
        provider, destination, key, unit_cost = "Tavily", TAVILY_URL, settings.tavily_api_key, 0.0
    else:
        provider, destination, key = "Brave Search", SEARCH_URL, settings.brave_search_api_key
        unit_cost = settings.careeros_brave_max_cost_per_request_usd
        if not key.strip() or unit_cost is None:
            raise HTTPException(
                503, "Set TAVILY_API_KEY for free-plan search, or configure Brave Search."
            )
    count = len(BOARDS) + 1
    maximum = round(unit_cost * count, 8)
    if maximum > settings.careeros_max_monthly_usd_budget:
        raise HTTPException(403, "The monthly search budget is below this run's maximum cost.")
    role, location = payload.role.strip(), payload.location.strip()
    if not role or not location:
        raise HTTPException(422, "Enter both a role and location.")
    if use_tavily and payload.page != 1:
        raise HTTPException(422, "Tavily supports one page per query. Select page 1.")
    max_results = min(20, payload.max_results or settings.careeros_india_shortlist_max_results)
    transient_only = payload.transient_only or not use_tavily
    profile = get_or_create_active_profile(db)
    extra = {
        "role": role,
        "location": location,
        "domains": [domain for _, domain in BOARDS] + ["public_web"],
        "maximum_usd": maximum,
        "max_results": max_results,
        "page": payload.page,
        "transient_only": transient_only,
    }
    if payload.approval_id is None:
        approval = create_approval_request(
            db,
            profile_id=profile.id,
            application_id=None,
            action_type=ACTION,
            target_destination=destination,
            dry_run=False,
            extra=extra,
            ttl_hours=1,
        )
        return {
            "approval_id": approval.id,
            "request_count": count,
            "maximum_usd": maximum,
            "provider": provider,
            "credits": count if use_tavily else None,
            "max_results_per_query": max_results,
            "transient_only": transient_only,
            "page": payload.page,
        }

    # Verify approval matches reviewed payload & isn't expired BEFORE consuming; reserve funding FIRST (D04)
    approval = db.get(Approval, payload.approval_id)
    if not approval or approval.profile_id != profile.id or approval.action_type != ACTION:
        raise HTTPException(403, "This search approval is unavailable.")
    expected_hash = compute_payload_hash(
        action_type=ACTION, target_destination=destination, dry_run=False, extra=extra
    )
    if approval.payload_hash != expected_hash:
        raise HTTPException(403, "Search no longer matches the reviewed role, city, or cost.")
    if approval.status not in {"pending", "approved"}:
        raise HTTPException(403, f"Approval cannot be used in state '{approval.status}'.")
    exp_at = approval.expires_at
    if exp_at.tzinfo is None:
        from datetime import timezone

        exp_at = exp_at.replace(tzinfo=timezone.utc)
    if exp_at <= utcnow():
        approval.status = "expired"
        db.commit()
        raise HTTPException(403, "Approval has expired.")

    provider_key = "tavily" if use_tavily else "brave_search"
    reservation = reserve_batch_budget(
        db,
        provider=provider_key,
        planned_requests=count,
        unit_cost_usd=unit_cost,
        credits_per_request=1.0 if use_tavily else 0.0,
        unit_kind="free_credits" if use_tavily else "usd",
        currency="CREDITS" if use_tavily else "USD",
        provider_call_limit=settings.tavily_monthly_free_credits if use_tavily else 10000,
    )
    if not reservation.ok:
        raise HTTPException(
            429,
            "Not enough search budget remains for the 15 boards and the public web. Approval was not consumed.",
        )

    try:
        if approval.status == "pending":
            decide_approval(db, approval_id=approval.id, approve=True)
        verify_and_consume_approval(
            db,
            approval_id=approval.id,
            expected_action_type=ACTION,
            expected_destination=destination,
            expected_dry_run=False,
            extra=extra,
        )
    except ApprovalError as exc:
        settle_batch_budget(db, reservation=reservation, attempted_count=0, uncertain_count=0)
        raise HTTPException(403, str(exc)) from exc

    search_fn = search_tavily if use_tavily else search_shortlist
    orch = await run_india_shortlist_orchestration(
        db,
        provider=provider,
        search_fn=search_fn,
        key=key,
        role=role,
        location=location,
        max_results=max_results,
        page=payload.page,
        reservation=reservation,
        transient_only=transient_only,
    )
    if (orch.get("persisted") or {}).get("persisted_lead_ids"):
        run_matching_for_active_profile(db)
    orch["budget"] = get_budget_snapshot(db)
    return orch


@router.post("/inspect-url")
async def inspect_job_url(
    payload: InspectUrlRequest, db: Session = Depends(get_db)
) -> dict[str, Any]:
    result = await inspect_public_job_url(
        db,
        url=payload.url,
        title_override=payload.title_override,
        employer_override=payload.employer_override,
        location_override=payload.location_override,
        manual_description=payload.manual_description,
    )
    if result["ok"]:
        run_matching_for_active_profile(db)
    return result


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = request_task_cancel(db, run_id)
    if tr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="TaskRun not found")
    return {"id": tr.id, "status": tr.status, "cancel_requested": tr.cancel_requested}
