"""Communication matching, approval-gated outreach, and interview preparation helpers."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from careeros.db.models import Application, Communication, Interview, JobCanonical, MatchAssessment
from careeros.security.approval_gate import (
    ApprovalError,
    create_approval_request,
    verify_and_consume_approval,
)
from careeros.security.sanitizer import sanitize_untrusted_text
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile


def record_inbound_communication(
    db: Session,
    *,
    subject: str,
    counterparty: str,
    body_text: str,
    external_thread_id: str = "",
) -> Communication:
    """Sanitize inbound email/message and match automatically to an application by employer or role."""
    profile = get_or_create_active_profile(db)
    sanitized = sanitize_untrusted_text(body_text)

    # Match to existing application if employer name appears in subject/counterparty/body
    matched_app_id: int | None = None
    apps = db.query(Application).filter(Application.profile_id == profile.id).all()
    haystack = f"{subject} {counterparty} {sanitized.clean_text[:500]}".lower()
    matches = []
    if external_thread_id:
        previous = (
            db.query(Communication)
            .filter_by(profile_id=profile.id, external_thread_id=external_thread_id[:160])
            .first()
        )
        if previous:
            matched_app_id = previous.application_id
    for app in apps:
        job = db.get(JobCanonical, app.job_canonical_id)
        if job and job.employer_name.lower() in haystack:
            matches.append(app.id)
    if len(matches) == 1 and not matched_app_id:
        matched_app_id = matches[0]

    comm = Communication(
        profile_id=profile.id,
        application_id=matched_app_id,
        channel="email",
        direction="inbound",
        subject=sanitize_untrusted_text(subject, max_chars=300).clean_text,
        counterparty=sanitize_untrusted_text(counterparty, max_chars=240).clean_text,
        body_sanitized=sanitized.clean_text,
        external_thread_id=external_thread_id[:160],
        requires_approval=False,
        status="received",
    )
    db.add(comm)
    db.commit()
    db.refresh(comm)
    return comm


def request_outreach_approval(
    db: Session, *, app_id: int, recipient: str, subject: str, body: str
) -> dict[str, Any]:
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")

    comm = Communication(
        profile_id=app.profile_id,
        application_id=app.id,
        channel="outreach_draft",
        direction="outbound_draft",
        subject=subject[:300],
        counterparty=recipient[:240],
        body_sanitized=body,
        requires_approval=True,
        status="draft",
    )
    db.add(comm)
    db.flush()

    approval = create_approval_request(
        db,
        profile_id=app.profile_id,
        application_id=app.id,
        action_type="send_outreach",
        target_destination=recipient,
        artifact_hashes={"subject_and_body": str(len(subject) + len(body))},
        screening_answers={"subject": subject, "body": body},
        dry_run=True,
        extra={"communication": comm.id, "app": app.id},
    )
    comm.approval_id = approval.id
    db.commit()
    return {"communication_id": comm.id, "approval_id": approval.id, "status": "pending_approval"}


def execute_approved_outreach(
    db: Session, *, comm_id: int, approval_id: int, dry_run: bool = True
) -> dict[str, Any]:
    comm = db.get(Communication, comm_id)
    if comm is None:
        raise ValueError("Communication draft not found")
    if not dry_run or comm.approval_id != approval_id or comm.status != "draft":
        raise ApprovalError("Only a matching outreach dry run is supported")
    verify_and_consume_approval(
        db,
        extra={"communication": comm.id, "app": comm.application_id},
        approval_id=approval_id,
        expected_action_type="send_outreach",
        expected_destination=comm.counterparty,
        expected_artifact_hashes={
            "subject_and_body": str(len(comm.subject) + len(comm.body_sanitized))
        },
        expected_screening_answers={"subject": comm.subject, "body": comm.body_sanitized},
        expected_dry_run=dry_run,
    )
    comm.status = "dry_run_verified"
    db.commit()
    log_audit_event(
        db,
        event_type="outreach_executed",
        actor="agent3_application",
        action="execute_approved_outreach",
        outcome="allowed",
        entity_type="communication",
        entity_id=str(comm.id),
        details={"dry_run": dry_run},
    )
    return {"communication_id": comm.id, "status": comm.status, "dry_run": dry_run}


def schedule_interview_with_prep(
    db: Session,
    *,
    app_id: int,
    round_name: str,
    scheduled_at: datetime | None,
    mode: str = "video",
    meeting_link: str = "",
) -> Interview:
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")
    job = db.get(JobCanonical, app.job_canonical_id)
    match = (
        db.query(MatchAssessment)
        .filter(
            MatchAssessment.profile_id == app.profile_id,
            MatchAssessment.job_canonical_id == app.job_canonical_id,
        )
        .first()
    )

    topics = (match.interview_topics_json if match else []) or ["Python & SQL problem solving"]
    gaps = (match.skill_gaps_json if match else []) or []

    prep_brief = {
        "employer": job.employer_name if job else "",
        "role": job.canonical_title if job else "",
        "key_topics": topics,
        "gaps_to_address_honestly": gaps[:4],
        "checklist": [
            "Review only verified metrics from your own projects & employment",
            "Prepare 2 concise STAR stories from confirmed experience",
            "Ask about team architecture, data quality, and mentorship",
        ],
    }
    mock_qs = [
        {
            "question": f"Walk through a real project involving {topics[0]}.",
            "focus": "Verified portfolio depth",
        },
        {
            "question": "How do you validate ML/RAG pipelines before shipping to production?",
            "focus": "Evaluation & reliability",
        },
    ]

    iv = Interview(
        application_id=app.id,
        round_name=round_name,
        scheduled_at=scheduled_at,
        mode=mode,
        meeting_link=meeting_link,
        prep_brief_json=prep_brief,
        mock_questions_json=mock_qs,
        status="scheduled" if scheduled_at else "prep",
    )
    db.add(iv)
    if scheduled_at and app.status in {"submitted", "awaiting"}:
        app.status = "interview"
    db.commit()
    db.refresh(iv)
    return iv
