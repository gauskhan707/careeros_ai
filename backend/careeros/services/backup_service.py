"""Portable profile snapshots and full Fernet-encrypted database + file bundle backup/restore."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from careeros.config import get_settings
from careeros.db.models import (
    Application,
    Approval,
    Artifact,
    AuditEvent,
    Budget,
    Communication,
    DailyBriefing,
    Feedback,
    Interview,
    JobCanonical,
    OAuthConnection,
    ResumeVersion,
    RunLease,
    SavedAnswer,
    SkillEvidence,
    Source,
    SubmissionAttempt,
    TaskRun,
    utcnow,
)
from careeros.security.crypto import decrypt_secret, encrypt_secret
from careeros.security.redaction import redact_structure
from careeros.services.audit_service import log_audit_event
from careeros.services.product_improvements import get_feature_flags, set_feature_flags
from careeros.services.profile_service import (
    get_geo_overrides,
    get_or_create_active_profile,
    save_geo_overrides,
)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _parse_iso(val: str | None) -> datetime | None:
    if not val:
        return None
    return datetime.fromisoformat(val)


def create_backup_archive(db: Session) -> dict[str, Any]:
    """Export portable JSON + ZIP backup archive inside data/backups/."""
    settings = get_settings()
    settings.ensure_directories()
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    zip_path = settings.backups_dir / f"careeros_backup_{ts}.zip"

    profile = get_or_create_active_profile(db)
    evidences = db.query(SkillEvidence).filter(SkillEvidence.profile_id == profile.id).all()
    saved_answers = db.query(SavedAnswer).filter(SavedAnswer.profile_id == profile.id).all()
    jobs = db.query(JobCanonical).all()
    apps = db.query(Application).filter(Application.profile_id == profile.id).all()
    sources = db.query(Source).all()
    briefings = db.query(DailyBriefing).filter(DailyBriefing.profile_id == profile.id).all()

    from careeros.services.profile_service import get_active_profile_out

    snapshot = {
        "schema_version": "1.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "full_name": profile.full_name,
            "email": profile.email,
            "phone": profile.phone,
            "headline": profile.headline,
            "summary": profile.summary,
            "city": profile.city,
            "state": profile.state,
            "country": profile.country,
            "authorized_countries": profile.authorized_countries_json,
            "needs_sponsorship": profile.needs_sponsorship,
            "visa_notes": profile.visa_notes,
            "notice_period_days": profile.notice_period_days,
            "available_from": profile.available_from,
            "links": profile.links_json,
            "experience_months_verified": profile.experience_months_verified,
            "source_mode": profile.source_mode,
        },
        "preferences": get_active_profile_out(db).preferences.model_dump(mode="json"),
        "skill_evidence": [
            {
                "category": e.category,
                "title": e.title,
                "organization": e.organization,
                "location": e.location,
                "start_date": e.start_date,
                "end_date": e.end_date,
                "duration_months": e.duration_months,
                "description": e.description,
                "skills": e.skills_json,
                "evidence_url": e.evidence_url,
                "verified_by_user": e.verified_by_user,
            }
            for e in evidences
        ],
        "saved_answers": [
            {
                "question_key": a.question_key,
                "question_prompt": a.question_prompt,
                "answer_text": a.answer_text,
                "is_unknown": a.is_unknown,
                "sensitivity": a.sensitivity,
                "verified_by_user": a.verified_by_user,
            }
            for a in saved_answers
        ],
        "counts": {
            "jobs": len(jobs),
            "applications": len(apps),
            "sources": len(sources),
            "briefings": len(briefings),
        },
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("snapshot.fernet", encrypt_secret(json.dumps(snapshot, default=str)))

    log_audit_event(
        db,
        event_type="backup_created",
        actor="user",
        action="create_backup_archive",
        outcome="allowed",
        details={"filename": zip_path.name, "bytes": zip_path.stat().st_size},
    )
    return {
        "filename": zip_path.name,
        "path": str(zip_path),
        "bytes": zip_path.stat().st_size,
        "snapshot": snapshot,
    }


class ArchiveCompressionError(ValueError):
    """An archive member has an unsafe expansion ratio."""


def _assert_safe_zip_entries(archive: zipfile.ZipFile) -> None:
    names = archive.namelist()
    if len(names) > 2 or len(names) != len(set(names)):
        raise ValueError("Unexpected or duplicate backup entries")
    for info in archive.infolist():
        if info.filename == "manifest.json" and info.file_size > 65536:
            raise ValueError("Archive manifest too large")
        if ".." in Path(info.filename).parts or info.filename.startswith(("/", "\\")) or ":" in info.filename:
            raise ValueError(f"Unsafe archive member path: {info.filename}")
        if info.file_size > 102400 and (info.compress_size <= 0 or info.file_size / info.compress_size > 120):
            raise ArchiveCompressionError("Blocked suspicious ZIP compression ratio")


def read_archive(payload: bytes) -> dict[str, Any]:
    """Read authenticated server snapshots without extracting any filesystem paths."""
    with zipfile.ZipFile(BytesIO(payload)) as archive:
        _assert_safe_zip_entries(archive)
        if (
            archive.namelist() != ["snapshot.fernet"]
            or archive.getinfo("snapshot.fernet").file_size > 10 * 1024**2
        ):
            raise ValueError("Unexpected backup contents")
        result = json.loads(decrypt_secret(archive.read("snapshot.fernet").decode("ascii")))
    if not isinstance(result, dict):
        raise ValueError("Expected profile snapshot")
    return result


def restore_from_snapshot(db: Session, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Restore profile, preferences, skill evidence, and saved answers from a backup snapshot."""
    from careeros.schemas import PreferenceUpdateIn, ProfileUpdateIn, SkillEvidenceIn
    from careeros.services.profile_service import (
        _apply_preference_update,
        _replace_skill_evidence,
        clear_assessments,
    )

    if (
        snapshot.get("schema_version") != "1.0"
        or not isinstance(snapshot.get("profile"), dict)
        or not snapshot["profile"]
        or not all(isinstance(snapshot.get(k), list) for k in ("skill_evidence", "saved_answers"))
    ):
        raise ValueError("Incomplete profile snapshot")
    data = ProfileUpdateIn.model_validate(snapshot["profile"])
    prefs = PreferenceUpdateIn.model_validate(snapshot["preferences"])
    ev_list = [SkillEvidenceIn.model_validate(ev) for ev in snapshot["skill_evidence"]]
    profile = get_or_create_active_profile(db)
    mode = snapshot["profile"].get("source_mode", "live")
    if mode not in {"sample_fixture", "live"} or (
        mode != profile.source_mode and (profile.version > 1 or profile.confirmed_by_user_at)
    ):
        raise ValueError("Cannot mix live and demo records")
    for field, value in data.model_dump(exclude_unset=True).items():
        if field in {"preferences", "skill_evidence", "confirm"}:
            continue
        if value is not None or field == "notice_period_days":
            setattr(
                profile,
                field + "_json" if field in {"authorized_countries", "links"} else field,
                value,
            )

    clear_assessments(db, profile.id)
    profile.version += 1
    profile.confirmed_by_user_at = None
    profile.source_mode = (
        "sample_fixture" if snapshot["profile"].get("source_mode") == "sample_fixture" else "live"
    )
    prefs.scheduler_enabled = False
    prefs.dry_run_default = True
    _apply_preference_update(profile.preferences, prefs)
    _replace_skill_evidence(db, profile.id, ev_list)
    db.query(Approval).filter(
        Approval.profile_id == profile.id, Approval.status.in_(["pending", "approved"])
    ).update({"status": "invalidated"})
    db.query(SavedAnswer).filter_by(profile_id=profile.id).delete()
    seen: set[str] = set()
    for ans in snapshot["saved_answers"]:
        if (
            not isinstance(ans, dict)
            or not isinstance(ans.get("question_key"), str)
            or ans["question_key"] in seen
            or not 1 <= len(ans["question_key"]) <= 120
        ):
            raise ValueError("Invalid saved answer")
        seen.add(ans["question_key"])
        db.add(
            SavedAnswer(
                profile_id=profile.id,
                question_key=ans["question_key"][:120],
                question_prompt=str(ans.get("question_prompt", ""))[:300],
                answer_text=str(ans.get("answer_text", ""))[:4000],
                is_unknown=True,
                verified_by_user=False,
                sensitivity="sensitive",
            )
        )
    from careeros.orchestrator.scheduler import stop_scheduler

    stop_scheduler()
    db.commit()
    log_audit_event(
        db,
        event_type="backup_restored",
        actor="user",
        action="restore_from_snapshot",
        outcome="allowed",
        entity_type="profile",
        entity_id=str(profile.id),
        details={"restored_evidence": len(ev_list)},
    )
    return {"restored": True, "profile_id": profile.id, "evidence_count": len(ev_list)}


