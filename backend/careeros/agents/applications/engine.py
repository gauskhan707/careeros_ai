"""Agent 3 application lifecycle: preparation, screening Q&A, approval gate, typed connectors, and durable ledger."""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta, timezone
from typing import Any

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from careeros.agents.applications.connectors import (
    AmbiguousSubmissionError,
    get_submission_connector,
    resolve_connector_descriptor,
    validate_submission_target,
)
from careeros.agents.applications.documents import (
    build_cover_letter_markdown,
    build_tailored_resume_package,
    compute_diff_from_master,
    export_ats_docx,
    export_ats_pdf,
    get_export_dir,
    verify_tailored_package_claims,
)
from careeros.agents.discovery.normalizer import normalize_employer_slug
from careeros.agents.discovery.persistence import refresh_expiry
from careeros.config import get_settings
from careeros.db.models import (
    Application,
    Artifact,
    JobCanonical,
    MatchAssessment,
    Profile,
    ResumeVersion,
    SavedAnswer,
    SkillEvidence,
    SubmissionAttempt,
    utcnow,
)
from careeros.security.approval_gate import (
    ApprovalError,
    create_approval_request,
    invalidate_application_approvals,
    verify_and_consume_approval,
)
from careeros.services.audit_service import log_audit_event
from careeros.services.document_store import keep_documents, read_document
from careeros.services.profile_service import get_or_create_active_profile

VALID_TRANSITIONS: dict[str, set[str]] = {
    "discovered": {"shortlisted", "prepared", "withdrawn"},
    "shortlisted": {"prepared", "awaiting_review", "withdrawn"},
    "prepared": {
        "awaiting_review",
        "approved",
        "submitting",
        "submitted",
        "withdrawn",
        "failed_uncertain",
        "needs_verification",
    },
    "awaiting_review": {
        "approved",
        "prepared",
        "submitting",
        "submitted",
        "withdrawn",
        "needs_verification",
    },
    "approved": {
        "submitting",
        "submitted",
        "prepared",
        "awaiting_review",
        "withdrawn",
        "failed_uncertain",
        "needs_verification",
    },
    "submitting": {
        "submitted",
        "prepared",
        "approved",
        "failed",
        "failed_uncertain",
        "needs_verification",
    },
    "submitted": {"awaiting", "awaiting_response", "interview", "offer", "rejected", "withdrawn"},
    "awaiting": {"interview", "offer", "rejected", "withdrawn"},
    "awaiting_response": {"interview", "offer", "rejected", "withdrawn"},
    "interview": {"offer", "rejected", "withdrawn"},
    "offer": {"withdrawn"},
    "rejected": set(),
    "withdrawn": set(),
    "failed_uncertain": {"prepared", "submitted", "withdrawn"},
    "needs_verification": {"prepared", "submitted", "withdrawn"},
    "failed": {"prepared", "withdrawn"},
}

_SAVED_ANSWER_TTL_DAYS = 90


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

    requisition = (job.requisition_id or "").strip().casefold()
    employer = normalize_employer_slug(job.employer_name)
    identity = f"job:{job.id}"
    if requisition and employer != "unknown-employer":
        identity = f"req:{employer}:{requisition}"
        previous = (
            db.query(Application, JobCanonical)
            .join(JobCanonical, JobCanonical.id == Application.job_canonical_id)
            .filter(
                Application.profile_id == profile.id,
                JobCanonical.is_demo == job.is_demo,
                JobCanonical.requisition_id != "",
            )
        )
        if any(
            (j.requisition_id or "").strip().casefold() == requisition
            and normalize_employer_slug(j.employer_name) == employer
            for _, j in previous
        ):
            raise ValueError("Already tracking this employer requisition at another location")
    idem = hashlib.sha256(f"{profile.id}:{job.is_demo}:{identity}".encode()).hexdigest()
    app = Application(
        profile_id=profile.id,
        job_canonical_id=job.id,
        status="shortlisted",
        submission_mode="dry_run" if get_settings().careeros_dry_run_default else "manual_package",
        idempotency_key=idem,
        notes=notes,
    )
    db.add(app)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        stored = (
            db.query(Application).filter_by(profile_id=profile.id, job_canonical_id=job.id).first()
        )
        if stored:
            return stored
        raise ValueError("Already tracking a conflicting application") from None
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


