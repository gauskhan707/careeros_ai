"""Switchable gated product improvements (F01 Decision Brief, F02 Learning Loop, F03 Interview Brief)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from careeros.agents.discovery.normalizer import matches_preset_filters, normalize_employer_slug
from careeros.config import get_settings
from careeros.db.base import get_session_factory
from careeros.db.models import (
    Application,
    Communication,
    DS_ML_MATCH_WEIGHTS,
    DailyBriefing,
    EligibilityAssessment,
    Feedback,
    Interview,
    JobCanonical,
    MatchAssessment,
    SkillEvidence,
    WorkspaceSettings,
    utcnow,
)
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile


def _feature_flags_path() -> Path:
    return get_settings().data_dir / ".feature_flags.json"


def load_persisted_feature_flags() -> dict[str, bool]:
    """Read one workspace's preferences from its persistent store."""
    path = _feature_flags_path()
    s = get_settings()
    raw = {}
    if s.careeros_database_url.startswith("postgresql"):
        with get_session_factory()() as db:
            row = db.get(WorkspaceSettings, 1)
            if row:
                raw = row.feature_flags
    elif path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
    if isinstance(raw, dict):
        for key in get_feature_flags():
            if isinstance(raw.get(key), bool):
                setattr(s, f"careeros_feature_{key}", raw[key])
    return get_feature_flags()


def get_feature_flags() -> dict[str, bool]:
    s = get_settings()
    return {
        "daily_decision_brief": bool(s.careeros_feature_daily_decision_brief),
        "learning_loop": bool(s.careeros_feature_learning_loop),
        "interview_brief": bool(s.careeros_feature_interview_brief),
    }


def set_feature_flags(
    *,
    daily_decision_brief: bool | None = None,
    learning_loop: bool | None = None,
    interview_brief: bool | None = None,
) -> dict[str, bool]:
    s = get_settings()
    flags = get_feature_flags()
    updates = dict(daily_decision_brief=daily_decision_brief, learning_loop=learning_loop,
                   interview_brief=interview_brief)
    flags.update({key: value for key, value in updates.items() if value is not None})
    if s.careeros_database_url.startswith("postgresql"):
        with get_session_factory()() as db:
            db.merge(WorkspaceSettings(id=1, feature_flags=flags))
            db.commit()
    else:
        s.ensure_directories()
        path = _feature_flags_path()
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(flags), encoding="utf-8")
        pending.replace(path)
    for key, value in flags.items():
        setattr(s, f"careeros_feature_{key}", value)
    return flags


# ---------------------------------------------------------------------------
# F01: Daily Decision Brief
# ---------------------------------------------------------------------------

def _suppressed_job_ids(db: Session, profile_id: int) -> set[int]:
    """Resolve current net snoozed/dismissed job IDs honoring latest explicit undo signal."""
    rows = (
        db.query(Feedback)
        .filter(
            Feedback.profile_id == profile_id,
            Feedback.signal.in_(["snooze", "dismiss", "thumbs_down", "undo"]),
        )
        .order_by(Feedback.id.asc())
        .all()
    )
    state: dict[int, bool] = {}
    for row in rows:
        if row.signal in {"snooze", "dismiss", "thumbs_down"}:
            state[row.job_canonical_id] = True
        elif row.signal == "undo":
            state[row.job_canonical_id] = False
    return {jid for jid, suppressed in state.items() if suppressed}


