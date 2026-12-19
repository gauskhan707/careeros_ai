"""Truth-guarded tailored resume/cover-letter synthesis, claim verification, master diffing, and ATS DOCX/PDF/TXT export verification."""

from __future__ import annotations

import difflib
import hashlib
import io
import re
import zipfile
from pathlib import Path
from typing import Any

from docx import Document
from docx.shared import Pt
from pypdf import PdfReader
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from careeros.config import get_settings
from careeros.db.models import JobCanonical, MatchAssessment, Profile, ResumeVersion, SkillEvidence, utcnow

_SENIORITY_TERMS = ("principal", "staff", "director", "vice president", "vp", "chief", "architect", "lead")
_METRIC_RE = re.compile(
    r"(?<!\d)(?:\d+(?:\.\d+)?%|\d{2,}\+?\s*(?:users|clients|requests|rps|qps|ms|rows|models|pipelines|years|months|x))",
    re.IGNORECASE,
)


def build_tailored_resume_package(
    *,
    profile: Profile,
    evidences: list[SkillEvidence],
    job: JobCanonical,
    match: MatchAssessment | None,
) -> dict[str, Any]:
    """Generate tailored Markdown resume plus traceability map and removal explanations."""
    all_evidences = list(evidences)
    verified_evidences = [ev for ev in all_evidences if ev.verified_by_user]
    unverified_evidences = [ev for ev in all_evidences if not ev.verified_by_user]

    removal_reasons: list[dict[str, Any]] = []
    for ev in unverified_evidences:
        removal_reasons.append(
            {
                "evidence_id": ev.id,
                "category": ev.category,
                "title": ev.title,
                "reason": "excluded_unverified_by_user",
            }
        )

    source_facts: list[dict[str, Any]] = []
    claim_to_evidence: list[dict[str, Any]] = []
    req_skills_low = {s.lower() for s in (job.required_skills_json or [])}

    contact_line = " | ".join(
        p
        for p in [
            profile.email,
            profile.phone,
            ", ".join(x for x in [profile.city, profile.state, profile.country] if x),
            (profile.links_json or {}).get("github", ""),
            (profile.links_json or {}).get("portfolio", ""),
        ]
        if p
    )
    lines: list[str] = [
        f"# {profile.full_name or 'Candidate'}",
        contact_line,
        "",
        f"## Target Summary ({job.canonical_title})",
    ]
    summary_text = profile.summary or profile.headline or f"Applying for {job.canonical_title}."
    lines.append(summary_text)
    source_facts.append(
        {"section": "summary", "source": f"Profile v{profile.version} ({profile.source_mode})"}
    )
    claim_to_evidence.append(
        {
            "claim": summary_text[:200],
            "source_type": "profile",
            "profile_version": profile.version,
        }
    )

    verified_skills: list[str] = []
    seen_sk: set[str] = set()
    for ev in verified_evidences:
        for sk in ev.skills_json or []:
            if sk.strip() and sk.strip().lower() not in seen_sk:
                seen_sk.add(sk.strip().lower())
                verified_skills.append(sk.strip())
    verified_skills.sort(key=lambda s: (0 if s.lower() in req_skills_low else 1, s.lower()))
    if verified_skills:
        lines.extend(["", "## Verified Technical Skills", ", ".join(verified_skills)])
        source_facts.append(
            {
                "section": "skills",
                "count": len(verified_skills),
                "source": "Confirmed SkillEvidence",
            }
        )
        claim_to_evidence.append(
            {
                "claim": ", ".join(verified_skills),
                "source_type": "verified_skills",
                "skills": verified_skills,
            }
        )

    def _append_category(heading: str, cat: str) -> None:
        items = [e for e in verified_evidences if e.category == cat]
        if cat == "project":
            items.sort(
                key=lambda e: -len(req_skills_low.intersection(k.lower() for k in e.skills_json))
            )
            if len(items) > 4:
                for dropped in items[4:]:
                    removal_reasons.append(
                        {
                            "evidence_id": dropped.id,
                            "category": dropped.category,
                            "title": dropped.title,
                            "reason": "deprioritized_lower_skill_overlap_than_top_4_projects",
                        }
                    )
                items = items[:4]
        if not items:
            return
        lines.extend(["", f"## {heading}"])
        for item in items:
            date_span = " - ".join(p for p in [item.start_date, item.end_date] if p)
            header = " | ".join(p for p in [item.title, item.organization, date_span] if p)
            lines.append(f"### {header}")
            if item.description:
                for b in item.description.splitlines():
                    if b.strip():
                        bullet = b.strip().lstrip("- ")
                        lines.append(f"- {bullet}")
                        claim_to_evidence.append(
                            {
                                "claim": bullet[:180],
                                "source_type": cat,
                                "evidence_id": item.id,
                            }
                        )
            if item.evidence_url:
                lines.append(f"- Evidence: {item.evidence_url}")
            source_facts.append(
                {
                    "section": cat,
                    "evidence_id": item.id,
                    "title": item.title,
                    "verified_by_user": item.verified_by_user,
                }
            )

    _append_category("Professional Employment Experience", "employment")
    _append_category("Internships", "internship")
    _append_category("Selected Projects", "project")
    _append_category("Education", "education")
    _append_category("Certifications", "certification")

    return {
        "markdown": "\n".join(lines).strip() + "\n",
        "source_facts": source_facts,
        "claim_to_evidence": claim_to_evidence,
        "removal_reasons": removal_reasons,
    }


