"""Truth-guarded tailored resume/cover-letter synthesis, master diffing, and ATS DOCX/PDF export & verification."""

from __future__ import annotations

import difflib
import hashlib
import io
from pathlib import Path
from typing import Any

from docx import Document
from docx.shared import Pt
from pypdf import PdfReader
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from careeros.config import get_settings
from careeros.db.models import JobCanonical, MatchAssessment, Profile, ResumeVersion, SkillEvidence


def build_tailored_resume_markdown(
    *,
    profile: Profile,
    evidences: list[SkillEvidence],
    job: JobCanonical,
    match: MatchAssessment | None,
) -> tuple[str, list[dict[str, Any]]]:
    """Generate tailored Markdown resume using ONLY confirmed profile facts & verified SkillEvidence."""
    evidences = [ev for ev in evidences if ev.verified_by_user]
    source_facts: list[dict[str, Any]] = []
    req_skills_low = {s.lower() for s in (job.required_skills_json or [])}

    lines: list[str] = [
        f"# {profile.full_name or 'Candidate'}",
        " | ".join(
            p
            for p in [
                profile.email,
                profile.phone,
                ", ".join(x for x in [profile.city, profile.state, profile.country] if x),
                (profile.links_json or {}).get("github", ""),
                (profile.links_json or {}).get("portfolio", ""),
            ]
            if p
        ),
        "",
        f"## Target Summary ({job.canonical_title})",
    ]
    if profile.summary:
        lines.append(profile.summary)
    else:
        lines.append(profile.headline or f"Interested in the {job.canonical_title} position.")
    source_facts.append(
        {"section": "summary", "source": f"Profile v{profile.version} ({profile.source_mode})"}
    )

    # Skills ordered with job-matched skills first (zero invented skills!)
    verified_skills: list[str] = []
    seen_sk: set[str] = set()
    for ev in evidences:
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

    def _append_category(heading: str, cat: str) -> None:
        items = [e for e in evidences if e.category == cat]
        if cat == "project":
            items.sort(
                key=lambda e: -len(req_skills_low.intersection(k.lower() for k in e.skills_json))
            )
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
                        lines.append(f"- {b.strip().lstrip('- ')}")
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

    return "\n".join(lines).strip() + "\n", source_facts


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


def export_ats_docx(markdown_text: str, out_path: Path) -> dict[str, Any]:
    """Generate clean single-column ATS-readable DOCX and verify readability."""
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    for raw_line in markdown_text.splitlines():
        ln = raw_line.strip()
        if not ln:
            continue
        if ln.startswith("# "):
            p = doc.add_heading(ln[2:].strip(), level=1)
        elif ln.startswith("## "):
            p = doc.add_heading(ln[3:].strip(), level=2)
        elif ln.startswith("### "):
            p = doc.add_heading(ln[4:].strip(), level=3)
        elif ln.startswith("- "):
            p = doc.add_paragraph(ln[2:].strip(), style="List Bullet")
        else:
            p = doc.add_paragraph(ln)
        _ = p

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))

    # Verify ATS readability round-trip
    check_doc = Document(str(out_path))
    extracted_words = sum(len(p.text.split()) for p in check_doc.paragraphs)
    data = out_path.read_bytes()
    return {
        "format": "docx",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "single_column": True,
        "tables_count": len(check_doc.tables),
        "paragraphs_count": len(check_doc.paragraphs),
        "extracted_words": extracted_words,
        "ats_readable": extracted_words >= 15 and len(check_doc.tables) == 0,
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
    return {
        "format": "pdf",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "pages": len(reader.pages),
        "extracted_words": extracted_words,
        "ats_readable": extracted_words >= 15,
    }


def get_export_dir() -> Path:
    settings = get_settings()
    settings.ensure_directories()
    return settings.exports_dir