def _is_answer_valid(sa: SavedAnswer | None, now: Any) -> bool:
    if sa is None or sa.is_unknown or not sa.verified_by_user or not sa.answer_text.strip():
        return False
    if sa.expires_at is not None:
        exp = sa.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if now >= exp:
            return False
    updated = sa.updated_at
    if updated is not None:
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        if (now - updated) > timedelta(days=_SAVED_ANSWER_TTL_DAYS):
            return False
    return True


def _build_screening_qa(
    db: Session, profile: Profile, job: JobCanonical
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    now = utcnow()
    saved = {
        sa.question_key: sa
        for sa in db.query(SavedAnswer)
        .filter(SavedAnswer.profile_id == profile.id, SavedAnswer.verified_by_user.is_(True))
        .all()
    }
    answers: dict[str, Any] = {}
    unknowns: list[dict[str, Any]] = []

    country_raw = (job.country or "India").strip() or "India"
    country_slug = re.sub(r"[^a-z0-9]+", "_", country_raw.lower()).strip("_") or "india"
    auth_key = "work_auth_india" if country_slug == "india" else f"work_auth_{country_slug}"
    if _is_answer_valid(saved.get(auth_key), now):
        answers[auth_key] = saved[auth_key].answer_text
    else:
        unknowns.append(
            {
                "question_key": auth_key,
                "prompt": f"Are you legally authorized to work in {country_raw}?",
                "sensitivity": "sensitive",
            }
        )

    if _is_answer_valid(saved.get("notice_period"), now):
        answers["notice_period"] = saved["notice_period"].answer_text
    else:
        unknowns.append(
            {
                "question_key": "notice_period",
                "prompt": "What is your notice period (days)?",
                "sensitivity": "normal",
            }
        )

    if job.geo_tier == 9 or country_slug == "united_states" or "sponsor" in job.description_sanitized.lower():
        if _is_answer_valid(saved.get("us_sponsorship"), now):
            answers["us_sponsorship"] = saved["us_sponsorship"].answer_text
        else:
            unknowns.append(
                {
                    "question_key": "us_sponsorship",
                    "prompt": f"Will you require visa sponsorship for {country_raw}?",
                    "sensitivity": "sensitive",
                }
            )
    elif country_slug != "india":
        spons_key = f"visa_sponsorship_{country_slug}"
        if _is_answer_valid(saved.get(spons_key), now):
            answers[spons_key] = saved[spons_key].answer_text
        else:
            unknowns.append(
                {
                    "question_key": spons_key,
                    "prompt": f"Will you require work visa sponsorship for {country_raw}?",
                    "sensitivity": "sensitive",
                }
            )

    if _is_answer_valid(saved.get("current_ctc"), now):
        answers["current_ctc"] = saved["current_ctc"].answer_text
    else:
        ctc_prompt = (
            "What is your expected compensation (never auto-guessed)?"
            if profile.source_mode == "sample_fixture"
            else "What is your current compensation (currency & period; never auto-guessed)?"
        )
        unknowns.append(
            {
                "question_key": "current_ctc",
                "prompt": ctc_prompt,
                "sensitivity": "sensitive",
            }
        )

    # For live profiles, keep Expected Compensation explicitly separate from Current Compensation.
    if profile.source_mode != "sample_fixture":
        if _is_answer_valid(saved.get("expected_ctc"), now):
            answers["expected_ctc"] = saved["expected_ctc"].answer_text
        else:
            unknowns.append(
                {
                    "question_key": "expected_ctc",
                    "prompt": (
                        f"What is your expected compensation in {job.salary_currency or 'your target currency'} "
                        f"per {job.salary_period or 'year'} (never copied from current CTC)?"
                    ),
                    "sensitivity": "sensitive",
                }
            )

    return answers, unknowns


def prepare_application_package(db: Session, app_id: int) -> dict[str, Any]:
    """Generate truthful tailored MD/DOCX/PDF artifacts, claim check, master diff, and Q&A."""
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")
    if app.status in {"failed_uncertain", "needs_verification"}:
        raise ValueError(
            "Application has an uncertain submission attempt; reconcile receipt before resetting"
        )

    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, app.job_canonical_id)
    if job is None:
        raise ValueError("Target job not found")

    refresh_expiry(db)
    if job.verification_status in {"withdrawn", "expired"} or app.status not in {
        "shortlisted",
        "prepared",
        "awaiting_review",
        "approved",
    }:
        raise ValueError("Closed listing or application cannot be prepared")
    if profile.id != app.profile_id or not profile.confirmed_by_user_at:
        raise ValueError("Confirm the career profile before preparing materials")
    if (profile.source_mode == "sample_fixture") != job.is_demo:
        raise ValueError(
            "Use your confirmed live profile for live jobs and the sample only for demo jobs"
        )
    all_evidences = db.query(SkillEvidence).filter_by(profile_id=profile.id).all()
    master_resume = (
        db.query(ResumeVersion)
        .filter(ResumeVersion.profile_id == profile.id, ResumeVersion.status == "confirmed")
        .order_by(ResumeVersion.is_master.desc(), ResumeVersion.id.desc())
        .first()
    )
    match = (
        db.query(MatchAssessment)
        .filter(
            MatchAssessment.profile_id == profile.id,
            MatchAssessment.job_canonical_id == job.id,
            MatchAssessment.profile_version == profile.version,
        )
        .first()
    )

    invalidate_application_approvals(db, application_id=app.id, reason="materials_regenerated")

    pkg = build_tailored_resume_package(
        profile=profile, evidences=all_evidences, job=job, match=match
    )
    tailored_md: str = pkg["markdown"]
    source_facts: list[dict[str, Any]] = list(pkg["source_facts"])
    cover_md = build_cover_letter_markdown(
        profile=profile, evidences=all_evidences, job=job, match=match
    )
    claim_report = verify_tailored_package_claims(
        tailored_md=tailored_md,
        cover_md=cover_md,
        profile=profile,
        evidences=all_evidences,
        job=job,
    )
    diff_report = compute_diff_from_master(master_resume, tailored_md)

    revision = secrets.token_hex(8)
    source_facts.append(
        {
            "profile_version": profile.version,
            "job_version": job.content_version,
            "revision": revision,
            "removal_reasons": pkg["removal_reasons"],
            "claim_to_evidence": pkg["claim_to_evidence"],
            "claim_verification": claim_report,
        }
    )
    export_dir = get_export_dir()
    docx_path = export_dir / f"app_{app.id}_{revision}_resume.docx"
    pdf_path = export_dir / f"app_{app.id}_{revision}_resume.pdf"
    cover_pdf_path = export_dir / f"app_{app.id}_{revision}_cover_letter.pdf"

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
    keep_documents(db, art_docx, art_pdf, art_cover)

    answers, unknowns = _build_screening_qa(db, profile, job)
    if app.screening_answers_json:
        allowed = set(answers) | {q["question_key"] for q in unknowns}
        answers.update({k: v for k, v in app.screening_answers_json.items() if k in allowed and v})
        unknowns = [q for q in unknowns if q["question_key"] not in answers]
    outreach_draft = (
        f"Hi {job.employer_name} Recruiting Team,\n\n"
        f"I recently reviewed your {job.canonical_title} opening ({job.official_apply_url}). "
        f"Could you share which skills matter most for this role?\n\nBest,\n{profile.full_name}"
    )
    app.tailored_resume_artifact_id = art_pdf.id
    app.cover_letter_artifact_id = art_cover.id
    app.screening_answers_json = answers
    app.unknown_questions_json = unknowns
    app.outreach_draft = outreach_draft
    app.claims_verified = bool(claim_report["passed"])
    app.verification_report_json = claim_report
    if app.status in {"discovered", "shortlisted", "approved", "awaiting_review"}:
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
            "claims_verified": app.claims_verified,
        },
    )
    return {
        "application_id": app.id,
        "status": app.status,
        "claims_verified": app.claims_verified,
        "verification_report": claim_report,
        "removal_reasons": pkg["removal_reasons"],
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


def edit_artifact_text(
    db: Session,
    *,
    app_id: int,
    artifact_id: int,
    new_text: str,
) -> dict[str, Any]:
    """Allow truthful manual editing of prepared resume/cover letter, re-verifying claims and ATS readability."""
    app = db.get(Application, app_id)
    art = db.get(Artifact, artifact_id)
    if app is None or art is None or art.application_id != app.id:
        raise ValueError("Artifact not found for application")
    if app.submitted_at or app.status not in {"prepared", "awaiting_review", "approved"}:
        raise ValueError("Cannot edit artifacts after submission or lock")
    cleaned = new_text.strip() + "\n"
    if len(cleaned) < 20 or len(cleaned) > 100000:
        raise ValueError("Edited document text must be between 20 and 100,000 characters")

    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, app.job_canonical_id)
    if job is None:
        raise ValueError("Target job not found")
    evidences = db.query(SkillEvidence).filter_by(profile_id=profile.id).all()

    is_cover = art.artifact_type == "cover_letter_pdf"
    report = verify_tailored_package_claims(
        tailored_md="" if is_cover else cleaned,
        cover_md=cleaned if is_cover else "",
        profile=profile,
        evidences=evidences,
        job=job,
    )
    if not report["passed"]:
        raise ValueError(
            "Edited artifact blocked: introduces unverified claims ("
            + ", ".join(report["unsupported_claims"][:5])
            + ")"
        )

    export_dir = get_export_dir()
    rev = secrets.token_hex(6)
    if art.artifact_type == "tailored_resume_docx":
        new_path = export_dir / f"app_{app.id}_{rev}_resume_edited.docx"
        ats_report = export_ats_docx(cleaned, new_path)
    else:
        suffix = "cover_edited.pdf" if is_cover else "resume_edited.pdf"
        new_path = export_dir / f"app_{app.id}_{rev}_{suffix}"
        ats_report = export_ats_pdf(cleaned, new_path)

    if not ats_report.get("ats_readable"):
        new_path.unlink(missing_ok=True)
        raise ValueError("Edited export failed ATS readability verification")

    invalidate_application_approvals(db, application_id=app.id, reason="artifact_edited")
    art.file_path = str(new_path)
    art.sha256 = ats_report["sha256"]
    art.content_text = cleaned
    art.ats_readability_report_json = ats_report
    keep_documents(db, art)
    app.claims_verified = True
    app.verification_report_json = report
    app.status = "prepared"
    app.last_status_change_at = utcnow()
    db.commit()
    db.refresh(art)
    return {
        "artifact_id": art.id,
        "sha256": art.sha256,
        "ats_readability_report": ats_report,
        "verification_report": report,
        "status": app.status,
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

    if (
        app.status not in {"prepared", "awaiting_review", "approved"}
        or not answers_update
        or any(
            not k.strip() or len(k) > 120 or not v.strip() or len(v) > 4000
            for k, v in answers_update.items()
        )
    ):
        raise ValueError("Provide nonempty answers on a prepared application")
    merged = dict(app.screening_answers_json or {})
    merged.update({k: v for k, v in answers_update.items() if k})
    app.screening_answers_json = merged
    app.unknown_questions_json = [
        uq
        for uq in (app.unknown_questions_json or [])
        if uq.get("question_key") not in answers_update
    ]

    if save_to_profile:
        expires_at = utcnow() + timedelta(days=_SAVED_ANSWER_TTL_DAYS)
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
            sa.expires_at = expires_at

    invalidate_application_approvals(db, application_id=app.id, reason="screening_answers_modified")
    if app.status in {"approved", "awaiting_review"}:
        app.status = "prepared"
    db.commit()
    db.refresh(app)
    return app


def _artifact_hashes_for_app(db: Session, app: Application) -> dict[str, str]:
    arts = (
        db.query(Artifact)
        .filter_by(application_id=app.id)
        .order_by(Artifact.id.desc())
        .limit(3)
        .all()
    )
    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, app.job_canonical_id)
    if (
        len({a.artifact_type for a in arts}) != 3
        or app.profile_id != profile.id
        or not profile.confirmed_by_user_at
        or app.status not in {"prepared", "awaiting_review", "approved", "submitting"}
    ):
        raise ApprovalError("Prepare a complete package with a confirmed profile first")
    hashes = {}
    for a in arts:
        meta = a.source_facts_json[-1] if a.source_facts_json else {}
        try:
            read_document(db, a)
        except (OSError, ValueError) as exc:
            raise ApprovalError("Package missing, stale, changed or unreadable. Prepare again.") from exc
        if (
            meta.get("profile_version") != profile.version
            or meta.get("job_version") != job.content_version
            or not a.ats_readability_report_json.get("ats_readable")
        ):
            raise ApprovalError("Package missing, stale, changed or unreadable. Prepare again.")
        hashes[f"{a.artifact_type}:{a.id}"] = a.sha256
    return hashes