def _pack_files(directory: Path, references: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Only archive the active profile's referenced files. Fail on missing or altered bytes."""
    items = {}
    total = 0
    for path, expected in references:
        if not path:
            continue
        p = Path(path)
        if p.is_symlink() or not p.is_file() or p.resolve().parent != directory.resolve():
            raise ValueError("A referenced file is missing or outside the profile directory")
        total += p.stat().st_size
        if total > 30 * 1024**2:
            raise ValueError("Profile files exceed the backup size limit")
        raw = p.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("A stored file differs from its recorded checksum")
        items[p.name] = {"name": p.name, "sha256": expected, "b64": base64.b64encode(raw).decode("ascii")}
    return list(items.values())


def _verified_files(bundle: dict) -> dict[tuple[str, str], bytes]:
    """Validate all references and all bytes before the first change on disk."""
    verified = {}
    for kind, records, name_key, hash_key in (
        ("uploads", "resumes", "stored_name", "file_hash_sha256"),
        ("exports", "artifacts", "file_name", "sha256"),
    ):
        names = set()
        for entry in bundle["files"][kind]:
            name = entry["name"]
            if (
                not isinstance(name, str) or not name or name.startswith(".")
                or any(c in name for c in ("/", chr(92), ":", chr(0)))
                or name.rstrip(" .") != name or name.casefold() in names
            ):
                raise ValueError("Unsafe or duplicate backup file name")
            names.add(name.casefold())
            raw = base64.b64decode(entry["b64"], validate=True)
            if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
                raise ValueError("Corrupt backup file")
            verified[kind, name] = raw
        for record in bundle[records]:
            name = record[name_key]
            if not name:
                continue
            raw = verified.get((kind, name))
            if raw is None or hashlib.sha256(raw).hexdigest() != record[hash_key]:
                raise ValueError("Missing or mismatched backup file")
    return verified


def create_full_encrypted_backup(db: Session) -> dict[str, Any]:
    """Create full encrypted bundle covering DB records + uploaded resumes + generated artifacts."""
    settings = get_settings()
    settings.ensure_directories()
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    zip_path = settings.backups_dir / f"careeros_full_backup_{ts}.zip"

    profile = get_or_create_active_profile(db)
    from careeros.services.profile_service import get_active_profile_out

    resumes = db.query(ResumeVersion).filter_by(profile_id=profile.id).all()
    jobs = db.query(JobCanonical).all()
    apps = db.query(Application).filter_by(profile_id=profile.id).all()
    arts = db.query(Artifact).filter_by(profile_id=profile.id).all()
    attempts = (
        db.query(SubmissionAttempt)
        .join(Application, Application.id == SubmissionAttempt.application_id)
        .filter(Application.profile_id == profile.id)
        .all()
    )
    comms = db.query(Communication).filter_by(profile_id=profile.id).all()
    interviews = (
        db.query(Interview)
        .join(Application, Application.id == Interview.application_id)
        .filter(Application.profile_id == profile.id)
        .all()
    )
    briefings = db.query(DailyBriefing).filter_by(profile_id=profile.id).all()
    oauth_conns = db.query(OAuthConnection).filter_by(profile_id=profile.id).all()
    evidences = db.query(SkillEvidence).filter_by(profile_id=profile.id).all()
    answers = db.query(SavedAnswer).filter_by(profile_id=profile.id).all()
    feedbacks = db.query(Feedback).filter_by(profile_id=profile.id).all()
    budgets = db.query(Budget).all()
    sources = db.query(Source).order_by(Source.id.asc()).all()
    task_runs = db.query(TaskRun).order_by(TaskRun.id.desc()).limit(50).all()
    audit_rows = db.query(AuditEvent).order_by(AuditEvent.id.desc()).limit(200).all()
    geo_ovr = get_geo_overrides(profile.id)
    flags = get_feature_flags()

    bundle = {
        "schema_version": "2.0",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "full_name": profile.full_name,
            "email": profile.email,
            "phone": profile.phone,
            "headline": profile.headline,
            "summary": profile.summary,
            "city": profile.city,
            "state": profile.state,
            "country": profile.country,
            "authorized_countries": profile.authorized_countries_json,
            "needs_sponsorship": profile.needs_sponsorship,
            "visa_notes": profile.visa_notes,
            "notice_period_days": profile.notice_period_days,
            "available_from": profile.available_from,
            "links": profile.links_json,
            "experience_months_verified": profile.experience_months_verified,
            "source_mode": profile.source_mode,
        },
        "preferences": get_active_profile_out(db).preferences.model_dump(mode="json"),
        "skill_evidence": [
            {
                "category": e.category,
                "title": e.title,
                "organization": e.organization,
                "location": e.location,
                "start_date": e.start_date,
                "end_date": e.end_date,
                "duration_months": e.duration_months,
                "description": e.description,
                "skills": e.skills_json,
                "evidence_url": e.evidence_url,
                "verified_by_user": e.verified_by_user,
            }
            for e in evidences
        ],
        "saved_answers": [
            {
                "question_key": a.question_key,
                "question_prompt": a.question_prompt,
                "answer_text": a.answer_text,
                "is_unknown": a.is_unknown,
                "sensitivity": a.sensitivity,
                "verified_by_user": a.verified_by_user,
                "expires_at": _iso(a.expires_at),
            }
            for a in answers
        ],
        "resumes": [
            {
                "old_id": r.id,
                "version_number": r.version_number,
                "label": r.label,
                "is_master": r.is_master,
                "original_filename": r.original_filename,
                "file_hash_sha256": r.file_hash_sha256,
                "mime_type": r.mime_type,
                "stored_name": Path(r.stored_path).name if r.stored_path else "",
                "raw_text": r.raw_text,
                "parsed_facts": r.parsed_facts_json,
                "confirmed_facts": r.confirmed_facts_json,
                "status": r.status,
            }
            for r in resumes
        ],
        "jobs_canonical": [
            {
                "old_id": j.id,
                "employer_name": j.employer_name,
                "canonical_title": j.canonical_title,
                "normalized_role_family": j.normalized_role_family,
                "requisition_id": j.requisition_id,
                "canonical_url": j.canonical_url,
                "official_apply_url": j.official_apply_url,
                "location_raw": j.location_raw,
                "city": j.city,
                "state": j.state,
                "country": j.country,
                "geo_tier": j.geo_tier,
                "work_mode": j.work_mode,
                "remote_scope": j.remote_scope,
                "employment_type": j.employment_type,
                "remote_restrictions_text": j.remote_restrictions_text,
                "experience_min_years": j.experience_min_years,
                "experience_max_years": j.experience_max_years,
                "experience_strict": j.experience_strict,
                "salary_min": j.salary_min,
                "salary_max": j.salary_max,
                "salary_currency": j.salary_currency,
                "salary_period": j.salary_period,
                "salary_known": j.salary_known,
                "required_degree": j.required_degree,
                "degree_strict": j.degree_strict,
                "injection_flags": j.injection_flags_json,
                "posted_at": _iso(j.posted_at),
                "verified_at": _iso(j.verified_at),
                "expires_at": _iso(j.expires_at),
                "first_seen_at": _iso(j.first_seen_at),
                "last_seen_at": _iso(j.last_seen_at),
                "content_version": j.content_version,
                "required_skills": j.required_skills_json,
                "preferred_skills": j.preferred_skills_json,
                "description_sanitized": j.description_sanitized,
                "verification_status": j.verification_status,
                "is_demo": j.is_demo,
                "is_lead": j.is_lead,
                "retention_mode": j.retention_mode,
                "legal_eligibility": j.legal_eligibility_json,
                "dedup_fingerprint": j.dedup_fingerprint,
            }
            for j in jobs
        ],
        "applications": [
            {
                "old_id": a.id,
                "old_job_id": a.job_canonical_id,
                "status": a.status,
                "submission_mode": a.submission_mode,
                "screening_answers": a.screening_answers_json,
                "unknown_questions": a.unknown_questions_json,
                "outreach_draft": a.outreach_draft,
                "receipt": a.receipt_json,
                "idempotency_key": a.idempotency_key,
                "claims_verified": a.claims_verified,
                "verification_report": a.verification_report_json,
                "manual_confirmation_source": a.manual_confirmation_source,
                "submitted_at": _iso(a.submitted_at),
                "notes": a.notes,
            }
            for a in apps
        ],
        "artifacts": [
            {
                "old_id": art.id,
                "old_app_id": art.application_id,
                "old_job_id": art.job_canonical_id,
                "artifact_type": art.artifact_type,
                "file_name": Path(art.file_path).name if art.file_path else "",
                "sha256": art.sha256,
                "content_text": art.content_text,
                "source_facts": art.source_facts_json,
                "diff_from_master": art.diff_from_master_json,
                "ats_readability_report": art.ats_readability_report_json,
            }
            for art in arts
        ],
        "submission_attempts": [
            {
                "old_app_id": sa.application_id,
                "connector_key": sa.connector_key,
                "submission_mode": sa.submission_mode,
                "idempotency_key": sa.idempotency_key,
                "attempt_status": sa.attempt_status,
                "dry_run": sa.dry_run,
                "target_url": sa.target_url,
                "payload_hash": sa.payload_hash,
                "external_reference": sa.external_reference,
                "error_message": sa.error_message,
            }
            for sa in attempts
        ],
        "communications": [
            {
                "old_app_id": c.application_id,
                "channel": c.channel,
                "direction": c.direction,
                "subject": c.subject,
                "counterparty": c.counterparty,
                "body_sanitized": c.body_sanitized,
                "snippet": c.snippet,
                "external_thread_id": c.external_thread_id,
                "external_message_id": c.external_message_id,
                "classification": c.classification,
                "classification_confidence": c.classification_confidence,
                "linkage_method": c.linkage_method,
                "status": c.status,
            }
            for c in comms
        ],
        "interviews": [
            {
                "old_app_id": iv.application_id,
                "round_name": iv.round_name,
                "scheduled_at": _iso(iv.scheduled_at),
                "source_timezone": iv.source_timezone,
                "scheduled_at_ist": iv.scheduled_at_ist,
                "mode": iv.mode,
                "is_practice": iv.is_practice,
                "invite_status": iv.invite_status,
                "calendar_event_id": iv.calendar_event_id,
                "prep_brief": iv.prep_brief_json,
                "mock_questions": iv.mock_questions_json,
                "status": iv.status,
            }
            for iv in interviews
        ],
        "briefings": [
            {
                "briefing_date": b.briefing_date,
                "status": b.status,
                "summary_text": b.summary_text,
                "highlights": b.highlights_json,
                "partial_warnings": b.partial_warnings_json,
                "notified_job_ids": b.notified_job_ids_json,
            }
            for b in briefings
        ],
        "feedback": [
            {
                "old_job_id": f.job_canonical_id,
                "signal": f.signal,
                "reason": f.reason,
                "expected_eligibility": f.expected_eligibility,
                "notes": f.notes,
            }
            for f in feedbacks
        ],
        "oauth_connections": [
            {
                "provider": oc.provider,
                "service": oc.service,
                "account_email": oc.account_email,
                "scope_mode": oc.scope_mode,
                "scopes": oc.scopes_json,
                "history_id": oc.history_id,
            }
            for oc in oauth_conns
        ],
        "files": {
            "uploads": _pack_files(settings.uploads_dir, [(r.stored_path, r.file_hash_sha256) for r in resumes]),
            "exports": _pack_files(settings.exports_dir, [(a.file_path, a.sha256) for a in arts]),
        },
        "operational_state": {
            "credentials_excluded": True,
            "budgets": [
                {
                    "period_key": b.period_key,
                    "scope": b.scope,
                    "limit_calls": b.limit_calls,
                    "used_calls": b.used_calls,
                    "limit_usd": b.limit_usd,
                    "spent_usd": b.spent_usd,
                    "currency": b.currency,
                    "unit_kind": b.unit_kind,
                    "resets_at": _iso(b.resets_at),
                }
                for b in budgets
            ],
            "sources": [
                {
                    "adapter_key": s.adapter_key,
                    "status": s.status,
                    "approved_by_user": bool(s.approved_by_user),
                    "health_score": float(s.health_score or 0.0),
                    "avg_latency_ms": int(s.avg_latency_ms or 0),
                    "yield_count": int(s.yield_count or 0),
                    "last_error": redact_structure(s.last_error or ""),
                    "terms_notes": str(s.terms_notes or ""),
                    "last_successful_run_at": _iso(s.last_successful_run_at),
                }
                for s in sources
            ],
            "task_runs": [
                {
                    "task_type": tr.task_type,
                    "trigger": tr.trigger,
                    "window_key": tr.window_key,
                    "workflow_scope": tr.workflow_scope,
                    "status": "cancelled" if tr.status in {"running", "queued"} else tr.status,
                    "started_at": _iso(tr.started_at),
                    "finished_at": _iso(tr.finished_at),
                    "summary_json": redact_structure(tr.summary_json or {}),
                    "checkpoint_json": redact_structure(tr.checkpoint_json or {}),
                    "error_message": str(tr.error_message or "")[:500],
                }
                for tr in reversed(task_runs)
            ],
            "audit_events": [
                {
                    "event_type": ev.event_type,
                    "actor": ev.actor,
                    "action": ev.action,
                    "outcome": ev.outcome,
                    "entity_type": ev.entity_type,
                    "entity_id": ev.entity_id,
                    "details_json": redact_structure(ev.details_json or {}),
                    "created_at": _iso(ev.created_at),
                }
                for ev in reversed(audit_rows)
            ],
            "geo_overrides": geo_ovr,
            "feature_flags": flags,
        },
    }

    inner_json = json.dumps(bundle, sort_keys=True, default=str)
    payload_sha256 = hashlib.sha256(inner_json.encode("utf-8")).hexdigest()
    manifest = {
        "schema_version": "2.0",
        "created_at": bundle["created_at"],
        "payload_sha256": payload_sha256,
        "counts": {
            "jobs": len(jobs),
            "applications": len(apps),
            "artifacts": len(arts),
            "resumes": len(resumes),
            "uploads": len(bundle["files"]["uploads"]),
            "exports": len(bundle["files"]["exports"]),
        },
    }
    encrypted = encrypt_secret(inner_json)
    if len(encrypted) > 50 * 1024**2 - 65536:
        raise ValueError("Backup exceeds the restore size limit")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        zf.writestr("full_bundle.fernet", encrypted)

    log_audit_event(
        db,
        event_type="full_backup_created",
        actor="user",
        action="create_full_encrypted_backup",
        outcome="allowed",
        details={"filename": zip_path.name, "payload_sha256": payload_sha256, "bytes": zip_path.stat().st_size},
    )
    return {
        "filename": zip_path.name,
        "path": str(zip_path),
        "bytes": zip_path.stat().st_size,
        "manifest": manifest,
    }


