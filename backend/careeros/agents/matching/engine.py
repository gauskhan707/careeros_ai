"""Agent 2 matching engine: strict mandatory constraint checks first, then evidence-backed heuristic scoring."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from careeros.agents.discovery.normalizer import (
    analyze_legal_and_visa_axes,
    extract_experience_bounds,
    matches_preset_filters,
)
from careeros.agents.matching.semantic import compute_corpus_semantic_scores
from careeros.db.models import (
    DEFAULT_MATCH_WEIGHTS,
    DS_ML_MATCH_WEIGHTS,
    EligibilityAssessment,
    Feedback,
    JobCanonical,
    MatchAssessment,
    Preference,
    Profile,
    SkillEvidence,
    utcnow,
)
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile

SCORE_VERSION_DSML = "dsml-v3.0"
SCORE_VERSION_LEGACY = "heuristic-v2.0"


def _collect_profile_skills(
    profile: Profile, evidences: list[SkillEvidence]
) -> tuple[dict[str, str], list[SkillEvidence], list[SkillEvidence], list[SkillEvidence]]:
    """Return (skill_to_provenance, employment_list, internship_list, project_list)."""
    skill_sources: dict[str, str] = {}
    employment: list[SkillEvidence] = []
    internships: list[SkillEvidence] = []
    projects: list[SkillEvidence] = []

    for ev in evidences:
        if ev.category == "employment":
            employment.append(ev)
            prov = f"Employment: {ev.title} @ {ev.organization}"
        elif ev.category == "internship":
            internships.append(ev)
            prov = f"Internship: {ev.title} @ {ev.organization}"
        elif ev.category == "project":
            projects.append(ev)
            prov = f"Project: {ev.title}"
        elif ev.category == "education":
            prov = f"Education: {ev.title}"
        elif ev.category == "certification":
            prov = f"Certification: {ev.title}"
        else:
            prov = f"Confirmed Profile Skill: {ev.title}"

        for sk in ev.skills_json or []:
            key = sk.strip().lower()
            if key and key not in skill_sources:
                skill_sources[key] = prov
    return skill_sources, employment, internships, projects


def _evaluate_eligibility(
    job: JobCanonical,
    profile: Profile,
    pref: Preference,
    evidences: list[SkillEvidence],
) -> tuple[str, bool, list[dict[str, Any]], list[str], list[str]]:
    """Verify mandatory constraints first. Never infer eligibility from high fit score."""
    now_iso = utcnow().isoformat()
    checks: list[dict[str, Any]] = []
    missing: list[str] = []
    uncertain: list[str] = []
    ineligible_reasons: list[str] = []
    potential_reasons: list[str] = []
    is_stretch = False

    auth_countries = {c.strip().lower() for c in (profile.authorized_countries_json or [])}
    india_authorized = "india" in auth_countries or "in" in auth_countries

    # 1. Verification / open status check
    if job.verification_status in {"expired", "withdrawn"}:
        checks.append(
            {
                "constraint": "listing_open",
                "outcome": "fail",
                "strictness": "mandatory",
                "evidence_quote": f"Posting status is {job.verification_status}.",
                "source_url": job.canonical_url,
                "timestamp": now_iso,
            }
        )
        ineligible_reasons.append(f"Posting is {job.verification_status}")

    # 2. Geography & Work Authorization check
    if profile.confirmed_by_user_at is None:
        uncertain.append("Confirm the profile before relying on eligibility.")
    if job.work_mode == "remote":
        if not india_authorized:
            uncertain.append("India work authorization is unconfirmed.")
        if job.remote_scope == "country_restricted":
            if job.remote_restrictions_text or job.location_raw:
                checks.append(
                    {
                        "constraint": "geography_work_authorization",
                        "outcome": "fail",
                        "strictness": "mandatory",
                        "evidence_quote": job.remote_restrictions_text or job.location_raw,
                        "source_url": job.canonical_url,
                        "timestamp": now_iso,
                    }
                )
                ineligible_reasons.append(
                    f"Remote restricted outside India: {job.remote_restrictions_text or job.location_raw}"
                )
        elif job.remote_scope == "timezone_restricted":
            checks.append(
                {
                    "constraint": "geography_timezone",
                    "outcome": "uncertain",
                    "strictness": "mandatory",
                    "evidence_quote": job.remote_restrictions_text or job.location_raw,
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            uncertain.append("Timezone restriction may conflict with IST; verify async overlap.")
        elif job.remote_scope == "unknown":
            checks.append(
                {
                    "constraint": "geography_work_authorization",
                    "outcome": "unknown",
                    "strictness": "mandatory",
                    "evidence_quote": job.location_raw
                    or "Remote without explicit country eligibility",
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            uncertain.append(
                "Remote listing has no explicit India / worldwide eligibility evidence."
            )
        else:
            checks.append(
                {
                    "constraint": "geography_work_authorization",
                    "outcome": "pass",
                    "strictness": "mandatory",
                    "evidence_quote": job.remote_restrictions_text or job.location_raw,
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
    elif job.geo_tier == 9:
        legal_axes = job.legal_eligibility_json or analyze_legal_and_visa_axes(
            geo_tier=job.geo_tier,
            work_mode=job.work_mode,
            remote_scope=job.remote_scope,
            restrictions_text=job.remote_restrictions_text,
            description_text=job.description_sanitized,
            location_raw=job.location_raw,
        )
        visa_axis = legal_axes.get("visa_sponsorship", {})
        v_status = visa_axis.get("status", "unknown")
        v_ev = visa_axis.get("evidence", job.location_raw)
        if v_status == "ruled_out":
            checks.append(
                {
                    "constraint": "international_visa_sponsorship",
                    "outcome": "fail",
                    "strictness": "mandatory",
                    "evidence_quote": v_ev,
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            if profile.needs_sponsorship:
                ineligible_reasons.append(f"International role does not sponsor visas ({v_ev})")
        elif v_status == "conflicting":
            checks.append(
                {
                    "constraint": "international_visa_sponsorship",
                    "outcome": "unknown",
                    "strictness": "mandatory",
                    "evidence_quote": v_ev,
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            uncertain.append(f"Conflicting visa sponsorship policy: {v_ev}")
        elif v_status == "confirmed":
            checks.append(
                {
                    "constraint": "international_visa_sponsorship",
                    "outcome": "pass_conditional",
                    "strictness": "mandatory",
                    "evidence_quote": v_ev,
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            potential_reasons.append(
                f"International relocation role mentions visa sponsorship ({v_ev}); verify level/quota."
            )
        else:
            checks.append(
                {
                    "constraint": "international_visa_sponsorship",
                    "outcome": "unknown",
                    "strictness": "mandatory",
                    "evidence_quote": v_ev,
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            uncertain.append(v_ev or "International location: visa sponsorship policy not explicitly stated.")
    else:
        # India Tier 3-8
        checks.append(
            {
                "constraint": "geography_work_authorization",
                "outcome": "pass" if india_authorized else "unknown",
                "strictness": "mandatory",
                "evidence_quote": f"Located in India ({job.location_raw}) matching India authorization.",
                "source_url": job.canonical_url,
                "timestamp": now_iso,
            }
        )
        if not india_authorized:
            uncertain.append("India work authorization not confirmed in profile.")

    # 3. Experience check — strictly uses verified full-time employment months (never inflates with projects!)
    emp_years = round((profile.experience_months_verified or 0) / 12.0, 2)
    senior = re.search(
        r"\b(?:staff|principal|architect|director|vp|head|senior|sr|lead|manager|iii|iv|am/m)\b",
        job.canonical_title,
        re.I,
    )
    # Some portals shorten the title while retaining the actual position in the opening line.
    # A junior working alongside a senior colleague is not a senior vacancy.
    opening = re.match(
        r"^\s*(?:(?:we(?:'re| are) (?:hiring|seeking|looking for)|job title|position|role)"
        r"[\s:–-]*)?(?:(?:a|an|the)\s+)?(?:senior|sr\.?|principal|staff|lead)\s+"
        r"(?:data scientist|servicenow developer|(?:ai|ml|machine learning|data science) engineer)\b",
        job.description_sanitized[:160], re.I,
    )
    if not senior and opening:
        senior = opening
    if emp_years < 2 and re.search(r"\bfounding\b", job.canonical_title, re.I):
        uncertain.append("Founding position. Verify the expected level of independent responsibility.")
    if (
        senior
        and emp_years < 2
        and not re.search(r"\b(?:junior|assistant|trainee|intern)\b", job.canonical_title, re.I)
    ):
        ineligible_reasons.append("Outside early-career target based on title seniority")
        checks.append(
            {
                "constraint": "seniority",
                "outcome": "fail",
                "strictness": "heuristic",
                "evidence_quote": opening.group(0) if opening else job.canonical_title,
                "source_url": job.canonical_url,
                "timestamp": now_iso,
            }
        )
    if job.experience_min_years is not None:
        gap = job.experience_min_years - emp_years
        if gap <= 0:
            checks.append(
                {
                    "constraint": "experience_years",
                    "outcome": "pass",
                    "strictness": "strict" if job.experience_strict else "flexible",
                    "evidence_quote": f"Requires {job.experience_min_years}+ yrs; confirmed employment = {emp_years} yrs ({profile.experience_months_verified}m).",
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
        elif job.experience_strict:
            checks.append(
                {
                    "constraint": "experience_years",
                    "outcome": "fail",
                    "strictness": "mandatory",
                    "evidence_quote": f"Strict {job.experience_min_years}+ yrs required vs {emp_years} yrs verified employment.",
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            ineligible_reasons.append(
                f"Requires {job.experience_min_years}+ years strictly (candidate has {profile.experience_months_verified} months verified employment)"
            )
            missing.append(f"{job.experience_min_years}+ years experience (strict)")
        elif gap <= 2.0 and not job.experience_strict:
            is_stretch = True
            checks.append(
                {
                    "constraint": "experience_years",
                    "outcome": "stretch",
                    "strictness": "flexible",
                    "evidence_quote": f"Preferred {job.experience_min_years}+ yrs (flexible); candidate has {emp_years} yrs employment.",
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            potential_reasons.append(
                f"Stretch role: prefers {job.experience_min_years}+ yrs (flexible requirement)."
            )
            missing.append(f"{job.experience_min_years}+ years preferred (flexible stretch)")
        else:
            checks.append(
                {
                    "constraint": "experience_years",
                    "outcome": "fail",
                    "strictness": "likely_mandatory",
                    "evidence_quote": f"Asks for {job.experience_min_years}+ yrs vs {emp_years} yrs verified employment.",
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            ineligible_reasons.append(
                f"Experience gap too wide ({job.experience_min_years}+ yrs vs {emp_years} yrs)"
            )
            missing.append(f"{job.experience_min_years}+ years experience")

    # 4. Degree check where explicitly mandatory
    if job.degree_strict and job.required_degree:
        has_edu = any(
            e.category == "education"
            and re.search(
                r"\b" + re.escape(job.required_degree.casefold().replace(".", "")) + r"\b",
                e.title.casefold().replace(".", ""),
            )
            for e in evidences
        )
        if not has_edu:
            uncertain.append(
                f"Requires {job.required_degree}; confirm education entries in profile."
            )
            checks.append(
                {
                    "constraint": "required_degree",
                    "outcome": "unknown",
                    "strictness": "mandatory",
                    "evidence_quote": f"Posting states mandatory degree ({job.required_degree}); degree match unconfirmed.",
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )

    # 5. User hard preferences (DS/ML preset exclusions, employment types, work modes, mandatory skills)
    preset_ok, preset_reason = matches_preset_filters(
        title=job.canonical_title,
        family=job.normalized_role_family,
        employment_type=job.employment_type,
        target_roles=pref.target_roles_json or [],
        related_roles=pref.related_roles_json or [],
        allowed_employment_types=pref.employment_types_json or [],
        excluded_keywords=pref.excluded_title_keywords_json or [],
        description=job.description_sanitized,
        skills=job.required_skills_json or [],
    )
    if not preset_ok and not job.is_demo:
        checks.append(
            {
                "constraint": "role_and_type_preset",
                "outcome": "fail",
                "strictness": "mandatory",
                "evidence_quote": f"{job.canonical_title} ({job.employment_type})",
                "explanation": preset_reason,
                "source_url": job.canonical_url,
                "timestamp": now_iso,
            }
        )
        ineligible_reasons.append(preset_reason)
    elif not preset_ok and job.is_demo and (
        "excluded" in preset_reason.lower() and job.employment_type != "unknown"
    ):
        # Even demo analyst/intern roles must stay excluded under strict DS/ML full-time preset
        checks.append(
            {
                "constraint": "role_and_type_preset",
                "outcome": "fail",
                "strictness": "mandatory",
                "evidence_quote": f"{job.canonical_title} ({job.employment_type})",
                "explanation": preset_reason,
                "source_url": job.canonical_url,
                "timestamp": now_iso,
            }
        )
        ineligible_reasons.append(preset_reason)

    allowed_types = {t.lower() for t in (pref.employment_types_json or [])}
    if allowed_types and job.employment_type == "unknown":
        checks.append(
            {
                "constraint": "employment_type",
                "outcome": "unknown",
                "strictness": "mandatory",
                "evidence_quote": (job.legal_eligibility_json or {}).get(
                    "employment_type_conflict", "Employment type not stated (unknown)"
                ),
                "source_url": job.canonical_url,
                "timestamp": now_iso,
            }
        )
        uncertain.append("Employment type is unknown or conflicted; stays in review out of full-time recommendations.")

    allowed_modes = {m.lower() for m in (pref.work_modes_json or [])}
    if allowed_modes and job.work_mode != "unknown" and job.work_mode.lower() not in allowed_modes:
        ineligible_reasons.append(f"Work mode '{job.work_mode}' excluded by user preferences")

    # Mandatory skills gate (preferred skills never fail eligibility)
    mandatory_skills = list((job.legal_eligibility_json or {}).get("mandatory_skills") or [])
    if mandatory_skills:
        skill_prov_keys = {sk.strip().lower() for ev in evidences for sk in (ev.skills_json or []) if sk.strip()}
        missing_mand = [ms for ms in mandatory_skills if ms.strip().lower() not in skill_prov_keys]
        if missing_mand:
            checks.append(
                {
                    "constraint": "mandatory_skills",
                    "outcome": "fail" if profile.confirmed_by_user_at else "unknown",
                    "strictness": "mandatory",
                    "evidence_quote": f"Mandatory skills required: {', '.join(missing_mand)}",
                    "source_url": job.canonical_url,
                    "timestamp": now_iso,
                }
            )
            if profile.confirmed_by_user_at:
                ineligible_reasons.append(
                    f"Missing mandatory required skill(s): {', '.join(missing_mand)}"
                )
            else:
                uncertain.append(f"Confirm mandatory skills: {', '.join(missing_mand)}")

    strict_cert = re.search(
        r"\b(?:must (?:hold|have)|required|mandatory)\b[^.;\n]{0,55}\b(?:certified|certification)\b|\b(?:certification|certified)\b[^.;\n]{0,55}\b(?:required|mandatory)\b",
        job.description_sanitized,
        re.I,
    )
    if strict_cert and not any(
        e.category == "certification"
        and len(e.title) > 4
        and e.title.casefold() in strict_cert.group().casefold()
        for e in evidences
    ):
        uncertain.append("Confirm required certification")
        checks.append(
            {
                "constraint": "certification",
                "outcome": "unknown",
                "strictness": "mandatory",
                "evidence_quote": strict_cert.group(),
                "source_url": job.canonical_url,
                "timestamp": now_iso,
            }
        )
    if job.geo_tier in {
        t["tier"] for t in pref.geo_priority_tiers_json if not t.get("enabled", True)
    }:
        ineligible_reasons.append("Location excluded by preferences")
    if is_stretch and not pref.include_stretch_roles:
        ineligible_reasons.append("Stretch roles disabled")
    if (
        job.experience_min_years is not None
        and job.experience_min_years > pref.experience_max_years
        and not pref.include_stretch_roles
    ):
        ineligible_reasons.append("Exceeds preferred experience range")
    if (
        job.remote_scope == "global_remote_india_eligible"
        and job.experience_min_years is None
        and (
            len(job.description_sanitized.strip()) < 125
            or re.search(r"\b(?:ii|iii|experienced)\b", job.canonical_title, re.I)
        )
    ):
        uncertain.append(
            "Limited evidence for a global role. Verify seniority and India hiring with the employer."
        )
    if not job.description_sanitized.strip() and job.experience_min_years is None:
        uncertain.append("Posting has no description. Check the requirements with the employer.")
    if job.is_lead:
        uncertain.append("Public index lead only; verify actual open status on the employer posting.")
    elif job.verification_status == "unknown":
        uncertain.append("Open status has not been verified.")
    if job.injection_flags_json:
        uncertain.append("Flagged posting text requires manual verification.")
    missing.extend(r for r in ineligible_reasons if r not in missing)
    for check in checks:
        if check["constraint"] in {
            "experience_years",
            "required_degree",
            "international_visa_sponsorship",
        }:
            key = {
                "experience_years": r"\b(?:years?|yrs?)\b",
                "required_degree": re.escape(job.required_degree),
                "international_visa_sponsorship": "visa|sponsor|relocat",
            }[check["constraint"]]
            excerpt = re.search(
                r"[^.\n]{0,70}(?:" + key + r")[^.\n]{0,85}", job.description_sanitized, re.I
            )
            if excerpt:
                check["explanation"] = check["evidence_quote"]
                check["evidence_quote"] = excerpt.group().strip()
    if ineligible_reasons:
        status = "ineligible"
    elif uncertain:
        # Unknown eligibility MUST NEVER be upgraded to confirmed eligible by high match score
        status = "unknown"
    elif potential_reasons or is_stretch:
        status = "potentially_eligible"
    else:
        status = "eligible"

    return status, is_stretch, checks, missing, uncertain


def run_matching_for_active_profile(db: Session) -> dict[str, Any]:
    """Run Agent 2 eligibility + evidence-backed ranking across all canonical jobs."""
    profile = get_or_create_active_profile(db)
    pref = profile.preferences or Preference(profile_id=profile.id)
    evidences = (
        db.query(SkillEvidence)
        .filter(SkillEvidence.profile_id == profile.id, SkillEvidence.verified_by_user.is_(True))
        .all()
        if profile.confirmed_by_user_at
        else []
    )
    from careeros.agents.discovery.persistence import refresh_expiry

    refresh_expiry(db)
    jobs = db.query(JobCanonical).all()
    eligibility_by_job = {
        e.job_canonical_id: e
        for e in db.query(EligibilityAssessment).filter_by(profile_id=profile.id)
    }
    matches_by_job = {
        m.job_canonical_id: m for m in db.query(MatchAssessment).filter_by(profile_id=profile.id)
    }

    if not jobs:
        return {"evaluated": 0, "counts": {}}

    skill_prov, employment, internships, projects = _collect_profile_skills(profile, evidences)

    # Build sanitized profile text for local TF-IDF semantic similarity (no PII sent!)
    profile_doc = " ".join(
        [
            profile.headline,
            profile.summary,
            " ".join(pref.target_roles_json or []),
            " ".join(pref.role_synonyms_json or []),
            " ".join(skill_prov.keys()),
            " ".join(f"{e.title} {e.description}" for e in employment + internships + projects),
        ]
    )
    job_docs = [
        f"{j.canonical_title} {' '.join(j.required_skills_json or [])} {j.description_sanitized[:2500]}"
        for j in jobs
    ]
    semantic_sims = compute_corpus_semantic_scores(profile_doc, job_docs)

    # Feedback calibration by role family (bounded +/-8 points)
    fb_rows = db.query(Feedback).filter(Feedback.profile_id == profile.id).all()
    family_bias: dict[str, float] = {}
    if fb_rows:
        job_family_map = {j.id: j.normalized_role_family for j in jobs}
        for fb in fb_rows:
            fam = job_family_map.get(fb.job_canonical_id, "")
            if not fam:
                continue
            if fb.signal in {"thumbs_up", "shortlist", "applied", "interview"}:
                family_bias[fam] = min(8.0, family_bias.get(fam, 0.0) + 2.5)
            elif fb.signal in {"thumbs_down", "dismiss", "false_positive_eligibility"}:
                family_bias[fam] = max(-8.0, family_bias.get(fam, 0.0) - 3.0)

    scoring_preset = getattr(pref, "scoring_preset", "ds_ml_preset") or "ds_ml_preset"
    base_weights = (
        dict(DS_ML_MATCH_WEIGHTS)
        if scoring_preset == "ds_ml_preset"
        else dict(DEFAULT_MATCH_WEIGHTS)
    )
    if pref.weights_json:
        preset_keys = set(base_weights.keys())
        overrides = {k: float(v) for k, v in pref.weights_json.items() if k in preset_keys}
        if overrides:
            base_weights = overrides
    weight_sum = sum(base_weights.values()) or 1.0
    weights = {k: round(v / weight_sum, 4) for k, v in base_weights.items()}
    score_version = SCORE_VERSION_DSML if scoring_preset == "ds_ml_preset" else SCORE_VERSION_LEGACY

    target_role_tokens = {
        r.lower().strip()
        for r in (
            (pref.target_roles_json or [])
            + (pref.related_roles_json or [])
            + (pref.role_synonyms_json or [])
        )
        if r.strip()
    }
    enabled_tiers = {
        int(t["tier"]) for t in (pref.geo_priority_tiers_json or []) if t.get("enabled", True)
    } or set(range(1, 10))

    counts: dict[str, int] = {
        "eligible": 0,
        "potentially_eligible": 0,
        "unknown": 0,
        "ineligible": 0,
    }
    now = utcnow()

    for idx, job in enumerate(jobs):
        # Reassess previously saved vacancies as well as fresh provider responses.
        if job.experience_min_years is None and re.search(
            r"\d\s*\+?\s*yoe\b", job.canonical_title + " " + job.description_sanitized, re.I
        ):
            bounds = extract_experience_bounds(job.description_sanitized, job.canonical_title)
            if bounds[0] is not None:
                job.experience_min_years, job.experience_max_years, job.experience_strict = bounds
        elig_status, is_stretch, checks, missing, uncertain = _evaluate_eligibility(
            job, profile, pref, evidences
        )
        counts[elig_status] = counts.get(elig_status, 0) + 1

        # Upsert EligibilityAssessment
        elig = eligibility_by_job.get(job.id)
        if elig is None:
            elig = EligibilityAssessment(
                job_canonical_id=job.id,
                profile_id=profile.id,
            )
            db.add(elig)
        elig.profile_version = profile.version
        elig.status = elig_status
        elig.is_stretch_role = is_stretch
        elig.mandatory_checks_json = checks
        elig.missing_requirements_json = missing
        elig.uncertain_fields_json = uncertain
        elig.assessed_at = now
        db.flush()

        # Subscore 1: Skills (explicit overlap 65% + TF-IDF semantic cosine 35%)
        req_skills = [s for s in (job.required_skills_json or []) if s]
        matched_skills: list[str] = []
        skill_gaps: list[str] = []
        citations: list[dict[str, Any]] = []

        for sk in req_skills:
            sk_low = sk.lower()
            if sk_low in skill_prov:
                matched_skills.append(sk)
                prov = skill_prov[sk_low]
                citations.append({"claim": f"Skill '{sk}' verified", "source": prov})
            else:
                skill_gaps.append(sk)

        explicit_ratio = (len(matched_skills) / len(req_skills)) if req_skills else 0.55
        sem_sim = semantic_sims[idx]
        skills_score = round(
            min(100.0, (explicit_ratio * 65.0) + (min(1.0, sem_sim * 2.2) * 35.0)), 1
        )

        # Subscore 2: Experience (uses verified employment + separate internship credit without inflation)
        emp_yrs = (profile.experience_months_verified or 0) / 12.0
        intern_months = sum(i.duration_months for i in internships)
        if job.experience_min_years is None:
            exp_score = 78.0 if emp_yrs >= 0.4 else 68.0
        elif emp_yrs >= job.experience_min_years:
            exp_score = 95.0
        elif job.experience_min_years - emp_yrs <= 1.0 and not job.experience_strict:
            exp_score = 72.0 + min(10.0, intern_months * 1.5)
        elif job.experience_min_years - emp_yrs <= 2.0 and not job.experience_strict:
            exp_score = 52.0
        else:
            exp_score = 15.0

        # Subscore 3: Location alignment (respects enabled tiers without distorting tier-grouped feed)
        if job.geo_tier not in enabled_tiers:
            loc_score = 20.0
        elif elig_status == "ineligible" and job.remote_scope == "country_restricted":
            loc_score = 0.0
        elif job.geo_tier <= 2:
            loc_score = 95.0 if elig_status != "unknown" else 55.0
        elif job.city and profile.city and job.city.lower() in profile.city.lower():
            loc_score = 96.0
        else:
            loc_score = 85.0 if job.geo_tier < 9 else 55.0

        # Subscore 4: Portfolio & Project Evidence
        proj_blob = " ".join(
            f"{p.title} {p.description} {' '.join(p.skills_json or [])}" for p in projects
        ).lower()
        proj_hits = sum(1 for sk in req_skills if sk.lower() in proj_blob)
        has_github = bool(
            (profile.links_json or {}).get("github") or any(p.evidence_url for p in projects)
        )
        if projects:
            portfolio_score = min(100.0, 48.0 + proj_hits * 14.0 + (15.0 if has_github else 0.0))
        else:
            portfolio_score = 35.0 if has_github else 20.0

        for p in projects[:2]:
            if any(sk.lower() in f"{p.title} {p.description}".lower() for sk in req_skills):
                citations.append(
                    {
                        "claim": f"Portfolio alignment via '{p.title}'",
                        "source": p.evidence_url or "Confirmed Project",
                    }
                )

        # Subscore 5: Role & Salary Alignment (missing salary treated as neutral UNKNOWN, NEVER zero!)
        title_low = job.canonical_title.lower()
        role_hit = (
            any(rt in title_low or title_low in rt for rt in target_role_tokens)
            or job.normalized_role_family != "other"
        )
        base_align = 85.0 if role_hit else 45.0
        if (
            job.salary_known
            and pref.salary_min
            and job.salary_max
            and job.salary_currency == pref.salary_currency
            and job.salary_period == pref.salary_period
        ):
            if job.salary_max < pref.salary_min:
                base_align -= 25.0
            else:
                base_align += 10.0
            salary_note = f"Salary disclosed: {job.salary_min}-{job.salary_max} {job.salary_currency}/{job.salary_period or 'yr'}"
        elif job.salary_known:
            salary_note = f"Salary disclosed ({job.salary_currency}); verify parity with {pref.salary_currency}."
        else:
            salary_note = "Salary not disclosed by employer (treated as unknown, not zero)."

        bias = family_bias.get(job.normalized_role_family, 0.0)
        alignment_score = max(0.0, min(100.0, base_align + bias))

        # Subscore 6: Freshness & Employer Evidence (used by DS/ML preset; never double-counts geo tier)
        if job.posted_at:
            posted_utc = (
                job.posted_at.replace(tzinfo=now.tzinfo)
                if job.posted_at.tzinfo is None
                else job.posted_at
            )
            age_days = max(0.0, (now - posted_utc).total_seconds() / 86400.0)
            fresh_pts = 55.0 if age_days <= 7 else (40.0 if age_days <= 30 else 20.0)
        else:
            fresh_pts = 25.0
        if job.verification_status == "verified_open" and not job.is_lead:
            emp_pts = 45.0
        elif job.verification_status == "probably_open" and "confidential" not in job.employer_name.lower() and not job.is_lead:
            emp_pts = 30.0
        else:
            emp_pts = 10.0
        freshness_employer_score = round(min(100.0, fresh_pts + emp_pts), 1)

        if scoring_preset == "ds_ml_preset":
            overall = round(
                skills_score * weights.get("skills", 0.30)
                + exp_score * weights.get("experience", 0.25)
                + portfolio_score * weights.get("portfolio", 0.20)
                + alignment_score * weights.get("alignment", 0.15)
                + freshness_employer_score * weights.get("freshness_employer", 0.10),
                1,
            )
        else:
            overall = round(
                skills_score * weights.get("skills", 0.30)
                + exp_score * weights.get("experience", 0.25)
                + loc_score * weights.get("location", 0.20)
                + portfolio_score * weights.get("portfolio", 0.15)
                + alignment_score * weights.get("alignment", 0.10),
                1,
            )

        strongest_ev = (
            f"{citations[0]['claim']} ({citations[0]['source']})"
            if citations
            else (
                f"Verified employment: {employment[0].title}"
                if employment
                else "Profile skills alignment only — add verified employment/project citations."
            )
        )
        biggest_blocker = (
            missing[0]
            if missing
            else (
                uncertain[0]
                if uncertain
                else (
                    f"Preferred/optional skill gap: {', '.join(skill_gaps[:3])}"
                    if skill_gaps
                    else "None identified"
                )
            )
        )

        # Actionable recommendations & interview prep without changing credentials
        learning_recs = [
            f"Build a small verifiable GitHub micro-project demonstrating {gap} before applying."
            for gap in skill_gaps[:3]
        ]
        interview_topics = [
            f"{sk} fundamentals & applied tradeoffs"
            for sk in (matched_skills[:3] or req_skills[:3])
        ]
        if job.normalized_role_family == "genai_engineer":
            interview_topics.append(
                "RAG chunking, hybrid retrieval, grounding & evaluation metrics"
            )
        elif job.normalized_role_family in {"ml_engineer", "data_scientist"}:
            interview_topics.append(
                "Leakage prevention, validation splits, precision-recall tradeoffs"
            )

        if elig_status == "ineligible":
            next_action = f"Skip or review blocker: {'; '.join(missing[:2]) or 'Mandatory constraint mismatch'}"
        elif elig_status == "unknown":
            next_action = (
                "Verify remote/visa eligibility on original posting before preparing application."
            )
        elif is_stretch:
            next_action = (
                "Stretch role: shortlist if portfolio projects strongly offset experience gap."
            )
        else:
            next_action = (
                "Review source and skill gaps before shortlisting."
                if overall < 75
                else "Review this strong match and prepare a package."
            )

        match = matches_by_job.get(job.id)
        if match is None:
            match = MatchAssessment(
                job_canonical_id=job.id,
                profile_id=profile.id,
                eligibility_id=elig.id,
            )
            db.add(match)
        match.profile_version = profile.version
        match.eligibility_id = elig.id
        match.score_version = score_version
        match.overall_score = overall
        match.skills_score = skills_score
        match.experience_score = exp_score
        match.location_score = loc_score
        match.portfolio_score = portfolio_score
        match.alignment_score = alignment_score
        match.freshness_employer_score = freshness_employer_score
        match.weights_json = weights
        match.matched_skills_json = matched_skills
        match.skill_gaps_json = skill_gaps
        match.evidence_citations_json = citations
        match.strongest_evidence = strongest_ev[:300]
        match.biggest_blocker = biggest_blocker[:300]
        match.salary_uncertainty_note = salary_note
        match.employer_summary = (
            f"{job.employer_name} — {job.location_raw or 'Location unspecified'}"
        )
        match.learning_recommendations_json = learning_recs
        match.interview_topics_json = interview_topics
        match.next_action = next_action[:240]
        match.assessed_at = now

    db.commit()
    log_audit_event(
        db,
        event_type="matching_completed",
        actor="agent2_matching",
        action="run_matching_for_active_profile",
        outcome="info",
        entity_type="profile",
        entity_id=str(profile.id),
        details={"evaluated": len(jobs), "counts": counts},
    )
    return {"evaluated": len(jobs), "counts": counts, "score_version": score_version}
