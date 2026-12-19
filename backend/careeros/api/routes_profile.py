"""Profile, resume onboarding, preferences, export, deletion, and demo fixture routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from careeros.api.deps import verify_api_access
from careeros.db.base import get_db
from careeros.schemas import ConfirmResumeFactsIn, ProfileOut, ProfileUpdateIn, ResumeVersionOut
from careeros.security.sanitizer import UnsafeUploadError
from careeros.services.profile_service import (
    confirm_resume_facts,
    delete_profile_completely,
    export_profile_bundle,
    get_active_profile_out,
    preview_preset_changes,
    seed_sample_profile_and_demo_jobs,
    update_profile,
    upload_and_parse_resume,
)
from careeros.services.resume_parser import ScannedPdfError

router = APIRouter(
    prefix="/api/profile", tags=["profile"], dependencies=[Depends(verify_api_access)]
)


@router.get("", response_model=ProfileOut)
def read_profile(db: Session = Depends(get_db)) -> ProfileOut:
    return get_active_profile_out(db)


@router.put("", response_model=ProfileOut)
def edit_profile(payload: ProfileUpdateIn, db: Session = Depends(get_db)) -> ProfileOut:
    try:
        return update_profile(db, payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/resume/upload", response_model=ResumeVersionOut)
async def upload_resume(
    file: UploadFile = File(...),
    label: str = Form(default="Master Resume"),
    db: Session = Depends(get_db),
) -> ResumeVersionOut:
    if get_active_profile_out(db).source_mode == "sample_fixture":
        raise HTTPException(409, "Delete the sample profile before importing your own résumé.")
    content = await file.read(10 * 1024 * 1024 + 1)
    try:
        rv = upload_and_parse_resume(
            db,
            filename=file.filename or "resume.txt",
            content=content,
            mime_type=file.content_type or "application/octet-stream",
            label=label,
        )
    except UnsafeUploadError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ScannedPdfError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Cannot extract readable résumé text. Try a text document.",
        ) from exc

    return ResumeVersionOut(
        id=rv.id,
        profile_id=rv.profile_id,
        version_number=rv.version_number,
        label=rv.label,
        is_master=rv.is_master,
        original_filename=rv.original_filename,
        file_hash_sha256=rv.file_hash_sha256,
        mime_type=rv.mime_type,
        status=rv.status,
        parsed_facts=rv.parsed_facts_json,
        confirmed_facts=rv.confirmed_facts_json,
        created_at=rv.created_at,
    )


@router.post("/resume/confirm", response_model=ProfileOut)
def confirm_resume(payload: ConfirmResumeFactsIn, db: Session = Depends(get_db)) -> ProfileOut:
    try:
        return confirm_resume_facts(db, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.post("/demo-seed")
def seed_demo(db: Session = Depends(get_db)) -> dict:
    p = get_active_profile_out(db)
    if p.source_mode != "sample_fixture" and (
        p.version > 1 or p.resumes or p.confirmed_by_user_at or p.skill_evidence
    ):
        raise HTTPException(409, "Sample data cannot replace an existing profile.")
    return seed_sample_profile_and_demo_jobs(db)


@router.get("/export")
def export_profile(db: Session = Depends(get_db)) -> dict:
    return export_profile_bundle(db)


class PresetPreviewIn(BaseModel):
    scoring_preset: str = "ds_ml_preset"
    related_roles: list[str] | None = None


@router.post("/preset/preview")
def preview_preset(payload: PresetPreviewIn, db: Session = Depends(get_db)) -> dict:
    return preview_preset_changes(
        db, preset_name=payload.scoring_preset, related_roles=payload.related_roles
    )


@router.delete("")
def delete_profile(
    delete_demo_jobs: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    return delete_profile_completely(db, delete_demo_jobs=delete_demo_jobs)