def _binding(
    app: Application,
    job: JobCanonical,
    profile: Profile,
    *,
    connector_key: str,
    submission_mode: str,
    tenant_host: str,
) -> dict[str, Any]:
    return {
        "application_id": app.id,
        "profile_id": app.profile_id,
        "profile_version": profile.version,
        "job_id": job.id,
        "job_version": job.content_version,
        "requisition": job.requisition_id,
        "employer_slug": normalize_employer_slug(job.employer_name),
        "tenant": tenant_host,
        "connector_key": connector_key,
        "submission_mode": submission_mode,
        "estimated_cost_usd": 0.0,
    }


def request_application_approval(
    db: Session,
    *,
    app_id: int,
    dry_run: bool | None = None,
    ttl_hours: int = 24,
) -> Any:
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")
    if app.unknown_questions_json:
        raise ApprovalError(
            "Sensitive/unknown screening questions require user input before requesting submission approval"
        )
    if not app.claims_verified:
        raise ApprovalError(
            "Package claims verification failed; repair or re-prepare package before requesting approval"
        )
    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, app.job_canonical_id)
    if job is None:
        raise ValueError("Target job not found")

    dest = job.official_apply_url or job.canonical_url
    refresh_expiry(db)
    host = validate_submission_target(dest)
    if job.verification_status in {"unknown", "expired", "withdrawn"} or dry_run is False:
        raise ApprovalError("Only dry runs for active listings are supported")
    use_dry_run = True
    desc = resolve_connector_descriptor(job, mode="dry_run")
    invalidate_application_approvals(db, application_id=app.id, reason="new_review")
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
        extra=_binding(
            app,
            job,
            profile,
            connector_key=desc.key,
            submission_mode="dry_run",
            tenant_host=host,
        ),
    )


