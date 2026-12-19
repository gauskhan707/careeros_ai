"""Matching, eligibility assessment, feedback calibration, and evaluation metrics routes."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from careeros.agents.matching.engine import run_matching_for_active_profile
from careeros.api.deps import verify_api_access
from careeros.db.base import get_db
from careeros.db.models import EligibilityAssessment, Feedback, JobCanonical, MatchAssessment
from careeros.services.product_improvements import (
    apply_calibrated_weights,
    reset_calibrated_weights,
    suggest_calibrated_weights,
)
from careeros.services.profile_service import get_or_create_active_profile

router = APIRouter(prefix="/api/matching", tags=["matching"], dependencies=[Depends(verify_api_access)])


class FeedbackIn(BaseModel):
    job_canonical_id: int
    signal: Literal[
        "thumbs_up",
        "thumbs_down",
        "shortlist",
        "dismiss",
        "snooze",
        "undo",
        "applied",
        "interview",
        "rejected",
        "false_positive_eligibility",
    ]
    reason: str = Field(default="", max_length=300)
    expected_eligibility: str = Field(default="", max_length=32)
    notes: str = Field(default="", max_length=2000)


@router.post("/run")
def run_matching(db: Session = Depends(get_db)) -> dict[str, Any]:
    return run_matching_for_active_profile(db)


@router.post("/feedback")
def submit_feedback(payload: FeedbackIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, payload.job_canonical_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    match = (
        db.query(MatchAssessment)
        .filter(MatchAssessment.job_canonical_id == job.id, MatchAssessment.profile_id == profile.id)
        .first()
    )
    fb = Feedback(
        profile_id=profile.id,
        job_canonical_id=job.id,
        match_assessment_id=match.id if match else None,
        signal=payload.signal,
        reason=payload.reason,
        expected_eligibility=payload.expected_eligibility,
        notes=payload.notes,
    )
    db.add(fb)
    db.commit()
    db.refresh(fb)
    return {"id": fb.id, "signal": fb.signal, "job_canonical_id": job.id}


@router.get("/metrics")
def matching_metrics(db: Session = Depends(get_db)) -> dict[str, Any]:
    profile = get_or_create_active_profile(db)
    eligs = db.query(EligibilityAssessment).filter(EligibilityAssessment.profile_id == profile.id).all()
    matches = db.query(MatchAssessment).filter(MatchAssessment.profile_id == profile.id).all()
    fbs = db.query(Feedback).filter(Feedback.profile_id == profile.id).all()

    by_status: dict[str, int] = {}
    stretch_count = 0
    for e in eligs:
        by_status[e.status] = by_status.get(e.status, 0) + 1
        if e.is_stretch_role:
            stretch_count += 1

    avg_score = round(sum(m.overall_score for m in matches) / len(matches), 1) if matches else 0.0
    return {
        "assessed_jobs": len(eligs),
        "by_eligibility": by_status,
        "stretch_roles": stretch_count,
        "average_heuristic_score": avg_score,
        "feedback_count": len(fbs),
    }


class ApplyWeightsIn(BaseModel):
    weights: dict[str, float] | None = None
    force: bool = False


@router.get("/learning/suggestion")
def learning_suggestion(force: bool = False, db: Session = Depends(get_db)) -> dict[str, Any]:
    return suggest_calibrated_weights(db, force=force)


@router.post("/learning/apply")
def learning_apply(payload: ApplyWeightsIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return apply_calibrated_weights(db, custom_weights=payload.weights, force=payload.force)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/learning/reset")
def learning_reset(db: Session = Depends(get_db)) -> dict[str, Any]:
    return reset_calibrated_weights(db)
