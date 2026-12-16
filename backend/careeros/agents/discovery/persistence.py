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
            content_version=1,
            dedup_fingerprint=norm.dedup_fingerprint,
        )
        db.add(existing)
        db.flush()
        created = True
    else:
        existing.last_seen_at = now
        # Upgrade official ATS apply URL when a direct ATS source reports the same requisition
        if cand.is_direct_ats or existing.verified_at is None:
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
                "verification_status",
                "normalized_role_family",
            )
            changed = {key: getattr(norm, key) for key in keys}
            changed.update(
                required_skills_json=norm.required_skills,
                injection_flags_json=norm.injection_flags,
                description_text=norm.description_text if source.retention_allowed else "",
            )
            if any(getattr(existing, k) != v for k, v in changed.items()):
                existing.content_version += 1
                for key, value in changed.items():
                    setattr(existing, key, value)
            if cand.is_direct_ats:
                existing.verified_at = now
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


def refresh_expiry(db: Session) -> None:
    """Revoke stale verification without inferring closure from a partial search."""
    from datetime import timedelta

    now = utcnow()
    jobs = db.query(JobCanonical).filter(JobCanonical.is_demo.is_(False))
    expired = jobs.filter(
        JobCanonical.expires_at <= now,
        JobCanonical.verification_status.notin_(["expired", "withdrawn"]),
    ).update({"verification_status": "expired"}, synchronize_session=False)
    stale = jobs.filter(
        JobCanonical.verification_status.in_(["verified_open", "probably_open"]),
        JobCanonical.last_seen_at < now - timedelta(days=7),
    ).update({"verification_status": "unknown"}, synchronize_session=False)
    old_checks = jobs.filter(
        JobCanonical.verification_status == "verified_open",
        JobCanonical.verified_at < now - timedelta(days=2),
    ).update({"verification_status": "unknown"}, synchronize_session=False)
    if expired or stale or old_checks:
        db.commit()
        db.expire_all()