def execute_submission(
    db: Session,
    *,
    app_id: int,
    approval_id: int | None = None,
    mode: str = "dry_run",
    manual_confirmation_note: str = "",
    confirmation_source: str = "user_confirmed",
    observed_redirect_url: str | None = None,
    _test_connector: Any | None = None,
) -> dict[str, Any]:
    """Execute submission ONLY with atomic lock, durable attempt ledger, and verified approval."""
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")

    if app.status in {"failed_uncertain", "needs_verification"}:
        raise ApprovalError(
            "Submission blocked: previous attempt needs verification. Inspect receipt and reconcile manually before retrying."
        )
    if app.submitted_at or app.status == "submitting" or app.status not in {"prepared", "awaiting_review", "approved"}:
        raise ApprovalError("Duplicate submission prevented: application is already submitted or in flight.")

    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, app.job_canonical_id)
    if job is None:
        raise ValueError("Target job not found")

    refresh_expiry(db)
    if mode == "authorized_api":
        raise ApprovalError("No authorized submission connector")

    prior_status = app.status
    dest = job.official_apply_url or job.canonical_url

    if mode == "manual_package":
        if not manual_confirmation_note.strip():
            raise ApprovalError("Confirm the external submission with a receipt note")
        if confirmation_source not in {"user_confirmed", "provider_proof"}:
            raise ApprovalError("Invalid confirmation source")
        locked = db.execute(
            update(Application)
            .where(
                Application.id == app.id,
                Application.status.in_(["prepared", "awaiting_review", "approved"]),
                Application.submitted_at.is_(None),
            )
            .values(status="submitting")
        ).rowcount
        if locked != 1:
            db.rollback()
            raise ApprovalError("Duplicate submission prevented: concurrent submission in flight.")

        attempt = SubmissionAttempt(
            application_id=app.id,
            approval_id=None,
            connector_key="manual_package",
            submission_mode="manual_package",
            idempotency_key=f"manual:{app.id}:{secrets.token_hex(8)}",
            attempt_status="succeeded",
            dry_run=False,
            target_url=dest,
            request_payload_json={"confirmation_source": confirmation_source},
            response_payload_json={"note": manual_confirmation_note.strip()},
            completed_at=utcnow(),
        )
        db.add(attempt)
        db.flush()
        invalidate_application_approvals(db, application_id=app.id, reason="manual_confirmation")
        receipt = {
            "mode": "manual_package",
            "attempt_id": attempt.id,
            "confirmation_source": confirmation_source,
            "apply_url": job.official_apply_url,
            "confirmed_at": utcnow().isoformat(),
            "note": manual_confirmation_note.strip(),
        }
        db.refresh(app)
        app.status = "submitted"
        app.submission_mode = "manual_package"
        app.manual_confirmation_source = confirmation_source
        app.receipt_json = receipt
        app.submitted_at = utcnow()
        app.last_status_change_at = utcnow()
        db.commit()
        return {"status": app.status, "receipt": receipt, "attempt_id": attempt.id}

    if approval_id is None:
        raise ApprovalError("Explicit approval_id is required for automated/dry-run submission")

    if job.verification_status in {"unknown", "expired", "withdrawn"} or mode != "dry_run":
        raise ApprovalError("Unavailable listing or unsupported submission mode")
    if not app.claims_verified:
        raise ApprovalError("Package claims unverified; prepare again before submission")

    locked = db.execute(
        update(Application)
        .where(
            Application.id == app.id,
            Application.status.in_(["prepared", "awaiting_review", "approved"]),
            Application.submitted_at.is_(None),
        )
        .values(status="submitting")
    ).rowcount
    if locked != 1:
        db.rollback()
        raise ApprovalError("Duplicate submission prevented: concurrent submission already executing.")

    connector = _test_connector or get_submission_connector(job, mode)
    attempt = SubmissionAttempt(
        application_id=app.id,
        approval_id=approval_id,
        connector_key=getattr(connector, "key", "dry_run"),
        submission_mode=mode,
        idempotency_key=f"sub:{app.id}:{approval_id}:{secrets.token_hex(6)}",
        attempt_status="pending",
        dry_run=True,
        target_url=dest,
    )
    db.add(attempt)
    db.commit()
    db.refresh(app)
    db.refresh(attempt)

    try:
        host = validate_submission_target(dest, observed_redirect_url=observed_redirect_url)
        hashes = _artifact_hashes_for_app(db, app)
        desc = resolve_connector_descriptor(job, mode=mode)
        consumed = verify_and_consume_approval(
            db,
            approval_id=approval_id,
            expected_action_type="submit_application",
            expected_destination=dest,
            expected_artifact_hashes=hashes,
            expected_screening_answers=app.screening_answers_json,
            expected_dry_run=True,
            extra=_binding(
                app,
                job,
                profile,
                connector_key=desc.key,
                submission_mode=mode,
                tenant_host=host,
            ),
        )
    except ApprovalError as exc:
        attempt.attempt_status = "failed"
        attempt.error_message = str(exc)
        attempt.completed_at = utcnow()
        app.status = prior_status
        app.last_status_change_at = utcnow()
        db.commit()
        raise

    attempt.attempt_status = "dispatched"
    attempt.payload_hash = consumed.payload_hash
    attempt.request_payload_json = {
        "approval_id": consumed.id,
        "artifact_hashes": hashes,
        "screening_answers_keys": sorted(app.screening_answers_json.keys()),
    }
    db.commit()

    try:
        receipt = connector.dispatch(
            application_id=app.id,
            target_url=dest,
            payload_hash=consumed.payload_hash,
            approval_id=consumed.id,
            dry_run=True,
            screening_answers=app.screening_answers_json,
        )
    except (AmbiguousSubmissionError, TimeoutError, ConnectionError) as exc:
        attempt.attempt_status = "needs_verification"
        attempt.error_message = str(exc)
        attempt.completed_at = utcnow()
        uncertain_receipt = {
            "mode": mode,
            "uncertain_state": "needs_verification",
            "attempt_id": attempt.id,
            "approval_id": consumed.id,
            "error": str(exc),
            "timestamp": utcnow().isoformat(),
        }
        app.status = "needs_verification"
        app.receipt_json = uncertain_receipt
        app.last_status_change_at = utcnow()
        db.commit()
        return {
            "status": "needs_verification",
            "attempt_id": attempt.id,
            "receipt": uncertain_receipt,
        }
    except Exception as exc:
        attempt.attempt_status = "failed"
        attempt.error_message = str(exc)
        attempt.completed_at = utcnow()
        app.status = "failed"
        app.last_status_change_at = utcnow()
        db.commit()
        raise ApprovalError(f"Submission connector failed: {exc}") from exc

    attempt.attempt_status = "dry_run_ok"
    attempt.external_reference = str(receipt.get("receipt_id", ""))
    attempt.response_payload_json = receipt
    attempt.completed_at = utcnow()
    receipt["attempt_id"] = attempt.id
    app.submission_mode = "dry_run"
    app.receipt_json = receipt
    app.status = "approved"
    app.last_status_change_at = utcnow()
    db.commit()
    return {"status": "dry_run_verified", "attempt_id": attempt.id, "receipt": receipt}


