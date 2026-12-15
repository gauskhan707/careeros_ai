"""Worker 8: Deterministic normalization, geo-tier classification, skill/experience extraction, and deduplication."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from careeros.security.sanitizer import sanitize_untrusted_text

_INDIA_CITIES_TIER_3 = ("mumbai", "navi mumbai", "thane", "vashi", "airoli", "powai", "andheri", "bandra", "lower parel", "belapur")
_INDIA_CITIES_TIER_4 = ("pune", "hinjewadi", "kharadi", "baner", "magarpatta")
_INDIA_CITIES_TIER_5 = ("hyderabad", "secunderabad", "gachibowli", "madhapur", "hitech city")
_INDIA_CITIES_TIER_6 = ("bangalore", "bengaluru", "whitefield", "koramangala", "indiranagar", "electronic city")
_INDIA_CITIES_TIER_7 = ("delhi", "new delhi", "delhi ncr", "ncr", "gurgaon", "gurugram", "noida", "greater noida", "faridabad", "ghaziabad")
_INDIA_OTHER_MARKERS = (
    "india", "chennai", "kolkata", "ahmedabad", "jaipur", "kochi", "chandigarh", "indore",
    "coimbatore", "trivandrum", "thiruvananthapuram", "bhubaneswar", "nagpur", "lucknow",
    "surat", "vadodara", "mysore", "mysuru", "maharashtra", "karnataka", "telangana",
    "tamil nadu", "uttar pradesh", "haryana", "kerala", "gujarat", "west bengal",
)

_RESTRICTED_COUNTRIES = (
    "us only", "usa only", "u.s. only", "united states only", "united states", "us-based",
    "must reside in the us", "us citizen", "us work authorization", "uk only", "united kingdom only",
    "canada only", "eu only", "europe only", "germany only", "australia only", "poland",
    "brazil only", "latam only", "americas only", "north america only", "emea only",
    "apac excluding india",
)

_FOREIGN_REMOTE_LOCATIONS = (
    "united states", "usa", "u.s.", "san francisco", "new york", "seattle", "austin", "boston",
    "united kingdom", "uk", "london", "canada", "toronto", "vancouver", "germany", "berlin",
    "munich", "france", "paris", "sweden", "stockholm", "spain", "madrid", "barcelona",
    "portugal", "lisbon", "serbia", "belgrade", "netherlands", "amsterdam", "ireland", "dublin",
    "japan", "tokyo", "singapore", "australia", "sydney", "melbourne", "south africa",
    "europe", "emea", "north america", "latam",
)

_GLOBAL_OPEN_MARKERS = (
    "worldwide", "work from anywhere", "anywhere in the world", "global remote",
    "remote global", "any location", "india eligible", "accepts india", "open to india",
)

_TECH_SKILLS = [
    "python", "sql", "postgresql", "mysql", "pandas", "numpy", "scikit-learn", "sklearn",
    "pytorch", "tensorflow", "keras", "xgboost", "lightgbm", "langchain", "langgraph",
    "llamaindex", "rag", "llm", "generative ai", "genai", "nlp", "computer vision",
    "transformers", "huggingface", "fastapi", "flask", "django", "docker", "kubernetes",
    "aws", "gcp", "azure", "mlflow", "airflow", "spark", "pyspark", "tableau", "power bi",
    "statistics", "a/b testing", "faiss", "pgvector", "qdrant", "pinecone", "chromadb",
    "openai", "anthropic", "git", "linux", "ci/cd", "mlops", "data analysis", "etl",
]

_ROLE_FAMILY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("genai_engineer", ("generative ai", "genai", "llm", "rag", "prompt engineer", "agentic", "ai agent")),
    ("ml_engineer", ("machine learning", "ml engineer", "mlops", "deep learning", "computer vision", "nlp engineer")),
    ("ai_engineer", ("ai engineer", "applied ai", "artificial intelligence", "ai developer")),
    ("data_scientist", ("data scientist", "data science", "applied scientist", "decision scientist")),
    ("data_analyst", ("data analyst", "analytics engineer", "business analyst", "bi analyst")),
]

_EXP_RANGE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:-|to|–|—)\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years|yrs)\b",
    re.IGNORECASE,
)
_EXP_MIN_RE = re.compile(
    r"(?:minimum|at\s+least|min\.?)?\s*(\d+(?:\.\d+)?)\s*\+\s*(?:years|yrs)\b|"
    r"(?:minimum|at\s+least)\s*(\d+(?:\.\d+)?)\s*(?:years|yrs)\b",
    re.IGNORECASE,
)
_STRICT_EXP_RE = re.compile(
    r"(?:minimum|at\s+least|must\s+have|required|non-negotiable|strictly).{0,40}(?:years|yrs)",
    re.IGNORECASE,
)
_FLEXIBLE_EXP_RE = re.compile(
    r"(?:preferred|nice\s+to\s+have|flexible|bonus|plus|or\s+equivalent)",
    re.IGNORECASE,
)


@dataclass(slots=True)
class RawJobCandidate:
    source_key: str
    external_id: str
    source_url: str
    apply_url: str
    title: str
    employer_name: str
    location_raw: str = ""
    countries: list[str] = field(default_factory=list)
    location_restrictions: list[str] = field(default_factory=list)
    timezone_restrictions: list[str] = field(default_factory=list)
    work_mode_hint: str = ""
    employment_type_hint: str = ""
    requisition_id: str = ""
    description_html_or_text: str = ""
    skills_hint: list[str] = field(default_factory=list)
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str = ""
    salary_period: str = ""
    posted_at: datetime | None = None
    expires_at: datetime | None = None
    is_closed: bool = False
    is_direct_ats: bool = False
    attribution_text: str = ""
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class NormalizedJob:
    employer_name: str
    employer_slug: str
    canonical_title: str
    normalized_role_family: str
    requisition_id: str
    canonical_url: str
    official_apply_url: str
    location_raw: str
    city: str
    state: str
    country: str
    geo_tier: int
    work_mode: str
    remote_scope: str
    remote_restrictions_text: str
    employment_type: str
    experience_min_years: float | None
    experience_max_years: float | None
    experience_strict: bool
    salary_min: float | None
    salary_max: float | None
    salary_currency: str
    salary_period: str
    salary_known: bool
    required_skills: list[str]
    preferred_skills: list[str]
    required_degree: str
    degree_strict: bool
    description_text: str
    description_sanitized: str
    injection_flags: list[str]
    verification_status: str
    posted_at: datetime | None
    expires_at: datetime | None
    dedup_fingerprint: str


def canonicalize_url(url: str) -> str:
    """Strip noisy tracking parameters (utm_*, src, ref) while preserving substantive query params."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        return url.strip()
    drop_prefixes = ("utm_", "gh_src", "lever-source", "src", "ref", "fbclid", "gclid")
    kept = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not any(k.lower().startswith(p) for p in drop_prefixes)
    ]
    clean_path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", urlencode(kept), "")
    )