def read_full_encrypted_backup(raw_zip: bytes) -> dict[str, Any]:
    """Decrypt and integrity-verify a full v2.0 backup archive without touching disk/DB."""
    with zipfile.ZipFile(BytesIO(raw_zip)) as zf:
        _assert_safe_zip_entries(zf)
        names = set(zf.namelist())
        if names != {"manifest.json", "full_bundle.fernet"}:
            raise ValueError("Invalid or incomplete full backup archive entries")
        if zf.getinfo("full_bundle.fernet").file_size > 50 * 1024 * 1024:
            raise ValueError("Full backup payload exceeds safety limit")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        if not isinstance(manifest, dict) or manifest.get("schema_version") != "2.0" or not manifest.get("payload_sha256"):
            raise ValueError("Unsupported or incomplete backup manifest")
        decrypted = decrypt_secret(zf.read("full_bundle.fernet").decode("ascii"))
    if hashlib.sha256(decrypted.encode("utf-8")).hexdigest() != manifest["payload_sha256"]:
        raise ValueError("Full backup integrity checksum mismatch")
    bundle = json.loads(decrypted)
    collections = (
        "skill_evidence", "resumes", "jobs_canonical", "applications", "artifacts", "submission_attempts",
        "communications", "interviews", "saved_answers", "briefings", "feedback", "oauth_connections",
    )
    if (
        not isinstance(bundle, dict) or bundle.get("schema_version") != "2.0"
        or not all(isinstance(bundle.get(k), dict) for k in ("profile", "preferences", "files"))
        or not all(isinstance(bundle.get(k), list) for k in collections)
        or not all(isinstance(bundle["files"].get(k), list) for k in ("uploads", "exports"))
    ):
        raise ValueError("Incomplete decrypted backup bundle")
    return bundle


