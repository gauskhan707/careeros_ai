"""10-category hiring email classifier, multi-signal application linker, and safe transition guard."""

from __future__ import annotations

import re
from email.utils import parseaddr
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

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
    # Ignore display-name text, including fake addresses before angle brackets.
    _, address = parseaddr(sender or "")
    domain = address.rpartition("@")[2].lower()
    return domain if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", domain) else ""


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
    prior_id = None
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
            prior_id = prev.application_id

    apps = db.query(Application).filter(Application.profile_id == profile_id).all()
    if not apps:
        return None, "", 0.0

    subj_low = (subject or "").lower()
    body_low = (body_text or "").lower()
    haystack = f"{subj_low}\n{body_low[:1500]}"
    sender_domain = _extract_sender_domain(counterparty)

    scored: list[tuple[float, str, int]] = []
    for app in apps:
        job = db.get(JobCanonical, app.job_canonical_id)
        if job is None:
            continue
        req = (job.requisition_id or "").strip().lower()
        has_req = len(req) >= 4 and bool(re.search(r"(?<!\w)" + re.escape(req) + r"(?!\w)", haystack))
        name = job.employer_name.strip().lower()
        named = bool(name and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", haystack))
        apply_host = (urlparse(job.official_apply_url or job.canonical_url or "").hostname or "").lower()
        shared = any(
            sender_domain == domain or sender_domain.endswith("." + domain)
            for domain in _ATS_RELAY_DOMAINS
        )
        # Compare complete DNS labels only. A shared recruiting service is not employer evidence.
        direct = bool(sender_domain and not shared and (
            apply_host == sender_domain or apply_host.endswith("." + sender_domain)
        ))
        sender_label = sender_domain.partition(".")[0].replace("-", "")
        brand = "".join(_employer_tokens(name))
        plausible_brand = not shared and len(brand) >= 4 and brand == sender_label
        if has_req and direct:
            scored.append((1.0, "requisition_and_domain", app.id))
        elif has_req and named and (shared or plausible_brand):
            scored.append((0.94, "requisition_and_employer", app.id))
        elif prior_id == app.id and direct:
            scored.append((0.91, "thread_and_domain", app.id))
        elif named and (direct or plausible_brand):
            scored.append((0.82, "employer_and_sender", app.id))

    if not scored:
        return None, "needs_review", 0.0
    scored.sort(key=lambda x: x[0], reverse=True)
    if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 0.05:
        # Ambiguous tie across multiple applications of the same employer unless req/thread disambiguated
        return None, "ambiguous_tie", scored[0][0]
    if prior_id and prior_id != scored[0][2]:
        return None, "conflicting_thread", 0.0
    return scored[0][2], scored[0][1], scored[0][0]


def apply_classification_to_application(db: Session, *, comm: Communication) -> str | None:
    """Safely update application status based on classified linked communication without risky jumps."""
    if comm.application_id is None or comm.classification_confidence < 0.70:
        return None
    app = db.get(Application, comm.application_id)
    if app is None:
        return None

    cat = comm.classification
    if (
        app.profile_id != comm.profile_id
        or app.status not in {"submitted", "awaiting", "awaiting_response", "interview"}
        or comm.linkage_method != "requisition_and_domain"
        or not comm.external_message_id.startswith("gmail:")
    ):
        return None

    target_status: str | None = None
    if cat == "interview_invite" and app.status in {"submitted", "awaiting", "awaiting_response"}:
        target_status = "interview"
    elif cat in {"recruiter_outreach", "assessment_coding_test", "follow_up_needed"} and app.status in {
        "submitted",
        "awaiting",
    }:
        target_status = "awaiting_response"
    elif cat == "rejection":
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
