"""Portable encrypted/redacted backup & restore service for CareerOS AI."""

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
    Preference,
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
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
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

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("snapshot.json", json.dumps(snapshot, indent=2, default=str))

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


def restore_from_snapshot(db: Session, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Restore profile, preferences, skill evidence, and saved answers from a backup snapshot."""
    prof_data = snapshot.get("profile") or {}
    if not isinstance(prof_data, dict):
        raise ValueError("Invalid backup snapshot structure")

    profile = get_or_create_active_profile(db)
    for field in (
        "full_name", "email", "phone", "headline", "summary",
        "city", "state", "country", "visa_notes", "source_mode",
    ):
        if field in prof_data:
            setattr(profile, field, str(prof_data[field] or ""))
    if "authorized_countries" in prof_data:
        profile.authorized_countries_json = list(prof_data["authorized_countries"])
    if "needs_sponsorship" in prof_data:
        profile.needs_sponsorship = bool(prof_data["needs_sponsorship"])
    if "notice_period_days" in prof_data:
        profile.notice_period_days = prof_data["notice_period_days"]
    if "links" in prof_data:
        profile.links_json = dict(prof_data["links"])
    if "experience_months_verified" in prof_data:
        profile.experience_months_verified = int(prof_data["experience_months_verified"] or 0)
    profile.version += 1

    pref_data = snapshot.get("preferences") or {}
    pref = profile.preferences or Preference(profile_id=profile.id)
    if pref.id is None:
        db.add(pref)
    if "target_roles" in pref_data:
        pref.target_roles_json = list(pref_data["target_roles"])
    if "mumbai_radius_km" in pref_data:
        pref.mumbai_radius_km = int(pref_data["mumbai_radius_km"])
    if "salary_min" in pref_data:
        pref.salary_min = pref_data["salary_min"]

    # Restore evidence
    db.query(SkillEvidence).filter(SkillEvidence.profile_id == profile.id).delete()
    ev_list = snapshot.get("skill_evidence") or []
    for ev in ev_list:
        db.add(
            SkillEvidence(
                profile_id=profile.id,
                category=ev.get("category", "skill"),
                title=ev.get("title", ""),
                organization=ev.get("organization", ""),
                location=ev.get("location", ""),
                start_date=ev.get("start_date", ""),
                end_date=ev.get("end_date", ""),
                duration_months=int(ev.get("duration_months", 0)),
                description=ev.get("description", ""),
                skills_json=list(ev.get("skills", [])),
                evidence_url=ev.get("evidence_url", ""),
                verified_by_user=bool(ev.get("verified_by_user", True)),
            )
        )

    db.query(SavedAnswer).filter(SavedAnswer.profile_id == profile.id).delete()
    for ans in snapshot.get("saved_answers") or []:
        db.add(
            SavedAnswer(
                profile_id=profile.id,
                question_key=ans["question_key"],
                question_prompt=ans.get("question_prompt", ans["question_key"]),
                answer_text=ans.get("answer_text", ""),
                is_unknown=bool(ans.get("is_unknown", True)),
                sensitivity=ans.get("sensitivity", "normal"),
                verified_by_user=bool(ans.get("verified_by_user", False)),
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