def build_daily_decision_brief(
    db: Session, *, limit: int = 10, force: bool = False
) -> dict[str, Any]:
    """Compile actionable, non-duplicate Decision Brief for junior DS/ML preset (F01)."""
    flags = get_feature_flags()
    if not flags["daily_decision_brief"] and not force:
        return {"enabled": False, "items": [], "summary": "Daily Decision Brief flag is disabled."}

    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    suppressed = _suppressed_job_ids(db, profile.id)

    prior_briefings = (
        db.query(DailyBriefing).filter(DailyBriefing.profile_id == profile.id).all()
    )
    already_notified: set[int] = set()
    for pb in prior_briefings:
        for jid in pb.notified_job_ids_json or []:
            already_notified.add(int(jid))

    seen_employer_role_keys: set[tuple[str, str, str]] = set()
    if already_notified:
        for prev_job in db.query(JobCanonical).filter(JobCanonical.id.in_(already_notified)).all():
            seen_employer_role_keys.add(
                (
                    normalize_employer_slug(prev_job.employer_name),
                    prev_job.normalized_role_family,
                    (prev_job.city or "").lower(),
                )
            )

    eligs = (
        db.query(EligibilityAssessment)
        .filter(
            EligibilityAssessment.profile_id == profile.id,
            EligibilityAssessment.status.in_(["eligible", "potentially_eligible"]),
        )
        .all()
    )
    elig_map = {e.job_canonical_id: e for e in eligs}
    matches = {
        m.job_canonical_id: m
        for m in db.query(MatchAssessment).filter(MatchAssessment.profile_id == profile.id).all()
    }
    jobs = (
        db.query(JobCanonical)
        .filter(JobCanonical.id.in_(elig_map.keys()))
        .all()
        if elig_map
        else []
    )

    curated: list[dict[str, Any]] = []
    for job in jobs:
        if (profile.source_mode == "sample_fixture") != job.is_demo:
            continue
        if job.id in suppressed or job.id in already_notified:
            continue
        if job.verification_status in {"expired", "withdrawn", "unknown"} and not job.is_demo:
            continue
        repost_key = (
            normalize_employer_slug(job.employer_name),
            job.normalized_role_family,
            (job.city or "").lower(),
        )
        if repost_key in seen_employer_role_keys:
            continue
        ok, _ = matches_preset_filters(
            title=job.canonical_title,
            family=job.normalized_role_family,
            employment_type=job.employment_type,
            target_roles=pref.target_roles_json if pref else ["Data Scientist", "ML Engineer"],
            related_roles=pref.related_roles_json if pref else [],
            allowed_employment_types=pref.employment_types_json if pref else ["full_time"],
            excluded_keywords=pref.excluded_title_keywords_json if pref else [],
            description=job.description_sanitized,
            skills=job.required_skills_json,
        )
        if not ok:
            continue

        elig = elig_map[job.id]
        match = matches.get(job.id)
        seen_employer_role_keys.add(repost_key)
        curated.append(
            {
                "job_id": job.id,
                "title": job.canonical_title,
                "employer": job.employer_name,
                "apply_url": job.official_apply_url or job.canonical_url,
                "geo_tier": job.geo_tier,
                "location": job.location_raw,
                "eligibility_status": elig.status,
                "eligibility_reasons": elig.mandatory_checks_json,
                "missing_requirements": elig.missing_requirements_json,
                "uncertain_fields": elig.uncertain_fields_json,
                "legal_axes": job.legal_eligibility_json,
                "overall_score": match.overall_score if match else 0.0,
                "strongest_evidence": match.strongest_evidence if match else "",
                "biggest_blocker": match.biggest_blocker if match else "",
                "matched_skills": match.matched_skills_json if match else [],
                "is_demo": job.is_demo,
            }
        )

    curated.sort(
        key=lambda x: (x["eligibility_status"] != "eligible", x["geo_tier"], -float(x["overall_score"]))
    )
    selected = curated[:limit]
    return {
        "enabled": True,
        "count": len(selected),
        "suppressed_count": len(suppressed),
        "items": selected,
    }


def record_decision_brief_action(
    db: Session, *, job_canonical_id: int, action: str
) -> dict[str, Any]:
    """Record explicit snooze, reject/dismiss, or undo action on a brief item."""
    if action not in {"snooze", "reject", "undo"}:
        raise ValueError("Action must be 'snooze', 'reject', or 'undo'")
    profile = get_or_create_active_profile(db)
    job = db.get(JobCanonical, job_canonical_id)
    if job is None:
        raise ValueError("JobCanonical not found")
    sig = {"snooze": "snooze", "reject": "dismiss", "undo": "undo"}[action]
    fb = Feedback(
        profile_id=profile.id,
        job_canonical_id=job.id,
        signal=sig,
        reason=f"decision_brief_{action}",
    )
    db.add(fb)
    db.commit()
    return {"job_canonical_id": job.id, "action": action, "signal": sig}


def evaluate_daily_decision_brief_quality(
    brief_result: dict[str, Any], prior_job_ids: set[int]
) -> dict[str, float]:
    """Compute F01 offline quality gate: >=80% actionable precision, <=2% repeat rate."""
    items = brief_result.get("items") or []
    if not items:
        return {"actionable_precision": 0.0, "repeat_rate": 0.0}
    actionable = sum(
        1
        for it in items
        if it.get("eligibility_status") in {"eligible", "potentially_eligible"}
        and bool(it.get("apply_url"))
    )
    repeats = sum(1 for it in items if int(it["job_id"]) in prior_job_ids)
    return {
        "actionable_precision": round(actionable / len(items), 4),
        "repeat_rate": round(repeats / len(items), 4),
    }


# ---------------------------------------------------------------------------
# F02: Application Learning Loop
# ---------------------------------------------------------------------------

