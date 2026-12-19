"""Conservative deduplication, multi-source evidence retention, and job persistence."""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from careeros.agents.discovery.normalizer import NormalizedJob, RawJobCandidate
from careeros.agents.discovery.workers import enrich_employer_from_candidate
from careeros.db.models import JobCanonical, JobRaw, JobSourceEvidence, Source, utcnow


def upsert_normalized_job(
    db: Session,
    *,
    source: Source,
    provider_run_id: int | None,
    cand: RawJobCandidate,
    norm: NormalizedJob,
) -> tuple[JobCanonical, bool]:
    """Store JobRaw and conservatively deduplicate into JobCanonical while preserving all source evidence."""
    now = utcnow()
    raw_bytes = json.dumps(
        cand.raw_payload or {"title": cand.title, "url": cand.source_url},
        sort_keys=True,
        default=str,
    ).encode("utf-8")
    raw_hash = hashlib.sha256(raw_bytes).hexdigest()

    job_raw = JobRaw(
        provider_run_id=provider_run_id,
        source_id=source.id,
        external_id=cand.external_id[:240],
        source_url=cand.source_url[:1000],
        payload_json=cand.raw_payload
        if source.retention_allowed
        else {"redacted_per_source_terms": True},
        content_hash=raw_hash,
        retention_allowed=source.retention_allowed,
        fetched_at=now,
    )
    db.add(job_raw)
    db.flush()

    employer = enrich_employer_from_candidate(db, cand)

    # Deduplication priority:
    # 1. Exact dedup_fingerprint
    existing = (
        db.query(JobCanonical)
        .filter(JobCanonical.dedup_fingerprint == norm.dedup_fingerprint)
        .first()
    )

    # 2. Employer + non-empty Requisition ID
    if existing is None and norm.canonical_url:
        # Same destination can appear under multiple feeds. Reject conflicting vacancy IDs.
        candidates = (
            db.query(JobCanonical)
            .filter(
                JobCanonical.employer_id == employer.id,
                JobCanonical.city == norm.city,
                JobCanonical.country == norm.country,
                JobCanonical.is_demo.is_(False),
                (JobCanonical.canonical_url == norm.canonical_url)
                | (JobCanonical.official_apply_url == norm.official_apply_url),
            )
            .all()
        )
        existing = next(
            (
                job
                for job in candidates
                if (
                    not norm.requisition_id
                    or not job.requisition_id
                    or job.requisition_id == norm.requisition_id
                )
                and (norm.city or job.location_raw.casefold() == norm.location_raw.casefold())
            ),
            None,
        )
    created = False
    if existing is None:
        existing = JobCanonical(
            employer_id=employer.id,
            employer_name=norm.employer_name,
            canonical_title=norm.canonical_title,
            normalized_role_family=norm.normalized_role_family,
            requisition_id=norm.requisition_id,
            canonical_url=norm.canonical_url,
            official_apply_url=norm.official_apply_url,
            location_raw=norm.location_raw,
            city=norm.city,
            state=norm.state,
            country=norm.country,
            geo_tier=norm.geo_tier,
            work_mode=norm.work_mode,
            remote_scope=norm.remote_scope,
            remote_restrictions_text=norm.remote_restrictions_text,
            employment_type=norm.employment_type,
            experience_min_years=norm.experience_min_years,
            experience_max_years=norm.experience_max_years,
            experience_strict=norm.experience_strict,
            salary_min=norm.salary_min,
            salary_max=norm.salary_max,
            salary_currency=norm.salary_currency,
            salary_period=norm.salary_period,
            salary_known=norm.salary_known,
            required_skills_json=norm.required_skills,
            preferred_skills_json=norm.preferred_skills,
            required_degree=norm.required_degree,
            degree_strict=norm.degree_strict,
            description_text=norm.description_text if source.retention_allowed else "",
            description_sanitized=norm.description_sanitized,
            injection_flags_json=norm.injection_flags,
            verification_status=norm.verification_status,
            posted_at=norm.posted_at,
            first_seen_at=now,
            last_seen_at=now,
            verified_at=now if norm.verification_status == "verified_open" else None,
            expires_at=norm.expires_at,
            is_demo=False,
            is_lead=norm.is_lead,
            retention_mode=norm.retention_mode,
            legal_eligibility_json=norm.legal_eligibility,
            content_version=1,
            dedup_fingerprint=norm.dedup_fingerprint,
        )
        db.add(existing)
        db.flush()
        created = True
    else:
        existing.last_seen_at = now
        # Upgrade official ATS apply URL only when direct ATS reports or when prior observation wasn't directly verified
        if cand.is_direct_ats or (existing.verified_at is None and existing.verification_status != "verified_open"):
            keys = (
                "canonical_title",
                "canonical_url",
                "official_apply_url",
                "location_raw",
                "work_mode",
                "remote_scope",
                "geo_tier",
                "remote_restrictions_text",
                "employment_type",
                "experience_min_years",
                "experience_max_years",
                "experience_strict",
                "required_degree",
                "degree_strict",
                "description_sanitized",
                "salary_min",
                "salary_max",
                "salary_currency",
                "salary_period",
                "salary_known",
                "expires_at",
                "normalized_role_family",
            )
            changed = {key: getattr(norm, key) for key in keys}
            # Direct ATS owns verified_open & official apply URL; aggregator observations must never bump stale direct verification
            if cand.is_direct_ats or existing.is_lead:
                changed["verification_status"] = norm.verification_status
            changed.update(
                required_skills_json=norm.required_skills,
                preferred_skills_json=norm.preferred_skills,
                injection_flags_json=norm.injection_flags,
                legal_eligibility_json=norm.legal_eligibility,
                retention_mode=norm.retention_mode,
                description_text=norm.description_text if source.retention_allowed else "",
            )
            if any(getattr(existing, k) != v for k, v in changed.items()):
                existing.content_version += 1
                for key, value in changed.items():
                    setattr(existing, key, value)
            if cand.is_direct_ats:
                existing.verified_at = now
                existing.is_lead = False
                existing.requisition_id = norm.requisition_id or existing.requisition_id
        if not existing.posted_at and norm.posted_at:
            existing.posted_at = norm.posted_at
        if norm.verification_status in {"expired", "withdrawn"}:
            existing.verification_status = norm.verification_status
    db.flush()

    ev = (
        db.query(JobSourceEvidence)
        .filter(
            JobSourceEvidence.job_canonical_id == existing.id,
            JobSourceEvidence.source_id == source.id,
            JobSourceEvidence.external_id == cand.external_id[:240],
        )
        .first()
    )
    if ev is None:
        ev = JobSourceEvidence(
            job_canonical_id=existing.id,
            source_id=source.id,
            job_raw_id=job_raw.id,
            external_id=cand.external_id[:240],
            source_url=cand.source_url[:1000],
            apply_url=(cand.apply_url or cand.source_url)[:1000],
            attribution_text=cand.attribution_text[:240],
            raw_snippet=norm.description_sanitized[:400],
            first_seen_at=now,
            last_seen_at=now,
            verified_at=now if cand.is_direct_ats else None,
        )
        db.add(ev)
    else:
        ev.last_seen_at = now
        ev.job_raw_id = job_raw.id
        ev.source_url = cand.source_url
        ev.apply_url = cand.apply_url or cand.source_url
        ev.raw_snippet = norm.description_sanitized[:400]
        if cand.is_direct_ats:
            ev.verified_at = now
    db.flush()

    return existing, created


