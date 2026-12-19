"""International & Workable ATS adapters (S04, S06) behind safe defaults and SSRF guards."""

from __future__ import annotations

import base64
import json
import re
import time
from typing import Any

import httpx

from careeros.agents.discovery.base import AdapterResult, DiscoveryQuery
from careeros.agents.discovery.normalizer import RawJobCandidate
from careeros.config import Settings, get_settings
from careeros.security.url_guard import safe_fetch_bytes


def _safe_dt(value: Any):
    from careeros.agents.discovery.adapters import _parse_iso_dt

    return _parse_iso_dt(value)


def _select_rows(rows: list[RawJobCandidate], query: DiscoveryQuery) -> list[RawJobCandidate]:
    from careeros.agents.discovery.adapters import _select

    return _select(rows, query)


DEFAULT_WORKABLE_BOARDS: list[tuple[str, str]] = []  # Add vetted public Workable tenant slugs explicitly via UI


class SwedenJobSearchAdapter:
    """S04: Official Swedish Public Employment Service JobSearch API (CC0 1.0 Open Data)."""

    source_key = "sweden_jobsearch"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        role_q = " ".join(query.target_roles[:2]) or "Data Scientist"
        try:
            code, final_url, raw, _ = await safe_fetch_bytes(
                client,
                "https://jobsearch.api.jobtechdev.se/search",
                params={"q": role_q, "limit": min(25, max(5, query.max_per_source))},
                timeout=15.0,
            )
            if code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"JobTechDev HTTP {code}",
                )
            data = json.loads(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for hit in data.get("hits", []):
                wp = hit.get("workplace_address") or {}
                city = str(wp.get("municipality") or wp.get("city") or "")
                country = str(wp.get("country") or "Sweden")
                loc = ", ".join(p for p in [city, country] if p) or "Sweden"
                emp = (hit.get("employer") or {}).get("name") or "Swedish Employer"
                desc = str((hit.get("description") or {}).get("text") or "")
                app_details = hit.get("application_details") or {}
                apply_url = str(app_details.get("url") or hit.get("webpage_url") or final_url)
                emp_type = str((hit.get("working_hours_type") or {}).get("label") or "")
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(hit.get("id") or apply_url),
                        source_url=str(hit.get("webpage_url") or apply_url),
                        apply_url=apply_url,
                        title=str(hit.get("headline") or ""),
                        employer_name=str(emp),
                        location_raw=loc,
                        countries=["se"],
                        employment_type_hint=emp_type,
                        description_html_or_text=desc,
                        posted_at=_safe_dt(hit.get("publication_date")),
                        expires_at=_safe_dt(hit.get("application_deadline")),
                        attribution_text="Arbetsförmedlingen JobSearch (CC0)",
                        raw_payload={"id": hit.get("id"), "city": city},
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select_rows(candidates, query),
                http_status=code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class NorwayNAVAdapter:
    """S04: Official Norway NAV Arbeidsplassen Public Feed (Bearer token required, free public terms)."""

    source_key = "norway_nav"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        if not self.settings.norway_nav_token.strip():
            return AdapterResult(
                source_key=self.source_key,
                status="blocked_auth",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message="NORWAY_NAV_TOKEN missing; use Manual search link on arbeidsplassen.nav.no.",
            )
        try:
            code, final_url, raw, _ = await safe_fetch_bytes(
                client,
                "https://arbeidsplassen.nav.no/public-feed/api/v1/ads",
                params={"size": min(25, query.max_per_source)},
                headers={"Authorization": f"Bearer {self.settings.norway_nav_token.strip()}"},
                timeout=15.0,
            )
            if code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"NAV HTTP {code}",
                )
            data = json.loads(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for ad in data.get("content", []):
                work = ad.get("workLocations") or [{}]
                city = str((work[0] or {}).get("city") or (work[0] or {}).get("municipal") or "")
                loc = ", ".join(p for p in [city, "Norway"] if p)
                emp = (ad.get("employer") or {}).get("name") or "Norwegian Employer"
                src_url = str(ad.get("link") or final_url)
                apply_url = str(ad.get("applicationUrl") or src_url)
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(ad.get("uuid") or src_url),
                        source_url=src_url,
                        apply_url=apply_url,
                        title=str(ad.get("title") or ""),
                        employer_name=str(emp),
                        location_raw=loc,
                        countries=["no"],
                        employment_type_hint=str(ad.get("extent") or ""),
                        description_html_or_text=str(ad.get("description") or ""),
                        posted_at=_safe_dt(ad.get("published")),
                        expires_at=_safe_dt(ad.get("expires")),
                        attribution_text="NAV Arbeidsplassen Public Feed",
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select_rows(candidates, query),
                http_status=code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class WorkableDirectAdapter:
    """S04/S06: Official public Workable GET widget JSON endpoint for user-approved boards."""

    source_key = "workable_direct"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        slugs = list(query.watchlist.get("workable", []))
        if query.ats_boards_override and "workable" in query.ats_boards_override:
            slugs = list(query.ats_boards_override["workable"])
        if not slugs:
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=[],
                http_status=200,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        candidates: list[RawJobCandidate] = []
        errors: list[str] = []
        for slug in slugs:
            try:
                code, final_url, raw, _ = await safe_fetch_bytes(
                    client,
                    f"https://apply.workable.com/api/v1/widget/accounts/{slug}",
                    timeout=12.0,
                    max_bytes=8 * 1024 * 1024,
                )
                if code >= 400:
                    errors.append(f"{slug}:HTTP {code}")
                    continue
                data = json.loads(raw.decode("utf-8", errors="replace"))
                company = str(data.get("name") or slug.title())
                for item in data.get("jobs", []):
                    locs = item.get("locations") or []
                    addr = item.get("address") or {}
                    city = str(
                        addr.get("city")
                        or (locs[0].get("city") if locs else "")
                        or ""
                    )
                    country = str(
                        addr.get("country")
                        or (locs[0].get("country") if locs else "")
                        or ""
                    )
                    loc_str = ", ".join(p for p in [city, country] if p)
                    if item.get("telecommuting") or item.get("remote"):
                        loc_str = f"Remote · {loc_str}" if loc_str else "Remote"
                    job_url = str(item.get("url") or item.get("shortlink") or final_url)
                    apply_url = str(item.get("application_url") or job_url)
                    candidates.append(
                        RawJobCandidate(
                            source_key=self.source_key,
                            external_id=str(item.get("shortcode") or item.get("id") or job_url),
                            requisition_id=str(item.get("code") or item.get("shortcode") or ""),
                            source_url=job_url,
                            apply_url=apply_url,
                            title=str(item.get("title") or ""),
                            employer_name=company,
                            location_raw=loc_str,
                            work_mode_hint="remote" if item.get("remote") or item.get("telecommuting") else "",
                            employment_type_hint=str(item.get("employment_type") or ""),
                            description_html_or_text=str(item.get("description") or item.get("full_title") or ""),
                            posted_at=_safe_dt(item.get("published_on")),
                            is_direct_ats=True,
                            attribution_text=f"Workable ATS ({company})",
                        )
                    )
            except Exception as exc:
                errors.append(f"{slug}:{type(exc).__name__}")

        if not candidates and errors:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message="; ".join(errors[:3]),
            )
        return AdapterResult(
            source_key=self.source_key,
            status="partial" if errors else "success",
            candidates=_select_rows(candidates, query),
            http_status=200,
            duration_ms=int((time.perf_counter() - t0) * 1000),
            error_message="; ".join(errors[:3]),
        )


