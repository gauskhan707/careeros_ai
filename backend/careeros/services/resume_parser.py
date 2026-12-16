"""Truth-preserving resume text extractor and structured fact parser."""

from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any

import pdfplumber
from docx import Document
from pypdf import PdfReader

from careeros.security.sanitizer import detect_prompt_injection, sanitize_untrusted_text

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?91[-.\s]?)?[6-9]\d{9}\b|\+\d{1,3}[-.\s]?\d{6,12}")
_URL_RE = re.compile(r"https?://[^\s,)>\]\"']+")

_SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "summary": ("summary", "profile", "objective", "about me"),
    "experience": (
        "experience",
        "work experience",
        "employment",
        "professional experience",
        "work history",
    ),
    "internships": ("internship", "internships", "training"),
    "projects": ("projects", "academic projects", "personal projects", "key projects"),
    "education": ("education", "academic background", "academics", "qualifications"),
    "skills": ("skills", "technical skills", "core competencies", "tech stack", "tools"),
    "certifications": ("certifications", "certificates", "licenses", "achievements"),
}

_KNOWN_SKILLS = [
    "python",
    "sql",
    "postgresql",
    "mysql",
    "sqlite",
    "pandas",
    "numpy",
    "scikit-learn",
    "pytorch",
    "tensorflow",
    "keras",
    "xgboost",
    "lightgbm",
    "langchain",
    "langgraph",
    "llamaindex",
    "rag",
    "llm",
    "generative ai",
    "nlp",
    "computer vision",
    "transformers",
    "huggingface",
    "fastapi",
    "flask",
    "django",
    "docker",
    "kubernetes",
    "git",
    "aws",
    "gcp",
    "azure",
    "mlflow",
    "airflow",
    "spark",
    "pyspark",
    "tableau",
    "power bi",
    "matplotlib",
    "seaborn",
    "plotly",
    "statistics",
    "a/b testing",
    "feature engineering",
    "prompt engineering",
    "vector database",
    "faiss",
    "pgvector",
    "qdrant",
    "pinecone",
    "chromadb",
    "openai api",
    "anthropic",
    "react",
    "typescript",
    "javascript",
    "excel",
]

_MONTH_MAP = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_DATE_RANGE_RE = re.compile(
    r"(?P<start>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[\s,.-]+\d{4}|\d{1,2}/\d{4})\s*"
    r"(?:-|–|—|to)\s*"
    r"(?P<end>(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[\s,.-]+\d{4}|\d{1,2}/\d{4}|Present|Current|Now)",
    re.IGNORECASE,
)


def extract_text_from_resume(ext: str, content: bytes) -> str:
    """Extract readable text from .pdf, .docx, .txt, or .md safely."""
    if ext in {".txt", ".md"}:
        return content.decode("utf-8", errors="replace").strip()

    if ext == ".docx":
        doc = Document(io.BytesIO(content))
        parts: list[str] = []
        for para in doc.paragraphs:
            if para.text.strip():
                parts.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        return "\n".join(parts).strip()

    if ext == ".pdf":
        texts: list[str] = []
        try:
            reader = PdfReader(io.BytesIO(content))
            for page in reader.pages:
                extracted = page.extract_text() or ""
                if extracted.strip():
                    texts.append(extracted.strip())
        except Exception:
            texts = []
        joined = "\n".join(texts).strip()
        if len(joined) >= 40:
            return joined
        # Fallback to pdfplumber for table/layout heavy PDFs
        plumber_parts: list[str] = []
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            for page in pdf.pages:
                extracted = page.extract_text() or ""
                if extracted.strip():
                    plumber_parts.append(extracted.strip())
        return "\n".join(plumber_parts).strip()

    raise ValueError(f"Unsupported extension: {ext}")


