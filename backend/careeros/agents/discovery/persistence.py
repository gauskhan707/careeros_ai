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
    raw_bytes = json.dumps(cand.raw_payload or {"title": cand.title, "url": cand.source_url}, sort_keys=True, default=str).encode("utf-8")
    raw_hash = hashlib.sha256(raw_bytes).hexdigest()

    job_raw = JobRaw(
        provider_run_id=provider_run_id,
        source_id=source.id,
        external_id=cand.external_id[:240],
        source_url=cand.source_url[:1000],
        payload_json=cand.raw_payload if source.retention_allowed else {"redacted_per_source_terms": True},
        content_hash=raw_hash,
        retention_allowed=source.retention_allowed,
        fetched_at=now,
    )
    db.add(job_raw)
    db.flush()

    employer = enrich_employer_from_candidate(db, cand)

    # Deduplication priority:
    # 1. Exact dedup_fingerprint
    existing = db.query(JobCanonical).filter(JobCanonical.dedup_fingerprint == norm.dedup_fingerprint).first()

    # 2. Employer + non-empty Requisition ID
    if existing is None and norm.requisition_id:
        existing = (
            db.query(JobCanonical)
            .filter(
                JobCanonical.employer_id == employer.id,
                JobCanonical.requisition_id == norm.requisition_id,
            )
            .first()
        )

    # 3. Exact canonical_url + same location_raw (never merge distinct locations!)
    if existing is None and norm.canonical_url:
        existing = (
            db.query(JobCanonical)
            .filter(
                JobCanonical.canonical_url == norm.canonical_url,
                JobCanonical.city == norm.city,
                JobCanonical.country == norm.country,
            )
            .first()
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
            content_version=1,
            dedup_fingerprint=norm.dedup_fingerprint,
        )
        db.add(existing)
        db.flush()
        created = True
    else:
        existing.last_seen_at = now
        # Upgrade official ATS apply URL when a direct ATS source reports the same requisition
        if cand.is_direct_ats and norm.official_apply_url:
            existing.official_apply_url = norm.official_apply_url
            existing.verification_status = norm.verification_status
            existing.verified_at = now
        # Keep changed postings versioned
        if norm.description_sanitized and norm.description_sanitized != existing.description_sanitized:
            existing.description_sanitized = norm.description_sanitized
            existing.content_version += 1
        if not existing.posted_at and norm.posted_at:
            existing.posted_at = norm.posted_at
        if norm.verification_status == "expired":
            existing.verification_status = "expired"

    # Retain source-specific evidence row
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

    return existing, created
