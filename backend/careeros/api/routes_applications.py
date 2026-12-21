"""Application pipeline, artifacts, cryptographic approvals, communications, and interview routes."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from careeros.agents.applications.comms_interviews import (
    draft_reply_for_communication,
    execute_approved_outreach,
    record_inbound_communication,
    relink_communication,
    request_outreach_approval,
    schedule_interview_with_prep,
)
from careeros.agents.applications.documents import verify_text_export
from careeros.agents.applications.engine import (
    edit_artifact_text,
    execute_submission,
    prepare_application_package,
    reconcile_uncertain_submission,
    request_application_approval,
    shortlist_job,
    update_application_status,
    update_screening_answers,
)
from careeros.api.deps import verify_api_access
from careeros.db.base import get_db
from careeros.services.document_store import read_document
from careeros.db.models import (
    Application,
    Approval,
    Artifact,
    Communication,
    Interview,
    JobCanonical,
    SavedAnswer,
    SubmissionAttempt,
)
from careeros.security.approval_gate import ApprovalError, decide_approval
from careeros.services.profile_service import get_or_create_active_profile

router = APIRouter(
    prefix="/api/applications", tags=["applications"], dependencies=[Depends(verify_api_access)]
)


class ShortlistIn(BaseModel):
    job_canonical_id: int
    notes: str = Field(default="", max_length=2000)


class AnswersUpdateIn(BaseModel):
    answers: dict[str, str]
    save_to_profile: bool = True


class ApprovalRequestIn(BaseModel):
    dry_run: bool | None = None
    ttl_hours: int = Field(default=24, ge=1, le=168)


class ApprovalDecideIn(BaseModel):
    approve: bool
    decision_note: str = Field(default="", max_length=1000)


class SubmitIn(BaseModel):
    approval_id: int | None = None
    mode: str = Field(default="dry_run", pattern="^(dry_run|manual_package|authorized_api)$")
    manual_confirmation_note: str = Field(default="", max_length=1000)
    confirmation_source: str = Field(default="user_confirmed", pattern="^(user_confirmed|provider_proof)$")
    observed_redirect_url: str | None = None


class ArtifactEditIn(BaseModel):
    content_text: str = Field(..., min_length=20, max_length=100000)


class ReconcileIn(BaseModel):
    outcome: str = Field(..., pattern="^(confirmed_submitted|confirmed_not_submitted)$")
    note: str = Field(..., min_length=3, max_length=1000)
    external_reference: str = Field(default="", max_length=240)


class StatusUpdateIn(BaseModel):
    status: str
    note: str = Field(default="", max_length=1000)


class InboundCommIn(BaseModel):
    subject: str
    counterparty: str
    body_text: str
    external_thread_id: str = ""


class OutreachDraftIn(BaseModel):
    recipient: str
    subject: str
    body: str


class InterviewCreateIn(BaseModel):
    round_name: str
    scheduled_at: datetime | None = None
    mode: str = "video"
    meeting_link: str = ""
    is_practice: bool | None = None
    source_timezone: str = "Asia/Kolkata"
    source_communication_id: int | None = None
    invite_status: str | None = None


class RelinkIn(BaseModel):
    application_id: int | None = None
    undo: bool = False


@router.get("")
def list_applications(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    profile = get_or_create_active_profile(db)
    apps = (
        db.query(Application)
        .filter(Application.profile_id == profile.id)
        .order_by(Application.id.desc())
        .all()
    )
    out: list[dict[str, Any]] = []
    for app in apps:
        job = db.get(JobCanonical, app.job_canonical_id)
        arts = (
            db.query(Artifact)
            .filter(Artifact.application_id == app.id)
            .order_by(Artifact.id.desc())
            .all()
        )
        approvals = (
            db.query(Approval)
            .filter(Approval.application_id == app.id)
            .order_by(Approval.id.desc())
            .all()
        )
        interviews = db.query(Interview).filter(Interview.application_id == app.id).all()
        attempts = (
            db.query(SubmissionAttempt)
            .filter(SubmissionAttempt.application_id == app.id)
            .order_by(SubmissionAttempt.id.desc())
            .all()
        )
        out.append(
            {
                "id": app.id,
                "job_canonical_id": app.job_canonical_id,
                "job_title": job.canonical_title if job else "",
                "employer_name": job.employer_name if job else "",
                "official_apply_url": job.official_apply_url if job else "",
                "verification_status": job.verification_status if job else "unknown",
                "is_demo": job.is_demo if job else False,
                "status": app.status,
                "submission_mode": app.submission_mode,
                "claims_verified": app.claims_verified,
                "verification_report": app.verification_report_json,
                "manual_confirmation_source": app.manual_confirmation_source,
                "screening_answers": app.screening_answers_json,
                "unknown_questions": app.unknown_questions_json,
                "outreach_draft": app.outreach_draft,
                "receipt": app.receipt_json,
                "submitted_at": app.submitted_at,
                "notes": app.notes,
                "submission_attempts": [
                    {
                        "id": sa.id,
                        "approval_id": sa.approval_id,
                        "connector_key": sa.connector_key,
                        "submission_mode": sa.submission_mode,
                        "attempt_status": sa.attempt_status,
                        "dry_run": sa.dry_run,
                        "external_reference": sa.external_reference,
                        "error_message": sa.error_message,
                        "started_at": sa.started_at,
                        "completed_at": sa.completed_at,
                    }
                    for sa in attempts
                ],
                "artifacts": [
                    {
                        "id": a.id,
                        "artifact_type": a.artifact_type,
                        "sha256": a.sha256,
                        "content_text": a.content_text,
                        "diff_from_master": a.diff_from_master_json,
                        "source_facts": a.source_facts_json,
                        "ats_readability_report": a.ats_readability_report_json,
                        "created_at": a.created_at,
                    }
                    for a in arts
                ],
                "approvals": [
                    {
                        "id": ap.id,
                        "action_type": ap.action_type,
                        "target_destination": ap.target_destination,
                        "payload_hash": ap.payload_hash,
                        "status": ap.status,
                        "dry_run": ap.dry_run,
                        "expires_at": ap.expires_at,
                        "created_at": ap.created_at,
                    }
                    for ap in approvals
                ],
                "interviews": [
                    {
                        "id": iv.id,
                        "round_name": iv.round_name,
                        "scheduled_at": iv.scheduled_at,
                        "source_timezone": iv.source_timezone,
                        "scheduled_at_ist": iv.scheduled_at_ist,
                        "mode": iv.mode,
                        "is_practice": iv.is_practice,
                        "invite_status": iv.invite_status,
                        "calendar_event_id": iv.calendar_event_id,
                        "source_communication_id": iv.source_communication_id,
                        "prep_brief": iv.prep_brief_json,
                        "mock_questions": iv.mock_questions_json,
                        "status": iv.status,
                    }
                    for iv in interviews
                ],
            }
        )
    return out


@router.post("/shortlist")
def shortlist(payload: ShortlistIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        app = shortlist_job(db, payload.job_canonical_id, payload.notes)
        return {"id": app.id, "status": app.status, "job_canonical_id": app.job_canonical_id}
    except ValueError as exc:
        raise HTTPException(
            status_code=409 if "tracking" in str(exc) else 404, detail=str(exc)
        ) from exc


@router.post("/{app_id}/prepare")
def prepare(app_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return prepare_application_package(db, app_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{app_id}/answers")
def save_answers(
    app_id: int, payload: AnswersUpdateIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        app = update_screening_answers(
            db, app_id, payload.answers, save_to_profile=payload.save_to_profile
        )
        return {
            "id": app.id,
            "status": app.status,
            "screening_answers": app.screening_answers_json,
            "unknown_questions": app.unknown_questions_json,
        }
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/{app_id}/artifacts/{artifact_id}/download")
def download_artifact(
    app_id: int,
    artifact_id: int,
    format: str | None = Query(default=None, pattern="^(binary|txt)$"),
    db: Session = Depends(get_db),
) -> Response:
    art = db.get(Artifact, artifact_id)
    if art is None or art.application_id != app_id or not art.file_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found")
    try:
        raw = read_document(db, art)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, "Artifact missing or changed") from exc
    if format == "txt":
        txt_report = verify_text_export(art.content_text)
        if not txt_report.get("ats_readable"):
            raise HTTPException(422, "Text export failed readability check")
        return Response(
            content=art.content_text.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{art.artifact_type}_{art.id}.txt"',
                "X-Content-SHA256": txt_report["sha256"],
            },
        )
    word = Path(art.file_path).suffix.lower() == ".docx"
    mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if word else "application/pdf"
    filename = f"document_{art.id}.{'docx' if word else 'pdf'}"
    return Response(
        content=raw, media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-SHA256": art.sha256},
    )


@router.put("/{app_id}/artifacts/{artifact_id}/edit")
def edit_artifact(
    app_id: int, artifact_id: int, payload: ArtifactEditIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        return edit_artifact_text(
            db, app_id=app_id, artifact_id=artifact_id, new_text=payload.content_text
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc


@router.post("/{app_id}/approval-request")
def create_approval(
    app_id: int, payload: ApprovalRequestIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        ap = request_application_approval(
            db, app_id=app_id, dry_run=payload.dry_run, ttl_hours=payload.ttl_hours
        )
        return {
            "approval_id": ap.id,
            "status": ap.status,
            "payload_hash": ap.payload_hash,
            "target_destination": ap.target_destination,
            "dry_run": ap.dry_run,
            "expires_at": ap.expires_at,
        }
    except (ApprovalError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/approvals/{approval_id}/decide")
def decide_app_approval(
    approval_id: int, payload: ApprovalDecideIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        record = db.get(Approval, approval_id)
        if not record or record.action_type not in {"submit_application", "send_outreach"}:
            raise ApprovalError("Expected application approval")
        ap = decide_approval(
            db,
            approval_id=approval_id,
            approve=payload.approve,
            decision_note=payload.decision_note,
        )
        if ap.application_id and ap.status == "approved" and ap.action_type == "submit_application":
            app = db.get(Application, ap.application_id)
            if app and app.status == "prepared":
                app.status = "approved"
                db.commit()
        return {"approval_id": ap.id, "status": ap.status}
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{app_id}/submit")
def submit(app_id: int, payload: SubmitIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return execute_submission(
            db,
            app_id=app_id,
            approval_id=payload.approval_id,
            mode=payload.mode,
            manual_confirmation_note=payload.manual_confirmation_note,
            confirmation_source=payload.confirmation_source,
            observed_redirect_url=payload.observed_redirect_url,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{app_id}/reconcile")
def reconcile(app_id: int, payload: ReconcileIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return reconcile_uncertain_submission(
            db,
            app_id=app_id,
            outcome=payload.outcome,
            note=payload.note,
            external_reference=payload.external_reference,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.patch("/{app_id}/status")
def change_status(
    app_id: int, payload: StatusUpdateIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        app = update_application_status(
            db, app_id=app_id, new_status=payload.status, note=payload.note
        )
        return {"id": app.id, "status": app.status}
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/saved-answers")
def list_saved_answers(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    profile = get_or_create_active_profile(db)
    rows = db.query(SavedAnswer).filter(SavedAnswer.profile_id == profile.id).all()
    return [
        {
            "question_key": r.question_key,
            "question_prompt": r.question_prompt,
            "answer_text": r.answer_text,
            "is_unknown": r.is_unknown,
            "sensitivity": r.sensitivity,
            "verified_by_user": r.verified_by_user,
        }
        for r in rows
    ]


@router.get("/communications")
def list_communications(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    profile = get_or_create_active_profile(db)
    rows = (
        db.query(Communication)
        .filter(Communication.profile_id == profile.id)
        .order_by(Communication.id.desc())
        .all()
    )
    return [
        {
            "id": c.id,
            "application_id": c.application_id,
            "previous_application_id": c.previous_application_id,
            "channel": c.channel,
            "direction": c.direction,
            "subject": c.subject,
            "counterparty": c.counterparty,
            "body_sanitized": c.body_sanitized,
            "snippet": c.snippet,
            "external_message_id": c.external_message_id,
            "classification": c.classification,
            "classification_confidence": c.classification_confidence,
            "linkage_method": c.linkage_method,
            "is_unread": c.is_unread,
            "approval_id": c.approval_id,
            "status": c.status,
            "occurred_at": c.occurred_at,
        }
        for c in rows
    ]


@router.post("/communications/inbound")
def ingest_inbound(payload: InboundCommIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    c = record_inbound_communication(
        db,
        subject=payload.subject,
        counterparty=payload.counterparty,
        body_text=payload.body_text,
        external_thread_id=payload.external_thread_id,
    )
    return {
        "id": c.id,
        "matched_application_id": c.application_id,
        "classification": c.classification,
        "classification_confidence": c.classification_confidence,
        "linkage_method": c.linkage_method,
        "status": c.status,
    }


@router.post("/communications/{comm_id}/relink")
def relink_comm(comm_id: int, payload: RelinkIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        c = relink_communication(
            db, comm_id=comm_id, application_id=payload.application_id, undo=payload.undo
        )
        return {
            "id": c.id,
            "application_id": c.application_id,
            "previous_application_id": c.previous_application_id,
            "linkage_method": c.linkage_method,
        }
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/communications/{comm_id}/draft-reply")
def draft_reply(comm_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return draft_reply_for_communication(db, comm_id=comm_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/{app_id}/outreach/approval")
def outreach_approval(
    app_id: int, payload: OutreachDraftIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        return request_outreach_approval(
            db,
            app_id=app_id,
            recipient=payload.recipient,
            subject=payload.subject,
            body=payload.body,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/communications/{comm_id}/send")
def send_outreach(
    comm_id: int, approval_id: int, dry_run: bool = True, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        return execute_approved_outreach(
            db, comm_id=comm_id, approval_id=approval_id, dry_run=dry_run
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.post("/{app_id}/interviews")
def create_interview(
    app_id: int, payload: InterviewCreateIn, db: Session = Depends(get_db)
) -> dict[str, Any]:
    try:
        iv = schedule_interview_with_prep(
            db,
            app_id=app_id,
            round_name=payload.round_name,
            scheduled_at=payload.scheduled_at,
            mode=payload.mode,
            meeting_link=payload.meeting_link,
            is_practice=payload.is_practice,
            source_timezone=payload.source_timezone,
            source_communication_id=payload.source_communication_id,
            invite_status=payload.invite_status,
        )
        return {
            "id": iv.id,
            "round_name": iv.round_name,
            "is_practice": iv.is_practice,
            "source_timezone": iv.source_timezone,
            "scheduled_at_ist": iv.scheduled_at_ist,
            "invite_status": iv.invite_status,
            "prep_brief": iv.prep_brief_json,
            "mock_questions": iv.mock_questions_json,
            "status": iv.status,
        }
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/interviews/{interview_id}/brief")
def traceable_interview_brief(
    interview_id: int, force: bool = False, db: Session = Depends(get_db)
) -> dict[str, Any]:
    from careeros.services.product_improvements import generate_traceable_interview_brief

    try:
        return generate_traceable_interview_brief(db, interview_id=interview_id, force=force)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
