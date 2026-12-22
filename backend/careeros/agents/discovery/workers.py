"""Specialized discovery workers: source registry seeding, employer intel, deep URL inspect, and quarantined source discovery."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from careeros.agents.discovery.normalizer import (
    RawJobCandidate,
    normalize_candidate,
    normalize_employer_slug,
)
from careeros.config import get_settings
from careeros.db.models import Employer, Source, utcnow
from careeros.security.sanitizer import sanitize_untrusted_text
from careeros.security.url_guard import UnsafeURLError, safe_fetch_bytes, validate_link
from careeros.services.audit_service import log_audit_event

DEFAULT_SOURCES_CATALOG: list[dict[str, Any]] = [
    {
        "name": "Freehire (India & Global Direct Career Index)",
        "adapter_key": "freehire",
        "category": "india_portal",
        "base_url": "https://freehire.me/api/v1/jobs/search",
        "regions_json": ["IN", "GLOBAL"],
        "capabilities_json": ["india_jobs", "search_q", "country_filter", "direct_career_links"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 30,
        "attribution_required": True,
        "terms_notes": "MIT open-source aggregator (strelov1/freehire); aggregates hirist/jibe/ATS feeds via public JSON API.",
    },
    {
        "name": "Himalayas Remote Jobs",
        "adapter_key": "himalayas",
        "category": "remote_board",
        "base_url": "https://himalayas.app/jobs/api/search",
        "regions_json": ["GLOBAL", "IN"],
        "capabilities_json": ["remote_jobs", "location_restrictions", "timezone_restrictions"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 20,
        "attribution_required": True,
        "terms_notes": "Public JSON API without auth; structured locationRestrictions & timezoneRestrictions.",
    },
    {
        "name": "Remotive Remote Jobs",
        "adapter_key": "remotive",
        "category": "remote_board",
        "base_url": "https://remotive.com/api/remote-jobs",
        "regions_json": ["GLOBAL", "IN"],
        "capabilities_json": ["remote_jobs", "data_category"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 2,
        "attribution_required": True,
        "terms_notes": "Must link back and credit Remotive; <= 4 runs/day, never > 2 req/min; no third-party board republication.",
    },
    {
        "name": "Jobicy Remote Jobs v2",
        "adapter_key": "jobicy",
        "category": "remote_board",
        "base_url": "https://jobicy.com/api/v2/remote-jobs",
        "regions_json": ["GLOBAL", "APAC"],
        "capabilities_json": ["remote_jobs", "geo_tag"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 15,
        "attribution_required": True,
        "terms_notes": "Credit Jobicy and link to original URL; verify jobGeo explicitly.",
    },
    {
        "name": "Remote OK Feed",
        "adapter_key": "remoteok",
        "category": "remote_board",
        "base_url": "https://remoteok.com/api",
        "regions_json": ["GLOBAL"],
        "capabilities_json": ["remote_jobs", "tags"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 6,
        "attribution_required": True,
        "terms_notes": "Must display followed link back and mention Remote OK; do not use Remote OK logo.",
    },
    {
        "name": "Working Nomads Feed",
        "adapter_key": "workingnomads",
        "category": "remote_board",
        "base_url": "https://www.workingnomads.com/api/exposed_jobs/",
        "regions_json": ["GLOBAL"],
        "capabilities_json": ["remote_jobs"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 10,
        "attribution_required": True,
        "terms_notes": "Public exposed JSON feed; cache and link back.",
    },
    {
        "name": "We Work Remotely RSS",
        "adapter_key": "weworkremotely",
        "category": "remote_board",
        "base_url": "https://weworkremotely.com/remote-jobs.rss",
        "regions_json": ["GLOBAL"],
        "capabilities_json": ["remote_jobs", "rss"],
        "access_method": "rss",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 10,
        "attribution_required": True,
        "terms_notes": "Public RSS parsed with defusedxml.",
    },
    {
        "name": "Arbeitnow (EU Relocation & Visa)",
        "adapter_key": "arbeitnow",
        "category": "international_portal",
        "base_url": "https://www.arbeitnow.com/api/job-board-api",
        "regions_json": ["EU", "DE"],
        "capabilities_json": ["relocation_jobs", "visa_sponsorship"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 20,
        "attribution_required": True,
        "terms_notes": "Public job board API; tagged Tier 9 EU relocation unless India-remote verified.",
    },
    {
        "name": "Greenhouse Direct Employer Boards",
        "adapter_key": "greenhouse_direct",
        "category": "ats_direct",
        "base_url": "https://boards-api.greenhouse.io/v1/boards",
        "regions_json": ["IN", "GLOBAL"],
        "capabilities_json": ["direct_ats", "requisition_ids", "verified_open"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 40,
        "attribution_required": False,
        "terms_notes": "Official Greenhouse public Job Board JSON API (read-only discovery; application requires separate approval).",
    },
    {
        "name": "Lever Direct Employer Boards",
        "adapter_key": "lever_direct",
        "category": "ats_direct",
        "base_url": "https://api.lever.co/v0/postings",
        "regions_json": ["IN", "GLOBAL"],
        "capabilities_json": ["direct_ats", "verified_open"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 40,
        "attribution_required": False,
        "terms_notes": "Official Lever public Postings JSON API (Meesho, CRED, Paytm, Palantir).",
    },
    {
        "name": "Ashby Direct Employer Boards",
        "adapter_key": "ashby_direct",
        "category": "ats_direct",
        "base_url": "https://api.ashbyhq.com/posting-api/job-board",
        "regions_json": ["IN", "GLOBAL"],
        "capabilities_json": ["direct_ats", "ai_startups", "verified_open"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 40,
        "attribution_required": False,
        "terms_notes": "Official Ashby public Job Board API (Sarvam AI, ElevenLabs, Perplexity, Cohere).",
    },
    {
        "name": "SmartRecruiters India Boards",
        "adapter_key": "smartrecruiters_direct",
        "category": "ats_direct",
        "base_url": "https://api.smartrecruiters.com/v1/companies",
        "regions_json": ["IN"],
        "capabilities_json": ["direct_ats", "country_in_filter", "verified_open"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 30,
        "attribution_required": False,
        "terms_notes": "Official SmartRecruiters public Posting API with country=in filter.",
    },
    {
        "name": "Hacker News Who Is Hiring (Algolia)",
        "adapter_key": "hn_hiring",
        "category": "deep_research",
        "base_url": "https://hn.algolia.com/api/v1/search_by_date",
        "regions_json": ["GLOBAL", "STARTUP"],
        "capabilities_json": ["startup_signals", "remote_startups"],
        "access_method": "public_api",
        "status": "active",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 30,
        "attribution_required": True,
        "terms_notes": "Public Algolia HN Search API; eligibility marked unknown unless stated.",
    },
    # Optional Keyed Providers (Disabled until user adds keys / budget)
    {
        "name": "Adzuna India API (Keyed)",
        "adapter_key": "adzuna",
        "category": "india_portal",
        "base_url": "https://api.adzuna.com/v1/api/jobs/in/search/1",
        "regions_json": ["IN"],
        "capabilities_json": ["india_jobs", "salary_histograms"],
        "access_method": "keyed_api",
        "status": "disabled",
        "requires_credentials": True,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 25,
        "attribution_required": True,
        "terms_notes": "Free personal eval key (ADZUNA_APP_ID + ADZUNA_APP_KEY); disabled until configured.",
    },
    {
        "name": "Exa Deep Web Search (Keyed)",
        "adapter_key": "exa",
        "category": "deep_research",
        "base_url": "https://api.exa.ai/search",
        "regions_json": ["GLOBAL", "IN"],
        "capabilities_json": ["deep_web_discovery", "company_research"],
        "access_method": "keyed_api",
        "status": "disabled",
        "requires_credentials": True,
        "cost_per_call_usd": 0.004,
        "rate_limit_rpm": 60,
        "attribution_required": False,
        "terms_notes": "$10/mo free starter credits; disabled until EXA_API_KEY and budget > $0 set.",
    },
    {
        "name": "Brave Search API (Keyed)",
        "adapter_key": "brave_search",
        "category": "web_search",
        "base_url": "https://api.search.brave.com/res/v1/web/search",
        "regions_json": ["GLOBAL", "IN"],
        "capabilities_json": ["web_search"],
        "access_method": "keyed_api",
        "status": "disabled",
        "requires_credentials": True,
        "cost_per_call_usd": 0.005,
        "rate_limit_rpm": 20,
        "attribution_required": False,
        "terms_notes": "Requires credit card at sign-up for $5/mo credit; disabled until BRAVE_SEARCH_API_KEY set.",
    },
    {
        "name": "JSearch API (Keyed)",
        "adapter_key": "jsearch",
        "category": "india_portal",
        "base_url": "https://jsearch.p.rapidapi.com/search",
        "regions_json": ["IN", "GLOBAL"],
        "capabilities_json": ["google_for_jobs_wrapper"],
        "access_method": "keyed_api",
        "status": "disabled",
        "requires_credentials": True,
        "cost_per_call_usd": 0.01,
        "rate_limit_rpm": 10,
        "attribution_required": False,
        "terms_notes": "RapidAPI trial ~200 req/mo; disabled until JSEARCH_API_KEY set.",
    },
    {
        "name": "TheirStack API (Keyed)",
        "adapter_key": "theirstack",
        "category": "international_portal",
        "base_url": "https://api.theirstack.com/v1/jobs/search",
        "regions_json": ["IN", "GLOBAL"],
        "capabilities_json": ["technographics", "ats_index"],
        "access_method": "keyed_api",
        "status": "disabled",
        "requires_credentials": True,
        "cost_per_call_usd": 0.013,
        "rate_limit_rpm": 20,
        "attribution_required": False,
        "terms_notes": "Paid credit API ($19/mo+); disabled until THEIRSTACK_API_KEY set.",
    },
    # Policy-Disabled Restricted Portals (No unsupported scraping / anti-bot bypass)
    {
        "name": "Restricted India & Global Portals (Naukri / LinkedIn / Indeed / Internshala / Unstop)",
        "adapter_key": "restricted_portals_policy",
        "category": "india_portal",
        "base_url": "https://www.naukri.com",
        "regions_json": ["IN"],
        "capabilities_json": ["manual_url_import_only"],
        "access_method": "disabled_restricted",
        "status": "disabled",
        "requires_credentials": False,
        "cost_per_call_usd": 0.0,
        "rate_limit_rpm": 0,
        "attribution_required": True,
        "terms_notes": "Automated scraping disabled by CareerOS compliance policy (WAF/ToS/no open search API). Paste individual URLs via Manual URL Inspector instead.",
    },
]


DEFAULT_SOURCES_CATALOG.extend(
    [
        {
            **DEFAULT_SOURCES_CATALOG[0],
            "name": "Freehire · Worldwide remote",
            "adapter_key": "freehire_remote",
            "category": "remote_board",
            "regions_json": ["GLOBAL"],
        },
        {
            **DEFAULT_SOURCES_CATALOG[0],
            "name": "JobsForce India · Regional and fresher roles",
            "adapter_key": "jobsforce_india",
            "base_url": "https://jobsforceindia.com/api/public/v1/jobs",
            "regions_json": ["IN"],
            "terms_notes": "Public read-only search. Preserve JobsForce attribution, listing and apply URLs.",
            "capabilities_json": ["regional_jobs", "monthly_pay", "fresher"],
        },
        {
            "name": "Sweden JobSearch (Arbetsförmedlingen)",
            "adapter_key": "sweden_jobsearch",
            "category": "international_portal",
            "base_url": "https://jobsearch.api.jobtechdev.se/search",
            "regions_json": ["SE"],
            "capabilities_json": ["open_country_api", "cc0_public_domain"],
            "access_method": "public_api",
            "status": "disabled",
            "requires_credentials": False,
            "cost_per_call_usd": 0.0,
            "rate_limit_rpm": 30,
            "attribution_required": False,
            "terms_notes": "CC0 open public domain API. Starts disabled until International Discovery is checked.",
        },
        {
            "name": "Workable Direct Employer Boards",
            "adapter_key": "workable_direct",
            "category": "ats_direct",
            "base_url": "https://apply.workable.com/api/v1/widget/accounts",
            "regions_json": ["IN", "GLOBAL"],
            "capabilities_json": ["direct_ats", "verified_open"],
            "access_method": "public_api",
            "status": "active",
            "requires_credentials": False,
            "cost_per_call_usd": 0.0,
            "rate_limit_rpm": 20,
            "attribution_required": False,
            "terms_notes": "Permitted public Workable widget GET API for approved tenant boards.",
        },
        {
            "name": "Norway NAV Arbeidsplassen (Keyed)",
            "adapter_key": "norway_nav",
            "category": "international_portal",
            "base_url": "https://arbeidsplassen.nav.no/public-feed/api/v1/ads",
            "regions_json": ["NO"],
            "capabilities_json": ["open_country_api", "deep_link_required"],
            "access_method": "keyed_api",
            "status": "disabled",
            "requires_credentials": True,
            "cost_per_call_usd": 0.0,
            "rate_limit_rpm": 20,
            "attribution_required": True,
            "terms_notes": "Free NAV token required (NORWAY_NAV_TOKEN); sync deletions & deep-link outward.",
        },
        {
            "name": "Jooble Multi-Country API (Keyed)",
            "adapter_key": "jooble",
            "category": "international_portal",
            "base_url": "https://jooble.org/api",
            "regions_json": ["IN", "GLOBAL"],
            "capabilities_json": ["multi_country", "city_search"],
            "access_method": "keyed_api",
            "status": "disabled",
            "requires_credentials": True,
            "cost_per_call_usd": 0.0,
            "rate_limit_rpm": 20,
            "attribution_required": True,
            "terms_notes": "Disabled until JOOBLE_API_KEY configured.",
        },
        {
            "name": "USAJOBS Federal API (Keyed)",
            "adapter_key": "usajobs",
            "category": "international_portal",
            "base_url": "https://data.usajobs.gov/api/search",
            "regions_json": ["US"],
            "capabilities_json": ["us_citizenship_flagged"],
            "access_method": "keyed_api",
            "status": "disabled",
            "requires_credentials": True,
            "cost_per_call_usd": 0.0,
            "rate_limit_rpm": 20,
            "attribution_required": True,
            "terms_notes": "Disabled until USAJOBS_API_KEY + USAJOBS_USER_AGENT set; federal US citizenship required.",
        },
        {
            "name": "Reed UK API (Keyed)",
            "adapter_key": "reed_uk",
            "category": "international_portal",
            "base_url": "https://www.reed.co.uk/api/1.0/search",
            "regions_json": ["GB"],
            "capabilities_json": ["uk_jobs", "gbp_salary"],
            "access_method": "keyed_api",
            "status": "disabled",
            "requires_credentials": True,
            "cost_per_call_usd": 0.0,
            "rate_limit_rpm": 20,
            "attribution_required": True,
            "terms_notes": "Disabled until REED_API_KEY set.",
        },
        {
            "name": "Youth4work India (Evaluated · Manual only)",
            "adapter_key": "youth4work",
            "category": "india_portal",
            "base_url": "https://www.youth4work.com/jobs",
            "regions_json": ["IN"],
            "capabilities_json": ["manual_only"],
            "access_method": "disabled_restricted",
            "status": "disabled",
            "requires_credentials": False,
            "cost_per_call_usd": 0.0,
            "rate_limit_rpm": 0,
            "attribution_required": True,
            "terms_notes": "No public unauthenticated bulk REST job API verified; keep Manual only.",
        },
    ]
)


def ensure_default_sources(db: Session) -> list[Source]:
    """Ensure canonical source registry entries exist with accurate credential flags."""
    settings = get_settings()
    flags = settings.capability_flags()
    existing_sources = {row.adapter_key: row for row in db.query(Source).all()}
    missing: list[dict[str, Any]] = []
    for entry in DEFAULT_SOURCES_CATALOG:
        if entry["adapter_key"] in {"remoteok", "workingnomads", "remotive", "jobicy"}:
            entry = {**entry, "status": "disabled"}
        if entry["requires_credentials"]:
            entry = {
                **entry,
                "terms_notes": "Keyed service. Automatic activation disabled. Verify terms and pricing before use.",
            }
        key = entry["adapter_key"]
        existing = existing_sources.get(key)
        creds_ok = True if not entry["requires_credentials"] else bool(flags.get(key, False))
        if existing is None:
            missing.append(dict(
                name=entry["name"],
                adapter_key=key,
                category=entry["category"],
                base_url=entry["base_url"],
                regions_json=entry["regions_json"],
                capabilities_json=entry["capabilities_json"],
                access_method=entry["access_method"],
                status="disabled" if entry["requires_credentials"] else entry["status"],
                requires_credentials=entry["requires_credentials"],
                credentials_configured=creds_ok,
                cost_per_call_usd=entry["cost_per_call_usd"],
                rate_limit_rpm=entry["rate_limit_rpm"],
                attribution_required=entry["attribution_required"],
                terms_notes=entry["terms_notes"],
                approved_by_user=True,
            ))
        else:
            existing.credentials_configured = creds_ok
            if existing.requires_credentials:
                existing.status = "disabled"
                existing.terms_notes = entry["terms_notes"]
    if missing:
        # Directory and plan previews may race on the first visit. Never reset
        # an already configured source when another request inserts it first.
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
        db.execute(insert(Source).values(missing).on_conflict_do_nothing(index_elements=["adapter_key"]))
    db.commit()
    return db.query(Source).order_by(Source.id.asc()).all()


def enrich_employer_from_candidate(db: Session, cand: RawJobCandidate) -> Employer:
    """Worker 5: Maintain normalized Employer profiles with ATS & India presence intelligence."""
    slug = normalize_employer_slug(cand.employer_name)
    emp = db.query(Employer).filter(Employer.normalized_slug == slug).first()

    ats_platform = ""
    ats_slug = ""
    url_low = (cand.apply_url or cand.source_url or "").lower()
    if "greenhouse.io/" in url_low:
        ats_platform = "greenhouse"
    elif "lever.co/" in url_low:
        ats_platform = "lever"
    elif "ashbyhq.com/" in url_low:
        ats_platform = "ashby"
    elif "smartrecruiters.com/" in url_low:
        ats_platform = "smartrecruiters"
    elif "workable.com/" in url_low:
        ats_platform = "workable"

    india_present = "in" in [c.lower() for c in cand.countries] or any(
        k in cand.location_raw.lower()
        for k in (
            "india",
            "mumbai",
            "pune",
            "hyderabad",
            "bangalore",
            "bengaluru",
            "delhi",
            "noida",
            "gurgaon",
            "gurugram",
        )
    )

    parsed = urlparse(cand.source_url)
    parts = parsed.path.strip("/").split("/")
    if parsed.hostname in {
        "jobs.lever.co",
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
        "jobs.ashbyhq.com",
        "jobs.smartrecruiters.com",
        "apply.workable.com",
    } and re.fullmatch(r"[a-zA-Z0-9_-]{1,90}", parts[0]):
        ats_slug = parts[0]
    if emp is None:
        emp = Employer(
            canonical_name=cand.employer_name.strip()[:240] or "Unknown Employer",
            normalized_slug=slug,
            ats_platform=ats_platform,
            ats_slug=ats_slug,
            india_presence=True if india_present else None,
            intel_json={"observed_sources": [cand.source_key]},
        )
        db.add(emp)
        db.flush()
    else:
        if ats_platform and not emp.ats_platform:
            emp.ats_platform = ats_platform
        if ats_slug:
            emp.ats_slug = ats_slug
        if india_present:
            emp.india_presence = True
        sources_seen = set((emp.intel_json or {}).get("observed_sources", []))
        sources_seen.add(cand.source_key)
        emp.intel_json = {**(emp.intel_json or {}), "observed_sources": sorted(sources_seen)}
    return emp


BOARD_HOSTS = {
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
    "jobs.smartrecruiters.com": "smartrecruiters",
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "apply.workable.com": "workable",
}


def board_identity(url: str) -> tuple[str, str] | None:
    """Only extract a tenant label. Requests always use the vetted adapter's API origin."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    platform = BOARD_HOSTS.get(parsed.netloc.lower())
    slug = parsed.path.split("/")[1] if parsed.path.startswith("/") else ""
    if (
        not platform
        or parsed.scheme != "https"
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,62}", slug)
        or slug.lower() in {"embed", "api", "jobs", "apply", "search"}
    ):
        return None
    return platform, slug


