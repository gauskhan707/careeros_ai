"""Communication matching, 10-class email classification, approval-gated outreach, and timezone-aware interview prep."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parseaddr
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from careeros.agents.applications.email_classifier import (
    apply_classification_to_application,
    classify_email,
    link_email_to_application,
)
from careeros.db.models import Application, Communication, Interview, JobCanonical, MatchAssessment, utcnow
from careeros.security.approval_gate import (
    ApprovalError,
    create_approval_request,
    verify_and_consume_approval,
)
from careeros.security.sanitizer import sanitize_untrusted_text
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile

_IST_ZONE = ZoneInfo("Asia/Kolkata")


def translate_to_ist(dt: datetime, source_timezone: str = "UTC") -> str:
    """Format an aware or timezone-tagged datetime explicitly in Asia/Kolkata IST."""
    aware = dt
    if aware.tzinfo is None:
        try:
            aware = aware.replace(tzinfo=ZoneInfo(source_timezone or "UTC"))
        except Exception:
            aware = aware.replace(tzinfo=timezone.utc)
    return aware.astimezone(_IST_ZONE).strftime("%Y-%m-%d %H:%M IST")


def record_inbound_communication(
    db: Session,
    *,
    subject: str,
    counterparty: str,
    body_text: str,
    external_thread_id: str = "",
    external_message_id: str = "",
    snippet: str = "",
) -> Communication:
    """Sanitize inbound message, classify into 10 classes, link strongly, and guard status updates."""
    profile = get_or_create_active_profile(db)
    if external_message_id.strip():
        existing = (
            db.query(Communication)
            .filter_by(profile_id=profile.id, external_message_id=external_message_id.strip()[:160])
            .first()
        )
        if existing is not None:
            return existing

    sanitized = sanitize_untrusted_text(body_text)
    clean_subj = sanitize_untrusted_text(subject, max_chars=300).clean_text
    # Parse address syntax before removing markup. Otherwise a real address inside
    # angle brackets can disappear, leaving an attacker-controlled display name.
    _, address = parseaddr(counterparty[:1000])
    clean_cp = sanitize_untrusted_text(
        address if "@" in address else counterparty, max_chars=240
    ).clean_text

    matched_app_id, link_method, _ = link_email_to_application(
        db,
        profile_id=profile.id,
        subject=clean_subj,
        counterparty=address if "@" in address and len(address) <= 240 else "",
        body_text=sanitized.clean_text,
        external_thread_id=external_thread_id,
    )
    cls = classify_email(subject=clean_subj, body_text=sanitized.clean_text, sender=clean_cp)

    comm = Communication(
        profile_id=profile.id,
        application_id=matched_app_id,
        previous_application_id=matched_app_id,
        channel="email",
        direction="inbound",
        subject=clean_subj,
        counterparty=clean_cp,
        body_sanitized=sanitized.clean_text,
        snippet=sanitize_untrusted_text(snippet or sanitized.clean_text[:240], max_chars=400).clean_text,
        external_thread_id=external_thread_id[:160],
        external_message_id=external_message_id.strip()[:160],
        classification=cls["category"],
        classification_confidence=float(cls["confidence"]),
        linkage_method=link_method,
        is_unread=True,
        requires_approval=False,
        status="received",
    )
    db.add(comm)
    db.flush()
    apply_classification_to_application(db, comm=comm)
    db.commit()
    db.refresh(comm)
    return comm


def relink_communication(
    db: Session,
    *,
    comm_id: int,
    application_id: int | None = None,
    undo: bool = False,
) -> Communication:
    """Link, detach, or undo linkage of an inbound message cleanly."""
    profile = get_or_create_active_profile(db)
    comm = db.get(Communication, comm_id)
    if comm is None or comm.profile_id != profile.id:
        raise ValueError("Communication not found")
    if undo:
        current = comm.application_id
        comm.application_id = comm.previous_application_id
        comm.previous_application_id = current
        comm.linkage_method = "manual_undo"
    else:
        if application_id is not None:
            app = db.get(Application, application_id)
            if app is None or app.profile_id != profile.id:
                raise ValueError("Target application not found")
        comm.previous_application_id = comm.application_id
        comm.application_id = application_id
        comm.linkage_method = "manual_detached" if application_id is None else "manual_relink"
    db.commit()
    db.refresh(comm)
    return comm


def draft_reply_for_communication(db: Session, *, comm_id: int) -> dict[str, Any]:
    """Create an approval-gated follow-up/reply draft without sending any external email."""
    profile = get_or_create_active_profile(db)
    comm = db.get(Communication, comm_id)
    if comm is None or comm.profile_id != profile.id or not comm.application_id:
        raise ValueError("Linked inbound communication required to draft reply")
    app = db.get(Application, comm.application_id)
    job = db.get(JobCanonical, app.job_canonical_id) if app else None
    role_title = job.canonical_title if job else "this role"
    recipient = comm.counterparty
    subj = f"Re: {comm.subject}" if not comm.subject.lower().startswith("re:") else comm.subject
    body = (
        f"Hello,\n\nThank you for your update regarding the {role_title} position. "
        "I am confirming receipt and will share any requested verified details promptly.\n\n"
        f"Best regards,\n{profile.full_name}"
    )
    return request_outreach_approval(db, app_id=comm.application_id, recipient=recipient, subject=subj, body=body)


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
        classification="follow_up_needed",
        classification_confidence=1.0,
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
    is_practice: bool | None = None,
    source_timezone: str = "Asia/Kolkata",
    source_communication_id: int | None = None,
    calendar_event_id: str = "",
    invite_status: str | None = None,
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

    effective_practice = bool(is_practice) if is_practice is not None else (scheduled_at is None)
    ist_label = ""
    stored_dt = scheduled_at
    if stored_dt is not None:
        if stored_dt.tzinfo is None:
            try:
                stored_dt = stored_dt.replace(tzinfo=ZoneInfo(source_timezone or "UTC"))
            except Exception:
                stored_dt = stored_dt.replace(tzinfo=timezone.utc)
        ist_label = translate_to_ist(stored_dt, source_timezone)

    prep_brief = {
        "employer": job.employer_name if job else "",
        "role": job.canonical_title if job else "",
        "is_practice": effective_practice,
        "source_communication_id": source_communication_id,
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
        scheduled_at=stored_dt,
        source_timezone=source_timezone or "Asia/Kolkata",
        scheduled_at_ist=ist_label,
        mode=mode,
        meeting_link=meeting_link,
        is_practice=effective_practice,
        invite_status=invite_status or ("unconfirmed" if effective_practice else "confirmed"),
        calendar_event_id=calendar_event_id,
        source_communication_id=source_communication_id,
        prep_brief_json=prep_brief,
        mock_questions_json=mock_qs,
        status="prep" if effective_practice else "scheduled",
    )
    db.add(iv)
    if scheduled_at and not effective_practice and app.status in {"submitted", "awaiting", "awaiting_response"}:
        app.status = "interview"
        app.last_status_change_at = utcnow()
    db.commit()
    db.refresh(iv)
    return iv
