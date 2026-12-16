"""Discovery, source registry, manual URL inspection, and orchestrator run API routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from careeros.agents.discovery.workers import ensure_default_sources, inspect_public_job_url
from careeros.agents.matching.engine import run_matching_for_active_profile
from careeros.api.deps import verify_api_access
from careeros.db.base import get_db
from careeros.db.models import ProviderRun, Source, TaskRun
from careeros.orchestrator.engine import request_task_cancel, run_discovery_orchestration
from careeros.security.approval_gate import (
    ApprovalError,
    create_approval_request,
    decide_approval,
    verify_and_consume_approval,
)

router = APIRouter(
    prefix="/api/discovery", tags=["discovery"], dependencies=[Depends(verify_api_access)]
)


class DiscoveryRunRequest(BaseModel):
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
            422, "Use a new public job board URL from Greenhouse, Ashby, Lever or SmartRecruiters"
        )
    db.commit()
    return {"id": board.id, "status": board.status}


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
        source_keys=payload.source_keys,
        max_per_source=payload.max_per_source,
        trigger="manual",
    )
    if res["status"] in {"busy", "cancelled"}:
        return res
    match_res = run_matching_for_active_profile(db)
    res["matching"] = match_res
    return res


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


@router.get("/runs")
def list_discovery_runs(limit: int = 20, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    runs = db.query(TaskRun).order_by(TaskRun.id.desc()).limit(min(limit, 100)).all()
    out: list[dict[str, Any]] = []
    for r in runs:
        pruns = db.query(ProviderRun).filter(ProviderRun.task_run_id == r.id).all()
        out.append(
            {
                "id": r.id,
                "task_type": r.task_type,
                "trigger": r.trigger,
                "window_key": r.window_key,
                "status": r.status,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "summary": r.summary_json,
                "provider_runs_count": len(pruns),
            }
        )
    return out


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    tr = request_task_cancel(db, run_id)
    if tr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="TaskRun not found")
    return {"id": tr.id, "status": tr.status, "cancel_requested": tr.cancel_requested}
