"""10-category hiring email classifier, multi-signal application linker, and safe transition guard."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from careeros.agents.discovery.normalizer import normalize_employer_slug
from careeros.db.models import Application, Communication, JobCanonical, utcnow

EMAIL_CATEGORIES: tuple[str, ...] = (
    "submission_confirmation",
    "assessment_coding_test",
    "recruiter_outreach",
    "interview_invite",
    "reschedule_cancellation",
    "offer",
    "rejection",
    "role_closed_hold",
    "follow_up_needed",
    "unrelated_spam",
)

_ATS_RELAY_DOMAINS = {
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "workablemail.com",
    "workable.com",
    "myworkday.com",
    "icims.com",
    "smartrecruiters.com",
    "hackerrank.com",
    "codility.com",
    "linkedin.com",
    "naukri.com",
    "indeed.com",
    "gmail.com",
    "yahoo.com",
    "outlook.com",
    "hotmail.com",
}

_RESCHEDULE_PATTERNS = (
    r"\breschedul",
    r"\bpostponed\b",
    r"\bmoved to\b",
    r"\bnew interview time\b",
    r"\binterview (?:was |has been )?(?:cancell?ed|rescheduled|moved)\b",
    r"\bcancell?(?:ed|ation)\b.*\binterview\b",
)

_ROLE_CLOSED_PATTERNS = (
    r"\brole (?:has been )?closed\b",
    r"\brequisition (?:is |has been )?closed\b",
    r"\bposition (?:is |has been )?(?:on hold|closed|paused)\b",
    r"\bhiring freeze\b",
    r"\bno longer (?:hiring|recruiting) for this role\b",
)

_REJECTION_PATTERNS = (
    r"\bregret to inform\b",
    r"\bunfortunately\b",
    r"\bnot moving forward\b",
    r"\bdecided not to proceed\b",
    r"\bwill not be moving forward\b",
    r"\bother candidates whose\b",
    r"\bpursuing other applicants\b",
    r"\bnot selected\b",
    r"\bcannot extend an offer\b",
    r"\bunsuccessful\b",
)

_OFFER_PATTERNS = (
    r"\bpleased to offer\b",
    r"\bextend an offer\b",
    r"\bformal offer\b",
    r"\boffer letter\b",
    r"\boffer of employment\b",
    r"\bcompensation package\b",
    r"\bwelcome aboard\b",
)

_INTERVIEW_PATTERNS = (
    r"\binterview invitation\b",
    r"\binvite you to (?:an? |the )?interview\b",
    r"\bschedule (?:your|an) interview\b",
    r"\btechnical (?:round|interview|screen)\b",
    r"\bpanel interview\b",
    r"\bcalendar invite\b",
    r"\bzoom\.us/j/\b",
    r"\bmeet\.google\.com/\b",
    r"\bteams\.microsoft\.com/\b",
    r"\bcalendly\.com/\b",
    r"\binterviewer\b",
    r"\bhiring manager interview\b",
)

_ASSESSMENT_PATTERNS = (
    r"\bonline assessment\b",
    r"\bcoding assessment\b",
    r"\bcoding challenge\b",
    r"\btake[- ]home (?:assignment|project|challenge)\b",
    r"\btechnical test\b",
    r"\bhackerrank\b",
    r"\bcodility\b",
    r"\bcodesignal\b",
    r"\btestgorilla\b",
    r"\bcomplete your assessment\b",
)

_SUBMISSION_PATTERNS = (
    r"\bthank you for applying\b",
    r"\bthanks for applying\b",
    r"\bapplication (?:has been )?received\b",
    r"\bwe (?:have )?received your application\b",
    r"\bapplication confirmation\b",
    r"\bsuccessfully submitted your application\b",
)

_FOLLOW_UP_PATTERNS = (
    r"\bwaiting for your response\b",
    r"\bplease reply\b",
    r"\badditional information needed\b",
    r"\bconfirm your notice period\b",
    r"\bexpected ctc\b",
    r"\baction required\b",
    r"\bmissing document\b",
    r"\bplease share your availability\b.*\bdeadline\b",
)

_RECRUITER_PATTERNS = (
    r"\bquick call\b",
    r"\bintroductory (?:chat|call)\b",
    r"\brecruiter screen\b",
    r"\bshare your availability\b",
    r"\byour (?:profile|resume|background) caught\b",
    r"\bexciting opportunity\b",
    r"\binterested in speaking with you\b",
    r"\breaching out about\b",
)

_SPAM_PATTERNS = (
    r"\bunsubscribe\b",
    r"\bweekly digest\b",
    r"\bnewsletter\b",
    r"\bwebinar\b",
    r"\bcredit card\b",
    r"\bverification code\b",
    r"\bdiscount\b",
    r"\bflash sale\b",
    r"\bmutual fund\b",
    r"\bbilling statement\b",
)


def classify_email(*, subject: str, body_text: str, sender: str = "") -> dict[str, Any]:
    """Classify an inbound email deterministically into exact 10 hiring categories."""
    subj_low = (subject or "").lower()
    body_low = (body_text or "").lower()
    text = f"{subj_low}\n{body_low}"
    sender_low = (sender or "").lower()

    scores: dict[str, float] = {cat: 0.0 for cat in EMAIL_CATEGORIES}

    def _score_list(cat: str, patterns: tuple[str, ...], weight: float = 0.45) -> None:
        hits = sum(1 for pat in patterns if re.search(pat, text))
        subj_hits = sum(1 for pat in patterns if re.search(pat, subj_low))
        if hits:
            scores[cat] += min(0.98, weight + (hits - 1) * 0.18 + subj_hits * 0.15)

    _score_list("reschedule_cancellation", _RESCHEDULE_PATTERNS, 0.72)
    _score_list("role_closed_hold", _ROLE_CLOSED_PATTERNS, 0.70)
    _score_list("rejection", _REJECTION_PATTERNS, 0.65)
    _score_list("offer", _OFFER_PATTERNS, 0.68)
    _score_list("interview_invite", _INTERVIEW_PATTERNS, 0.62)
    _score_list("assessment_coding_test", _ASSESSMENT_PATTERNS, 0.64)
    _score_list("submission_confirmation", _SUBMISSION_PATTERNS, 0.62)
    _score_list("follow_up_needed", _FOLLOW_UP_PATTERNS, 0.56)
    _score_list("recruiter_outreach", _RECRUITER_PATTERNS, 0.54)
    _score_list("unrelated_spam", _SPAM_PATTERNS, 0.60)

    # Disambiguate compound phrases carefully
    if "no longer considering" in text:
        scores["rejection"] = max(scores["rejection"], 0.90)
    if "reschedul" in text or "cancell" in text and "interview" in text:
        scores["reschedule_cancellation"] = max(scores["reschedule_cancellation"], 0.92)
    if scores["rejection"] >= 0.65:
        scores["offer"] = 0.0
    if "interview" in subj_low and scores["reschedule_cancellation"] < 0.70 and scores["rejection"] < 0.65:
        scores["interview_invite"] = max(scores["interview_invite"], 0.88)
    if any(tok in sender_low for tok in ("hackerrank.com", "codility.com", "codesignal.com")):
        scores["assessment_coding_test"] = max(scores["assessment_coding_test"], 0.92)

    best_cat, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score < 0.35:
        return {"category": "unrelated_spam", "confidence": 0.55, "scores": scores}
    return {"category": best_cat, "confidence": round(min(0.99, best_score), 3), "scores": scores}


def _extract_sender_domain(sender: str) -> str:
    m = re.search(r"@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", sender or "")
    return m.group(1).lower() if m else ""


def _employer_tokens(employer_name: str) -> list[str]:
    cleaned = re.sub(
        r"\b(?:pvt|ltd|limited|inc|corp|llc|gmbh|labs|technologies|tech|ai|systems|solutions)\b",
        "",
        (employer_name or "").lower(),
    )
    toks = [t for t in re.split(r"[^a-z0-9]+", cleaned) if len(t) >= 3]
    if not toks:
        toks = [t for t in re.split(r"[^a-z0-9]+", (employer_name or "").lower()) if len(t) >= 3]
    return toks


def link_email_to_application(
    db: Session,
    *,
    profile_id: int,
    subject: str,
    counterparty: str,
    body_text: str,
    external_thread_id: str = "",
) -> tuple[int | None, str, float]:
    """Match email cleanly to one Application using thread, requisition, domain, or employer+title."""
    if external_thread_id:
        prev = (
            db.query(Communication)
            .filter(
                Communication.profile_id == profile_id,
                Communication.external_thread_id == external_thread_id[:160],
                Communication.application_id.is_not(None),
            )
            .order_by(Communication.id.desc())
            .first()
        )
        if prev and prev.application_id:
            return prev.application_id, "thread_id", 1.0

    apps = db.query(Application).filter(Application.profile_id == profile_id).all()
    if not apps:
        return None, "", 0.0

    subj_low = (subject or "").lower()
    cp_low = (counterparty or "").lower()
    body_low = (body_text or "").lower()
    haystack = f"{subj_low}\n{cp_low}\n{body_low[:1500]}"
    sender_domain = _extract_sender_domain(counterparty)

    scored: list[tuple[float, str, int]] = []
    for app in apps:
        job = db.get(JobCanonical, app.job_canonical_id)
        if job is None:
            continue
        score = 0.0
        method = ""
        req = (job.requisition_id or "").strip().lower()
        if len(req) >= 4 and re.search(r"(?<!\w)" + re.escape(req) + r"(?!\w)", haystack):
            score = max(score, 0.98)
            method = "requisition_id"

        emp_name_low = (job.employer_name or "").strip().lower()
        emp_slug = normalize_employer_slug(job.employer_name)
        apply_host = (urlparse(job.official_apply_url or job.canonical_url or "").hostname or "").lower()

        if sender_domain and sender_domain not in _ATS_RELAY_DOMAINS:
            sender_base = sender_domain.split(".")[0]
            if apply_host and (sender_domain in apply_host or sender_base in apply_host):
                score = max(score, 0.95)
                method = method or "sender_domain"
            elif emp_slug and len(sender_base) >= 3 and sender_base in emp_slug.replace("-", ""):
                score = max(score, 0.92)
                method = method or "sender_employer_domain"

        if emp_name_low and re.search(r"(?<!\w)" + re.escape(emp_name_low) + r"(?!\w)", haystack):
            score = max(score, 0.90)
            method = method or "employer_exact"
        else:
            toks = _employer_tokens(job.employer_name)
            if toks and all(re.search(r"\b" + re.escape(t) + r"\b", haystack) for t in toks):
                title_toks = [t for t in re.split(r"[^a-z0-9]+", job.canonical_title.lower()) if len(t) >= 3]
                title_overlap = sum(1 for t in title_toks if t in haystack)
                score = max(score, 0.88 if title_overlap else 0.82)
                method = method or "employer_tokens"

        if score >= 0.80:
            scored.append((score, method, app.id))

    if not scored:
        return None, "", 0.0
    scored.sort(key=lambda x: x[0], reverse=True)
    if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 0.05:
        # Ambiguous tie across multiple applications of the same employer unless req/thread disambiguated
        return None, "ambiguous_tie", scored[0][0]
    return scored[0][2], scored[0][1], scored[0][0]


def apply_classification_to_application(db: Session, *, comm: Communication) -> str | None:
    """Safely update application status based on classified linked communication without risky jumps."""
    if comm.application_id is None or comm.classification_confidence < 0.70:
        return None
    app = db.get(Application, comm.application_id)
    if app is None:
        return None

    cat = comm.classification
    if app.status in {"withdrawn", "offer"}:
        return None

    target_status: str | None = None
    if cat == "interview_invite" and app.status in {"submitted", "awaiting", "awaiting_response", "prepared", "approved"}:
        target_status = "interview"
    elif cat in {"recruiter_outreach", "assessment_coding_test", "follow_up_needed"} and app.status in {
        "submitted",
        "awaiting",
    }:
        target_status = "awaiting_response"
    elif cat in {"rejection", "role_closed_hold"} and app.status not in {"rejected", "offer", "withdrawn"}:
        if comm.classification_confidence >= 0.80:
            target_status = "rejected"
    elif cat == "offer" and comm.classification_confidence >= 0.85 and app.status in {
        "interview",
        "submitted",
        "awaiting",
        "awaiting_response",
    }:
        target_status = "offer"

    if target_status and target_status != app.status:
        app.status = target_status
        app.last_status_change_at = utcnow()
        app.notes = f"{app.notes}\n[Email:{cat}] {comm.subject[:120]}".strip()
        db.flush()
    return target_status