def _parse_month_year(token: str) -> tuple[int, int] | None:
    cleaned = token.strip().lower()
    if cleaned in {"present", "current", "now"}:
        now = datetime.now()
        return now.year, now.month
    iso = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])(?:-\d{2})?", cleaned)
    if iso:
        return int(iso[1]), int(iso[2])
    slash = re.match(r"^(\d{1,2})/(\d{4})$", cleaned)
    if slash:
        month, year = int(slash.group(1)), int(slash.group(2))
        if 1 <= month <= 12:
            return year, month
    parts = re.split(r"[\s,.-]+", cleaned)
    if len(parts) >= 2 and parts[0] in _MONTH_MAP and parts[-1].isdigit():
        return int(parts[-1]), _MONTH_MAP[parts[0]]
    return None


def _estimate_duration_months(start_str: str, end_str: str) -> int:
    s = _parse_month_year(start_str)
    e = _parse_month_year(end_str)
    if not s or not e:
        return 0
    months = (e[0] - s[0]) * 12 + (e[1] - s[1]) + 1
    return max(0, months)


def _split_sections(raw_text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for line in raw_text.splitlines():
        stripped = line.strip().lstrip("# ").strip()
        if not stripped:
            continue
        heading, colon, inline = stripped.partition(":")
        if colon and heading.lower() in _SECTION_ALIASES["skills"]:
            current = "skills"
            sections.setdefault(current, []).append(inline)
            continue
        normalized = re.sub(r"[:\-_]+$", "", stripped).strip().lower()
        matched_section: str | None = None
        if len(normalized) <= 45:
            for sec_name, aliases in _SECTION_ALIASES.items():
                if normalized in aliases:
                    matched_section = sec_name
                    break
        if matched_section:
            current = matched_section
            sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append(stripped)
    return sections


def _extract_skills(text: str, skill_lines: list[str]) -> list[str]:
    found: list[str] = []
    seen_lower: set[str] = set()

    # Explicitly listed skills in skills section
    for ln in skill_lines:
        clean_ln = re.sub(r"^[A-Za-z &/]+:\s*", "", ln)
        for token in re.split(r"[,|•;/]+", clean_ln):
            item = token.strip(" .-*")
            if 1 <= len(item) <= 40 and item.lower() not in seen_lower:
                seen_lower.add(item.lower())
                found.append(item)

    # Canonical technical terms evidenced in resume text
    lower_text = text.lower()
    for skill in _KNOWN_SKILLS:
        pattern = r"(?<!\w)" + re.escape(skill) + r"(?!\w)"
        if re.search(pattern, lower_text) and skill.lower() not in seen_lower:
            seen_lower.add(skill.lower())
            found.append(skill.title() if len(skill) > 3 else skill.upper())

    return found


def _parse_entries(lines: list[str], default_category: str) -> list[dict[str, Any]]:
    """Group bullet/entry lines conservatively into structured entries without inventing facts."""
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for ln in lines:
        date_match = _DATE_RANGE_RE.search(ln)
        if (
            date_match
            and current
            and not current["start_date"]
            and not (ln[: date_match.start()] + ln[date_match.end() :]).strip(" |,-–—()")
        ):
            start, end = date_match["start"], date_match["end"]
            current.update(
                start_date=start,
                end_date=end,
                duration_months=_estimate_duration_months(start, end),
                is_current=end.lower() in {"present", "current", "now"},
            )
            continue
        is_bullet = ln.startswith(("-", "•", "*"))
        looks_like_heading = (not is_bullet) and (
            date_match is not None
            or "|" in ln
            or " at " in ln.lower()
            or " — " in ln
            or " - " in ln
        )
        if looks_like_heading or current is None:
            if current:
                entries.append(current)
            title_part = ln
            org = ""
            start_date = ""
            end_date = ""
            duration_months = 0
            if date_match:
                start_date = date_match.group("start").strip()
                end_date = date_match.group("end").strip()
                duration_months = _estimate_duration_months(start_date, end_date)
                title_part = (ln[: date_match.start()] + ln[date_match.end() :]).strip(" |,-–—()")
            if "|" in title_part:
                pieces = [p.strip() for p in title_part.split("|") if p.strip()]
                title_part = pieces[0] if pieces else title_part
                org = pieces[1] if len(pieces) > 1 else ""
            elif " at " in title_part.lower():
                idx = title_part.lower().find(" at ")
                org = title_part[idx + 4 :].strip()
                title_part = title_part[:idx].strip()

            lower_entry = ln.lower()
            category = default_category
            if default_category == "employment" and re.search(
                r"\b(intern|internship|trainee|apprentice)\b", lower_entry
            ):
                category = "internship"

            current = {
                "category": category,
                "title": title_part or ln[:120],
                "organization": org,
                "start_date": start_date,
                "end_date": end_date,
                "is_current": end_date.lower() in {"present", "current", "now"},
                "duration_months": duration_months,
                "description": "",
                "skills": [],
                "evidence_url": "",
            }
        else:
            desc_line = ln.lstrip("-•* ").strip()
            current["description"] = (
                f"{current['description']}\n{desc_line}".strip()
                if current["description"]
                else desc_line
            )
            url_m = _URL_RE.search(desc_line)
            if url_m and not current["evidence_url"]:
                current["evidence_url"] = url_m.group(0)

    if current:
        entries.append(current)
    return entries


def parse_resume_facts(raw_text: str) -> dict[str, Any]:
    """Extract structured, non-fabricated facts separating employment, internships, projects, and education."""
    injection_flags = detect_prompt_injection(raw_text)
    raw_text = sanitize_untrusted_text(raw_text, max_chars=200000).clean_text
    sections = _split_sections(raw_text)
    header_lines = sections.get("header", [])

    emails = _EMAIL_RE.findall(raw_text)
    phones = _PHONE_RE.findall(raw_text)
    urls = _URL_RE.findall(raw_text)

    links: dict[str, str] = {}
    for u in urls:
        lu = u.lower()
        if "github.com" in lu and "github" not in links:
            links["github"] = u
        elif "linkedin.com" in lu and "linkedin" not in links:
            links["linkedin"] = u
        elif "kaggle.com" in lu and "kaggle" not in links:
            links["kaggle"] = u
        elif "huggingface.co" in lu and "huggingface" not in links:
            links["huggingface"] = u
        elif "portfolio" not in links:
            links["portfolio"] = u

    full_name = ""
    for ln in header_lines[:4]:
        if not _EMAIL_RE.search(ln) and not _URL_RE.search(ln) and not _PHONE_RE.search(ln):
            if 2 <= len(ln.split()) <= 5 and len(ln) <= 60:
                full_name = ln
                break

    employment_raw = _parse_entries(sections.get("experience", []), "employment")
    employment = [e for e in employment_raw if e["category"] == "employment"]
    internships = [e for e in employment_raw if e["category"] == "internship"]
    internships.extend(_parse_entries(sections.get("internships", []), "internship"))
    projects = _parse_entries(sections.get("projects", []), "project")
    education = _parse_entries(sections.get("education", []), "education")
    certifications = _parse_entries(sections.get("certifications", []), "certification")
    skills = _extract_skills(raw_text, sections.get("skills", []))

    months = set()
    now = datetime.now()
    for entry in employment:
        start, end = _parse_month_year(entry["start_date"]), _parse_month_year(entry["end_date"])
        if start and end:
            months.update(
                range(
                    start[0] * 12 + start[1],
                    min(end[0] * 12 + end[1], now.year * 12 + now.month) + 1,
                )
            )
    verified_emp_months = len(months)
    internship_months = sum(e.get("duration_months", 0) for e in internships)

    return {
        "contact": {
            "full_name": full_name,
            "email": emails[0] if emails else "",
            "phone": phones[0] if phones else "",
        },
        "links": links,
        "summary": "\n".join(sections.get("summary", []))[:1500],
        "employment": employment,
        "internships": internships,
        "projects": projects,
        "education": education,
        "certifications": certifications,
        "skills": skills,
        "experience_months_employment_only": verified_emp_months,
        "internship_months_separate": internship_months,
        "injection_flags": injection_flags,
        "confirmation_required": True,
    }