def restore_full_encrypted_backup(db: Session, raw_zip: bytes) -> dict[str, Any]:
    """Atomically restore full encrypted DB & file bundle with safety defaults enforced."""
    bundle = read_full_encrypted_backup(raw_zip)
    settings = get_settings()
    settings.ensure_directories()

    from careeros.orchestrator.scheduler import stop_scheduler
    from careeros.schemas import PreferenceUpdateIn, ProfileUpdateIn, SkillEvidenceIn
    from careeros.services.profile_service import (
        _apply_preference_update, _replace_skill_evidence, clear_assessments,
    )

    verified = _verified_files(bundle)
    created_files: list[Path] = []
    file_paths: dict[tuple[str, str], str] = {}
    data = ProfileUpdateIn.model_validate(bundle["profile"])
    prefs = PreferenceUpdateIn.model_validate(bundle["preferences"])
    ev_list = [SkillEvidenceIn.model_validate(ev) for ev in bundle.get("skill_evidence", [])]

    profile = get_or_create_active_profile(db)
    mode = bundle["profile"].get("source_mode")
    if mode not in {"live", "sample_fixture"} or (
        mode != profile.source_mode and (profile.version > 1 or profile.confirmed_by_user_at)
    ):
        raise ValueError("Cannot mix live and demo records")
    if db.query(RunLease).filter(RunLease.expires_at > utcnow()).first() or db.query(TaskRun).filter(
        TaskRun.status == "running", TaskRun.lease_expires_at > utcnow()
    ).first():
        raise ValueError("Wait for active work to finish before restoring")

    def restore_file(kind: str, name: str) -> str:
        if not name:
            return ""
        key = (kind, name)
        if key not in file_paths:
            folder = settings.uploads_dir if kind == "uploads" else settings.exports_dir
            raw = verified[key]
            # Reuse identical local bytes. Never overwrite an existing file, even on a late SQL error.
            dest = folder / name
            if dest.is_symlink() or not dest.is_file() or dest.stat().st_size != len(raw) or dest.read_bytes() != raw:
                dest = folder / f"restored_{secrets.token_hex(16)}{Path(name).suffix}"
                with dest.open("xb") as handle:
                    created_files.append(dest)
                    handle.write(raw)
            file_paths[key] = str(dest.resolve())
        return file_paths[key]

    stop_scheduler()
    try:
        clear_assessments(db, profile.id)
        app_ids = db.query(Application.id).filter_by(profile_id=profile.id)
        db.query(Approval).filter(Approval.profile_id == profile.id).update({"status": "invalidated"})
        db.query(SubmissionAttempt).filter(SubmissionAttempt.application_id.in_(app_ids)).delete(synchronize_session=False)
        db.query(Artifact).filter_by(profile_id=profile.id).delete()
        db.query(Interview).filter(Interview.application_id.in_(app_ids)).delete(synchronize_session=False)
        db.query(Communication).filter_by(profile_id=profile.id).delete()
        db.query(Application).filter_by(profile_id=profile.id).delete()
        db.query(ResumeVersion).filter_by(profile_id=profile.id).delete()
        db.query(SavedAnswer).filter_by(profile_id=profile.id).delete()
        db.query(Feedback).filter_by(profile_id=profile.id).delete()
        db.query(DailyBriefing).filter_by(profile_id=profile.id).delete()
        db.query(OAuthConnection).filter_by(profile_id=profile.id).delete()

        for field, value in data.model_dump(exclude_unset=True).items():
            if field in {"preferences", "skill_evidence", "confirm"}:
                continue
            if value is not None or field == "notice_period_days":
                setattr(
                    profile,
                    field + "_json" if field in {"authorized_countries", "links"} else field,
                    value,
                )
        profile.source_mode = (
            "sample_fixture" if bundle["profile"].get("source_mode") == "sample_fixture" else "live"
        )
        profile.version += 1
        profile.confirmed_by_user_at = None

        # Mandatory safety invariants on restore: dry-run ON, scheduler paused, approvals invalidated!
        prefs.scheduler_enabled = False
        prefs.dry_run_default = True
        _apply_preference_update(profile.preferences, prefs)
        _replace_skill_evidence(db, profile.id, ev_list)

        for r in bundle["resumes"]:
            stored = restore_file("uploads", r["stored_name"])
            db.add(
                ResumeVersion(
                    profile_id=profile.id,
                    version_number=r["version_number"],
                    label=r["label"],
                    is_master=r["is_master"],
                    original_filename=r["original_filename"],
                    file_hash_sha256=r["file_hash_sha256"],
                    mime_type=r["mime_type"],
                    stored_path=stored,
                    raw_text=r["raw_text"],
                    parsed_facts_json=r["parsed_facts"],
                    confirmed_facts_json=r["confirmed_facts"],
                    status=r["status"],
                )
            )

        job_id_map: dict[int, int] = {}
        for j in bundle.get("jobs_canonical", []):
            existing = db.query(JobCanonical).filter_by(dedup_fingerprint=j["dedup_fingerprint"]).first()
            if existing is not None and existing.is_demo != j["is_demo"]:
                raise ValueError("Cannot merge sample and live jobs")
            if existing is None:
                existing = JobCanonical(
                    employer_name=j["employer_name"],
                    canonical_title=j["canonical_title"],
                    normalized_role_family=j["normalized_role_family"],
                    requisition_id=j["requisition_id"],
                    canonical_url=j["canonical_url"],
                    official_apply_url=j["official_apply_url"],
                    location_raw=j["location_raw"],
                    city=j["city"],
                    state=j["state"],
                    country=j["country"],
                    geo_tier=j["geo_tier"],
                    work_mode=j["work_mode"],
                    remote_scope=j["remote_scope"],
                    employment_type=j["employment_type"],
                    remote_restrictions_text=j.get("remote_restrictions_text", ""),
                    experience_min_years=j.get("experience_min_years"),
                    experience_max_years=j.get("experience_max_years"),
                    experience_strict=j.get("experience_strict", False),
                    salary_min=j.get("salary_min"),
                    salary_max=j.get("salary_max"),
                    salary_currency=j.get("salary_currency", ""),
                    salary_period=j.get("salary_period", ""),
                    salary_known=j.get("salary_known", False),
                    required_degree=j.get("required_degree", ""),
                    degree_strict=j.get("degree_strict", False),
                    injection_flags_json=j.get("injection_flags", []),
                    posted_at=_parse_iso(j.get("posted_at")),
                    expires_at=_parse_iso(j.get("expires_at")),
                    verified_at=_parse_iso(j.get("verified_at")),
                    first_seen_at=_parse_iso(j.get("first_seen_at")) or utcnow(),
                    last_seen_at=_parse_iso(j.get("last_seen_at")) or utcnow(),
                    content_version=j.get("content_version", 1),
                    required_skills_json=j["required_skills"],
                    preferred_skills_json=j["preferred_skills"],
                    description_sanitized=j["description_sanitized"],
                    verification_status=j["verification_status"],
                    is_demo=j["is_demo"],
                    is_lead=j["is_lead"],
                    retention_mode=j["retention_mode"],
                    legal_eligibility_json=j["legal_eligibility"],
                    dedup_fingerprint=j["dedup_fingerprint"],
                )
                db.add(existing)
                db.flush()
            job_id_map[j["old_id"]] = existing.id

        app_id_map: dict[int, int] = {}
        for a in bundle.get("applications", []):
            mapped_job = job_id_map.get(a["old_job_id"])
            if mapped_job is None:
                raise ValueError("Missing job for application")
            new_app = Application(
                profile_id=profile.id,
                job_canonical_id=mapped_job,
                status="needs_verification" if a["status"] == "submitting" else a["status"],
                submission_mode="dry_run",
                screening_answers_json=a["screening_answers"],
                unknown_questions_json=a["unknown_questions"],
                outreach_draft=a["outreach_draft"],
                receipt_json=a["receipt"],
                idempotency_key=a["idempotency_key"],
                claims_verified=a["claims_verified"],
                verification_report_json=a["verification_report"],
                manual_confirmation_source=a["manual_confirmation_source"],
                submitted_at=_parse_iso(a.get("submitted_at")),
                notes=a["notes"],
            )
            db.add(new_app)
            db.flush()
            app_id_map[a["old_id"]] = new_app.id

        for art in bundle.get("artifacts", []):
            mapped_app = app_id_map.get(art["old_app_id"]) if art.get("old_app_id") else None
            fpath = restore_file("exports", art["file_name"])
            db.add(
                Artifact(
                    profile_id=profile.id,
                    application_id=mapped_app,
                    job_canonical_id=job_id_map.get(art["old_job_id"]) if art.get("old_job_id") else None,
                    artifact_type=art["artifact_type"],
                    file_path=fpath,
                    sha256=art["sha256"],
                    content_text=art["content_text"],
                    source_facts_json=art["source_facts"],
                    diff_from_master_json=art["diff_from_master"],
                    ats_readability_report_json=art["ats_readability_report"],
                )
            )

        db.flush()
        for artifact in db.query(Artifact).filter_by(profile_id=profile.id).order_by(Artifact.id):
            if artifact.application_id:
                app = db.get(Application, artifact.application_id)
                if artifact.artifact_type == "tailored_resume_pdf":
                    app.tailored_resume_artifact_id = artifact.id
                elif artifact.artifact_type == "cover_letter_pdf":
                    app.cover_letter_artifact_id = artifact.id

        for sa in bundle.get("submission_attempts", []):
            mapped_app = app_id_map.get(sa["old_app_id"])
            if mapped_app:
                db.add(
                    SubmissionAttempt(
                        application_id=mapped_app,
                        connector_key=sa["connector_key"],
                        submission_mode=sa["submission_mode"],
                        idempotency_key=sa["idempotency_key"],
                        attempt_status=sa["attempt_status"],
                        dry_run=sa["dry_run"],
                        target_url=sa["target_url"],
                        payload_hash=sa["payload_hash"],
                        external_reference=sa["external_reference"],
                        error_message=sa["error_message"],
                    )
                )

        for c in bundle.get("communications", []):
            db.add(
                Communication(
                    profile_id=profile.id,
                    application_id=app_id_map.get(c["old_app_id"]) if c.get("old_app_id") else None,
                    channel=c["channel"],
                    direction=c["direction"],
                    subject=c["subject"],
                    counterparty=c["counterparty"],
                    body_sanitized=c["body_sanitized"],
                    snippet=c["snippet"],
                    external_thread_id=c["external_thread_id"],
                    external_message_id=c["external_message_id"],
                    classification=c["classification"],
                    classification_confidence=c["classification_confidence"],
                    linkage_method=c["linkage_method"],
                    status=c["status"],
                )
            )

        for iv in bundle.get("interviews", []):
            mapped_app = app_id_map.get(iv["old_app_id"])
            if mapped_app:
                db.add(
                    Interview(
                        application_id=mapped_app,
                        round_name=iv["round_name"],
                        scheduled_at=_parse_iso(iv.get("scheduled_at")),
                        source_timezone=iv["source_timezone"],
                        scheduled_at_ist=iv["scheduled_at_ist"],
                        mode=iv["mode"],
                        is_practice=iv["is_practice"],
                        invite_status=iv["invite_status"],
                        calendar_event_id=iv["calendar_event_id"],
                        prep_brief_json=iv["prep_brief"],
                        mock_questions_json=iv["mock_questions"],
                        status=iv["status"],
                    )
                )

        for ans in bundle.get("saved_answers", []):
            db.add(
                SavedAnswer(
                    profile_id=profile.id,
                    question_key=ans["question_key"],
                    question_prompt=ans["question_prompt"],
                    answer_text=ans["answer_text"],
                    is_unknown=ans["is_unknown"],
                    sensitivity=ans["sensitivity"],
                    verified_by_user=ans["verified_by_user"],
                    expires_at=_parse_iso(ans.get("expires_at")),
                )
            )

        for feedback in bundle["feedback"]:
            db.add(Feedback(
                profile_id=profile.id, job_canonical_id=job_id_map[feedback["old_job_id"]],
                signal=feedback["signal"], reason=feedback["reason"], notes=feedback["notes"],
                expected_eligibility=feedback.get("expected_eligibility", ""),
            ))

        for briefing in bundle["briefings"]:
            highlights = briefing["highlights"]
            for match in highlights.get("top_matches", []):
                match["job_id"] = job_id_map[match["job_id"]]
            db.add(DailyBriefing(
                profile_id=profile.id, briefing_date=briefing["briefing_date"],
                status=briefing["status"], summary_text=briefing["summary_text"],
                highlights_json=highlights, partial_warnings_json=briefing["partial_warnings"],
                notified_job_ids_json=[job_id_map[i] for i in briefing["notified_job_ids"] if i in job_id_map],
            ))

        for oc in bundle.get("oauth_connections", []):
            db.add(
                OAuthConnection(
                    profile_id=profile.id,
                    provider=oc["provider"],
                    service=oc["service"],
                    account_email=oc["account_email"],
                    scope_mode=oc["scope_mode"],
                    scopes_json=oc["scopes"],
                    history_id=oc["history_id"],
                    status="paused",
                    sync_paused=True,
                )
            )

        files_restored = len(file_paths)
        op_state = bundle.get("operational_state") or {}
        sources_updated = 0
        budgets_restored = 0
        task_runs_restored = 0
        audit_events_restored = 0

        if isinstance(op_state, dict):
            src_by_key = {s.adapter_key: s for s in db.query(Source).all()}
            for src_data in op_state.get("sources", []) or []:
                key = str(src_data.get("adapter_key") or "")
                target_src = src_by_key.get(key)
                if target_src is None:
                    continue
                target_src.health_score = float(src_data.get("health_score", target_src.health_score))
                target_src.avg_latency_ms = int(src_data.get("avg_latency_ms", target_src.avg_latency_ms))
                target_src.yield_count = int(src_data.get("yield_count", target_src.yield_count))
                target_src.last_error = str(src_data.get("last_error") or "")[:500]
                if src_data.get("last_successful_run_at"):
                    target_src.last_successful_run_at = _parse_iso(src_data.get("last_successful_run_at"))
                sources_updated += 1

            existing_budgets = {(b.period_key, b.scope): b for b in db.query(Budget).all()}
            for b_data in op_state.get("budgets", []) or []:
                scope = str(b_data.get("scope") or "")
                period_key = str(b_data.get("period_key") or "")
                if not scope or not period_key:
                    continue
                row = existing_budgets.get((period_key, scope))
                max_safe_usd = min(float(b_data.get("limit_usd") or 0.0), float(settings.careeros_max_monthly_usd_budget))
                if row is not None:
                    row.used_calls = max(0, int(b_data.get("used_calls") or 0))
                    row.spent_usd = max(0.0, float(b_data.get("spent_usd") or 0.0))
                    if scope == "global_monthly":
                        row.limit_usd = max_safe_usd
                else:
                    db.add(
                        Budget(
                            period_key=period_key,
                            scope=scope,
                            limit_calls=max(0, int(b_data.get("limit_calls") or 0)),
                            used_calls=max(0, int(b_data.get("used_calls") or 0)),
                            limit_usd=max_safe_usd if scope == "global_monthly" else 0.0,
                            spent_usd=max(0.0, float(b_data.get("spent_usd") or 0.0)),
                            currency=str(b_data.get("currency") or "USD"),
                            unit_kind=str(b_data.get("unit_kind") or "mixed"),
                            resets_at=_parse_iso(b_data.get("resets_at")),
                        )
                    )
                budgets_restored += 1

            if op_state.get("task_runs") is not None:
                db.query(TaskRun).delete(synchronize_session=False)
                for tr_data in op_state.get("task_runs", []) or []:
                    st_val = str(tr_data.get("status") or "cancelled")
                    if st_val in {"running", "queued"}:
                        st_val = "cancelled"
                    db.add(
                        TaskRun(
                            task_type=str(tr_data.get("task_type") or "discovery_run"),
                            trigger=str(tr_data.get("trigger") or "restored"),
                            window_key=str(tr_data.get("window_key") or ""),
                            workflow_scope=str(tr_data.get("workflow_scope") or "all"),
                            status=st_val,
                            started_at=_parse_iso(tr_data.get("started_at")) or utcnow(),
                            finished_at=_parse_iso(tr_data.get("finished_at")),
                            summary_json=tr_data.get("summary_json") or {},
                            checkpoint_json=tr_data.get("checkpoint_json") or {},
                            error_message=str(tr_data.get("error_message") or "")[:500],
                        )
                    )
                    task_runs_restored += 1

            if op_state.get("audit_events") is not None:
                db.query(AuditEvent).delete(synchronize_session=False)
                for ev_data in op_state.get("audit_events", []) or []:
                    db.add(
                        AuditEvent(
                            event_type=str(ev_data.get("event_type") or "restored_event"),
                            actor=str(ev_data.get("actor") or "system"),
                            action=str(ev_data.get("action") or "restored"),
                            outcome=str(ev_data.get("outcome") or "info"),
                            entity_type=str(ev_data.get("entity_type") or ""),
                            entity_id=str(ev_data.get("entity_id") or ""),
                            details_json=redact_structure(ev_data.get("details_json") or {}),
                            created_at=_parse_iso(ev_data.get("created_at")) or utcnow(),
                        )
                    )
                    audit_events_restored += 1

        db.commit()
    except Exception:
        db.rollback()
        for path in created_files:
            path.unlink(missing_ok=True)
        raise

    if isinstance(op_state, dict):
        geo_data = op_state.get("geo_overrides")
        if isinstance(geo_data, dict):
            save_geo_overrides(
                profile.id,
                paused_search_cities=[
                    str(c) for c in (geo_data.get("paused_search_cities") or []) if isinstance(c, str)
                ],
                city_aliases={
                    str(k): [str(v) for v in vals if isinstance(v, str)]
                    for k, vals in (geo_data.get("city_aliases") or {}).items()
                    if isinstance(vals, list)
                },
            )
        flags_data = op_state.get("feature_flags")
        if isinstance(flags_data, dict):
            set_feature_flags(
                daily_decision_brief=flags_data.get("daily_decision_brief")
                if isinstance(flags_data.get("daily_decision_brief"), bool)
                else None,
                learning_loop=flags_data.get("learning_loop")
                if isinstance(flags_data.get("learning_loop"), bool)
                else None,
                interview_brief=flags_data.get("interview_brief")
                if isinstance(flags_data.get("interview_brief"), bool)
                else None,
            )

    log_audit_event(
        db,
        event_type="full_backup_restored",
        actor="user",
        action="restore_full_encrypted_backup",
        outcome="allowed",
        entity_type="profile",
        entity_id=str(profile.id),
        details={
            "files_restored": files_restored,
            "dry_run_default": True,
            "scheduler_paused": True,
            "credentials_excluded": True,
            "sources_updated": sources_updated,
            "budgets_restored": budgets_restored,
        },
    )
    return {
        "restored": True,
        "schema_version": "2.0",
        "profile_id": profile.id,
        "evidence_count": len(ev_list),
        "applications_restored": len(app_id_map),
        "files_restored": files_restored,
        "dry_run_default": True,
        "scheduler_paused": True,
        "approvals_invalidated": True,
        "operational_restored": {
            "credentials_excluded": True,
            "sources_updated": sources_updated,
            "budgets_restored": budgets_restored,
            "task_runs_restored": task_runs_restored,
            "audit_events_restored": audit_events_restored,
        },
    }