def propose_board(db: Session, url: str) -> Source | None:
    import hashlib
    from careeros.agents.discovery.adapters import DEFAULT_BOARDS

    board = board_identity(url)
    if not board:
        # Handle Workday links as quarantined manual/reviewed-only domain records (never auto-scraped)
        try:
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if parsed.scheme == "https" and host.endswith(".myworkdayjobs.com"):
                key = "watch_workday_" + hashlib.sha256(host.encode()).hexdigest()[:24]
                if not db.query(Source).filter_by(adapter_key=key).first():
                    src = Source(
                        name=f"Workday Careers · {host}",
                        adapter_key=key,
                        category="watchlist",
                        base_url=f"https://{host}",
                        regions_json=["UNKNOWN"],
                        capabilities_json=["manual_only", "workday_reviewed_only"],
                        access_method="quarantined",
                        status="quarantined",
                        approved_by_user=False,
                        requires_credentials=False,
                        credentials_configured=False,
                        rate_limit_rpm=0,
                        cost_per_call_usd=0.0,
                        attribution_required=True,
                        terms_notes="Workday career tenant held as reviewed-only / Manual only without tenant API credentials.",
                    )
                    db.add(src)
                    db.flush()
                    return src
        except ValueError:
            pass
        return None
    platform, slug = board
    if any(key.casefold() == slug.casefold() for key, _ in DEFAULT_BOARDS.get(platform, [])):
        return None
    key = "watch_" + platform + "_" + hashlib.sha256(slug.casefold().encode()).hexdigest()[:24]
    if db.query(Source).filter_by(adapter_key=key).first():
        return None
    src = Source(
        name=f"{platform.title()} board · {slug}",
        adapter_key=key,
        category="watchlist",
        base_url=f"https://{urlparse(url).netloc.lower()}/{slug}",
        regions_json=["UNKNOWN"],
        capabilities_json=["public_job_board"],
        access_method="board",
        status="quarantined",
        approved_by_user=False,
        requires_credentials=False,
        credentials_configured=False,
        rate_limit_rpm=5,
        cost_per_call_usd=0,
        attribution_required=True,
        terms_notes=f"Confirm the employer and access rights first. Search results, limits and health roll up to {platform} direct.",
    )
    db.add(src)
    db.flush()
    return src


