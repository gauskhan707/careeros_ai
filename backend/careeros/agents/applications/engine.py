"""Agent 3 application lifecycle: preparation, screening Q&A, approval gate, dry-run/manual submission, and receipts."""

from __future__ import annotations

import hashlib
import secrets
from typing import Any

from sqlalchemy.orm import Session

from careeros.agents.applications.documents import (
    build_cover_letter_markdown,
    build_tailored_resume_markdown,
    compute_diff_from_master,
    export_ats_docx,
    export_ats_pdf,
    get_export_dir,
)
from careeros.config import get_settings
from careeros.db.models import (
    Application,
    Approval,
    Artifact,
    JobCanonical,
    MatchAssessment,
    ResumeVersion,
    SavedAnswer,
    SkillEvidence,
    utcnow,
)
from careeros.security.approval_gate import (
    ApprovalError,
    create_approval_request,
    invalidate_application_approvals,
    verify_and_consume_approval,
)
from careeros.security.url_guard import UnsafeURLError, validate_outbound_url
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile

VALID_TRANSITIONS: dict[str, set[str]] = {
    "discovered": {"shortlisted", "prepared", "withdrawn"},
    "shortlisted": {"prepared", "withdrawn"},
    "prepared": {"approved", "submitted", "withdrawn", "failed_uncertain"},
    "approved": {"submitted", "prepared", "withdrawn", "failed_uncertain"},
    "submitted": {"awaiting", "interview", "offer", "rejected", "withdrawn"},
    "awaiting": {"interview", "offer", "rejected", "withdrawn"},
    "interview": {"offer", "rejected", "withdrawn"},
    "offer": {"withdrawn"},
    "rejected": set(),
    "withdrawn": set(),
    "failed_uncertain": {"prepared", "withdrawn"},
}


def shortlist_job(db: Session, job_id: int, notes: str = "") -> Application:
    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, job_id)
    if job is None:
        raise ValueError("JobCanonical not found")

    existing = (
        db.query(Application)
        .filter(Application.profile_id == profile.id, Application.job_canonical_id == job.id)
        .first()
    )
    if existing is not None:
        return existing

    idem = hashlib.sha256(f"{profile.id}:{job.id}:{job.requisition_id}".encode()).hexdigest()[:32]
    app = Application(
        profile_id=profile.id,
        job_canonical_id=job.id,
        status="shortlisted",
        submission_mode="dry_run" if get_settings().careeros_dry_run_default else "manual_package",
        idempotency_key=idem,
        notes=notes,
    )
    db.add(app)
    db.commit()
    db.refresh(app)
    log_audit_event(
        db,
        event_type="application_shortlisted",
        actor="agent3_application",
        action="shortlist_job",
        outcome="allowed",
        entity_type="application",
        entity_id=str(app.id),
        details={"job_id": job.id},
    )
    return app


def _build_screening_qa(db: Session, profile_id: int, job: JobCanonical) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    saved = {
        sa.question_key: sa
        for sa in db.query(SavedAnswer).filter(SavedAnswer.profile_id == profile_id).all()
    }
    answers: dict[str, Any] = {}
    unknowns: list[dict[str, Any]] = []

    # Standard deterministic questions
    if "work_auth_india" in saved and not saved["work_auth_india"].is_unknown:
        answers["work_auth_india"] = saved["work_auth_india"].answer_text
    else:
        unknowns.append({
            "question_key": "work_auth_india",
            "prompt": "Are you legally authorized to work in India?",
            "sensitivity": "sensitive",
        })

    if "notice_period" in saved and not saved["notice_period"].is_unknown:
        answers["notice_period"] = saved["notice_period"].answer_text
    else:
        unknowns.append({
            "question_key": "notice_period",
            "prompt": "What is your notice period?",
            "sensitivity": "normal",
        })

    # Sensitive fields: NEVER silently guess sponsorship or salary!
    if job.geo_tier == 9 or "sponsor" in job.description_sanitized.lower():
        sa_spons = saved.get("us_sponsorship")
        if sa_spons and not sa_spons.is_unknown and sa_spons.verified_by_user:
            answers["visa_sponsorship"] = sa_spons.answer_text
        else:
            unknowns.append({
                "question_key": "us_sponsorship",
                "prompt": "Will you require visa sponsorship for this role?",
                "sensitivity": "sensitive",
            })

    sa_ctc = saved.get("current_ctc")
    if sa_ctc and not sa_ctc.is_unknown and sa_ctc.verified_by_user:
        answers["salary_expectation"] = sa_ctc.answer_text
    else:
        unknowns.append({
            "question_key": "current_ctc",
            "prompt": "What is your expected compensation (never auto-guessed)?",
            "sensitivity": "sensitive",
        })

    return answers, unknowns