def suggest_calibrated_weights(db: Session, *, force: bool = False) -> dict[str, Any]:
    """Propose rationalized weight shifts ONLY from deliberate signals without relaxing hard rules."""
    flags = get_feature_flags()
    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    current_weights = dict((pref.weights_json if pref else None) or DS_ML_MATCH_WEIGHTS)
    if not flags["learning_loop"] and not force:
        return {
            "enabled": False,
            "current_weights": current_weights,
            "suggested_weights": current_weights,
            "sample_size": 0,
            "uncertainty": "feature_disabled",
            "rationale": [],
        }

    deliberate = (
        db.query(Feedback)
        .filter(
            Feedback.profile_id == profile.id,
            Feedback.signal.in_(
                ["thumbs_up", "shortlist", "applied", "interview", "thumbs_down", "dismiss", "rejected"]
            ),
        )
        .all()
    )
    pos_signals = {"thumbs_up", "shortlist", "applied", "interview"}
    neg_signals = {"thumbs_down", "dismiss", "rejected"}

    deltas = {k: 0.0 for k in ("skills", "experience", "portfolio", "alignment", "freshness_employer")}
    pos_count = 0
    neg_count = 0
    for fb in deliberate:
        match = (
            db.query(MatchAssessment)
            .filter_by(profile_id=profile.id, job_canonical_id=fb.job_canonical_id)
            .first()
        )
        if match is None:
            continue
        direction = 1.0 if fb.signal in pos_signals else (-0.8 if fb.signal in neg_signals else 0.0)
        if direction > 0:
            pos_count += 1
        elif direction < 0:
            neg_count += 1
        deltas["skills"] += direction * ((match.skills_score - 50.0) / 100.0)
        deltas["experience"] += direction * ((match.experience_score - 50.0) / 100.0)
        deltas["portfolio"] += direction * ((match.portfolio_score - 50.0) / 100.0)
        deltas["alignment"] += direction * ((match.alignment_score - 50.0) / 100.0)
        deltas["freshness_employer"] += direction * ((match.freshness_employer_score - 50.0) / 100.0)

    n = pos_count + neg_count
    suggested: dict[str, float] = {}
    step = 0.06 if n >= 6 else 0.03
    for k, base_w in DS_ML_MATCH_WEIGHTS.items():
        cur_w = float(current_weights.get(k, base_w))
        raw_shift = (deltas[k] / max(1, n)) * step if n else 0.0
        suggested[k] = max(0.05, min(0.55, cur_w + raw_shift))

    total = sum(suggested.values()) or 1.0
    suggested = {k: round(v / total, 4) for k, v in suggested.items()}

    rationale: list[str] = []
    for k in suggested:
        diff = suggested[k] - float(current_weights.get(k, DS_ML_MATCH_WEIGHTS.get(k, 0.0)))
        if abs(diff) >= 0.005:
            verb = "Increase" if diff > 0 else "Reduce"
            rationale.append(
                f"{verb} '{k}' weight by {abs(diff) * 100:.1f}pp based on {n} deliberate signals."
            )
    if not rationale:
        rationale.append("Insufficient weight delta; retaining baseline DS/ML weights.")

    return {
        "enabled": True,
        "sample_size": n,
        "positive_signals": pos_count,
        "negative_signals": neg_count,
        "uncertainty": "high_uncertainty_low_sample" if n < 8 else "calibrated",
        "hard_constraints_untouched": True,
        "current_weights": current_weights,
        "suggested_weights": suggested,
        "rationale": rationale,
    }


def apply_calibrated_weights(
    db: Session, *, custom_weights: dict[str, float] | None = None, force: bool = False
) -> dict[str, Any]:
    sugg = suggest_calibrated_weights(db, force=force)
    if not sugg["enabled"]:
        raise ValueError("Learning Loop feature flag is disabled")
    target = custom_weights or sugg["suggested_weights"]
    cleaned = {k: max(0.01, float(v)) for k, v in target.items() if k in DS_ML_MATCH_WEIGHTS}
    if not cleaned:
        raise ValueError("Provide valid DS/ML weights")
    tot = sum(cleaned.values())
    normed = {k: round(v / tot, 4) for k, v in cleaned.items()}

    profile = get_or_create_active_profile(db)
    profile.preferences.weights_json = normed
    db.commit()
    log_audit_event(
        db,
        event_type="learning_weights_applied",
        actor="user",
        action="apply_calibrated_weights",
        outcome="allowed",
        details={"weights": normed, "sample_size": sugg["sample_size"]},
    )
    return {"applied": True, "weights": normed, "hard_constraints_untouched": True}


def reset_calibrated_weights(db: Session) -> dict[str, Any]:
    profile = get_or_create_active_profile(db)
    profile.preferences.weights_json = dict(DS_ML_MATCH_WEIGHTS)
    db.commit()
    return {"reset": True, "weights": profile.preferences.weights_json}