def active_boards(sources: list[Source]) -> dict[str, list[str]]:
    tenants = {}
    for src in sources:
        if src.access_method == "board" and src.status == "active" and src.approved_by_user:
            identity = board_identity(src.base_url)
            if identity:
                platform, slug = identity
                tenants.setdefault(platform, []).append(slug)
    return tenants


def discover_new_sources_quarantined(db: Session, candidates: list[RawJobCandidate]) -> list[str]:
    """Worker 7: Register newly spotted external career/ATS domains into quarantined state for human approval."""
    known_hosts = {urlparse(s.base_url).netloc.lower() for s in db.query(Source).all()}
    known_hosts.update(
        {
            "freehire.me",
            "himalayas.app",
            "remotive.com",
            "jobicy.com",
            "remoteok.com",
            "www.workingnomads.com",
            "weworkremotely.com",
            "www.arbeitnow.com",
            "boards-api.greenhouse.io",
            "job-boards.greenhouse.io",
            "boards.greenhouse.io",
            "jobs.lever.co",
            "api.lever.co",
            "jobs.ashbyhq.com",
            "api.ashbyhq.com",
            "jobs.smartrecruiters.com",
            "api.smartrecruiters.com",
            "news.ycombinator.com",
            "demo.careeros.invalid",
        }
    )

    newly_quarantined: list[str] = []
    for cand in candidates:
        # Extract only fixed-host ATS links from untrusted hiring signals. Never follow a link here.
        links = re.findall(
            r'https://[A-Za-z.-]+/[A-Za-z0-9_-]+(?=[/\s?"<>#]|$)',
            cand.description_html_or_text[:20000],
        )
        for url in (cand.source_url, cand.apply_url, *dict.fromkeys(links)):
            board = propose_board(db, url or "")
            if board:
                newly_quarantined.append(board.base_url)
            if url not in (cand.source_url, cand.apply_url):
                continue
            if not url:
                continue
            try:
                validate_link(url)
                parsed = urlparse(url)
            except ValueError:
                continue
            host = parsed.netloc.lower()
            if not host or host in known_hosts:
                continue
            # Look for direct ATS / career subdomains worth reviewing
            if any(
                marker in host
                for marker in (
                    "careers.",
                    "jobs.",
                    "apply.",
                    "workable.com",
                    "myworkdayjobs.com",
                    "recruitee.com",
                )
            ):
                adapter_key = f"discovered_{re.sub(r'[^a-z0-9]+', '_', host)[:50]}"
                if not db.query(Source).filter(Source.adapter_key == adapter_key).first():
                    src = Source(
                        name=f"Discovered Domain ({host[:150]})",
                        adapter_key=adapter_key,
                        category="discovered",
                        base_url=f"{parsed.scheme}://{host}",
                        regions_json=["UNKNOWN"],
                        capabilities_json=["quarantined_candidate"],
                        access_method="quarantined",
                        status="quarantined",
                        requires_credentials=False,
                        credentials_configured=False,
                        cost_per_call_usd=0.0,
                        rate_limit_rpm=5,
                        attribution_required=True,
                        terms_notes="Auto-discovered career domain held in quarantine pending SSRF/ToS verification and explicit user approval.",
                        approved_by_user=False,
                    )
                    db.add(src)
                    newly_quarantined.append(host)
                    known_hosts.add(host)
    if newly_quarantined:
        db.commit()
        log_audit_event(
            db,
            event_type="source_discovered_quarantined",
            actor="agent1_discovery",
            action="discover_new_sources",
            outcome="info",
            details={"quarantined_hosts": newly_quarantined[:10]},
        )
    return newly_quarantined


def extract_jsonld_job_posting(html_text: str) -> dict[str, Any]:
    """Safely extract Schema.org JobPosting fields from untrusted HTML without running scripts."""
    import json

    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = tag.string or tag.get_text() or ""
        if not raw.strip() or len(raw) > 200_000:
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        nodes = payload if isinstance(payload, list) else (payload.get("@graph", [payload]) if isinstance(payload, dict) else [])
        for node in nodes:
            if isinstance(node, dict) and node.get("@type") == "JobPosting":
                org = node.get("hiringOrganization") or {}
                emp_name = org.get("name", "") if isinstance(org, dict) else ""
                loc_raw = ""
                jloc = node.get("jobLocation")
                if isinstance(jloc, list) and jloc:
                    jloc = jloc[0]
                if isinstance(jloc, dict):
                    addr = jloc.get("address") or {}
                    if isinstance(addr, dict):
                        loc_raw = ", ".join(
                            str(addr.get(k) or "")
                            for k in ("addressLocality", "addressRegion", "addressCountry")
                            if addr.get(k)
                        )
                if node.get("jobLocationType") == "TELECOMMUTE":
                    loc_raw = f"Remote · {loc_raw}".strip(" ·")
                return {
                    "title": sanitize_untrusted_text(str(node.get("title") or ""), max_chars=240).clean_text,
                    "employer_name": sanitize_untrusted_text(str(emp_name), max_chars=200).clean_text,
                    "location_raw": sanitize_untrusted_text(loc_raw, max_chars=200).clean_text,
                    "employment_type_hint": str(node.get("employmentType") or "")[:40],
                    "description": sanitize_untrusted_text(str(node.get("description") or "")).clean_text,
                    "valid_through": str(node.get("validThrough") or "")[:40],
                }
    return {}


async def verify_employer_careers_link(
    client: httpx.AsyncClient, employer_site_url: str, tenant_url: str
) -> dict[str, Any]:
    """Confirm whether an employer's own career page references the claimed recruiting tenant URL."""
    validate_link(employer_site_url)
    validate_link(tenant_url)
    tenant_host = (urlparse(tenant_url).hostname or "").lower()
    tenant_slug = urlparse(tenant_url).path.strip("/").split("/")[0].lower()
    code, final_url, raw, _ = await safe_fetch_bytes(
        client, employer_site_url, timeout=10.0, max_bytes=2 * 1024 * 1024
    )
    if code >= 400:
        return {"verified": False, "http_status": code, "reason": f"HTTP {code}"}
    html = raw.decode("utf-8", errors="replace").lower()
    linked = tenant_host in html and (not tenant_slug or tenant_slug in html)
    return {
        "verified": linked,
        "http_status": code,
        "final_url": final_url,
        "tenant_host": tenant_host,
        "tenant_slug": tenant_slug,
    }


def find_ambiguous_job_merges(db: Session) -> list[dict[str, Any]]:
    """Surface potential duplicate/cross-location openings for manual review (S10)."""
    from careeros.db.models import JobCanonical

    rows = (
        db.query(JobCanonical)
        .filter(JobCanonical.is_demo.is_(False))
        .order_by(JobCanonical.id.desc())
        .limit(250)
        .all()
    )
    by_slug: dict[str, list[JobCanonical]] = {}
    for r in rows:
        slug = normalize_employer_slug(r.employer_name)
        if slug != "unknown-employer":
            by_slug.setdefault(slug, []).append(r)

    candidates: list[dict[str, Any]] = []
    for slug, group in by_slug.items():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                t1 = set(re.findall(r"[a-z0-9]+", a.canonical_title.lower()))
                t2 = set(re.findall(r"[a-z0-9]+", b.canonical_title.lower()))
                if not t1 or not t2:
                    continue
                jaccard = len(t1 & t2) / len(t1 | t2)
                if jaccard >= 0.75 and (
                    a.requisition_id == b.requisition_id or not a.requisition_id or not b.requisition_id
                ):
                    candidates.append(
                        {
                            "employer_slug": slug,
                            "similarity": round(jaccard, 2),
                            "job_a": {"id": a.id, "title": a.canonical_title, "city": a.city or a.location_raw, "req": a.requisition_id, "url": a.official_apply_url},
                            "job_b": {"id": b.id, "title": b.canonical_title, "city": b.city or b.location_raw, "req": b.requisition_id, "url": b.official_apply_url},
                            "reason": "Shared requisition ID across locations" if (a.requisition_id and a.requisition_id == b.requisition_id) else "Similar title at same employer without shared requisition ID",
                        }
                    )
    return candidates[:30]


async def inspect_public_job_url(
    db: Session,
    *,
    url: str,
    title_override: str = "",
    employer_override: str = "",
    location_override: str = "",
    manual_description: str = "",
) -> dict[str, Any]:
    """Worker 6 + 8: Safely fetch a single public job URL (or use pasted JD if site blocks bots) and verify status."""
    settings = get_settings()
    fetched_status: int | None = None
    final_url = url
    extracted_title = title_override
    extracted_desc = manual_description
    fetch_error = ""

    try:
        validate_link(url)
    except ValueError:
        return {"ok": False, "error": "Provide a public HTTP or HTTPS listing link"}
    if not manual_description.strip():
        if urlparse(url).scheme != "https" or urlparse(url).hostname not in {
            "boards-api.greenhouse.io",
            "api.ashbyhq.com",
            "api.lever.co",
            "api.smartrecruiters.com",
        }:
            return {
                "ok": False,
                "error": "Paste the job description. Automatic imports are limited to public ATS APIs.",
            }
        try:
            async with httpx.AsyncClient() as client:
                fetched_status, final_url, raw, _ = await safe_fetch_bytes(
                    client, url, timeout=12.0
                )
            if fetched_status < 400:
                html_text = raw.decode("utf-8", errors="replace")
                soup = BeautifulSoup(html_text, "html.parser")
                if not extracted_title and soup.title and soup.title.string:
                    extracted_title = soup.title.string.strip()[:220]
                extracted_desc = sanitize_untrusted_text(html_text).clean_text
            else:
                fetch_error = f"HTTP {fetched_status} returned (site may restrict automated fetches; paste JD manually if needed)."
        except (UnsafeURLError, httpx.HTTPError) as exc:
            fetch_error = str(exc)

    if not extracted_desc and fetch_error:
        return {
            "ok": False,
            "url": url,
            "http_status": fetched_status,
            "verification_status": "unknown",
            "error": fetch_error,
        }

    host = urlparse(final_url).netloc or "Manual URL"
    jsonld = extract_jsonld_job_posting(manual_description) if "<script" in (manual_description or "").lower() else {}
    cand = RawJobCandidate(
        source_key="manual_url_inspector",
        external_id=final_url,
        source_url=final_url,
        apply_url=final_url,
        title=extracted_title or jsonld.get("title") or "Inspected Job Posting",
        employer_name=employer_override or jsonld.get("employer_name") or host,
        location_raw=location_override or jsonld.get("location_raw") or "",
        employment_type_hint=jsonld.get("employment_type_hint") or "",
        description_html_or_text=jsonld.get("description") or extracted_desc,
        is_direct_ats=False,
        attribution_text="Manual URL Inspector",
    )
    norm = normalize_candidate(cand)
    # Note: HTTP 200 alone never guarantees open if explicit closed markers appear (handled by normalize_candidate)
    if norm.verification_status != "expired":
        norm.verification_status = "unknown"

    # Persist into manual source entry
    manual_src = db.query(Source).filter(Source.adapter_key == "manual_url_inspector").first()
    if manual_src is None:
        manual_src = Source(
            name="Manual URL & JD Inspector",
            adapter_key="manual_url_inspector",
            category="deep_research",
            base_url="https://localhost/manual",
            regions_json=["IN", "GLOBAL"],
            capabilities_json=["manual_url_import"],
            access_method="public_api",
            status="active",
            requires_credentials=False,
            credentials_configured=True,
            approved_by_user=True,
            last_successful_run_at=utcnow(),
        )
        db.add(manual_src)
        db.flush()

    from careeros.agents.discovery.persistence import upsert_normalized_job

    job, created = upsert_normalized_job(
        db, source=manual_src, provider_run_id=None, cand=cand, norm=norm
    )
    db.commit()
    return {
        "ok": True,
        "created": created,
        "job_id": job.id,
        "canonical_title": job.canonical_title,
        "geo_tier": job.geo_tier,
        "remote_scope": job.remote_scope,
        "verification_status": job.verification_status,
        "injection_flags": job.injection_flags_json,
        "http_status": fetched_status,
        "data_dir_mode": settings.careeros_env,
    }