def prepare_application_package(db: Session, app_id: int) -> dict[str, Any]:
    """Generate truthful tailored MD/DOCX/PDF artifacts, master diff, ATS readability report, and Q&A."""
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")
    if app.status == "failed_uncertain":
        raise ValueError("Application is in failed_uncertain state; inspect receipt before resetting")

    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, app.job_canonical_id)
    if job is None:
        raise ValueError("Target job not found")

    evidences = db.query(SkillEvidence).filter(SkillEvidence.profile_id == profile.id).all()
    master_resume = (
        db.query(ResumeVersion)
        .filter(ResumeVersion.profile_id == profile.id)
        .order_by(ResumeVersion.is_master.desc(), ResumeVersion.id.desc())
        .first()
    )
    match = (
        db.query(MatchAssessment)
        .filter(MatchAssessment.profile_id == profile.id, MatchAssessment.job_canonical_id == job.id)
        .first()
    )

    # Invalidate any prior approvals because materials are being regenerated
    invalidate_application_approvals(db, application_id=app.id, reason="materials_regenerated")

    tailored_md, source_facts = build_tailored_resume_markdown(
        profile=profile, evidences=evidences, job=job, match=match
    )
    cover_md = build_cover_letter_markdown(
        profile=profile, evidences=evidences, job=job, match=match
    )
    diff_report = compute_diff_from_master(master_resume, tailored_md)

    export_dir = get_export_dir()
    docx_path = export_dir / f"app_{app.id}_resume.docx"
    pdf_path = export_dir / f"app_{app.id}_resume.pdf"
    cover_pdf_path = export_dir / f"app_{app.id}_cover_letter.pdf"

    docx_report = export_ats_docx(tailored_md, docx_path)
    pdf_report = export_ats_pdf(tailored_md, pdf_path)
    cover_pdf_report = export_ats_pdf(cover_md, cover_pdf_path)

    art_docx = Artifact(
        profile_id=profile.id,
        application_id=app.id,
        job_canonical_id=job.id,
        artifact_type="tailored_resume_docx",
        file_path=str(docx_path),
        sha256=docx_report["sha256"],
        content_text=tailored_md,
        source_facts_json=source_facts,
        diff_from_master_json=diff_report,
        ats_readability_report_json=docx_report,
    )
    art_pdf = Artifact(
        profile_id=profile.id,
        application_id=app.id,
        job_canonical_id=job.id,
        artifact_type="tailored_resume_pdf",
        file_path=str(pdf_path),
        sha256=pdf_report["sha256"],
        content_text=tailored_md,
        source_facts_json=source_facts,
        diff_from_master_json=diff_report,
        ats_readability_report_json=pdf_report,
    )
    art_cover = Artifact(
        profile_id=profile.id,
        application_id=app.id,
        job_canonical_id=job.id,
        artifact_type="cover_letter_pdf",
        file_path=str(cover_pdf_path),
        sha256=cover_pdf_report["sha256"],
        content_text=cover_md,
        source_facts_json=source_facts,
        diff_from_master_json=[],
        ats_readability_report_json=cover_pdf_report,
    )
    db.add_all([art_docx, art_pdf, art_cover])
    db.flush()

    answers, unknowns = _build_screening_qa(db, profile.id, job)
    outreach_draft = (
        f"Hi {job.employer_name} Recruiting Team,\n\n"
        f"I recently reviewed your {job.canonical_title} opening ({job.official_apply_url}). "
        f"With {profile.experience_months_verified} months verified experience and hands-on work in "
        f"{', '.join((match.matched_skills_json if match else [])[:4]) or 'Python & AI'}, "
        f"I would welcome the chance to apply or connect.\n\nBest,\n{profile.full_name or 'Candidate'}"
    )

    app.tailored_resume_artifact_id = art_pdf.id
    app.cover_letter_artifact_id = art_cover.id
    app.screening_answers_json = answers
    app.unknown_questions_json = unknowns
    app.outreach_draft = outreach_draft
    if app.status in {"discovered", "shortlisted", "approved"}:
        app.status = "prepared"
    app.last_status_change_at = utcnow()
    db.commit()

    log_audit_event(
        db,
        event_type="application_prepared",
        actor="agent3_application",
        action="prepare_application_package",
        outcome="allowed",
        entity_type="application",
        entity_id=str(app.id),
        details={
            "artifacts": [art_docx.id, art_pdf.id, art_cover.id],
            "unknown_questions": len(unknowns),
        },
    )
    return {
        "application_id": app.id,
        "status": app.status,
        "artifacts": [
            {"id": art_docx.id, "type": art_docx.artifact_type, "ats": docx_report},
            {"id": art_pdf.id, "type": art_pdf.artifact_type, "ats": pdf_report},
            {"id": art_cover.id, "type": art_cover.artifact_type, "ats": cover_pdf_report},
        ],
        "diff": diff_report,
        "screening_answers": answers,
        "unknown_questions": unknowns,
        "outreach_draft": outreach_draft,
    }