def refresh_expiry(db: Session) -> list[int]:
    """Revoke stale verification (>48h direct check, >7d observation) and invalidate dependent matches/briefs."""
    from datetime import timedelta
    from careeros.db.models import DailyBriefing, EligibilityAssessment, MatchAssessment

    now = utcnow()
    jobs = db.query(JobCanonical).filter(JobCanonical.is_demo.is_(False))
    expired_ids = [
        r[0]
        for r in jobs.filter(
            JobCanonical.expires_at <= now,
            JobCanonical.verification_status.notin_(["expired", "withdrawn"]),
        )
        .with_entities(JobCanonical.id)
        .all()
    ]
    stale_obs_ids = [
        r[0]
        for r in jobs.filter(
            JobCanonical.verification_status.in_(["verified_open", "probably_open"]),
            JobCanonical.last_seen_at < now - timedelta(days=7),
        )
        .with_entities(JobCanonical.id)
        .all()
    ]
    stale_direct_ids = [
        r[0]
        for r in jobs.filter(
            JobCanonical.verification_status == "verified_open",
            JobCanonical.verified_at < now - timedelta(days=2),
        )
        .with_entities(JobCanonical.id)
        .all()
    ]

    changed_ids = sorted(set(expired_ids + stale_obs_ids + stale_direct_ids))
    if not changed_ids:
        return []

    if expired_ids:
        db.query(JobCanonical).filter(JobCanonical.id.in_(expired_ids)).update(
            {"verification_status": "expired"}, synchronize_session=False
        )
        db.query(EligibilityAssessment).filter(
            EligibilityAssessment.job_canonical_id.in_(expired_ids),
            EligibilityAssessment.status != "ineligible",
        ).update(
            {
                "status": "ineligible",
                "missing_requirements_json": ["Posting is expired"],
            },
            synchronize_session=False,
        )
        db.query(MatchAssessment).filter(
            MatchAssessment.job_canonical_id.in_(expired_ids)
        ).update(
            {"next_action": "Skipped: posting expired; invalidated cached recommendation."},
            synchronize_session=False,
        )

    stale_only_ids = sorted((set(stale_obs_ids) | set(stale_direct_ids)) - set(expired_ids))
    if stale_only_ids:
        db.query(JobCanonical).filter(JobCanonical.id.in_(stale_only_ids)).update(
            {"verification_status": "unknown"}, synchronize_session=False
        )
        db.query(EligibilityAssessment).filter(
            EligibilityAssessment.job_canonical_id.in_(stale_only_ids),
            EligibilityAssessment.status.in_(["eligible", "potentially_eligible"]),
        ).update(
            {
                "status": "unknown",
                "uncertain_fields_json": [
                    "Stale verification (>48h direct or >7d observation); re-verify before acting."
                ],
            },
            synchronize_session=False,
        )
        db.query(MatchAssessment).filter(
            MatchAssessment.job_canonical_id.in_(stale_only_ids)
        ).update(
            {"next_action": "Stale verification: recheck original posting before applying."},
            synchronize_session=False,
        )

    changed_set = set(changed_ids)
    for briefing in db.query(DailyBriefing).all():
        top = (briefing.highlights_json or {}).get("top_matches", [])
        if any(int(item.get("job_id", -1)) in changed_set for item in top):
            filtered = [item for item in top if int(item.get("job_id", -1)) not in changed_set]
            briefing.highlights_json = {**(briefing.highlights_json or {}), "top_matches": filtered}
            warnings = list(briefing.partial_warnings_json or [])
            note = "Some previously highlighted jobs became stale or expired and were removed."
            if note not in warnings:
                warnings.append(note)
                briefing.partial_warnings_json = warnings
            briefing.status = "stale"

    db.commit()
    db.expire_all()
    return changed_ids