def normalize_employer_slug(name: str) -> str:
    cleaned = re.sub(r"\b(inc|llc|ltd|pvt|private|limited|corp|corporation|co)\b\.?", "", name.lower())
    slug = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    return slug or "unknown-employer"


def classify_role_family(title: str) -> str:
    low = title.lower()
    for family, keywords in _ROLE_FAMILY_RULES:
        if any(kw in low for kw in keywords):
            return family
    return "other"


def classify_geo_and_remote(
    *,
    location_raw: str,
    description_text: str,
    countries: list[str] | None = None,
    location_restrictions: list[str] | None = None,
    timezone_restrictions: list[str] | None = None,
    work_mode_hint: str = "",
) -> tuple[int, str, str, str, str, str, str]:
    """Return (geo_tier, work_mode, remote_scope, restrictions_text, city, state, country)."""
    loc_low = (location_raw or "").lower()
    desc_low = (description_text or "").lower()
    combined = f"{loc_low}\n{desc_low[:1600]}"
    countries_low = [c.lower() for c in (countries or []) if c]
    restr_low = [r.lower() for r in (location_restrictions or []) if r]
    tz_list = [str(t) for t in (timezone_restrictions or []) if t]

    has_remote = (
        work_mode_hint.lower() == "remote"
        or "remote" in loc_low
        or "work from home" in combined
        or "telecommute" in combined
        or bool(restr_low)
    )
    has_hybrid = work_mode_hint.lower() == "hybrid" or "hybrid" in loc_low or "hybrid" in desc_low[:600]
    has_onsite = work_mode_hint.lower() in {"onsite", "on-site"} or "on-site" in loc_low or "onsite" in loc_low

    if has_hybrid and not ("remote" in loc_low and "hybrid" not in loc_low):
        work_mode = "hybrid"
    elif has_remote and not has_onsite:
        work_mode = "remote"
    elif has_onsite:
        work_mode = "onsite"
    elif loc_low and not has_remote:
        work_mode = "onsite"
    else:
        work_mode = "unknown"

    city = ""
    state = ""
    country = ""

    # Check Indian city tiers cleanly
    in_mumbai = any(m in loc_low for m in _INDIA_CITIES_TIER_3)
    in_pune = any(m in loc_low for m in _INDIA_CITIES_TIER_4)
    in_hyd = any(m in loc_low for m in _INDIA_CITIES_TIER_5)
    in_blr = any(m in loc_low for m in _INDIA_CITIES_TIER_6)
    in_ncr = any(m in loc_low for m in _INDIA_CITIES_TIER_7)
    in_india = (
        in_mumbai or in_pune or in_hyd or in_blr or in_ncr
        or "in" in countries_low
        or "india" in countries_low
        or any(m in loc_low for m in _INDIA_OTHER_MARKERS)
        or any("india" in r for r in restr_low)
    )

    if in_mumbai:
        city, state, country = "Mumbai", "Maharashtra", "India"
    elif in_pune:
        city, state, country = "Pune", "Maharashtra", "India"
    elif in_hyd:
        city, state, country = "Hyderabad", "Telangana", "India"
    elif in_blr:
        city, state, country = "Bengaluru", "Karnataka", "India"
    elif in_ncr:
        city, state, country = "Delhi NCR", "Delhi NCR", "India"
    elif in_india:
        country = "India"

    if work_mode == "remote":
        # Check explicit country/timezone restrictions BEFORE calling anything India-eligible
        if restr_low:
            if any("india" in r or "worldwide" in r or "anywhere" in r or "global" in r for r in restr_low):
                if in_india and all("india" in r for r in restr_low):
                    return 1, "remote", "india_remote", f"Allowed: {', '.join(location_restrictions or [])}", city, state, "India"
                return 2, "remote", "global_remote_india_eligible", f"Allowed: {', '.join(location_restrictions or [])}", city, state, country or "Worldwide"
            return 2, "remote", "country_restricted", f"Restricted to: {', '.join(location_restrictions or [])}", city, state, (location_restrictions or [""])[0]

        if any(rc in combined for rc in _RESTRICTED_COUNTRIES):
            return 2, "remote", "country_restricted", "Country-restricted remote posting", city, state, country or "Restricted"

        # If location_raw names a specific foreign country/city alongside Remote without India/Worldwide, mark country_restricted
        if any(fl in loc_low for fl in _FOREIGN_REMOTE_LOCATIONS) and not any(
            gm in combined for gm in _GLOBAL_OPEN_MARKERS
        ) and not in_india:
            return 2, "remote", "country_restricted", f"Location-scoped remote ({location_raw})", city, state, country or location_raw[:120]

        if in_india and ("india" in loc_low or "in" in countries_low or "ist" in combined or "india" in desc_low[:600]):
            return 1, "remote", "india_remote", "Remote within India", city, state, "India"

        if any(gm in combined for gm in _GLOBAL_OPEN_MARKERS):
            return 2, "remote", "global_remote_india_eligible", "Explicitly global / India-eligible remote", city, state, country or "Worldwide"

        if tz_list and not any("5.5" in t or "ist" in t.lower() or "asia/kolkata" in t.lower() for t in tz_list):
            return 2, "remote", "timezone_restricted", f"Timezone restriction: {', '.join(tz_list)}", city, state, country or "Restricted"

        # Remote keyword alone NEVER proves India eligibility
        return 2, "remote", "unknown", "Remote without explicit geographic eligibility evidence", city, state, country

    if in_mumbai:
        return 3, work_mode, "not_remote", "", city, state, "India"
    if in_pune:
        return 4, work_mode, "not_remote", "", city, state, "India"
    if in_hyd:
        return 5, work_mode, "not_remote", "", city, state, "India"
    if in_blr:
        return 6, work_mode, "not_remote", "", city, state, "India"
    if in_ncr:
        return 7, work_mode, "not_remote", "", city, state, "India"
    if in_india:
        return 8, work_mode, "not_remote", "", city, state, "India"

    # Non-India location -> Tier 9 (International relocation / visa-sponsored)
    return 9, work_mode, "not_remote", "", city, state, (location_raw or "International")[:120]


