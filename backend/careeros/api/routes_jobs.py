"""Job feed and evidence inspection routes (supports demo fixtures in Phase 1 and live + matched jobs in Phases 2-3)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import case, func, or_
from datetime import timedelta
from careeros.db.models import utcnow
from careeros.agents.discovery.persistence import refresh_expiry

from careeros.api.deps import verify_api_access
from careeros.config import get_settings
from careeros.db.base import get_db
from careeros.db.models import (
    EligibilityAssessment,
    JobCanonical,
    MatchAssessment,
    Source,
)
from careeros.services.profile_service import get_or_create_active_profile

router = APIRouter(prefix="/api/jobs", tags=["jobs"], dependencies=[Depends(verify_api_access)])


@router.get("")
def list_jobs(
    include_demo: bool = Query(default=True),
    geo_tier: int | None = Query(default=None, ge=1, le=9),
    work_mode: str | None = Query(default=None),
    eligibility: str | None = Query(default=None),
    q: str | None = Query(default=None),
    employment_type: str | None = None,
    freshness_days: int | None = Query(default=None, ge=1, le=365),
    max_years: float | None = Query(default=None, ge=0, le=50),
    salary_known: bool = False,
    verified_only: bool = False,
    target_only: bool = False,
    junior_only: bool = False,
    include_closed: bool = False,
    queue: str = Query(default="all", pattern="^(all|india|remote_worldwide|international|leads)$"),
    sort_by: str = Query(default="geo_priority"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = get_or_create_active_profile(db)
    jobs_only = get_settings().careeros_jobs_only
    if jobs_only:
        include_demo = include_closed = False
        eligibility = None
    refresh_expiry(db)
    query = (
        db.query(JobCanonical, EligibilityAssessment, MatchAssessment)
        .outerjoin(
            EligibilityAssessment,
            (EligibilityAssessment.job_canonical_id == JobCanonical.id)
            & (EligibilityAssessment.profile_id == profile.id)
            & (EligibilityAssessment.profile_version == profile.version),
        )
        .outerjoin(MatchAssessment, MatchAssessment.eligibility_id == EligibilityAssessment.id)
    )
    if not include_closed:
        query = query.filter(JobCanonical.verification_status.notin_(["expired", "withdrawn"]))
    if target_only and profile.preferences:
        from sqlalchemy import not_
        from careeros.agents.discovery.normalizer import target_families

        roles = list(profile.preferences.target_roles_json or []) + list(
            profile.preferences.related_roles_json or []
        )
        active_low = " ".join(r.lower() for r in roles)
        allowed_types = {t.lower() for t in (profile.preferences.employment_types_json or [])}
        if roles:
            query = query.filter(
                or_(
                    JobCanonical.normalized_role_family.in_(target_families(roles)),
                    *(
                        JobCanonical.canonical_title.icontains(role.strip(), autoescape=True)
                        for role in roles
                        if role.strip()
                    ),
                )
            )
        if allowed_types:
            query = query.filter(
                (JobCanonical.employment_type == "unknown")
                | (JobCanonical.employment_type.in_(allowed_types))
            )
        for kw in profile.preferences.excluded_title_keywords_json or []:
            k = kw.strip().lower()
            if not k or k in active_low:
                continue
            if k in {"intern", "internship"} and "internship" in allowed_types:
                continue
            if k in {"contract", "freelance", "part-time"} and k.replace("-", "_") in allowed_types:
                continue
            if len(k) <= 4:
                query = query.filter(
                    not_(
                        JobCanonical.canonical_title.ilike(f"{k} %")
                        | JobCanonical.canonical_title.ilike(f"% {k} %")
                        | JobCanonical.canonical_title.ilike(f"% {k}")
                        | JobCanonical.canonical_title.ilike(f"%({k})%")
                        | JobCanonical.canonical_title.ilike(f"{k}/%")
                        | JobCanonical.canonical_title.ilike(f"%/{k}%")
                    )
                )
            else:
                query = query.filter(not_(JobCanonical.canonical_title.icontains(k, autoescape=True)))
    if junior_only:
        # Accept missing year limits for review but never advertise them as confirmed junior roles.
        title = func.lower(JobCanonical.canonical_title)
        query = query.filter(
            or_(JobCanonical.experience_min_years.is_(None), JobCanonical.experience_min_years <= 2),
            ~title.regexp_match(
                r"(^|[^a-z0-9])(interns?|internships?|senior|sr|staff|principal|lead|director|head|"
                r"manager|architect|analysts?|contract|freelance|part[ -]?time|unpaid)([^a-z0-9]|$)"
            ),
            JobCanonical.employment_type.in_(["full_time", "unknown"]),
        )
    if queue == "india":
        query = query.filter(JobCanonical.geo_tier.in_([1, 3, 4, 5, 6, 7, 8]), JobCanonical.is_lead.is_(False))
    elif queue == "remote_worldwide":
        query = query.filter(JobCanonical.work_mode == "remote", JobCanonical.geo_tier.in_([1, 2]))
    elif queue == "international":
        query = query.filter(JobCanonical.geo_tier == 9)
    elif queue == "leads":
        query = query.filter(JobCanonical.is_lead.is_(True))
    if eligibility:
        query = query.filter(EligibilityAssessment.status == eligibility)
    if employment_type:
        query = query.filter(JobCanonical.employment_type == employment_type)
    if freshness_days:
        query = query.filter(JobCanonical.posted_at >= utcnow() - timedelta(days=freshness_days))
    if max_years is not None:
        query = query.filter(JobCanonical.experience_min_years <= max_years)
    if salary_known:
        query = query.filter(JobCanonical.salary_known.is_(True))
    if verified_only:
        query = query.filter(JobCanonical.verification_status == "verified_open")

    if not include_demo:
        query = query.filter(JobCanonical.is_demo.is_(False))
    if geo_tier is not None:
        query = query.filter(JobCanonical.geo_tier == geo_tier)
    if work_mode:
        query = query.filter(JobCanonical.work_mode == work_mode)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            JobCanonical.canonical_title.ilike(like)
            | JobCanonical.employer_name.ilike(like)
            | JobCanonical.location_raw.ilike(like)
        )

    rank = case(
        {"eligible": 0, "potentially_eligible": 1, "unknown": 2, "ineligible": 3},
        value=EligibilityAssessment.status,
        else_=2,
    )
    fit = MatchAssessment.overall_score.desc().nulls_last()
    recency = JobCanonical.posted_at.desc().nulls_last()
    order = (
        [rank, fit, recency, JobCanonical.geo_tier]
        if sort_by == "relevance"
        else [case((rank <= 1, 0), else_=rank), JobCanonical.geo_tier, rank, fit, recency]
    )
    if jobs_only:
        # Apply these before counting and paging. A hiring thread is a lead,
        # and a foreign address alone isn't evidence of a relocation offer.
        axes = JobCanonical.legal_eligibility_json
        visa = axes[("visa_sponsorship", "status")].as_string()
        relocation = axes[("relocation", "status")].as_string()
        query = query.filter(
            JobCanonical.is_lead.is_(False),
            JobCanonical.remote_scope != "country_restricted",
            or_(
                JobCanonical.geo_tier != 9,
                visa == "confirmed",
                (relocation == "confirmed") & (func.coalesce(visa, "unknown") == "unknown"),
            ),
        )
        # Do not use profile scores from earlier deployments to order public postings.
        unknown_remote = (JobCanonical.geo_tier == 2) & (
            JobCanonical.remote_scope != "global_remote_india_eligible"
        )
        geography = case((unknown_remote, 10), else_=JobCanonical.geo_tier)
        order = [recency, geography] if sort_by == "newest" else [geography, recency]
    total = query.count()
    rows = (
        query.options(selectinload(JobCanonical.source_evidences))
        .order_by(*order, JobCanonical.id)
        .offset(offset)
        .limit(limit)
    )
    source_names = {s.id: s.name for s in db.query(Source).all()}
    items: list[dict[str, Any]] = []
    for job, elig, match in rows:
        evidences = job.source_evidences
        items.append(
            {
                "id": job.id,
                "employer_name": job.employer_name,
                "canonical_title": job.canonical_title,
                "normalized_role_family": job.normalized_role_family,
                "requisition_id": job.requisition_id,
                "canonical_url": job.canonical_url,
                "official_apply_url": job.official_apply_url,
                "location_raw": job.location_raw,
                "city": job.city,
                "state": job.state,
                "country": job.country,
                "geo_tier": job.geo_tier,
                "work_mode": job.work_mode,
                "remote_scope": job.remote_scope,
                "remote_restrictions_text": job.remote_restrictions_text,
                "employment_type": job.employment_type,
                "experience_min_years": job.experience_min_years,
                "experience_max_years": job.experience_max_years,
                "experience_strict": job.experience_strict,
                "salary_min": job.salary_min,
                "salary_max": job.salary_max,
                "salary_currency": job.salary_currency,
                "salary_period": job.salary_period,
                "salary_known": job.salary_known,
                "required_skills": job.required_skills_json,
                "preferred_skills": job.preferred_skills_json,
                "description_sanitized": job.description_sanitized,
                "injection_flags": job.injection_flags_json,
                "verification_status": job.verification_status,
                "posted_at": job.posted_at,
                "first_seen_at": job.first_seen_at,
                "last_seen_at": job.last_seen_at,
                "verified_at": job.verified_at,
                "is_demo": job.is_demo,
                "is_lead": job.is_lead,
                "retention_mode": job.retention_mode,
                "legal_eligibility": job.legal_eligibility_json,
                "sources": [
                    {
                        "source_name": source_names.get(ev.source_id, "Unknown"),
                        "source_url": ev.source_url,
                        "apply_url": ev.apply_url,
                        "attribution_text": ev.attribution_text,
                        "verified_at": ev.verified_at,
                    }
                    for ev in evidences
                ],
                "eligibility": (
                    {
                        "status": elig.status,
                        "is_stretch_role": elig.is_stretch_role,
                        "mandatory_checks": elig.mandatory_checks_json,
                        "missing_requirements": elig.missing_requirements_json,
                        "uncertain_fields": elig.uncertain_fields_json,
                        "assessed_at": elig.assessed_at,
                    }
                    if elig and not jobs_only
                    else None
                ),
                "match": (
                    {
                        "score_version": match.score_version,
                        "overall_score": match.overall_score,
                        "skills_score": match.skills_score,
                        "experience_score": match.experience_score,
                        "location_score": match.location_score,
                        "portfolio_score": match.portfolio_score,
                        "alignment_score": match.alignment_score,
                        "freshness_employer_score": match.freshness_employer_score,
                        "strongest_evidence": match.strongest_evidence,
                        "biggest_blocker": match.biggest_blocker,
                        "matched_skills": match.matched_skills_json,
                        "skill_gaps": match.skill_gaps_json,
                        "evidence_citations": match.evidence_citations_json,
                        "salary_uncertainty_note": match.salary_uncertainty_note,
                        "learning_recommendations": match.learning_recommendations_json,
                        "interview_topics": match.interview_topics_json,
                        "next_action": match.next_action,
                    }
                    if match and not jobs_only
                    else None
                ),
            }
        )

    return {"total": total, "limit": limit, "offset": offset, "items": items}