def reconcile_uncertain_submission(
    db: Session,
    *,
    app_id: int,
    outcome: str,
    note: str,
    external_reference: str = "",
) -> dict[str, Any]:
    """Resolve an uncertain/needs_verification submission after checking external ATS state."""
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")
    if app.status not in {"needs_verification", "failed_uncertain"}:
        raise ValueError("Application does not require submission reconciliation")
    if not note.strip():
        raise ValueError("Verification evidence note is required")
    if outcome not in {"confirmed_submitted", "confirmed_not_submitted"}:
        raise ValueError("Outcome must be 'confirmed_submitted' or 'confirmed_not_submitted'")

    latest_attempt = (
        db.query(SubmissionAttempt)
        .filter(SubmissionAttempt.application_id == app.id)
        .order_by(SubmissionAttempt.id.desc())
        .first()
    )
    if outcome == "confirmed_submitted":
        src = "provider_proof" if external_reference.strip() else "user_confirmed"
        app.status = "submitted"
        app.submitted_at = utcnow()
        app.manual_confirmation_source = src
        app.receipt_json = {
            **(app.receipt_json or {}),
            "reconciled": "confirmed_submitted",
            "confirmation_source": src,
            "external_reference": external_reference.strip(),
            "note": note.strip(),
            "reconciled_at": utcnow().isoformat(),
        }
        if latest_attempt:
            latest_attempt.attempt_status = "succeeded"
            latest_attempt.external_reference = external_reference.strip()
            latest_attempt.completed_at = utcnow()
    else:
        invalidate_application_approvals(db, application_id=app.id, reason="reconciled_not_submitted")
        app.status = "prepared"
        app.receipt_json = {
            **(app.receipt_json or {}),
            "reconciled": "confirmed_not_submitted",
            "note": note.strip(),
            "reconciled_at": utcnow().isoformat(),
        }
        if latest_attempt:
            latest_attempt.attempt_status = "failed"
            latest_attempt.error_message = f"Reconciled not submitted: {note.strip()}"
            latest_attempt.completed_at = utcnow()

    app.notes = f"{app.notes}\n[Reconciled: {outcome}] {note.strip()}".strip()
    app.last_status_change_at = utcnow()
    db.commit()
    return {"id": app.id, "status": app.status, "receipt": app.receipt_json}


def update_application_status(
    db: Session, *, app_id: int, new_status: str, note: str = ""
) -> Application:
    app = db.get(Application, app_id)
    if app is None:
        raise ValueError("Application not found")
    if new_status in {"approved", "submitted"} or (
        app.status in {"failed_uncertain", "needs_verification"} and not note.strip()
    ):
        raise ValueError("Use approval or receipt workflow. Reconciliation requires a note.")
    allowed = VALID_TRANSITIONS.get(app.status, set())
    if new_status != app.status and new_status not in allowed:
        raise ValueError(f"Invalid application transition from {app.status} to {new_status}")
    invalidate_application_approvals(db, application_id=app.id, reason="status_change")
    app.status = new_status
    app.last_status_change_at = utcnow()
    if note:
        app.notes = f"{app.notes}\n{note}".strip()
    db.commit()
    db.refresh(app)
    return app