def extract_experience_bounds(text: str, title: str = "") -> tuple[float | None, float | None, bool]:
    if not text and not title:
        return None, None, False
    range_m = _EXP_RANGE_RE.search(text)
    if range_m:
        lo, hi = float(range_m.group(1)), float(range_m.group(2))
        strict = bool(_STRICT_EXP_RE.search(text)) and not bool(_FLEXIBLE_EXP_RE.search(text))
        return lo, hi, strict
    min_m = _EXP_MIN_RE.search(text)
    if min_m:
        val = float(min_m.group(1) or min_m.group(2))
        strict = bool(_STRICT_EXP_RE.search(text)) or ("+" in min_m.group(0) and not bool(_FLEXIBLE_EXP_RE.search(text)))
        return val, None, strict

    title_low = (title or "").lower()
    if re.search(r"\b(staff|principal|architect|director|vp|head of)\b", title_low):
        return 6.0, None, True
    if re.search(r"\b(senior|sr\.?|lead|manager)\b", title_low):
        return 4.0, None, False
    if any(kw in f"{title_low} {text.lower()}" for kw in ("fresher", "entry level", "entry-level", "new grad", "graduate", "0-1 year", "intern")):
        return 0.0, 1.0, False
    return None, None, False


def extract_job_skills(text: str, hint_skills: list[str] | None = None) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for s in hint_skills or []:
        cleaned = s.strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            found.append(cleaned)
    low = text.lower()
    for skill in _TECH_SKILLS:
        pat = r"(?<!\w)" + re.escape(skill) + r"(?!\w)"
        if re.search(pat, low) and skill.lower() not in seen:
            seen.add(skill.lower())
            found.append(skill.upper() if len(skill) <= 3 else skill.title())
    return found


