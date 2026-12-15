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
        lines.append(profile.headline or f"Candidate targeting {job.canonical_title} with verified skills.")
    source_facts.append({"section": "summary", "source": f"Profile v{profile.version} ({profile.source_mode})"})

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
        source_facts.append({"section": "skills", "count": len(verified_skills), "source": "Confirmed SkillEvidence"})

    def _append_category(heading: str, cat: str) -> None:
        items = [e for e in evidences if e.category == cat]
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

    if match and match.matched_skills_json:
        lines.extend(
            [
                "",
                "## Role Alignment Note",
                f"- Verified overlap with {job.employer_name} ({job.canonical_title}): {', '.join(match.matched_skills_json)}",
            ]
        )

    return "\n".join(lines).strip() + "\n", source_facts


def build_cover_letter_markdown(
    *,
    profile: Profile,
    evidences: list[SkillEvidence],
    job: JobCanonical,
    match: MatchAssessment | None,
) -> str:
    """Draft truthful cover letter citing only verified employment/internship/project facts."""
    matched = (match.matched_skills_json if match else []) or []
    projects = [e for e in evidences if e.category == "project"]
    employment = [e for e in evidences if e.category == "employment"]

    body: list[str] = [
        f"Dear {job.employer_name} Hiring Team,",
        "",
        f"I am applying for the {job.canonical_title} role ({job.location_raw or 'listed location'}). "
        f"Based on my verified profile ({profile.experience_months_verified} months confirmed employment experience"
        f"{', plus separate internship and project work' if projects else ''}), "
        f"my background aligns directly with your technical requirements.",
        "",
    ]
    if matched:
        body.append(
            f"My confirmed hands-on skills matching your posting include: {', '.join(matched[:8])}."
        )
    if employment:
        emp0 = employment[0]
        body.append(
            f"Most recently as {emp0.title} at {emp0.organization} ({emp0.start_date} - {emp0.end_date}), "
            f"I worked on: {emp0.description or 'applied engineering deliverables'}."
        )
    if projects:
        p0 = projects[0]
        body.append(
            f"In addition, my project '{p0.title}' ({p0.evidence_url or 'verified portfolio'}) demonstrates practical experience in {p0.description or ', '.join(p0.skills_json)}."
        )
    body.extend(
        [
            "",
            "Thank you for considering my application. All statements above reflect verified items in my career profile.",
            "",
            f"Sincerely,\n{profile.full_name or 'Candidate'}",
        ]
    )
    return "\n".join(body).strip() + "\n"


def compute_diff_from_master(master_resume: ResumeVersion | None, tailored_text: str) -> list[dict[str, Any]]:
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

    pdf_doc = SimpleDocTemplate(str(out_path), pagesize=LETTER, leftMargin=48, rightMargin=48, topMargin=42, bottomMargin=42)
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