def evaluate_learning_loop_gain(
    *,
    train_rows: list[dict[str, Any]],
    heldout_rows: list[dict[str, Any]],
    k: int = 5,
) -> dict[str, float]:
    """Measure Precision@K lift on held-out labeled examples without relaxing hard rules."""
    def _prec_at_k(rows: list[dict[str, Any]], weights: dict[str, float]) -> float:
        scored = []
        for r in rows:
            if not r.get("hard_eligible", True):
                continue
            s = sum(float(r["subscores"].get(col, 50.0)) * float(w) for col, w in weights.items())
            scored.append((s, bool(r["relevant"])))
        scored.sort(key=lambda x: -x[0])
        top = scored[:k]
        return sum(1 for _, rel in top if rel) / max(1, len(top))

    baseline_p = _prec_at_k(heldout_rows, DS_ML_MATCH_WEIGHTS)
    deltas = {col: 0.0 for col in DS_ML_MATCH_WEIGHTS}
    for r in train_rows:
        sign = 1.0 if r.get("relevant") else -1.0
        for col in deltas:
            deltas[col] += sign * ((float(r["subscores"].get(col, 50.0)) - 50.0) / 100.0)
    scale = 0.35 / max(1, len(train_rows))
    raw = {col: max(0.05, DS_ML_MATCH_WEIGHTS[col] + deltas[col] * scale) for col in deltas}
    tot = sum(raw.values())
    learned_w = {col: val / tot for col, val in raw.items()}
    learned_p = _prec_at_k(heldout_rows, learned_w)
    return {
        "baseline_precision_at_k": round(baseline_p, 4),
        "learned_precision_at_k": round(learned_p, 4),
        "gain_pp": round((learned_p - baseline_p) * 100.0, 2),
    }


# ---------------------------------------------------------------------------
# F03: Traceable Interview Brief (Confirmed Invites Only)
# ---------------------------------------------------------------------------

def generate_traceable_interview_brief(
    db: Session, *, interview_id: int, force: bool = False
) -> dict[str, Any]:
    """Build source-traceable prep brief strictly from confirmed invite & verified SkillEvidence."""
    flags = get_feature_flags()
    if not flags["interview_brief"] and not force:
        raise ValueError("Interview Brief feature flag is disabled")
    iv = db.get(Interview, interview_id)
    if iv is None:
        raise ValueError("Interview not found")
    if iv.is_practice or iv.invite_status not in {"confirmed", "rescheduled"}:
        raise ValueError(
            "Traceable Interview Brief requires a confirmed employer invitation (practice sessions excluded)"
        )

    app = db.get(Application, iv.application_id)
    job = db.get(JobCanonical, app.job_canonical_id) if app else None
    profile = get_or_create_active_profile(db)
    match = (
        db.query(MatchAssessment)
        .filter_by(profile_id=profile.id, job_canonical_id=job.id)
        .first()
        if job
        else None
    )
    comm = db.get(Communication, iv.source_communication_id) if iv.source_communication_id else None
    verified_evidence = (
        db.query(SkillEvidence)
        .filter(SkillEvidence.profile_id == profile.id, SkillEvidence.verified_by_user.is_(True))
        .all()
    )

    verified_stories = [
        {
            "evidence_id": ev.id,
            "category": ev.category,
            "title": ev.title,
            "organization": ev.organization,
            "verified_skills": ev.skills_json,
            "evidence_url": ev.evidence_url,
            "provenance": f"SkillEvidence#{ev.id} (verified_by_user=True)",
        }
        for ev in verified_evidence
        if ev.category in {"employment", "internship", "project"}
    ][:4]

    gaps = list((match.skill_gaps_json if match else []) or [])
    topics = list((match.interview_topics_json if match else []) or (job.required_skills_json[:4] if job else []))
    return {
        "enabled": True,
        "interview_id": iv.id,
        "invite_status": iv.invite_status,
        "is_practice": False,
        "logistics": {
            "employer": job.employer_name if job else "",
            "role": job.canonical_title if job else "",
            "round_name": iv.round_name,
            "mode": iv.mode,
            "source_timezone": iv.source_timezone,
            "scheduled_at_ist": iv.scheduled_at_ist,
            "auto_rsvp": False,
        },
        "traceability": {
            "application_id": app.id if app else None,
            "job_canonical_id": job.id if job else None,
            "job_url": job.official_apply_url if job else "",
            "invitation_communication_id": comm.id if comm else None,
            "invitation_subject": comm.subject if comm else "",
            "skill_evidence_ids": [s["evidence_id"] for s in verified_stories],
        },
        "topics": topics,
        "verified_star_stories": verified_stories,
        "gaps_to_handle_honestly": gaps,
        "role_questions_to_ask": [
            f"What evaluation benchmarks does the team prioritize for {re.sub(r'[^A-Za-z0-9 /+-]+', '', job.canonical_title) if job else 'this role'}?",
            "How are data quality checks and production monitoring shared across engineers?",
        ],
        "generated_at": utcnow().isoformat(),
    }