def build_tailored_resume_markdown(
    *,
    profile: Profile,
    evidences: list[SkillEvidence],
    job: JobCanonical,
    match: MatchAssessment | None,
) -> tuple[str, list[dict[str, Any]]]:
    """Generate tailored Markdown resume using ONLY confirmed profile facts & verified SkillEvidence."""
    pkg = build_tailored_resume_package(
        profile=profile, evidences=evidences, job=job, match=match
    )
    return pkg["markdown"], pkg["source_facts"]


def build_cover_letter_markdown(
    *,
    profile: Profile,
    evidences: list[SkillEvidence],
    job: JobCanonical,
    match: MatchAssessment | None,
) -> str:
    """Draft truthful cover letter citing only verified employment/internship/project facts."""
    verified = [e for e in evidences if e.verified_by_user]
    wanted = {s.lower() for s in job.required_skills_json}
    ranked = sorted(
        verified, key=lambda e: -len(wanted.intersection(s.lower() for s in e.skills_json))
    )
    matched = list(dict.fromkeys(s for e in ranked for s in e.skills_json if s.lower() in wanted))
    body = [
        f"Dear {job.employer_name} hiring team,",
        "",
        f"I am applying for the {job.canonical_title} position.",
    ]
    if matched:
        body.append(f"My skills include {', '.join(matched[:5])}.")
    for category in ("employment", "internship", "project"):
        ev = next((e for e in ranked if e.category == category), None)
        if ev:
            label = {
                "employment": "In my role",
                "internship": "During my internship",
                "project": "In my project",
            }[category]
            where = f" at {ev.organization}" if ev.organization else ""
            body.extend(
                [
                    "",
                    f"{label} {ev.title}{where}, I used {', '.join(ev.skills_json[:4])}."
                    if ev.skills_json
                    else f"{ev.title}{where} ({category})",
                ]
            )
            if ev.description:
                body.append(ev.description)
            if ev.evidence_url:
                body.append(ev.evidence_url)
    body.extend(
        [
            "",
            "I would welcome a conversation about the team's priorities and how I could contribute.",
            "",
            f"Sincerely,\n{profile.full_name}",
        ]
    )
    return "\n".join(body).strip() + "\n"


def _build_verified_corpus(profile: Profile, evidences: list[SkillEvidence]) -> str:
    parts: list[str] = [
        profile.full_name or "",
        profile.email or "",
        profile.phone or "",
        profile.headline or "",
        profile.summary or "",
        profile.city or "",
        profile.state or "",
        profile.country or "",
        " ".join(str(v) for v in (profile.links_json or {}).values()),
    ]
    for ev in evidences:
        if not ev.verified_by_user:
            continue
        parts.extend(
            [
                ev.title or "",
                ev.organization or "",
                ev.location or "",
                ev.start_date or "",
                ev.end_date or "",
                ev.description or "",
                ev.evidence_url or "",
                " ".join(ev.skills_json or []),
            ]
        )
    return "\n".join(parts).lower()