class USAJOBSAdapter:
    """S04: Official USAJOBS Search API (requires key + User-Agent; flags US citizenship restriction)."""

    source_key = "usajobs"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        if not (self.settings.usajobs_api_key.strip() and self.settings.usajobs_user_agent.strip()):
            return AdapterResult(
                source_key=self.source_key,
                status="blocked_auth",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message="USAJOBS_API_KEY + USAJOBS_USER_AGENT missing; add in .env to enable.",
            )
        try:
            q_str = " ".join(query.target_roles[:2]) or "Data Scientist"
            code, final_url, raw, _ = await safe_fetch_bytes(
                client,
                "https://data.usajobs.gov/api/search",
                params={"Keyword": q_str, "ResultsPerPage": min(25, query.max_per_source)},
                headers={
                    "Host": "data.usajobs.gov",
                    "User-Agent": self.settings.usajobs_user_agent.strip(),
                    "Authorization-Key": self.settings.usajobs_api_key.strip(),
                },
                timeout=15.0,
            )
            if code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"USAJOBS HTTP {code}",
                )
            data = json.loads(raw.decode("utf-8", errors="replace"))
            items = (data.get("SearchResult") or {}).get("SearchResultItems") or []
            candidates: list[RawJobCandidate] = []
            for wrap in items:
                d = wrap.get("MatchedObjectDescriptor") or {}
                loc = str(d.get("PositionLocationDisplay") or "United States")
                summary = str(((d.get("UserArea") or {}).get("Details") or {}).get("JobSummary") or "")
                who_may = str((((d.get("UserArea") or {}).get("Details") or {}).get("WhoMayApply") or {}).get("Name") or "")
                # Federal announcements generally require US citizenship; state it explicitly for M02/M03 blocking
                citizen_note = "US Citizens only — federal civil service citizenship required without visa sponsorship."
                full_desc = f"{summary}\n{who_may}\n{citizen_note}".strip()
                job_url = str(d.get("PositionURI") or final_url)
                rem_list = d.get("PositionRemuneration") or [{}]
                sal_min = rem_list[0].get("MinimumRange")
                sal_max = rem_list[0].get("MaximumRange")
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(wrap.get("MatchedObjectId") or job_url),
                        source_url=job_url,
                        apply_url=str((d.get("ApplyURI") or [job_url])[0]),
                        title=str(d.get("PositionTitle") or ""),
                        employer_name=str(d.get("OrganizationName") or "U.S. Federal Agency"),
                        location_raw=loc,
                        countries=["us"],
                        location_restrictions=["United States Citizens Only"],
                        employment_type_hint="full_time",
                        description_html_or_text=full_desc,
                        salary_min=float(sal_min) if sal_min else None,
                        salary_max=float(sal_max) if sal_max else None,
                        salary_currency="USD" if sal_min else "",
                        salary_period="annual" if sal_min else "",
                        posted_at=_safe_dt(d.get("PublicationStartDate")),
                        expires_at=_safe_dt(d.get("ApplicationCloseDate")),
                        attribution_text="USAJOBS Official Federal API",
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select_rows(candidates, query),
                http_status=code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class ReedUKAdapter:
    """S04: Official Reed.co.uk Jobseeker API (Basic Auth api_key:'')."""

    source_key = "reed_uk"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        if not self.settings.reed_api_key.strip():
            return AdapterResult(
                source_key=self.source_key,
                status="blocked_auth",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message="REED_API_KEY missing; add in .env to enable.",
            )
        try:
            q_str = " ".join(query.target_roles[:2]) or "Data Scientist"
            token = base64.b64encode(f"{self.settings.reed_api_key.strip()}:".encode()).decode("ascii")
            code, final_url, raw, _ = await safe_fetch_bytes(
                client,
                "https://www.reed.co.uk/api/1.0/search",
                params={
                    "keywords": q_str,
                    "locationName": "London",
                    "fullTime": "true",
                    "resultsToTake": min(25, query.max_per_source),
                },
                headers={"Authorization": f"Basic {token}"},
                timeout=15.0,
            )
            if code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"Reed UK HTTP {code}",
                )
            data = json.loads(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for item in data.get("results", []):
                job_url = str(item.get("jobUrl") or final_url)
                city = str(item.get("locationName") or "London")
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(item.get("jobId") or job_url),
                        source_url=job_url,
                        apply_url=job_url,
                        title=str(item.get("jobTitle") or ""),
                        employer_name=str(item.get("employerName") or "UK Employer"),
                        location_raw=f"{city}, UK",
                        countries=["gb"],
                        employment_type_hint="full_time",
                        description_html_or_text=str(item.get("jobDescription") or ""),
                        salary_min=item.get("minimumSalary"),
                        salary_max=item.get("maximumSalary"),
                        salary_currency=str(item.get("currency") or "GBP") if item.get("minimumSalary") else "",
                        salary_period="annual" if item.get("minimumSalary") else "",
                        posted_at=_safe_dt(item.get("date")),
                        expires_at=_safe_dt(item.get("expirationDate")),
                        attribution_text="Reed UK API",
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select_rows(candidates, query),
                http_status=code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class JoobleAdapter:
    """S04: Documented Jooble REST POST API."""

    source_key = "jooble"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        if not self.settings.jooble_api_key.strip():
            return AdapterResult(
                source_key=self.source_key,
                status="blocked_auth",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message="JOOBLE_API_KEY missing; add in .env to enable.",
            )
        try:
            url = f"https://jooble.org/api/{self.settings.jooble_api_key.strip()}"
            from careeros.security.url_guard import before_request, validate_outbound_url

            validate_outbound_url(url)
            reserve = before_request.get()
            if reserve:
                await reserve()
            resp = await client.post(
                url,
                json={
                    "keywords": " ".join(query.target_roles[:2]) or "Data Scientist",
                    "location": "India",
                    "ResultOnPage": min(25, query.max_per_source),
                    "page": 1,
                },
                timeout=15.0,
            )
            if resp.status_code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=resp.status_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"Jooble HTTP {resp.status_code}",
                )
            data = resp.json()
            candidates: list[RawJobCandidate] = []
            for item in data.get("jobs", []):
                job_url = str(item.get("link") or "")
                if not re.match(r"^https?://", job_url):
                    continue
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(item.get("id") or job_url),
                        source_url=job_url,
                        apply_url=job_url,
                        title=str(item.get("title") or ""),
                        employer_name=str(item.get("company") or item.get("source") or "Jooble Listing"),
                        location_raw=str(item.get("location") or ""),
                        employment_type_hint=str(item.get("type") or ""),
                        description_html_or_text=str(item.get("snippet") or ""),
                        posted_at=_safe_dt(item.get("updated")),
                        attribution_text="Jooble API Lead",
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select_rows(candidates, query),
                http_status=resp.status_code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )
