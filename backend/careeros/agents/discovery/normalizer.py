"""Worker 8: Deterministic normalization, geo-tier classification, skill/experience extraction, and deduplication."""

from __future__ import annotations

import hashlib
import re
from careeros.security.url_guard import validate_link
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from careeros.security.sanitizer import detect_suspicious_job_signals, sanitize_untrusted_text

_INDIA_CITIES_TIER_3 = (
    "mumbai",
    "navi mumbai",
    "thane",
    "vashi",
    "airoli",
    "powai",
    "andheri",
    "bandra",
    "lower parel",
    "belapur",
)
_INDIA_CITIES_TIER_4 = ("pune", "hinjewadi", "kharadi", "baner", "magarpatta")
_INDIA_CITIES_TIER_5 = ("hyderabad", "secunderabad", "gachibowli", "madhapur", "hitech city")
_INDIA_CITIES_TIER_6 = (
    "bangalore",
    "bengaluru",
    "whitefield",
    "koramangala",
    "indiranagar",
    "electronic city",
)
_INDIA_CITIES_TIER_7 = (
    "delhi",
    "new delhi",
    "delhi ncr",
    "ncr",
    "gurgaon",
    "gurugram",
    "noida",
    "greater noida",
    "faridabad",
    "ghaziabad",
)
_INDIA_OTHER_MARKERS = (
    "india",
    "chennai",
    "kolkata",
    "ahmedabad",
    "jaipur",
    "kochi",
    "chandigarh",
    "indore",
    "coimbatore",
    "trivandrum",
    "thiruvananthapuram",
    "bhubaneswar",
    "nagpur",
    "lucknow",
    "surat",
    "vadodara",
    "mysore",
    "mysuru",
    "maharashtra",
    "karnataka",
    "telangana",
    "tamil nadu",
    "uttar pradesh",
    "haryana",
    "kerala",
    "gujarat",
    "west bengal",
)

_RESTRICTED_COUNTRIES = (
    "us only",
    "usa only",
    "u.s. only",
    "united states only",
    "united states",
    "us-based",
    "must reside in the us",
    "us citizen",
    "us work authorization",
    "uk only",
    "united kingdom only",
    "canada only",
    "eu only",
    "europe only",
    "germany only",
    "australia only",
    "poland",
    "brazil only",
    "latam only",
    "americas only",
    "north america only",
    "emea only",
    "apac excluding india",
)

_FOREIGN_REMOTE_LOCATIONS = (
    "united states",
    "usa",
    "u.s.",
    "san francisco",
    "new york",
    "seattle",
    "austin",
    "boston",
    "united kingdom",
    "uk",
    "london",
    "canada",
    "toronto",
    "vancouver",
    "germany",
    "berlin",
    "munich",
    "france",
    "paris",
    "sweden",
    "stockholm",
    "spain",
    "madrid",
    "barcelona",
    "portugal",
    "lisbon",
    "serbia",
    "belgrade",
    "netherlands",
    "amsterdam",
    "ireland",
    "dublin",
    "japan",
    "tokyo",
    "singapore",
    "australia",
    "sydney",
    "melbourne",
    "south africa",
    "europe",
    "emea",
    "north america",
    "latam",
    "korea",
    "poland",
    "brazil",
    "mexico",
    "middle east",
)

_GLOBAL_OPEN_MARKERS = (
    "worldwide",
    "work from anywhere",
    "anywhere in the world",
    "global remote",
    "remote global",
    "any location",
    "india eligible",
    "accepts india",
    "open to india",
)

_TECH_SKILLS = [
    "python",
    "sql",
    "postgresql",
    "mysql",
    "pandas",
    "numpy",
    "scikit-learn",
    "sklearn",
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
    "genai",
    "nlp",
    "computer vision",
    "transformers",
    "huggingface",
    "fastapi",
    "flask",
    "django",
    "docker",
    "kubernetes",
    "aws",
    "gcp",
    "azure",
    "mlflow",
    "airflow",
    "spark",
    "pyspark",
    "tableau",
    "power bi",
    "statistics",
    "a/b testing",
    "faiss",
    "pgvector",
    "qdrant",
    "pinecone",
    "chromadb",
    "openai",
    "anthropic",
    "git",
    "linux",
    "ci/cd",
    "mlops",
    "data analysis",
    "etl",
    "rust",
    "cuda",
    "c++",
    "golang",
    "spacy",
    "opencv",
    "vllm",
    "bert",
]

_ROLE_FAMILY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "genai_engineer",
        ("generative ai", "genai", "llm", "rag", "prompt engineer", "agentic", "ai agent"),
    ),
    (
        "ml_engineer",
        (
            "machine learning",
            "ml engineer",
            "mlops",
            "deep learning",
            "computer vision",
            "nlp",
            "applied ml",
            "python ml",
        ),
    ),
    ("ai_engineer", ("ai engineer", "applied ai", "artificial intelligence", "ai developer")),
    (
        "data_scientist",
        ("data scientist", "data science", "applied scientist", "decision scientist"),
    ),
    ("data_analyst", ("data analyst", "analytics engineer", "business analyst", "bi analyst", "mis analyst", "reporting analyst")),
]

_EXP_RANGE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:(?:years?|yrs?)\s*)?(?:-|to|–|—)\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_EXP_MIN_RE = re.compile(
    r"(?:minimum|at\s+least|min\.?)?\s*(\d+(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)\b|"
    r"(?:minimum|at\s+least)\s*(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_STRICT_EXP_RE = re.compile(
    r"(?:minimum|at\s+least|must\s+have|required|non-negotiable|strictly).{0,40}(?:years?|yrs?)",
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
    is_lead: bool = False
    retention_mode: str = "full"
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
    is_lead: bool = False
    retention_mode: str = "full"
    legal_eligibility: dict[str, Any] = field(default_factory=dict)


def canonicalize_url(url: str) -> str:
    """Strip noisy tracking parameters (utm_*, src, ref) while preserving substantive query params."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        return url.strip()
    drop_prefixes = ("utm_", "gh_src", "lever-source", "src", "ref", "fbclid", "gclid", "mc_cid", "mc_eid")
    kept = sorted(
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not any(k.lower().startswith(p) for p in drop_prefixes)
    )
    clean_path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", urlencode(kept), "")
    )


def normalize_employer_slug(name: str) -> str:
    cleaned = re.sub(
        r"\b(inc|llc|ltd|pvt|private|limited|corp|corporation|co)\b\.?", "", name.lower()
    )
    slug = re.sub(r"[^a-z0-9]+", "-", cleaned).strip("-")
    return slug or "unknown-employer"


def classify_role_family(title: str) -> str:
    low = title.lower()
    for family, keywords in _ROLE_FAMILY_RULES:
        if any(re.search(r"(?<!\w)" + re.escape(kw) + r"(?!\w)", low) for kw in keywords):
            return family
    return "other"


def target_families(roles: list[str]) -> set[str]:
    return {classify_role_family(role) for role in roles} - {"other"}


def is_target_role(
    title: str,
    family: str,
    roles: list[str],
    *,
    related_roles: list[str] | None = None,
    description: str = "",
    skills: list[str] | None = None,
) -> bool:
    """Match configured core + related roles across titles and ML duties/skills."""
    active_roles = [r.strip() for r in (roles or []) + (related_roles or []) if r and r.strip()]
    if not active_roles:
        return True
    families = target_families(active_roles)
    if family in families:
        return True
    title_low = title.lower()
    if any(role.lower() in title_low for role in active_roles):
        return True
    # Match duties & skills for Python+ML / NLP / CV / Applied ML roles even when title is generic
    if description or skills:
        duty_blob = f"{title_low} {' '.join(skills or []).lower()} {description[:1200].lower()}"
        ml_signals = (
            "machine learning",
            "deep learning",
            "scikit-learn",
            "pytorch",
            "tensorflow",
            "rag",
            "llm",
            "nlp",
            "computer vision",
            "mlops",
        )
        if family in {"ml_engineer", "data_scientist", "ai_engineer", "genai_engineer"}:
            return True
        if "python ml" in " ".join(r.lower() for r in active_roles) and (
            "python" in duty_blob and any(sig in duty_blob for sig in ml_signals)
        ):
            return True
        if any(
            kw in duty_blob
            for kw in ("data science", "machine learning model", "train model", "ml pipeline")
        ) and not re.search(r"\b(?:sales|hr|recruiter|video|marketing)\b", title_low):
            return True
    return False


def matches_preset_filters(
    *,
    title: str,
    family: str,
    employment_type: str,
    target_roles: list[str],
    related_roles: list[str] | None = None,
    allowed_employment_types: list[str] | None = None,
    excluded_keywords: list[str] | None = None,
    description: str = "",
    skills: list[str] | None = None,
) -> tuple[bool, str]:
    """Single shared filter used consistently across retrieval, matching, feed, and briefings."""
    active_roles = [r.strip() for r in (target_roles or []) + (related_roles or []) if r and r.strip()]
    active_low = " ".join(r.lower() for r in active_roles)
    title_low = (title or "").lower()
    allowed_types = {t.lower() for t in (allowed_employment_types or [])}

    for kw in excluded_keywords or []:
        k = kw.strip().lower()
        if not k:
            continue
        # Respect explicit user opt-ins (e.g., if user explicitly adds Data Analyst or Senior or internship)
        if k in active_low:
            continue
        if k in {"intern", "internship"} and "internship" in allowed_types:
            continue
        if k in {"contract", "freelance", "part-time"} and k.replace("-", "_") in allowed_types:
            continue
        if k in {"senior", "sr", "lead", "staff", "principal", "director"} and re.search(
            r"\b(?:junior|entry[- ]level|associate|fresher|intern)\b", title_low
        ):
            continue
        if re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", title_low):
            return False, f"Title excluded by user keyword '{kw}'"

    if (
        allowed_types
        and employment_type != "unknown"
        and employment_type.lower() not in allowed_types
    ):
        return False, f"Employment type '{employment_type}' excluded"

    if not is_target_role(
        title,
        family,
        target_roles,
        related_roles=related_roles,
        description=description,
        skills=skills,
    ):
        return False, "Role outside target/related DS & ML selection"

    return True, "matches"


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
    combined = f"{loc_low}\n{desc_low}"
    countries_low = [c.lower() for c in (countries or []) if c]
    restr_low = [r.lower() for r in (location_restrictions or []) if r]
    tz_list = [str(t) for t in (timezone_restrictions or []) if t]

    has_remote = (
        work_mode_hint.lower() == "remote"
        or "remote" in loc_low
        or "work from home" in combined
        or "telecommute" in combined
        or bool(restr_low)
        or bool(re.search(r"\b(?:fully remote|remote (?:from|within|in) india)\b", desc_low))
    )
    has_hybrid = (
        work_mode_hint.lower() == "hybrid" or "hybrid" in loc_low or "hybrid" in desc_low[:600]
    )
    has_onsite = (
        work_mode_hint.lower() in {"onsite", "on-site"}
        or "on-site" in loc_low
        or "onsite" in loc_low
    )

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
    def has_place(m: str) -> bool:
        return bool(re.search(r"\b" + re.escape(m) + r"\b", loc_low))

    in_mumbai = any(has_place(m) for m in _INDIA_CITIES_TIER_3)
    in_pune = any(has_place(m) for m in _INDIA_CITIES_TIER_4)
    in_hyd = any(has_place(m) for m in _INDIA_CITIES_TIER_5)
    in_blr = any(has_place(m) for m in _INDIA_CITIES_TIER_6)
    in_ncr = any(has_place(m) for m in _INDIA_CITIES_TIER_7)
    in_india = (
        in_mumbai
        or in_pune
        or in_hyd
        or in_blr
        or in_ncr
        or "in" in countries_low
        or "india" in countries_low
        or any(has_place(m) for m in _INDIA_OTHER_MARKERS)
        or any(r in {"india", "in"} for r in restr_low)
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
        allowed = ", ".join(location_restrictions or countries or [])
        evidence = " · ".join(filter(None, [location_raw, allowed]))
        restriction = re.search(
            r"\b(?:(?:except|excluding|excludes|outside|not (?:available |open )?(?:to |in )?)\s*india|"
            r"(?:us|u\.s\.|usa|uk|canada|europe|eu|emea|united states|latam|germany|americas|north america)[ -]only|"
            r"must (?:be (?:based|located)|reside|live) in (?:the )?(?:us|usa|united states|uk|canada|eu|europe)|"
            r"us (?:citizenship|work authorization) required|us-based only)\b",
            f"{combined}\n{allowed.lower()}",
        )
        if restriction:
            return 2, work_mode, "country_restricted", restriction.group(), city, state, country
        foreign = any(has_place(m) for m in (*_FOREIGN_REMOTE_LOCATIONS, "us", "eu", "latam"))
        allowed_in = bool(set(restr_low) & {"india", "in"}) or bool(
            re.search(r"\bindia\b", allowed, re.I)
        )
        global_scope = re.search(
            r"\b(?:worldwide|anywhere in the world|global remote|remote global|work from anywhere)\b",
            loc_low + " " + allowed.lower(),
        )
        explicit = re.search(
            r"\b(?:remote (?:from|within|in) india|open to (?:candidates in )?india|accepts india|india eligible|open worldwide|work from anywhere in the world)\b",
            description_text,
            re.I,
        )
        if (restr_low or countries_low) and not (
            allowed_in or "in" in countries_low or global_scope
        ):
            scope = (
                "unknown"
                if re.search(r"apac|asia|multiple|anywhere", allowed, re.I)
                else "country_restricted"
            )
            return 2, work_mode, scope, evidence, city, state, country
        if foreign and not in_india and not allowed_in:
            return 2, work_mode, "country_restricted", evidence, city, state, country
        timezone_rule = re.search(
            r"\b(?:must|required|mandatory|expected to)\b[^.;\n]{0,48}?\b(?:us|u\.s\.|pst|est|gmt|cet|pacific|eastern) (?:working |business |core )?(?:hours|timezone|time zone|time)\b",
            combined,
            re.I,
        )
        if timezone_rule:
            return 2, work_mode, "timezone_restricted", timezone_rule.group(), city, state, country
        if tz_list and not any(
            t.lower() in {"5.5", "ist", "asia/kolkata", "+05:30", "utc+05:30"} for t in tz_list
        ):
            return (
                2,
                work_mode,
                "timezone_restricted",
                evidence + " · " + ", ".join(tz_list),
                city,
                state,
                country,
            )
        if (
            global_scope
            or (
                (allowed_in or in_india)
                and (foreign or len(restr_low) > 1 or len(countries_low) > 1)
            )
            or explicit
            and not in_india
        ):
            return (
                2,
                work_mode,
                "global_remote_india_eligible",
                evidence + " " + (explicit.group() if explicit else ""),
                city,
                state,
                country or "Worldwide",
            )
        if in_india or allowed_in:
            return 1, work_mode, "india_remote", evidence, city, state, "India"
        return 2, work_mode, "unknown", evidence or "Remote", city, state, country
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


def extract_experience_bounds(
    text: str, title: str = ""
) -> tuple[float | None, float | None, bool]:
    if not text and not title:
        return None, None, False
    # Include the title for older listings. Normalize only numeric experience shorthand.
    if title and not text.startswith(title):
        text = title + "\n" + text
    text = re.sub(r"(?<=\d)(\s*\+?\s*)yoe\b", r"\1 years", text, flags=re.I)
    # Resolve distinct requirements locally. A bonus skill in another
    # sentence must not weaken an explicit minimum for the overall role.
    candidates = []
    for pattern in (_EXP_RANGE_RE, _EXP_MIN_RE):
        for found in pattern.finditer(text):
            if pattern == _EXP_RANGE_RE:
                lo, hi = map(float, found.groups())
                if lo > hi:
                    continue
            else:
                # A second match on the 7+ in "4–7+ YOE" would turn a range into a 7-year floor.
                if re.search(r"\d\s*(?:-|–|—|to)\s*$", text[max(0, found.start()-12):found.start()]):
                    continue
                lo, hi = float(found[1] or found[2]), None
            if lo > 60:
                continue
            before = re.split(r"[.;\n]", text[max(0, found.start() - 50) : found.start()])[-1]
            after = re.split(r"[.;\n]", text[found.end() : found.end() + 60])[0]
            context = before + found.group() + after
            strict = bool(
                _STRICT_EXP_RE.search(context)
                or re.search(r"\b(?:mandatory|required|minimum)\b", after, re.I)
            )
            strict = strict or ("+" in found.group() and not _FLEXIBLE_EXP_RE.search(context))
            candidates.append((lo, hi, strict))
    for match in re.finditer(
        r"\b(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b(?: of [^.;\n]{1,45})? (?:is )?(?:required|mandatory|minimum)\b",
        text,
        re.I,
    ):
        if not re.search(r"(?:-|–|—|to)\s*$", text[: match.start()][-6:]):
            candidates.append((float(match[1]), None, True))
    if candidates:
        return max(candidates, key=lambda row: (row[2], row[0]))
    exact = re.search(r"\b(\d{1,2}(?:\.\d+)?)\s*yoe\b", title, re.I)
    if exact:
        return float(exact[1]), None, False
    upper = re.search(r"\bup to (\d+)\s*(?:years?|yrs?)\b", text, re.I)
    if upper:
        return None, float(upper[1]), False
    title_low = (title or "").lower()
    # Seniority labels are signals, never evidence of a numeric employment requirement.
    if re.search(
        r"\b(?:fresher|entry.level|new grad|graduate trainee|intern|internship)\b", title_low
    ):
        return 0.0, None, False
    return None, None, False


def extract_job_skills_split(
    text: str, hint_skills: list[str] | None = None
) -> tuple[list[str], list[str], list[str]]:
    """Return (required_skills, preferred_skills, strictly_mandatory_skills)."""
    mandatory: list[str] = []
    preferred: list[str] = []
    neutral: list[str] = []
    seen_all: set[str] = set()

    for s in hint_skills or []:
        cleaned = s.strip()
        if cleaned and cleaned.lower() not in seen_all:
            seen_all.add(cleaned.lower())
            neutral.append(cleaned)

    def _find_in_clause(clause: str) -> list[str]:
        low_c = clause.lower()
        hits: list[str] = []
        for skill in _TECH_SKILLS:
            pat = r"(?<!\w)" + re.escape(skill) + r"(?!\w)"
            if re.search(pat, low_c):
                hits.append(skill.upper() if len(skill) <= 3 else skill.title())
        return hits

    for clause in re.split(r"[;\n]|\.\s+", text or ""):
        low_c = clause.lower()
        if not low_c.strip():
            continue
        pref_flag = bool(
            re.search(
                r"\b(?:preferred|nice[- ]to[- ]have|good[- ]to[- ]have|bonus|a\s+plus|optional|advantageous)\b",
                low_c,
            )
        )
        mand_flag = bool(
            re.search(
                r"\b(?:must\s+have|required|mandatory|non[- ]negotiable|essential)\b",
                low_c,
            )
        )
        for sk in _find_in_clause(clause):
            if mand_flag and not pref_flag:
                if sk.lower() not in {x.lower() for x in mandatory}:
                    mandatory.append(sk)
            elif pref_flag and not mand_flag:
                if sk.lower() not in {x.lower() for x in preferred}:
                    preferred.append(sk)
            else:
                if sk.lower() not in {x.lower() for x in neutral}:
                    neutral.append(sk)

    req_list: list[str] = []
    seen_req: set[str] = set()
    for sk in mandatory + neutral:
        if sk.lower() not in seen_req:
            seen_req.add(sk.lower())
            req_list.append(sk)

    # Do not demote skills already proved mandatory or generally required to preferred-only
    pref_only = [sk for sk in preferred if sk.lower() not in seen_req]
    return req_list, pref_only, mandatory


def extract_job_skills(text: str, hint_skills: list[str] | None = None) -> list[str]:
    req_list, _, _ = extract_job_skills_split(text, hint_skills)
    return req_list


def classify_employment_type_detailed(title: str, hint: str, text: str) -> tuple[str, str]:
    """Return (employment_type, conflict_note) honoring description full-time when hint is blank."""
    title_low = (title or "").lower()
    hint_low = (hint or "").lower().strip()
    desc_low = (text or "")[:2000].lower()

    has_grad_perm = bool(
        re.search(r"\b(?:graduate\s+(?:engineer|data\s+scientist|ml\s+engineer|role)|permanent)\b", title_low + " " + desc_low)
    )
    has_unpaid_or_intern = bool(
        re.search(r"\b(?:intern(?:ship)?|unpaid\s+training|stipend|training[- ]to[- ]hire)\b", title_low + " " + hint_low)
    ) or (not has_grad_perm and bool(re.search(r"\b(?:internship|summer intern|unpaid training)\b", desc_low[:600])))
    has_contract = bool(
        re.search(r"\b(?:contract(?:or)?|contract[- ]only|contract[- ]to[- ]hire|6[- ]month contract)\b", title_low + " " + hint_low + " " + desc_low[:800])
    )
    has_freelance = "freelance" in (title_low + " " + hint_low + " " + desc_low[:600])
    has_part_time = bool(re.search(r"\bpart[-_ ]?time\b", title_low + " " + hint_low + " " + desc_low[:600]))
    has_full_time = bool(
        re.search(r"\b(?:full[- ]time|full_time|permanent(?:\s+role|\s+position|\s+employment)?)\b", f"{title_low} {hint_low} {desc_low}")
    )

    signals = []
    if has_unpaid_or_intern:
        signals.append("internship")
    if has_contract:
        signals.append("contract")
    if has_freelance:
        signals.append("freelance")
    if has_part_time:
        signals.append("part_time")
    if has_full_time:
        signals.append("full_time")

    if len(set(signals)) > 1:
        # Conflicting metadata/text must never blindly pass full-time or be guessed
        if has_unpaid_or_intern:
            return "internship", f"Conflicting employment signals ({', '.join(signals)}); internship/training marker present."
        if has_contract:
            return "contract", f"Conflicting employment signals ({', '.join(signals)}); contract marker present."
        return "unknown", f"Conflicting employment signals ({', '.join(signals)}); verify with employer."

    if has_unpaid_or_intern:
        return "internship", ""
    if has_freelance:
        return "freelance", ""
    if has_contract:
        return "contract", ""
    if has_part_time:
        return "part_time", ""
    if has_full_time or hint_low in {"full_time", "full-time", "full time", "permanent"}:
        return "full_time", ""
    return "unknown", ""


def classify_employment_type(title: str, hint: str, text: str) -> str:
    emp_type, _ = classify_employment_type_detailed(title, hint, text)
    return emp_type


_VISA_NEG_RE = re.compile(
    r"(?:\b(?:do\s+not|does\s+not|don't|doesn't|cannot|can't|unable\s+to|will\s+not|won't|not\s+able\s+to|never|without|no)\b[^.;\n]{0,45}\b(?:visa\s+sponsorship|sponsorship|sponsor\b)|"
    r"\b(?:visa\s+sponsorship|sponsorship)\b[^.;\n]{0,30}\b(?:not\s+available|not\s+provided|not\s+offered|unavailable)\b|"
    r"\bmust\s+already\s+(?:be\s+)?(?:authorized|hold\s+(?:valid\s+)?work\s+authorization)|"
    r"\bcitizens?\s+only\b|\bus\s+citizens?\s+required\b)",
    re.I,
)
_VISA_POS_RE = re.compile(
    r"\b(?:visa\s+sponsorship\s+(?:provided|offered|available|supported)|will\s+sponsor|offer\s+(?:work\s+)?visa\s+sponsorship|sponsors?\s+(?:work\s+)?visas?)\b",
    re.I,
)
_VISA_COND_RE = re.compile(
    r"\b(?:conditional|case[- ]by[- ]case|may\s+sponsor|select\s+(?:candidates|roles))\b[^.;\n]{0,45}\b(?:visa|sponsor)\b",
    re.I,
)
_RELOC_POS_RE = re.compile(
    r"\b(?:relocation\s+(?:package|assistance|support|provided|offered)|relocate)\b",
    re.I,
)
_RELOC_NEG_RE = re.compile(
    r"\bno\s+relocation\b|\brelocation\s+(?:not\s+available|not\s+offered|not\s+provided)\b",
    re.I,
)


def analyze_legal_and_visa_axes(
    *,
    geo_tier: int,
    work_mode: str,
    remote_scope: str,
    restrictions_text: str,
    description_text: str,
    location_raw: str,
) -> dict[str, Any]:
    """Build structured M02 eligibility axes separated from geographic location."""
    text = f"{location_raw}\n{description_text}"
    india_axis = {"status": "unknown", "evidence": restrictions_text or location_raw}
    if remote_scope in {"india_remote", "global_remote_india_eligible"} or (
        3 <= geo_tier <= 8
    ):
        india_axis = {
            "status": "confirmed",
            "evidence": restrictions_text or f"India geo tier {geo_tier} ({location_raw})",
        }
    elif remote_scope == "country_restricted":
        india_axis = {
            "status": "ruled_out",
            "evidence": restrictions_text or location_raw,
        }

    payroll = {"status": "unknown", "evidence": ""}
    if "eor" in text.lower() or "employer of record" in text.lower() or (3 <= geo_tier <= 8):
        payroll = {"status": "confirmed", "evidence": "Local payroll / EOR signal"}
    elif remote_scope == "country_restricted":
        payroll = {"status": "ruled_out", "evidence": restrictions_text or location_raw}

    residency = {"status": "unknown", "evidence": ""}
    if remote_scope == "country_restricted":
        residency = {"status": "ruled_out", "evidence": restrictions_text or location_raw}
    elif 3 <= geo_tier <= 8 or remote_scope in {"india_remote", "global_remote_india_eligible"}:
        residency = {"status": "confirmed", "evidence": "India residency compatible"}

    tz = {"status": "unknown", "evidence": ""}
    if remote_scope == "timezone_restricted":
        tz = {"status": "conflicting", "evidence": restrictions_text}
    elif remote_scope == "india_remote" or "ist" in text.lower():
        tz = {"status": "confirmed", "evidence": "IST / India time compatible"}

    reloc = {"status": "unknown", "evidence": ""}
    if _RELOC_NEG_RE.search(text):
        reloc = {"status": "ruled_out", "evidence": _RELOC_NEG_RE.search(text).group()}  # type: ignore[union-attr]
    elif _RELOC_POS_RE.search(text):
        reloc = {"status": "confirmed", "evidence": _RELOC_POS_RE.search(text).group()}  # type: ignore[union-attr]

    # Parse clause-by-clause so negation NEVER ALSO matches a positive pattern inside the same clause
    has_neg = None
    has_pos = None
    has_cond = None
    for clause in re.split(r"[.;\n]+", text):
        c = clause.strip()
        if not c:
            continue
        if _VISA_NEG_RE.search(c):
            has_neg = has_neg or _VISA_NEG_RE.search(c)
        elif _VISA_COND_RE.search(c):
            has_cond = has_cond or _VISA_COND_RE.search(c)
        elif _VISA_POS_RE.search(c):
            has_pos = has_pos or _VISA_POS_RE.search(c)
    if has_neg and (has_pos or has_cond):
        visa = {
            "status": "conflicting",
            "evidence": f"Conflicting visa clauses: '{has_neg.group()}' vs '{(has_pos or has_cond).group()}'",  # type: ignore[union-attr]
        }
    elif has_neg:
        visa = {"status": "ruled_out", "evidence": has_neg.group()}
    elif has_cond:
        visa = {"status": "unknown", "evidence": f"Conditional visa policy: {has_cond.group()}"}
    elif has_pos:
        visa = {"status": "confirmed", "evidence": has_pos.group()}
    else:
        visa = {
            "status": "unknown",
            "evidence": "Relocation mentioned without explicit visa sponsorship"
            if reloc["status"] == "confirmed"
            else "Visa sponsorship policy not stated",
        }

    return {
        "india_eligible": india_axis,
        "payroll": payroll,
        "residency": residency,
        "timezone": tz,
        "relocation": reloc,
        "visa_sponsorship": visa,
    }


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
    req_clean = requisition_id.casefold().strip()
    if req_clean:
        key = f"req|{employer_slug}|{req_clean}|{city.casefold()}|{country.casefold()}"
    else:
        title_norm = re.sub(r"[^a-z0-9]+", " ", canonical_title.lower()).strip()
        loc_norm = re.sub(r"[^a-z0-9]+", " ", f"{city} {country} {work_mode}".lower()).strip()
        url_norm = canonicalize_url(official_apply_url)
        # Never merge distinct locations even if title + company match
        key = f"job|{employer_slug}|{title_norm}|{loc_norm}|{url_norm}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def normalize_candidate(cand: RawJobCandidate) -> NormalizedJob:
    """Deterministically normalize and sanitize a raw job candidate from any source adapter."""
    validate_link(cand.source_url)
    validate_link(cand.apply_url or cand.source_url)
    cand.title = sanitize_untrusted_text(cand.title, max_chars=300).clean_text
    cand.employer_name = sanitize_untrusted_text(cand.employer_name, max_chars=240).clean_text
    cand.location_raw = sanitize_untrusted_text(cand.location_raw, max_chars=240).clean_text
    if not cand.title or not cand.external_id:
        raise ValueError("Missing job identity")
    sanitized = sanitize_untrusted_text(cand.description_html_or_text)
    employer_slug = normalize_employer_slug(cand.employer_name)
    geo_tier, work_mode, remote_scope, restrictions_text, city, state, country = (
        classify_geo_and_remote(
            location_raw=cand.location_raw,
            description_text=sanitized.clean_text,
            countries=cand.countries,
            location_restrictions=cand.location_restrictions,
            timezone_restrictions=cand.timezone_restrictions,
            work_mode_hint=cand.work_mode_hint,
        )
    )
    exp_min, exp_max, exp_strict = extract_experience_bounds(
        f"{cand.title}\n{sanitized.clean_text}", title=cand.title
    )
    skills, pref_skills, mandatory_skills = extract_job_skills_split(
        f"{cand.title}\n{sanitized.clean_text}", cand.skills_hint
    )
    emp_type, emp_type_conflict = classify_employment_type_detailed(
        cand.title, cand.employment_type_hint, sanitized.clean_text
    )

    canon_url = canonicalize_url(cand.source_url)
    apply_url = canonicalize_url(cand.apply_url or cand.source_url)

    # Verification status honesty: never mark expired/closed/leads as verified_open
    now_utc = datetime.now(timezone.utc)
    if cand.is_closed or (
        cand.expires_at and cand.expires_at.replace(tzinfo=timezone.utc) < now_utc
    ):
        ver_status = "expired"
    elif any(
        phrase in sanitized.clean_text.lower()
        for phrase in (
            "no longer accepting applications",
            "position has been filled",
            "job is closed",
        )
    ):
        ver_status = "expired"
    elif "job withdrawn" in sanitized.clean_text.lower():
        ver_status = "withdrawn"
    elif cand.is_lead or cand.source_key in {"hn_hiring", "india_shortlist"}:
        ver_status = "unknown"
    elif cand.is_direct_ats:
        ver_status = "verified_open"
    else:
        ver_status = "probably_open"

    legal_axes = analyze_legal_and_visa_axes(
        geo_tier=geo_tier,
        work_mode=work_mode,
        remote_scope=remote_scope,
        restrictions_text=restrictions_text,
        description_text=sanitized.clean_text,
        location_raw=cand.location_raw,
    )
    legal_axes["mandatory_skills"] = mandatory_skills
    if emp_type_conflict:
        legal_axes["employment_type_conflict"] = emp_type_conflict

    req_degree = ""
    degree_strict = False
    degree = r"\b(?:b\.?tech|b\.?e|bachelor|master|m\.?tech|ph\.?d)\b"
    for phrase in re.split(r"[;\n]|\. ", sanitized.clean_text):
        deg_m = re.search(degree, phrase, re.I)
        if (
            deg_m
            and re.search(r"\b(?:required|must (?:hold|have)|mandatory|minimum)\b", phrase, re.I)
            and not re.search("equivalent|preferred", phrase, re.I)
        ):
            req_degree = deg_m.group()
            degree_strict = True
            break
    salary_known = cand.salary_min is not None or cand.salary_max is not None
    fp = compute_dedup_fingerprint(
        employer_slug=employer_slug,
        requisition_id=cand.requisition_id,
        canonical_title=cand.title,
        city=city or cand.location_raw.strip(),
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
        preferred_skills=pref_skills,
        required_degree=req_degree[:160],
        degree_strict=degree_strict,
        description_text=cand.description_html_or_text[:45000],
        description_sanitized=sanitized.clean_text[:45000],
        injection_flags=list(
            dict.fromkeys([*sanitized.flags, *detect_suspicious_job_signals(sanitized.clean_text, apply_url)])
        ),
        verification_status=ver_status,
        posted_at=cand.posted_at,
        expires_at=cand.expires_at,
        dedup_fingerprint=fp,
        is_lead=bool(cand.is_lead or cand.source_key in {"hn_hiring", "india_shortlist"}),
        retention_mode=cand.retention_mode,
        legal_eligibility=legal_axes,
    )
