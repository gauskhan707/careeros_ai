"""Portable profile snapshot. Treat the downloaded JSON as private."""

from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from careeros.config import get_settings
from careeros.db.models import (
    Application,
    DailyBriefing,
    JobCanonical,
    SavedAnswer,
    SkillEvidence,
    Source,
)
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile


def create_backup_archive(db: Session) -> dict[str, Any]:
    """Export portable JSON + ZIP backup archive inside data/backups/."""
    settings = get_settings()
    settings.ensure_directories()
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    zip_path = settings.backups_dir / f"careeros_backup_{ts}.zip"

    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    evidences = db.query(SkillEvidence).filter(SkillEvidence.profile_id == profile.id).all()
    saved_answers = db.query(SavedAnswer).filter(SavedAnswer.profile_id == profile.id).all()
    jobs = db.query(JobCanonical).all()
    apps = db.query(Application).filter(Application.profile_id == profile.id).all()
    sources = db.query(Source).all()
    briefings = db.query(DailyBriefing).filter(DailyBriefing.profile_id == profile.id).all()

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
            "links": profile.links_json,
            "experience_months_verified": profile.experience_months_verified,
            "source_mode": profile.source_mode,
        },
        "preferences": {
            "target_roles": pref.target_roles_json if pref else [],
            "role_synonyms": pref.role_synonyms_json if pref else [],
            "mumbai_radius_km": pref.mumbai_radius_km if pref else 45,
            "salary_min": pref.salary_min if pref else None,
            "salary_currency": pref.salary_currency if pref else "INR",
            "timezone": pref.timezone if pref else "Asia/Kolkata",
        },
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

    from careeros.services.profile_service import get_active_profile_out
    from careeros.security.crypto import encrypt_secret

    snapshot["preferences"] = get_active_profile_out(db).preferences.model_dump(mode="json")
    snapshot["profile"]["available_from"] = profile.available_from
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


def read_archive(payload: bytes) -> dict:
    """Read authenticated server snapshots without extracting any filesystem paths."""
    from io import BytesIO
    from careeros.security.crypto import decrypt_secret

    with zipfile.ZipFile(BytesIO(payload)) as archive:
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
    from careeros.schemas import ProfileUpdateIn, PreferenceUpdateIn, SkillEvidenceIn
    from careeros.services.profile_service import _apply_preference_update, _replace_skill_evidence
    from careeros.db.models import Approval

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
    from careeros.services.profile_service import clear_assessments

    clear_assessments(db, profile.id)
    profile.version += 1
    profile.confirmed_by_user_at = None
    profile.source_mode = (
        "sample_fixture" if snapshot["profile"].get("source_mode") == "sample_fixture" else "live"
    )
    prefs.scheduler_enabled = profile.preferences.scheduler_enabled
    prefs.dry_run_default = True
    _apply_preference_update(profile.preferences, prefs)
    _replace_skill_evidence(db, profile.id, ev_list)
    db.query(Approval).filter(
        Approval.profile_id == profile.id, Approval.status.in_(["pending", "approved"])
    ).update({"status": "invalidated"})
    db.query(SavedAnswer).filter_by(profile_id=profile.id).delete()
    seen = set()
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