def update_screening_answers(
    db: Session,
    app_id: int,
    answers_update: dict[str, str],
    *,
    save_to_profile: bool = True,
) -> Application:
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")

    merged = dict(app.screening_answers_json or {})
    merged.update({k: v for k, v in answers_update.items() if k})
    app.screening_answers_json = merged
    app.unknown_questions_json = [
        uq for uq in (app.unknown_questions_json or []) if uq.get("question_key") not in answers_update
    ]

    if save_to_profile:
        for k, v in answers_update.items():
            sa = (
                db.query(SavedAnswer)
                .filter(SavedAnswer.profile_id == app.profile_id, SavedAnswer.question_key == k)
                .first()
            )
            if sa is None:
                sa = SavedAnswer(
                    profile_id=app.profile_id,
                    question_key=k,
                    question_prompt=k.replace("_", " ").title(),
                )
                db.add(sa)
            sa.answer_text = v
            sa.is_unknown = not bool(v.strip())
            sa.verified_by_user = bool(v.strip())

    # Critical security invariant: editing answers invalidates any existing approval!
    invalidate_application_approvals(db, application_id=app.id, reason="screening_answers_modified")
    if app.status == "approved":
        app.status = "prepared"
    db.commit()
    db.refresh(app)
    return app


def _artifact_hashes_for_app(db: Session, app: Application) -> dict[str, str]:
    arts = db.query(Artifact).filter(Artifact.application_id == app.id).all()
    return {f"{a.artifact_type}:{a.id}": a.sha256 for a in arts}


def request_application_approval(
    db: Session,
    *,
    app_id: int,
    dry_run: bool | None = None,
    ttl_hours: int = 24,
) -> Approval:
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")
    if app.unknown_questions_json:
        raise ApprovalError(
            "Sensitive/unknown screening questions require user input before requesting submission approval"
        )
    job = db.get(JobCanonical, app.job_canonical_id)
    if job is None:
        raise ValueError("Target job not found")

    # Validate destination URL via SSRF guard (skipping .invalid demo fixture domains)
    dest = job.official_apply_url or job.canonical_url
    if not dest.endswith(".invalid") and ".invalid/" not in dest:
        try:
            validate_outbound_url(dest)
        except UnsafeURLError as exc:
            raise ApprovalError(f"Unsafe target destination blocked: {exc}") from exc

    use_dry_run = get_settings().careeros_dry_run_default if dry_run is None else dry_run
    hashes = _artifact_hashes_for_app(db, app)
    return create_approval_request(
        db,
        profile_id=app.profile_id,
        application_id=app.id,
        action_type="submit_application",
        target_destination=dest,
        artifact_hashes=hashes,
        screening_answers=app.screening_answers_json,
        dry_run=use_dry_run,
        ttl_hours=ttl_hours,
    )