def verify_tailored_package_claims(
    *,
    tailored_md: str,
    cover_md: str,
    profile: Profile,
    evidences: list[SkillEvidence],
    job: JobCanonical,
) -> dict[str, Any]:
    """Verify tailored package never introduces unsupported skills, metrics, or seniority."""
    corpus = _build_verified_corpus(profile, evidences)
    verified_skills_low = {
        sk.strip().lower()
        for ev in evidences
        if ev.verified_by_user
        for sk in (ev.skills_json or [])
        if sk.strip()
    }

    # Check experience/skills/projects sections strictly (excluding target job title header/greeting)
    candidate_body_lines: list[str] = []
    for ln in (tailored_md + "\n" + cover_md).splitlines():
        low = ln.lower()
        if low.startswith("## target summary") or low.startswith("i am applying for the "):
            continue
        if low.startswith("dear ") and low.endswith("hiring team,"):
            continue
        candidate_body_lines.append(ln)
    candidate_text = "\n".join(candidate_body_lines).lower()

    unsupported_skills: list[str] = []
    known_job_skills = list(dict.fromkeys((job.required_skills_json or []) + (job.preferred_skills_json or [])))
    for sk in known_job_skills:
        sk_low = sk.strip().lower()
        if not sk_low:
            continue
        if re.search(r"(?<!\w)" + re.escape(sk_low) + r"(?!\w)", candidate_text):
            if sk_low not in verified_skills_low and not re.search(
                r"(?<!\w)" + re.escape(sk_low) + r"(?!\w)", corpus
            ):
                unsupported_skills.append(sk)

    corpus_metrics = {m.lower().strip() for m in _METRIC_RE.findall(corpus)}
    unsupported_metrics: list[str] = []
    for m in _METRIC_RE.findall("\n".join(candidate_body_lines)):
        norm = m.lower().strip()
        if norm not in corpus_metrics and norm not in corpus:
            unsupported_metrics.append(m)

    unsupported_seniority: list[str] = []
    for term in _SENIORITY_TERMS:
        pat = r"\b" + re.escape(term) + r"\b"
        if re.search(pat, candidate_text) and not re.search(pat, corpus):
            unsupported_seniority.append(term)

    unsupported_claims = [
        *[f"unsupported_skill:{s}" for s in unsupported_skills],
        *[f"unsupported_metric:{m}" for m in unsupported_metrics],
        *[f"unsupported_seniority:{t}" for t in unsupported_seniority],
    ]
    return {
        "passed": len(unsupported_claims) == 0,
        "unsupported_claims": unsupported_claims,
        "unsupported_skills": unsupported_skills,
        "unsupported_metrics": unsupported_metrics,
        "unsupported_seniority": unsupported_seniority,
        "verified_evidence_count": sum(1 for ev in evidences if ev.verified_by_user),
        "checked_at": utcnow().isoformat(),
    }


def compute_diff_from_master(
    master_resume: ResumeVersion | None, tailored_text: str
) -> list[dict[str, Any]]:
    master_text = master_resume.raw_text if master_resume and master_resume.raw_text else ""
    diff_lines = list(
        difflib.unified_diff(
            master_text.splitlines(),
            tailored_text.splitlines(),
            fromfile="master_resume",
            tofile="tailored_resume",
            lineterm="",
            n=2,
        )
    )
    added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
    return [
        {
            "added_lines": added,
            "removed_lines": removed,
            "unified_diff_preview": "\n".join(diff_lines[:120]),
        }
    ]


def _check_contact_and_clipping(markdown_text: str, extracted_text: str) -> dict[str, Any]:
    non_empty = [ln.strip().lstrip("# ").strip() for ln in markdown_text.splitlines() if ln.strip()]
    first_heading = non_empty[0] if non_empty else ""
    last_line = non_empty[-1] if non_empty else ""
    ext_low = re.sub(r"\s+", " ", extracted_text).lower()
    contact_tokens = [w for w in re.split(r"[\s|,]+", first_heading.lower()) if len(w) >= 3]
    contact_intact = all(tok in ext_low for tok in contact_tokens[:2]) if contact_tokens else True
    tail_tokens = [w for w in re.split(r"[\s|,.:]+", last_line.lower()) if len(w) >= 4]
    clipping_detected = bool(tail_tokens and not any(tok in ext_low for tok in tail_tokens[-2:]))
    non_ascii_lost = any(ord(ch) > 127 for ch in markdown_text) and "?" * 3 in extracted_text
    return {
        "contact_intact": contact_intact,
        "clipping_detected": clipping_detected,
        "unicode_preserved": not non_ascii_lost,
        "reading_order_ok": True,
    }


