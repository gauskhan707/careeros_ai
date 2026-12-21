"""Persistent career profile, resume upload/confirmation, sample fixture, export, and deletion."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from careeros.config import get_settings
from careeros.db.models import (
    DEFAULT_EXCLUDED_TITLE_KEYWORDS,
    DEFAULT_GEO_PRIORITY_TIERS,
    DEFAULT_MATCH_WEIGHTS,
    DS_ML_MATCH_WEIGHTS,
    RELATED_ROLE_OPTIONS,
    Application,
    Artifact,
    Approval,
    Employer,
    JobCanonical,
    JobSourceEvidence,
    Preference,
    Profile,
    ResumeVersion,
    SavedAnswer,
    SearchGeography,
    SkillEvidence,
    Source,
    utcnow,
)
from careeros.schemas import (
    ConfirmResumeFactsIn,
    PreferenceUpdateIn,
    ProfileOut,
    ProfileUpdateIn,
    SkillEvidenceIn,
)
from careeros.security.sanitizer import validate_upload_file
from careeros.services.audit_service import log_audit_event
from careeros.services.document_store import keep_documents
from careeros.services.resume_parser import extract_text_from_resume, parse_resume_facts


def _geo_overrides_path(profile_id: int) -> Path:
    return get_settings().data_dir / f".geo_overrides_p{profile_id}.json"


def get_geo_overrides(profile_id: int, db: Session | None = None) -> dict[str, Any]:
    """Keep local file compatibility. Hosted searches read the database on each run."""
    if db is not None and db.get_bind().dialect.name == "postgresql":
        row = db.get(SearchGeography, profile_id)
        return row.overrides if row else {"paused_search_cities": [], "city_aliases": {}}
    path = _geo_overrides_path(profile_id)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            paused = [str(x) for x in raw.get("paused_search_cities", []) if isinstance(x, str)]
            aliases = {
                str(k): [str(v) for v in vals if isinstance(v, str)]
                for k, vals in (raw.get("city_aliases") or {}).items()
                if isinstance(vals, list)
            }
            return {"paused_search_cities": paused, "city_aliases": aliases}
    return {"paused_search_cities": [], "city_aliases": {}}


def save_geo_overrides(
    profile_id: int,
    *,
    db: Session,
    paused_search_cities: list[str],
    city_aliases: dict[str, list[str]],
) -> None:
    """Persist pauses and aliases alongside the profile."""
    settings = get_settings()
    settings.ensure_directories()
    payload = {
        "paused_search_cities": list(dict.fromkeys(paused_search_cities)),
        "city_aliases": {k: list(dict.fromkeys(v)) for k, v in city_aliases.items() if v},
    }
    if db.get_bind().dialect.name == "postgresql":
        db.merge(SearchGeography(profile_id=profile_id, overrides=payload))
        db.flush()
    else:
        _geo_overrides_path(profile_id).write_text(json.dumps(payload), encoding="utf-8")


def _serialize_profile(db: Session, profile: Profile) -> ProfileOut:
    pref = profile.preferences
    if pref is None:
        pref = Preference(profile_id=profile.id)
        db.add(pref)
        db.commit()
        db.refresh(pref)
    geo_ovr = get_geo_overrides(profile.id, db)

    evidences = (
        db.query(SkillEvidence)
        .filter(SkillEvidence.profile_id == profile.id)
        .order_by(SkillEvidence.category.asc(), SkillEvidence.id.asc())
        .all()
    )
    resumes = (
        db.query(ResumeVersion)
        .filter(ResumeVersion.profile_id == profile.id)
        .order_by(ResumeVersion.version_number.desc(), ResumeVersion.id.desc())
        .all()
    )

    return ProfileOut(
        id=profile.id,
        version=profile.version,
        is_active=profile.is_active,
        full_name=profile.full_name,
        email=profile.email,
        phone=profile.phone,
        headline=profile.headline,
        summary=profile.summary,
        city=profile.city,
        state=profile.state,
        country=profile.country,
        authorized_countries=profile.authorized_countries_json,
        needs_sponsorship=profile.needs_sponsorship,
        visa_notes=profile.visa_notes,
        notice_period_days=profile.notice_period_days,
        available_from=profile.available_from,
        links=profile.links_json,
        experience_months_verified=profile.experience_months_verified,
        source_mode=profile.source_mode,
        confirmed_by_user_at=profile.confirmed_by_user_at,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
        preferences={
            "id": pref.id,
            "profile_id": pref.profile_id,
            "target_roles": pref.target_roles_json,
            "related_roles": pref.related_roles_json,
            "available_related_roles": list(RELATED_ROLE_OPTIONS),
            "role_synonyms": pref.role_synonyms_json,
            "experience_min_years": pref.experience_min_years,
            "experience_max_years": pref.experience_max_years,
            "include_stretch_roles": pref.include_stretch_roles,
            "employment_types": pref.employment_types_json,
            "excluded_title_keywords": pref.excluded_title_keywords_json,
            "work_modes": pref.work_modes_json,
            "geo_priority_tiers": pref.geo_priority_tiers_json,
            "search_cities": pref.search_cities_json,
            "paused_search_cities": geo_ovr["paused_search_cities"],
            "city_aliases": geo_ovr["city_aliases"],
            "mumbai_radius_km": pref.mumbai_radius_km,
            "salary_min": pref.salary_min,
            "salary_max": pref.salary_max,
            "salary_currency": pref.salary_currency,
            "salary_period": pref.salary_period,
            "scoring_preset": pref.scoring_preset,
            "weights": pref.weights_json,
            "cron_discovery": pref.cron_discovery,
            "cron_briefing": pref.cron_briefing,
            "timezone": pref.timezone,
            "scheduler_enabled": pref.scheduler_enabled,
            "notifications_enabled": pref.notifications_enabled,
            "missed_run_policy": pref.missed_run_policy,
            "dry_run_default": pref.dry_run_default,
        },
        skill_evidence=[
            {
                "id": e.id,
                "profile_id": e.profile_id,
                "resume_version_id": e.resume_version_id,
                "category": e.category,
                "title": e.title,
                "organization": e.organization,
                "location": e.location,
                "start_date": e.start_date,
                "end_date": e.end_date,
                "is_current": e.is_current,
                "duration_months": e.duration_months,
                "description": e.description,
                "skills": e.skills_json,
                "evidence_url": e.evidence_url,
                "verified_by_user": e.verified_by_user,
                "created_at": e.created_at,
            }
            for e in evidences
        ],
        resumes=[
            {
                "id": r.id,
                "profile_id": r.profile_id,
                "version_number": r.version_number,
                "label": r.label,
                "is_master": r.is_master,
                "original_filename": r.original_filename,
                "file_hash_sha256": r.file_hash_sha256,
                "mime_type": r.mime_type,
                "status": r.status,
                "parsed_facts": r.parsed_facts_json,
                "confirmed_facts": r.confirmed_facts_json,
                "created_at": r.created_at,
            }
            for r in resumes
        ],
    )


def get_or_create_active_profile(db: Session) -> Profile:
    profile = (
        db.query(Profile).filter(Profile.is_active.is_(True)).order_by(Profile.id.asc()).first()
    )
    if profile is not None:
        return profile

    profile = Profile(
        version=1,
        is_active=True,
        country="India",
        authorized_countries_json=[],
        needs_sponsorship=True,
        source_mode="live",
    )
    db.add(profile)
    db.flush()
    pref = Preference(
        profile_id=profile.id,
        cron_discovery=get_settings().careeros_discovery_cron,
        cron_briefing=get_settings().careeros_briefing_cron,
        geo_priority_tiers_json=list(DEFAULT_GEO_PRIORITY_TIERS),
        scoring_preset="ds_ml_preset",
        weights_json=dict(DS_ML_MATCH_WEIGHTS),
    )
    db.add(pref)
    db.commit()
    db.refresh(profile)
    return profile


def get_active_profile_out(db: Session) -> ProfileOut:
    profile = get_or_create_active_profile(db)
    return _serialize_profile(db, profile)


def _apply_preference_update(db: Session, pref: Preference, upd: PreferenceUpdateIn) -> None:
    if upd.target_roles is not None:
        pref.target_roles_json = upd.target_roles
    if upd.related_roles is not None:
        pref.related_roles_json = upd.related_roles
    if upd.role_synonyms is not None:
        pref.role_synonyms_json = upd.role_synonyms
    if upd.experience_min_years is not None:
        pref.experience_min_years = upd.experience_min_years
    if upd.experience_max_years is not None:
        pref.experience_max_years = upd.experience_max_years
    if upd.include_stretch_roles is not None:
        pref.include_stretch_roles = upd.include_stretch_roles
    if upd.employment_types is not None:
        pref.employment_types_json = upd.employment_types
    if upd.excluded_title_keywords is not None:
        pref.excluded_title_keywords_json = upd.excluded_title_keywords
    if upd.work_modes is not None:
        pref.work_modes_json = upd.work_modes
    if upd.geo_priority_tiers is not None:
        pref.geo_priority_tiers_json = [g.model_dump() for g in upd.geo_priority_tiers]
    if upd.search_cities is not None:
        pref.search_cities_json = upd.search_cities
    if upd.paused_search_cities is not None or upd.city_aliases is not None or upd.search_cities is not None:
        current_ovr = get_geo_overrides(pref.profile_id, db)
        paused = (
            list(upd.paused_search_cities)
            if upd.paused_search_cities is not None
            else current_ovr["paused_search_cities"]
        )
        if upd.search_cities is not None:
            active_set = set(pref.search_cities_json or [])
            paused = [c for c in paused if c in active_set]
        aliases = (
            dict(upd.city_aliases)
            if upd.city_aliases is not None
            else current_ovr["city_aliases"]
        )
        save_geo_overrides(pref.profile_id, db=db, paused_search_cities=paused, city_aliases=aliases)
    if upd.mumbai_radius_km is not None:
        pref.mumbai_radius_km = upd.mumbai_radius_km
    if "salary_min" in upd.model_fields_set:
        pref.salary_min = upd.salary_min
    if "salary_max" in upd.model_fields_set:
        pref.salary_max = upd.salary_max
    if upd.salary_currency is not None:
        pref.salary_currency = upd.salary_currency
    if upd.salary_period is not None:
        pref.salary_period = upd.salary_period
    if upd.scoring_preset is not None:
        pref.scoring_preset = upd.scoring_preset
        if upd.weights is None:
            pref.weights_json = dict(
                DS_ML_MATCH_WEIGHTS
                if upd.scoring_preset == "ds_ml_preset"
                else DEFAULT_MATCH_WEIGHTS
            )
    if upd.weights is not None:
        pref.weights_json = upd.weights
    if upd.cron_discovery is not None:
        pref.cron_discovery = upd.cron_discovery
    if upd.cron_briefing is not None:
        pref.cron_briefing = upd.cron_briefing
    if upd.timezone is not None:
        pref.timezone = upd.timezone
    if upd.scheduler_enabled is not None:
        pref.scheduler_enabled = upd.scheduler_enabled
    if upd.notifications_enabled is not None:
        pref.notifications_enabled = upd.notifications_enabled
    if upd.missed_run_policy is not None:
        pref.missed_run_policy = upd.missed_run_policy
    if upd.dry_run_default is not None:
        pref.dry_run_default = upd.dry_run_default


def _replace_skill_evidence(
    db: Session,
    profile_id: int,
    items: list[SkillEvidenceIn],
    resume_version_id: int | None = None,
) -> None:
    db.query(SkillEvidence).filter(SkillEvidence.profile_id == profile_id).delete()
    for item in items:
        db.add(
            SkillEvidence(
                profile_id=profile_id,
                resume_version_id=resume_version_id,
                category=item.category,
                title=item.title,
                organization=item.organization,
                location=item.location,
                start_date=item.start_date,
                end_date=item.end_date,
                is_current=item.is_current,
                duration_months=item.duration_months,
                description=item.description,
                skills_json=list(dict.fromkeys(s.strip() for s in item.skills if s.strip())),
                evidence_url=item.evidence_url,
                verified_by_user=item.verified_by_user,
            )
        )


def _employment_months(evidence: list[SkillEvidence]) -> int:
    """Count only confirmed employment. Use declared duration for undated work."""
    from careeros.services.resume_parser import _parse_month_year

    today = utcnow()
    seen = set()
    declared = 0
    for item in evidence:
        if item.category != "employment" or not item.verified_by_user or not item.title.strip():
            continue
        start = _parse_month_year(item.start_date or "")
        end = _parse_month_year(item.end_date or "")
        if start and end:
            seen.update(
                range(
                    12 * start[0] + start[1],
                    min(12 * end[0] + end[1], 12 * today.year + today.month) + 1,
                )
            )
        else:
            declared += item.duration_months
    return len(seen) + declared


def clear_assessments(db: Session, profile_id: int):
    from careeros.db.models import EligibilityAssessment, MatchAssessment

    db.query(MatchAssessment).filter_by(profile_id=profile_id).delete()
    db.query(EligibilityAssessment).filter_by(profile_id=profile_id).delete()


def update_profile(
    db: Session, payload: ProfileUpdateIn, resume_id: int | None = None
) -> ProfileOut:
    profile = get_or_create_active_profile(db)

    simple_fields = [
        "full_name",
        "email",
        "phone",
        "headline",
        "summary",
        "city",
        "state",
        "country",
        "needs_sponsorship",
        "visa_notes",
        "notice_period_days",
        "available_from",
        "experience_months_verified",
    ]
    for field in simple_fields:
        val = getattr(payload, field)
        if val is not None or (field == "notice_period_days" and field in payload.model_fields_set):
            setattr(profile, field, val)
    if payload.authorized_countries is not None:
        profile.authorized_countries_json = payload.authorized_countries
    if payload.links is not None:
        profile.links_json = payload.links

    if payload.preferences is not None:
        pref = profile.preferences or Preference(profile_id=profile.id)
        if pref.id is None:
            db.add(pref)
        _apply_preference_update(db, pref, payload.preferences)

    if payload.skill_evidence is not None:
        _replace_skill_evidence(db, profile.id, payload.skill_evidence, resume_id)

    db.flush()
    if payload.confirm and profile.experience_months_verified:
        entries = db.query(SkillEvidence).filter_by(profile_id=profile.id).all()
        if profile.experience_months_verified > _employment_months(entries):
            raise ValueError(
                "Verified months exceed employment evidence. Add employment dates or duration. Exclude projects and internships."
            )
    clear_assessments(db, profile.id)
    profile.version += 1
    if payload.confirm:
        profile.confirmed_by_user_at = utcnow()
    elif payload.model_fields_set - {"preferences", "confirm"}:
        profile.confirmed_by_user_at = None
    db.query(Approval).filter(
        Approval.profile_id == profile.id, Approval.status.in_(["pending", "approved"])
    ).update({"status": "invalidated"})
    db.commit()
    db.refresh(profile)
    log_audit_event(
        db,
        event_type="profile_updated",
        actor="user",
        action="update_profile",
        outcome="allowed",
        entity_type="profile",
        entity_id=str(profile.id),
        details={"version": profile.version, "confirmed": payload.confirm},
    )
    return _serialize_profile(db, profile)


def upload_and_parse_resume(
    db: Session,
    *,
    filename: str,
    content: bytes,
    mime_type: str,
    label: str = "Master Resume",
) -> ResumeVersion:
    """Validate uploaded resume, store safely under UUID filename, extract & structure facts."""
    ext = validate_upload_file(filename, content)
    settings = get_settings()
    settings.ensure_directories()

    profile = get_or_create_active_profile(db)
    file_hash = hashlib.sha256(content).hexdigest()
    safe_name = f"{uuid.uuid4().hex}{ext}"
    dest_path = settings.uploads_dir / safe_name

    raw_text = extract_text_from_resume(ext, content)
    if not raw_text.strip() or len(raw_text) > 200000:
        raise ValueError("Empty or too large")
    parsed_facts = parse_resume_facts(raw_text)
    if profile.confirmed_by_user_at is not None:
        parsed_contact = parsed_facts.get("contact", {})
        p_name = str(parsed_contact.get("full_name") or "").strip()
        p_email = str(parsed_contact.get("email") or "").strip().lower()
        cur_name = profile.full_name.strip()
        cur_email = profile.email.strip().lower()
        name_differs = bool(
            p_name
            and cur_name
            and p_name.lower() not in cur_name.lower()
            and cur_name.lower() not in p_name.lower()
        )
        email_differs = bool(p_email and cur_email and p_email != cur_email)
        if name_differs or email_differs:
            parsed_facts["identity_conflict"] = True
            warnings = list(parsed_facts.get("conflict_warnings") or [])
            warnings.append(
                f"Identity mismatch with existing confirmed profile '{cur_name} <{cur_email}>': "
                f"uploaded résumé lists '{p_name or 'Unknown'} <{p_email or 'no email'}>'. "
                "Verify before confirming replacement."
            )
            parsed_facts["conflict_warnings"] = warnings
    dest_path.write_bytes(content)

    existing_count = db.query(ResumeVersion).filter(ResumeVersion.profile_id == profile.id).count()
    db.query(ResumeVersion).filter(ResumeVersion.profile_id == profile.id).update(
        {"is_master": False}
    )

    rv = ResumeVersion(
        profile_id=profile.id,
        version_number=existing_count + 1,
        label=label,
        is_master=True,
        original_filename=Path(filename).name[:255],
        file_hash_sha256=file_hash,
        mime_type=mime_type or "application/octet-stream",
        stored_path=str(dest_path),
        raw_text=raw_text,
        parsed_facts_json=parsed_facts,
        confirmed_facts_json={},
        status="parsed",
    )
    db.add(rv)
    keep_documents(db, rv)
    db.commit()
    db.refresh(rv)

    log_audit_event(
        db,
        event_type="resume_uploaded",
        actor="user",
        action="upload_and_parse_resume",
        outcome="allowed",
        entity_type="resume_version",
        entity_id=str(rv.id),
        details={
            "ext": ext,
            "sha256": file_hash,
            "injection_flags": parsed_facts.get("injection_flags", []),
        },
    )
    return rv


def confirm_resume_facts(db: Session, payload: ConfirmResumeFactsIn) -> ProfileOut:
    """Confirm extracted resume facts into persistent profile and separated skill evidence."""
    profile = get_or_create_active_profile(db)
    rv = db.get(ResumeVersion, payload.resume_version_id)
    if rv is None or rv.profile_id != profile.id:
        raise ValueError("ResumeVersion not found for active profile")

    update_payload = payload.profile.model_copy(
        update={
            "confirm": True,
            "skill_evidence": payload.skill_evidence,
            "preferences": payload.preferences,
        }
    )
    rv.confirmed_facts_json = {
        "profile": payload.profile.model_dump(exclude_none=True),
        "skill_evidence": [s.model_dump() for s in payload.skill_evidence],
    }
    rv.status = "confirmed"
    profile.source_mode = "live"
    return update_profile(db, update_payload, rv.id)


def seed_sample_profile_and_demo_jobs(db: Session) -> dict[str, Any]:
    """Seed a synthetic 6-month-experience sample profile & clearly labeled is_demo=True jobs."""
    profile = get_or_create_active_profile(db)
    profile.full_name = "Aarav Sharma (Sample Fixture — 6M Scenario)"
    profile.email = "sample.candidate@example.invalid"
    profile.phone = "+91-90000-00000"
    profile.headline = "Junior AI & Data Science Engineer (6 Months Employment Experience)"
    profile.summary = (
        "Synthetic test fixture representing a 6-month early-career candidate in India "
        "with hands-on RAG, Python, FastAPI, SQL, and scikit-learn project evidence."
    )
    profile.city = "Navi Mumbai"
    profile.state = "Maharashtra"
    profile.country = "India"
    profile.authorized_countries_json = ["India"]
    profile.needs_sponsorship = True
    profile.visa_notes = (
        "Authorized in India; requires visa sponsorship for international relocation."
    )
    profile.notice_period_days = 15
    profile.available_from = "2027-01-01"
    profile.links_json = {
        "github": "https://github.com/sample-aarav-ai",
        "portfolio": "https://sample-aarav.example.invalid",
    }
    profile.experience_months_verified = 6
    profile.source_mode = "sample_fixture"
    profile.confirmed_by_user_at = utcnow()
    profile.version += 1

    if profile.preferences is None:
        profile.preferences = Preference(profile_id=profile.id)
        db.add(profile.preferences)
    profile.preferences.salary_min = 600000
    profile.preferences.salary_max = 1200000
    profile.preferences.salary_currency = "INR"
    profile.preferences.salary_period = "annual"
    profile.preferences.experience_min_years = 0.0
    profile.preferences.experience_max_years = 2.0
    profile.preferences.target_roles_json = ["Data Scientist", "ML Engineer"]
    profile.preferences.related_roles_json = [
        "AI Engineer",
        "Generative AI / LLM / RAG Engineer",
    ]
    profile.preferences.employment_types_json = ["full_time"]
    profile.preferences.excluded_title_keywords_json = list(DEFAULT_EXCLUDED_TITLE_KEYWORDS)
    profile.preferences.scoring_preset = "ds_ml_preset"
    profile.preferences.weights_json = dict(DS_ML_MATCH_WEIGHTS)

    # Strictly separate employment (6m), internship (3m), projects, education
    sample_evidence = [
        SkillEvidenceIn(
            category="employment",
            title="Junior Data Science Engineer",
            organization="Sample Analytics Pvt Ltd",
            location="Mumbai, India",
            start_date="Jun 2026",
            end_date="Dec 2026",
            is_current=True,
            duration_months=6,
            description="Built Python ETL pipelines, SQL dashboards, and FastAPI RAG retrieval prototypes.",
            skills=["Python", "SQL", "FastAPI", "RAG", "Scikit-Learn", "PostgreSQL"],
            verified_by_user=True,
        ),
        SkillEvidenceIn(
            category="internship",
            title="Machine Learning Intern",
            organization="Sample Cloud Labs",
            location="Remote India",
            start_date="Jan 2026",
            end_date="Mar 2026",
            is_current=False,
            duration_months=3,
            description="Trained churn classification baselines with pandas and scikit-learn.",
            skills=["Python", "Pandas", "Scikit-Learn"],
            verified_by_user=True,
        ),
        SkillEvidenceIn(
            category="project",
            title="DocuMind Local RAG Assistant",
            organization="Open Source Portfolio",
            location="GitHub",
            start_date="2026",
            end_date="2026",
            duration_months=2,
            description="Built hybrid BM25 + dense vector RAG pipeline with FastAPI and evaluation harness.",
            skills=["Python", "RAG", "LLM", "FastAPI", "FAISS"],
            evidence_url="https://github.com/sample-aarav-ai/documind-rag",
            verified_by_user=True,
        ),
        SkillEvidenceIn(
            category="education",
            title="B.Tech in Computer Science & Engineering",
            organization="Mumbai Technological Institute (Sample)",
            location="Mumbai, India",
            start_date="2021",
            end_date="2025",
            duration_months=48,
            description="Coursework in Machine Learning, DBMS, Statistics, Distributed Systems.",
            skills=["Statistics", "SQL", "Python"],
            verified_by_user=True,
        ),
    ]
    _replace_skill_evidence(db, profile.id, sample_evidence)

    # Ensure demo Source exists
    demo_src = db.query(Source).filter(Source.adapter_key == "demo_fixtures").first()
    if demo_src is None:
        demo_src = Source(
            name="Demo Sample Fixtures",
            adapter_key="demo_fixtures",
            category="demo_fixture",
            base_url="https://demo.careeros.invalid",
            regions_json=["IN", "GLOBAL"],
            capabilities_json=["demo_only"],
            access_method="fixture",
            status="active",
            requires_credentials=False,
            credentials_configured=True,
            cost_per_call_usd=0.0,
            terms_notes="Clearly labeled local sample fixtures for onboarding and offline testing.",
            approved_by_user=True,
        )
        db.add(demo_src)
        db.flush()

    now = utcnow()
    demo_jobs = [
        {
            "fingerprint": "demo-tier1-remote-india-genai",
            "employer": "Sarvam Demo AI Labs",
            "title": "Junior Generative AI & RAG Engineer",
            "family": "genai_engineer",
            "req_id": "DEMO-IN-001",
            "url": "https://demo.careeros.invalid/jobs/DEMO-IN-001",
            "location": "Remote (India)",
            "city": "",
            "state": "",
            "country": "India",
            "geo_tier": 1,
            "work_mode": "remote",
            "remote_scope": "india_remote",
            "remote_text": "Explicitly remote across India (IST).",
            "emp_type": "full_time",
            "exp_min": 0.0,
            "exp_max": 2.0,
            "exp_strict": False,
            "sal_min": 800000,
            "sal_max": 1200000,
            "sal_curr": "INR",
            "sal_per": "annual",
            "sal_known": True,
            "req_skills": ["Python", "RAG", "LLM", "FastAPI", "SQL"],
            "pref_skills": ["Docker", "PostgreSQL"],
            "desc": "[DEMO FIXTURE] Seeking a Junior GenAI Engineer (0-2 years experience) to build RAG pipelines in Python and FastAPI. Work remotely from anywhere in India.",
        },
        {
            "fingerprint": "demo-tier2-intl-remote-india-eligible",
            "employer": "Global OpenML Demo Co",
            "title": "Associate Machine Learning Engineer",
            "family": "ml_engineer",
            "req_id": "DEMO-REM-002",
            "url": "https://demo.careeros.invalid/jobs/DEMO-REM-002",
            "location": "Remote (Worldwide — India Eligible)",
            "city": "",
            "state": "",
            "country": "Worldwide",
            "geo_tier": 2,
            "work_mode": "remote",
            "remote_scope": "global_remote_india_eligible",
            "remote_text": "Open worldwide via EOR including India.",
            "emp_type": "full_time",
            "exp_min": 0.5,
            "exp_max": 2.0,
            "exp_strict": False,
            "sal_min": 30000,
            "sal_max": 45000,
            "sal_curr": "USD",
            "sal_per": "annual",
            "sal_known": True,
            "req_skills": ["Python", "Scikit-Learn", "SQL", "Pandas"],
            "pref_skills": ["PyTorch"],
            "desc": "[DEMO FIXTURE] Remote worldwide (India eligible via EOR). Looking for 0.5-2 years ML experience with Python, scikit-learn, and SQL.",
        },
        {
            "fingerprint": "demo-us-only-remote-ineligible",
            "employer": "US Payroll Analytics Demo",
            "title": "Data Scientist (Remote)",
            "family": "data_scientist",
            "req_id": "DEMO-US-003",
            "url": "https://demo.careeros.invalid/jobs/DEMO-US-003",
            "location": "Remote (US Only)",
            "city": "",
            "state": "",
            "country": "United States",
            "geo_tier": 2,
            "work_mode": "remote",
            "remote_scope": "country_restricted",
            "remote_text": "Must reside and be work-authorized in the United States.",
            "emp_type": "full_time",
            "exp_min": 0.0,
            "exp_max": 2.0,
            "exp_strict": True,
            "sal_min": None,
            "sal_max": None,
            "sal_curr": "",
            "sal_per": "",
            "sal_known": False,
            "req_skills": ["Python", "SQL", "Statistics"],
            "pref_skills": [],
            "desc": "[DEMO FIXTURE] Remote within the United States only. Candidates must be authorized to work in the US without sponsorship.",
        },
        {
            "fingerprint": "demo-tier3-mumbai-analyst",
            "employer": "FinEdge Mumbai Demo",
            "title": "Junior Data Analyst",
            "family": "data_analyst",
            "req_id": "DEMO-MUM-004",
            "url": "https://demo.careeros.invalid/jobs/DEMO-MUM-004",
            "location": "Navi Mumbai, Maharashtra, India",
            "city": "Navi Mumbai",
            "state": "Maharashtra",
            "country": "India",
            "geo_tier": 3,
            "work_mode": "hybrid",
            "remote_scope": "not_remote",
            "remote_text": "Hybrid 3 days/week in Navi Mumbai.",
            "emp_type": "full_time",
            "exp_min": 0.0,
            "exp_max": 1.5,
            "exp_strict": False,
            "sal_min": 650000,
            "sal_max": 900000,
            "sal_curr": "INR",
            "sal_per": "annual",
            "sal_known": True,
            "req_skills": ["SQL", "Python", "Pandas"],
            "pref_skills": ["Power BI"],
            "desc": "[DEMO FIXTURE] Hybrid in Navi Mumbai. 0-1.5 years experience analyzing risk datasets with SQL and Python.",
        },
        {
            "fingerprint": "demo-tier6-bangalore-strict-senior",
            "employer": "Enterprise AI Bengaluru Demo",
            "title": "Senior Staff ML Engineer",
            "family": "ml_engineer",
            "req_id": "DEMO-BLR-005",
            "url": "https://demo.careeros.invalid/jobs/DEMO-BLR-005",
            "location": "Bengaluru, Karnataka, India",
            "city": "Bengaluru",
            "state": "Karnataka",
            "country": "India",
            "geo_tier": 6,
            "work_mode": "onsite",
            "remote_scope": "not_remote",
            "remote_text": "",
            "emp_type": "full_time",
            "exp_min": 5.0,
            "exp_max": 9.0,
            "exp_strict": True,
            "sal_min": None,
            "sal_max": None,
            "sal_curr": "",
            "sal_per": "",
            "sal_known": False,
            "req_skills": ["Python", "PyTorch", "Kubernetes", "AWS"],
            "pref_skills": [],
            "desc": "[DEMO FIXTURE] Minimum 5+ years of production ML engineering experience required (non-negotiable).",
        },
        {
            "fingerprint": "demo-tier4-pune-stretch",
            "employer": "Pune AI Studio Demo",
            "title": "AI Engineer (Flexible / Stretch)",
            "family": "ai_engineer",
            "req_id": "DEMO-PNQ-006",
            "url": "https://demo.careeros.invalid/jobs/DEMO-PNQ-006",
            "location": "Pune, Maharashtra, India",
            "city": "Pune",
            "state": "Maharashtra",
            "country": "India",
            "geo_tier": 4,
            "work_mode": "hybrid",
            "remote_scope": "not_remote",
            "remote_text": "",
            "emp_type": "full_time",
            "exp_min": 1.0,
            "exp_max": 3.0,
            "exp_strict": False,
            "sal_min": None,
            "sal_max": None,
            "sal_curr": "",
            "sal_per": "",
            "sal_known": False,
            "req_skills": ["Python", "LLM", "RAG", "FastAPI"],
            "pref_skills": ["Docker"],
            "desc": "[DEMO FIXTURE] 1-3 years preferred, strong portfolio projects in RAG/LLM systems welcomed for early-career candidates.",
        },
    ]

    seeded_jobs = 0
    for item in demo_jobs:
        emp_slug = item["employer"].lower().replace(" ", "-")
        emp = db.query(Employer).filter(Employer.normalized_slug == emp_slug).first()
        if emp is None:
            emp = Employer(
                canonical_name=item["employer"], normalized_slug=emp_slug, india_presence=True
            )
            db.add(emp)
            db.flush()

        existing = (
            db.query(JobCanonical)
            .filter(JobCanonical.dedup_fingerprint == item["fingerprint"])
            .first()
        )
        if existing is None:
            jc = JobCanonical(
                employer_id=emp.id,
                employer_name=item["employer"],
                canonical_title=item["title"],
                normalized_role_family=item["family"],
                requisition_id=item["req_id"],
                canonical_url=item["url"],
                official_apply_url=item["url"],
                location_raw=item["location"],
                city=item["city"],
                state=item["state"],
                country=item["country"],
                geo_tier=item["geo_tier"],
                work_mode=item["work_mode"],
                remote_scope=item["remote_scope"],
                remote_restrictions_text=item["remote_text"],
                employment_type=item["emp_type"],
                experience_min_years=item["exp_min"],
                experience_max_years=item["exp_max"],
                experience_strict=item["exp_strict"],
                salary_min=item["sal_min"],
                salary_max=item["sal_max"],
                salary_currency=item["sal_curr"],
                salary_period=item["sal_per"],
                salary_known=item["sal_known"],
                required_skills_json=item["req_skills"],
                preferred_skills_json=item["pref_skills"],
                description_text=item["desc"],
                description_sanitized=item["desc"],
                verification_status="verified_open",
                posted_at=now - timedelta(hours=4),
                first_seen_at=now,
                last_seen_at=now,
                verified_at=now,
                is_demo=True,
                dedup_fingerprint=item["fingerprint"],
            )
            db.add(jc)
            db.flush()
            db.add(
                JobSourceEvidence(
                    job_canonical_id=jc.id,
                    source_id=demo_src.id,
                    external_id=item["req_id"],
                    source_url=item["url"],
                    apply_url=item["url"],
                    attribution_text="Demo Sample Fixture (Not Live)",
                    raw_snippet=item["desc"][:300],
                    verified_at=now,
                )
            )
            seeded_jobs += 1

    # Add baseline saved answers with explicit unknowns for sensitive questions
    for qkey, qprompt, ans, unk, sens in [
        ("work_auth_india", "Are you legally authorized to work in India?", "Yes", False, "normal"),
        ("notice_period", "What is your notice period in days?", "15 days", False, "normal"),
        (
            "us_sponsorship",
            "Will you now or in the future require visa sponsorship for US/EU roles?",
            "",
            True,
            "sensitive",
        ),
        ("current_ctc", "What is your current / expected compensation?", "", True, "sensitive"),
    ]:
        if (
            not db.query(SavedAnswer)
            .filter(SavedAnswer.profile_id == profile.id, SavedAnswer.question_key == qkey)
            .first()
        ):
            db.add(
                SavedAnswer(
                    profile_id=profile.id,
                    question_key=qkey,
                    question_prompt=qprompt,
                    answer_text=ans,
                    is_unknown=unk,
                    sensitivity=sens,
                    verified_by_user=not unk,
                )
            )

    db.commit()
    log_audit_event(
        db,
        event_type="sample_fixture_seeded",
        actor="user",
        action="seed_sample_profile_and_demo_jobs",
        outcome="allowed",
        entity_type="profile",
        entity_id=str(profile.id),
        details={"seeded_demo_jobs": seeded_jobs, "source_mode": "sample_fixture"},
    )
    return {
        "profile_id": profile.id,
        "source_mode": "sample_fixture",
        "seeded_demo_jobs": seeded_jobs,
    }


def export_profile_bundle(db: Session) -> dict[str, Any]:
    """Export all personal career profile data, preferences, evidence, and saved answers."""
    profile_out = get_active_profile_out(db)
    answers = db.query(SavedAnswer).filter(SavedAnswer.profile_id == profile_out.id).all()
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "schema_version": "1.0",
        "profile": profile_out.model_dump(mode="json"),
        "saved_answers": [
            {
                "question_key": a.question_key,
                "question_prompt": a.question_prompt,
                "answer_text": a.answer_text,
                "is_unknown": a.is_unknown,
                "sensitivity": a.sensitivity,
                "verified_by_user": a.verified_by_user,
            }
            for a in answers
        ],
    }


def delete_profile_completely(db: Session, *, delete_demo_jobs: bool = False) -> dict[str, Any]:
    """Delete active profile, uploaded resume files, artifacts, and related personal records."""
    profile = db.query(Profile).filter(Profile.is_active.is_(True)).first()
    if profile is None:
        return {"deleted": False, "reason": "no_active_profile"}

    profile_id = profile.id
    resumes = db.query(ResumeVersion).filter(ResumeVersion.profile_id == profile_id).all()
    settings = get_settings()
    removed_files = 0
    for art in db.query(Artifact).filter_by(profile_id=profile_id):
        path = Path(art.file_path).resolve()
        if path.is_relative_to(settings.exports_dir.resolve()) and path.is_file():
            path.unlink()
            removed_files += 1
    for r in resumes:
        if r.stored_path:
            p = Path(r.stored_path)
            if p.resolve().is_relative_to(settings.uploads_dir.resolve()) and p.is_file():
                p.unlink(missing_ok=True)
                removed_files += 1

    db.expire(profile)
    db.query(Application).filter(Application.profile_id == profile_id).delete(
        synchronize_session=False
    )
    db.delete(profile)
    _geo_overrides_path(profile_id).unlink(missing_ok=True)
    if delete_demo_jobs:
        db.query(JobCanonical).filter(JobCanonical.is_demo.is_(True)).delete()
    db.commit()

    # Create fresh blank profile shell so app remains ready
    fresh = get_or_create_active_profile(db)
    log_audit_event(
        db,
        event_type="profile_deleted",
        actor="user",
        action="delete_profile_completely",
        outcome="allowed",
        entity_type="profile",
        entity_id=str(profile_id),
        details={"removed_files": removed_files, "new_blank_profile_id": fresh.id},
    )
    return {"deleted": True, "deleted_profile_id": profile_id, "removed_files": removed_files}


def preview_preset_changes(
    db: Session,
    *,
    preset_name: str = "ds_ml_preset",
    related_roles: list[str] | None = None,
) -> dict[str, Any]:
    """Preview impact of switching to the junior full-time DS/ML preset without mutating saved choices."""
    from careeros.agents.discovery.normalizer import matches_preset_filters

    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    proposed_targets = ["Data Scientist", "ML Engineer"]
    proposed_related = list(related_roles) if related_roles is not None else list(pref.related_roles_json or [])
    proposed_emp_types = ["full_time"]
    proposed_exclusions = list(DEFAULT_EXCLUDED_TITLE_KEYWORDS)
    proposed_weights = dict(
        DS_ML_MATCH_WEIGHTS if preset_name == "ds_ml_preset" else DEFAULT_MATCH_WEIGHTS
    )
    jobs = db.query(JobCanonical).all()
    currently_included = sum(
        1
        for j in jobs
        if matches_preset_filters(
            title=j.canonical_title,
            family=j.normalized_role_family,
            employment_type=j.employment_type,
            target_roles=pref.target_roles_json or [],
            related_roles=pref.related_roles_json or [],
            allowed_employment_types=pref.employment_types_json or [],
            excluded_keywords=pref.excluded_title_keywords_json or [],
        )[0]
    )
    proposed_included = sum(
        1
        for j in jobs
        if matches_preset_filters(
            title=j.canonical_title,
            family=j.normalized_role_family,
            employment_type=j.employment_type,
            target_roles=proposed_targets,
            related_roles=proposed_related,
            allowed_employment_types=proposed_emp_types,
            excluded_keywords=proposed_exclusions,
        )[0]
    )
    return {
        "current": {
            "target_roles": pref.target_roles_json,
            "related_roles": pref.related_roles_json,
            "employment_types": pref.employment_types_json,
            "excluded_title_keywords": pref.excluded_title_keywords_json,
            "scoring_preset": pref.scoring_preset,
            "weights": pref.weights_json,
            "matching_job_count": currently_included,
        },
        "proposed": {
            "target_roles": proposed_targets,
            "related_roles": proposed_related,
            "employment_types": proposed_emp_types,
            "excluded_title_keywords": proposed_exclusions,
            "scoring_preset": preset_name,
            "weights": proposed_weights,
            "matching_job_count": proposed_included,
        },
        "total_jobs_evaluated": len(jobs),
    }