def classify_employment_type(title: str, hint: str, text: str) -> str:
    combined = f"{title} {hint}".lower()
    if "intern" in combined:
        return "internship"
    if "contract" in combined or "contractor" in combined:
        return "contract"
    if "freelance" in combined:
        return "freelance"
    if any(k in combined for k in ("full-time", "full time", "permanent", "full_time")):
        return "full_time"
    if "internship" in text[:400].lower():
        return "internship"
    return "full_time" if title else "unknown"


def compute_dedup_fingerprint(
    *,
    employer_slug: str,
    requisition_id: str,
    canonical_title: str,
    city: str,
    country: str,
    work_mode: str,
    official_apply_url: str,
) -> str:
    """Deduplicate by employer+requisition first; otherwise conservative title+employer+location."""
    req_clean = re.sub(r"[^a-z0-9_-]+", "", requisition_id.lower()) if requisition_id else ""
    if req_clean:
        key = f"req|{employer_slug}|{req_clean}"
    else:
        title_norm = re.sub(r"[^a-z0-9]+", " ", canonical_title.lower()).strip()
        loc_norm = re.sub(r"[^a-z0-9]+", " ", f"{city} {country} {work_mode}".lower()).strip()
        url_norm = canonicalize_url(official_apply_url)
        # Never merge distinct locations even if title + company match
        key = f"job|{employer_slug}|{title_norm}|{loc_norm}|{url_norm if not loc_norm else ''}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def normalize_candidate(cand: RawJobCandidate) -> NormalizedJob:
    """Deterministically normalize and sanitize a raw job candidate from any source adapter."""
    sanitized = sanitize_untrusted_text(cand.description_html_or_text)
    employer_slug = normalize_employer_slug(cand.employer_name)
    geo_tier, work_mode, remote_scope, restrictions_text, city, state, country = classify_geo_and_remote(
        location_raw=cand.location_raw,
        description_text=sanitized.clean_text,
        countries=cand.countries,
        location_restrictions=cand.location_restrictions,
        timezone_restrictions=cand.timezone_restrictions,
        work_mode_hint=cand.work_mode_hint,
    )
    exp_min, exp_max, exp_strict = extract_experience_bounds(f"{cand.title}\n{sanitized.clean_text}", title=cand.title)
    skills = extract_job_skills(f"{cand.title}\n{sanitized.clean_text}", cand.skills_hint)
    emp_type = classify_employment_type(cand.title, cand.employment_type_hint, sanitized.clean_text)

    canon_url = canonicalize_url(cand.source_url)
    apply_url = canonicalize_url(cand.apply_url or cand.source_url)

    # Verification status honesty: never mark expired/closed as open; never blindly upgrade aggregators
    now_utc = datetime.now(timezone.utc)
    if cand.is_closed or (cand.expires_at and cand.expires_at.replace(tzinfo=timezone.utc) < now_utc):
        ver_status = "expired"
    elif any(phrase in sanitized.clean_text.lower() for phrase in ("no longer accepting applications", "position has been filled", "job is closed")):
        ver_status = "expired"
    elif cand.is_direct_ats:
        ver_status = "verified_open"
    else:
        ver_status = "probably_open"

    req_degree = ""
    degree_strict = False
    deg_m = re.search(r"(b\.?tech|b\.?e\.?|bachelor|master|m\.?tech|phd|computer science)", sanitized.clean_text, re.IGNORECASE)
    if deg_m:
        req_degree = deg_m.group(0)
        degree_strict = bool(re.search(r"(required|must\s+hold|mandatory).{0,30}(degree|bachelor|master|phd)", sanitized.clean_text, re.IGNORECASE))

    salary_known = cand.salary_min is not None or cand.salary_max is not None
    fp = compute_dedup_fingerprint(
        employer_slug=employer_slug,
        requisition_id=cand.requisition_id,
        canonical_title=cand.title,
        city=city,
        country=country,
        work_mode=work_mode,
        official_apply_url=apply_url,
    )

    return NormalizedJob(
        employer_name=cand.employer_name.strip()[:240] or "Unknown Employer",
        employer_slug=employer_slug,
        canonical_title=cand.title.strip()[:300],
        normalized_role_family=classify_role_family(cand.title),
        requisition_id=cand.requisition_id.strip()[:160],
        canonical_url=canon_url[:1000],
        official_apply_url=apply_url[:1000],
        location_raw=cand.location_raw.strip()[:240],
        city=city[:120],
        state=state[:120],
        country=country[:120],
        geo_tier=geo_tier,
        work_mode=work_mode,
        remote_scope=remote_scope,
        remote_restrictions_text=restrictions_text[:1000],
        employment_type=emp_type,
        experience_min_years=exp_min,
        experience_max_years=exp_max,
        experience_strict=exp_strict,
        salary_min=cand.salary_min,
        salary_max=cand.salary_max,
        salary_currency=cand.salary_currency[:16],
        salary_period=cand.salary_period[:24],
        salary_known=salary_known,
        required_skills=skills,
        preferred_skills=[],
        required_degree=req_degree[:160],
        degree_strict=degree_strict,
        description_text=cand.description_html_or_text[:45000],
        description_sanitized=sanitized.clean_text[:45000],
        injection_flags=sanitized.flags,
        verification_status=ver_status,
        posted_at=cand.posted_at,
        expires_at=cand.expires_at,
        dedup_fingerprint=fp,
    )