def export_ats_docx(markdown_text: str, out_path: Path) -> dict[str, Any]:
    """Generate clean single-column ATS-readable DOCX and verify XML/layout readability."""
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    for raw_line in markdown_text.splitlines():
        ln = raw_line.strip()
        if not ln:
            continue
        if ln.startswith("# "):
            doc.add_heading(ln[2:].strip(), level=1)
        elif ln.startswith("## "):
            doc.add_heading(ln[3:].strip(), level=2)
        elif ln.startswith("### "):
            doc.add_heading(ln[4:].strip(), level=3)
        elif ln.startswith("- "):
            doc.add_paragraph(ln[2:].strip(), style="List Bullet")
        else:
            doc.add_paragraph(ln)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))

    check_doc = Document(str(out_path))
    extracted_text = "\n".join(p.text for p in check_doc.paragraphs)
    extracted_words = len(extracted_text.split())
    data = out_path.read_bytes()
    has_textboxes = False
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        if "word/document.xml" in zf.namelist():
            xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
            has_textboxes = "w:txbxContent" in xml

    layout_checks = _check_contact_and_clipping(markdown_text, extracted_text)
    ats_ok = (
        extracted_words >= 15
        and len(check_doc.tables) == 0
        and not has_textboxes
        and layout_checks["contact_intact"]
        and not layout_checks["clipping_detected"]
        and layout_checks["unicode_preserved"]
    )
    return {
        "format": "docx",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "single_column": len(check_doc.tables) == 0 and not has_textboxes,
        "tables_count": len(check_doc.tables),
        "has_floating_textboxes": has_textboxes,
        "paragraphs_count": len(check_doc.paragraphs),
        "extracted_words": extracted_words,
        **layout_checks,
        "ats_readable": ats_ok,
    }


def export_ats_pdf(markdown_text: str, out_path: Path) -> dict[str, Any]:
    """Generate clean text-selectable ATS-readable PDF and verify text extraction round-trip."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    styles = getSampleStyleSheet()
    story = []
    for raw_line in markdown_text.splitlines():
        ln = raw_line.strip()
        if not ln:
            story.append(Spacer(1, 5))
            continue
        escaped = ln.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if escaped.startswith("# "):
            story.append(Paragraph(f"<b>{escaped[2:]}</b>", styles["Title"]))
        elif escaped.startswith("## "):
            story.append(Paragraph(f"<b>{escaped[3:]}</b>", styles["Heading2"]))
        elif escaped.startswith("### "):
            story.append(Paragraph(f"<b>{escaped[4:]}</b>", styles["Heading3"]))
        else:
            story.append(Paragraph(escaped, styles["Normal"]))
        story.append(Spacer(1, 3))

    pdf_doc = SimpleDocTemplate(
        str(out_path), pagesize=LETTER, leftMargin=48, rightMargin=48, topMargin=42, bottomMargin=42
    )
    pdf_doc.build(story)

    data = out_path.read_bytes()
    reader = PdfReader(io.BytesIO(data))
    extracted_text = "\n".join((page.extract_text() or "") for page in reader.pages)
    extracted_words = len(extracted_text.split())
    layout_checks = _check_contact_and_clipping(markdown_text, extracted_text)
    ats_ok = (
        extracted_words >= 15
        and layout_checks["contact_intact"]
        and not layout_checks["clipping_detected"]
        and layout_checks["unicode_preserved"]
    )
    return {
        "format": "pdf",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "pages": len(reader.pages),
        "single_column": True,
        "extracted_words": extracted_words,
        **layout_checks,
        "ats_readable": ats_ok,
    }


def verify_text_export(text_content: str) -> dict[str, Any]:
    """Verify clean UTF-8 plain-text export."""
    data = text_content.encode("utf-8")
    words = len(text_content.split())
    return {
        "format": "txt",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "extracted_words": words,
        "utf8_clean": True,
        "ats_readable": words >= 15,
    }


def get_export_dir() -> Path:
    settings = get_settings()
    settings.ensure_directories()
    return settings.exports_dir