def execute_submission(
    db: Session,
    *,
    app_id: int,
    approval_id: int | None = None,
    mode: str = "dry_run",
    manual_confirmation_note: str = "",
) -> dict[str, Any]:
    """Execute submission ONLY with valid, unconsumed, matching approval (or record explicit manual fallback)."""
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")

    if app.status == "failed_uncertain":
        raise ApprovalError(
            "Submission blocked: previous attempt ended in failed_uncertain. Inspect receipt and reset manually before retrying."
        )
    if app.status == "submitted":
        raise ApprovalError("Duplicate submission prevented: application is already submitted.")

    job = db.get(JobCanonical, app.job_canonical_id)
    if job is None:
        raise ValueError("Target job not found")

    if mode == "manual_package":
        receipt = {
            "mode": "manual_package",
            "apply_url": job.official_apply_url,
            "confirmed_at": utcnow().isoformat(),
            "note": manual_confirmation_note or "User marked submitted manually after downloading package.",
        }
        app.status = "submitted"
        app.submission_mode = "manual_package"
        app.receipt_json = receipt
        app.submitted_at = utcnow()
        app.last_status_change_at = utcnow()
        db.commit()
        return {"status": app.status, "receipt": receipt}

    if approval_id is None:
        raise ApprovalError("Explicit approval_id is required for automated/dry-run submission")

    dry_run_flag = mode == "dry_run" or get_settings().careeros_dry_run_default
    dest = job.official_apply_url or job.canonical_url
    hashes = _artifact_hashes_for_app(db, app)

    # Deterministic authorization outside any LLM prompt!
    consumed = verify_and_consume_approval(
        db,
        approval_id=approval_id,
        expected_action_type="submit_application",
        expected_destination=dest,
        expected_artifact_hashes=hashes,
        expected_screening_answers=app.screening_answers_json,
        expected_dry_run=dry_run_flag,
    )

    if dry_run_flag:
        receipt = {
            "mode": "dry_run",
            "receipt_id": f"DRY-{secrets.token_hex(6).upper()}",
            "approval_id": consumed.id,
            "destination": dest,
            "external_side_effects": False,
            "timestamp": utcnow().isoformat(),
        }
        app.submission_mode = "dry_run"
        app.receipt_json = receipt
        # Dry-run validates the full pipeline without falsely marking external submission complete
        app.status = "approved"
        app.last_status_change_at = utcnow()
        db.commit()
        return {"status": "dry_run_verified", "receipt": receipt}

    # Live external API submission is only permitted on verified authorized targets; never bypasses CAPTCHA/WAF
    receipt = {
        "mode": "manual_fallback_required",
        "reason": "Direct unauthenticated ATS form POST disabled unless employer public submission key is verified; download package and submit via official link.",
        "official_apply_url": dest,
        "approval_id": consumed.id,
        "timestamp": utcnow().isoformat(),
    }
    app.submission_mode = "manual_package"
    app.receipt_json = receipt
    app.status = "prepared"
    app.last_status_change_at = utcnow()
    db.commit()
    return {"status": "manual_fallback_required", "receipt": receipt}


def update_application_status(
    db: Session, *, app_id: int, new_status: str, note: str = ""
) -> Application:
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")
    allowed = VALID_TRANSITIONS.get(app.status, set())
    if new_status != app.status and new_status not in allowed:
        raise ValueError(f"Invalid application transition from {app.status} to {new_status}")
    app.status = new_status
    app.last_status_change_at = utcnow()
    if note:
        app.notes = f"{app.notes}\n{note}".strip()
    db.commit()
    db.refresh(app)
    return app
