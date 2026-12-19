"""Modular live source adapters for India portals, remote boards, and direct ATS feeds."""

from __future__ import annotations

import json
import re
from email.utils import parsedate_to_datetime
from html import unescape
import time
from datetime import datetime, timezone
from typing import Any

import defusedxml.ElementTree as ET
import httpx

from careeros.agents.discovery.base import AdapterResult, DiscoveryAdapter, DiscoveryQuery
from careeros.agents.discovery.inventory import MARKET_CITY_PRESETS
from careeros.agents.discovery.normalizer import (
    RawJobCandidate,
    classify_employment_type,
    classify_geo_and_remote,
    classify_role_family,
    matches_preset_filters,
)
from careeros.config import Settings, get_settings
from careeros.security.url_guard import UnsafeURLError, safe_fetch_bytes


def _parse_iso_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        try:
            # Handle millisecond vs second epoch safely
            ts = float(value)
            if ts > 1e12:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except Exception:
            return None
    if isinstance(value, str):
        cleaned = value.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(cleaned)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            try:
                return parsedate_to_datetime(value).astimezone(timezone.utc)
            except (ValueError, TypeError, OverflowError):
                return None
    return None


def _matches_role_keywords(text: str, query: DiscoveryQuery) -> bool:
    terms = [t.lower().strip() for t in (query.target_roles + query.role_synonyms) if t.strip()]
    if not terms:
        return True
    low = re.sub(r"\s+", " ", text.lower())
    if any(re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", low) for t in terms):
        return True
    families = {classify_role_family(t) for t in terms} - {"other"}
    if classify_role_family(low) in families:
        return True
    if "data_analyst" in families and re.search(
        r"\b(?:data analytics|analytics (?:associate|analyst|intern)|bi developer|mis analyst|business intelligence)\b",
        low,
    ):
        return True
    return bool(
        families
        and re.search(
            r"\b(?:machine learning|ai/ml|ml/ai|nlp|deep learning|decision science)\b",
            low,
        )
    )


def matches_search_city(
    row: RawJobCandidate,
    target: str,
    *,
    custom_aliases: dict[str, tuple[str, ...] | list[str]] | None = None,
) -> bool:
    """Match only location evidence. This is a retrieval hint, never a legal finding."""
    city, sep, market = target.rpartition(", ")
    if not sep or not city.strip() or not market.strip():
        return False
    city = city.strip()
    market = market.strip()
    preset = MARKET_CITY_PRESETS.get(market)
    extra_aliases: list[str] = []
    if custom_aliases:
        for key in (target, city):
            vals = custom_aliases.get(key)
            if vals:
                extra_aliases.extend(str(v) for v in vals if str(v).strip())
    if preset and city in preset["cities"]:
        names = [city, *(k for k, v in preset["aliases"].items() if v == city), *extra_aliases]
    else:
        names = [city, *extra_aliases]
    location = row.location_raw.casefold()
    if city == "Mumbai":
        location = re.sub(r"\bnavi\s+mumbai\b", "", location)
    if not any(re.search(r"\b" + re.escape(name.casefold()) + r"\b", location) for name in names):
        return False
    regions = {market.casefold()}
    if preset:
        regions.add(preset["country_code"])
    else:
        regions.update({
            "UK": {"united kingdom", "gb", "england", "scotland"},
            "USA": {"united states", "united states of america", "us"},
            "UAE": {"united arab emirates", "ae"},
            "Japan": {"jp"},
            "South Korea": {"kr", "korea"},
            "Spain": {"es"},
            "Italy": {"it"},
            "Poland": {"pl"},
            "Brazil": {"br"},
        }.get(market, set()))
    regions.update({"UK": {"united kingdom", "england", "scotland"},
                    "USA": {"united states", "united states of america"},
                    "UAE": {"united arab emirates"}}.get(market, set()))
    if row.countries:
        return bool(regions.intersection(c.casefold() for c in row.countries))
    if preset and market == "India":
        return True
    # Avoid matching London, Ontario or Cambridge, MA to the UK on name alone.
    return any(part.strip() in regions for part in re.split(r"[,|/()]", location))


def _select(rows: list[RawJobCandidate], query: DiscoveryQuery) -> list[RawJobCandidate]:
    """Filter noise before applying a per-source display limit. Preserve new unknowns."""
    scored = []
    seen = set()
    for row in rows:
        if not row.title or not row.external_id or (row.employer_name, row.external_id) in seen:
            continue
        seen.add((row.employer_name, row.external_id))
        if re.search(
            r"\b(?:l1 support|sales business analyst|video (?:ad )?editor|marketing manager|sales executive|account executive|recruiter|content creator)\b",
            row.title,
            re.I,
        ) and not any(
            role.casefold() in row.title.casefold()
            for role in query.target_roles
            if role.casefold() not in {"generative ai", "ai"}
        ):
            continue
        title_hit = _matches_role_keywords(row.title, query)
        if not title_hit and not _matches_role_keywords(
            " ".join(row.skills_hint) + " " + row.description_html_or_text[:1200], query
        ):
            continue
        if row.is_closed or row.expires_at and row.expires_at < datetime.now(timezone.utc):
            continue
        tier, _, scope, *_ = classify_geo_and_remote(
            location_raw=row.location_raw,
            description_text=row.description_html_or_text[:1800],
            countries=row.countries,
            location_restrictions=row.location_restrictions,
            timezone_restrictions=row.timezone_restrictions,
            work_mode_hint=row.work_mode_hint,
        )
        senior = re.search(
            r"\b(senior|sr|manager|staff|principal|lead|director|iii|iv|head)\b", row.title, re.I
        )
        junior = re.search(
            r"\b(intern|junior|associate|graduate|fresher|trainee|entry.level)\b", row.title, re.I
        )
        # Do this before truncation. A recent internship must not displace a full-time vacancy.
        employment = classify_employment_type(
            row.title, row.employment_type_hint, row.description_html_or_text
        )
        in_preset, _ = matches_preset_filters(
            title=row.title, family=classify_role_family(row.title), employment_type=employment,
            target_roles=query.target_roles, allowed_employment_types=list(query.employment_types),
            excluded_keywords=list(query.excluded_title_keywords),
            description=row.description_html_or_text, skills=row.skills_hint,
        )
        stamp = row.posted_at.timestamp() if row.posted_at else 0
        score = (
            not in_preset,
            scope in {"country_restricted", "timezone_restricted"},
            tier == 9
            and not re.search(r"visa sponsorship|relocation", row.description_html_or_text, re.I),
            bool(senior),
            not title_hit,
            bool(query.employment_types) and employment == "unknown",
            bool(query.search_cities) and scope not in {"india_remote", "global_remote_india_eligible"},
            bool(query.search_cities) and not any(
                matches_search_city(row, t, custom_aliases=query.city_aliases)
                for t in query.search_cities
            ),
            not junior,
            -stamp,
            tier,
        )
        scored.append((score, row))
    return [row for _, row in sorted(scored, key=lambda pair: pair[0])[: query.max_per_source]]


def _terms(query: DiscoveryQuery) -> list[str]:
    return list(
        dict.fromkeys(t.split(" / ")[0].strip() for t in query.target_roles if t.strip())
    ) or ["Data Scientist", "ML Engineer"]


class JobsForceIndiaAdapter:
    """Public regional jobs, attributed to the recruiting agency where the client is undisclosed."""

    source_key = "jobsforce_india"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        started = time.perf_counter()
        rows = []
        for term in _terms(query):
            code, _, body, _ = await safe_fetch_bytes(
                client,
                "https://jobsforceindia.com/api/public/v1/jobs",
                params={"q": term, "per_page": 20, "posted_within_days": 30},
            )
            if code != 200:
                return AdapterResult(
                    self.source_key,
                    "partial" if rows else "failed",
                    _select(rows, query),
                    code,
                    error_message=f"HTTP {code}",
                )
            for item in json.loads(body)["results"]:
                loc, sal, exp = (
                    item["location"],
                    item.get("salary") or {},
                    item.get("experience") or {},
                )
                hiring = item.get("hiring") or {}
                rows.append(
                    RawJobCandidate(
                        self.source_key,
                        str(item["id"]),
                        item["url"],
                        item["apply_url"],
                        item["title"],
                        hiring.get("display") or hiring.get("name") or "Employer undisclosed",
                        location_raw=", ".join(
                            filter(None, [loc.get("city"), loc.get("state"), loc.get("country")])
                        ),
                        work_mode_hint=item.get("work_mode") or "",
                        employment_type_hint=item.get("job_type") or "",
                        description_html_or_text=" ".join(
                            [exp.get("label") or "", item.get("summary") or ""]
                        ),
                        salary_min=sal.get("min"),
                        salary_max=sal.get("max"),
                        salary_currency=sal.get("currency") or "",
                        salary_period=sal.get("period") or "",
                        posted_at=_parse_iso_dt(item.get("posted_date")),
                        expires_at=_parse_iso_dt(item.get("valid_through")),
                        attribution_text="JobsForce India",
                        raw_payload=item,
                    )
                )
        return AdapterResult(
            self.source_key,
            "success",
            _select(rows, query),
            200,
            duration_ms=int(1000 * (time.perf_counter() - started)),
        )


class FreehireIndiaAdapter:
    """Worker 1: Freehire public API querying India (countries=in) direct career & board postings."""

    source_key = "freehire"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        search_terms = _terms(query)
        per_term = max(5, min(20, query.max_per_source // max(1, len(search_terms)) + 3))
        candidates: list[RawJobCandidate] = []
        seen_ids: set[str] = set()
        last_status: int | None = None

        try:
            for term in search_terms:
                url = "https://freehire.me/api/v1/jobs/search"
                status_code, final_url, raw, _ = await safe_fetch_bytes(
                    client,
                    url,
                    params={
                        "q": term,
                        "limit": max(15, per_term),
                        "sort": "posted_at",
                        "order": "desc",
                        "posted_within_days": 30,
                        **(
                            {"countries": "in"}
                            if self.source_key == "freehire"
                            else {"work_mode": "remote", "regions": "global"}
                        ),
                    },
                    timeout=15.0,
                )
                last_status = status_code
                if status_code == 429:
                    return AdapterResult(
                        source_key=self.source_key,
                        status="rate_limited",
                        http_status=429,
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                        error_message="Freehire rate limited (HTTP 429)",
                    )
                if status_code >= 400:
                    return AdapterResult(
                        source_key=self.source_key,
                        status="failed",
                        http_status=status_code,
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                        error_message=f"Freehire returned HTTP {status_code}",
                    )
                payload = json.loads(raw.decode("utf-8", errors="replace"))
                for item in payload["data"]:
                    ext_id = str(
                        item.get("public_slug")
                        or item.get("external_id")
                        or item.get("apply_url")
                        or ""
                    )
                    if not ext_id or ext_id in seen_ids:
                        continue
                    seen_ids.add(ext_id)
                    job_url = item.get("url") or item.get("apply_url") or final_url
                    apply_url = item.get("apply_url") or job_url
                    candidates.append(
                        RawJobCandidate(
                            source_key=self.source_key,
                            external_id=ext_id,
                            source_url=str(job_url),
                            apply_url=str(apply_url),
                            title=str(item.get("title") or ""),
                            employer_name=str(item.get("company") or "Unknown"),
                            location_raw=str(
                                item.get("location") or ", ".join(item.get("cities") or [])
                            ),
                            countries=[str(c) for c in (item.get("countries") or [])],
                            work_mode_hint=str(item.get("work_mode") or ""),
                            employment_type_hint=str(item.get("employment_type") or ""),
                            description_html_or_text=str(item.get("description") or ""),
                            skills_hint=[str(s) for s in (item.get("skills") or [])],
                            posted_at=_parse_iso_dt(item.get("posted_at")),
                            is_closed=item.get("closed_at") is not None,
                            attribution_text=f"via Freehire ({item.get('source', 'direct')})",
                            raw_payload=item,
                        )
                    )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=last_status or 200,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except (UnsafeURLError, httpx.HTTPError, json.JSONDecodeError, ValueError) as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                http_status=last_status,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class FreehireRemoteAdapter(FreehireIndiaAdapter):
    source_key = "freehire_remote"


class HimalayasAdapter:
    """Worker 3: Himalayas remote jobs API with structured location & timezone restrictions."""

    source_key = "himalayas"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        terms = _terms(query)
        candidates: list[RawJobCandidate] = []
        seen: set[str] = set()
        last_status: int | None = None
        try:
            for term in terms:
                status_code, final_url, raw, _ = await safe_fetch_bytes(
                    client,
                    "https://himalayas.app/jobs/api/search",
                    params={"q": term, "country": "IN", "sort": "recent"},
                    timeout=15.0,
                )
                last_status = status_code
                if status_code == 429:
                    return AdapterResult(
                        source_key=self.source_key,
                        status="rate_limited",
                        http_status=429,
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                        error_message="Himalayas rate limited (HTTP 429)",
                    )
                if status_code >= 400:
                    return AdapterResult(
                        source_key=self.source_key,
                        status="failed",
                        http_status=status_code,
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                        error_message=f"Himalayas HTTP {status_code}",
                    )
                data = json.loads(raw.decode("utf-8", errors="replace"))
                for item in data["jobs"]:
                    ext_id = str(item.get("guid") or item.get("applicationLink") or "")
                    if not ext_id or ext_id in seen:
                        continue
                    seen.add(ext_id)
                    loc_restr = [str(x) for x in (item.get("locationRestrictions") or [])]
                    tz_restr = [str(x) for x in (item.get("timezoneRestrictions") or [])]
                    loc_raw = f"Remote ({', '.join(loc_restr)})" if loc_restr else "Remote"
                    candidates.append(
                        RawJobCandidate(
                            source_key=self.source_key,
                            external_id=ext_id,
                            source_url=str(item.get("applicationLink") or final_url),
                            apply_url=str(item.get("applicationLink") or final_url),
                            title=str(item.get("title") or ""),
                            employer_name=str(item.get("companyName") or "Unknown"),
                            location_raw=loc_raw,
                            location_restrictions=loc_restr,
                            timezone_restrictions=tz_restr,
                            work_mode_hint="remote",
                            employment_type_hint=str(item.get("employmentType") or ""),
                            description_html_or_text=str(
                                item.get("description") or item.get("excerpt") or ""
                            ),
                            salary_min=item.get("minSalary"),
                            salary_max=item.get("maxSalary"),
                            salary_currency=str(item.get("currency") or ""),
                            salary_period=str(item.get("salaryPeriod") or ""),
                            posted_at=_parse_iso_dt(item.get("pubDate")),
                            expires_at=_parse_iso_dt(item.get("expiryDate")),
                            attribution_text="Himalayas Remote Jobs API",
                            raw_payload=item,
                        )
                    )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=last_status or 200,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                http_status=last_status,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class RemotiveAdapter:
    """Worker 3: Remotive public remote jobs API (attribution required, low-frequency cached)."""

    source_key = "remotive"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        try:
            status_code, final_url, raw, _ = await safe_fetch_bytes(
                client,
                "https://remotive.com/api/remote-jobs",
                params={"category": "data", "limit": min(30, query.max_per_source)},
                timeout=15.0,
            )
            if status_code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="rate_limited" if status_code == 429 else "failed",
                    http_status=status_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"Remotive HTTP {status_code}",
                )
            data = json.loads(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for item in data["jobs"]:
                title = str(item.get("title") or "")
                desc = str(item.get("description") or "")
                if not _matches_role_keywords(f"{title} {desc[:400]}", query):
                    continue
                req_loc = str(item.get("candidate_required_location") or "")
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(item.get("id") or item.get("url")),
                        source_url=str(item.get("url") or final_url),
                        apply_url=str(item.get("url") or final_url),
                        title=title,
                        employer_name=str(item.get("company_name") or "Unknown"),
                        location_raw=f"Remote ({req_loc})" if req_loc else "Remote",
                        location_restrictions=[req_loc] if req_loc else [],
                        work_mode_hint="remote",
                        employment_type_hint=str(item.get("job_type") or ""),
                        description_html_or_text=desc,
                        skills_hint=[str(t) for t in (item.get("tags") or [])],
                        posted_at=_parse_iso_dt(item.get("publication_date")),
                        attribution_text="Remotive (source link required)",
                        raw_payload=item,
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=status_code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class JobicyAdapter:
    """Worker 3: Jobicy v2 public remote API."""

    source_key = "jobicy"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        try:
            status_code, final_url, raw, _ = await safe_fetch_bytes(
                client,
                "https://jobicy.com/api/v2/remote-jobs",
                params={"count": min(30, query.max_per_source), "industry": "data-science"},
                timeout=15.0,
            )
            if status_code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="rate_limited" if status_code == 429 else "failed",
                    http_status=status_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"Jobicy HTTP {status_code}",
                )
            data = json.loads(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for item in data["jobs"]:
                geo = str(item.get("jobGeo") or "")
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(item.get("id") or item.get("url")),
                        source_url=str(item.get("url") or final_url),
                        apply_url=str(item.get("url") or final_url),
                        title=str(item.get("jobTitle") or ""),
                        employer_name=str(item.get("companyName") or "Unknown"),
                        location_raw=f"Remote ({geo})" if geo else "Remote",
                        location_restrictions=[geo] if geo else [],
                        work_mode_hint="remote",
                        employment_type_hint=", ".join(item.get("jobType") or []),
                        description_html_or_text=str(
                            item.get("jobDescription") or item.get("jobExcerpt") or ""
                        ),
                        posted_at=_parse_iso_dt(item.get("pubDate")),
                        expires_at=_parse_iso_dt(item.get("expiryDate")),
                        attribution_text="Jobicy API v2",
                        raw_payload=item,
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=status_code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class RemoteOKAdapter:
    """Worker 3: Remote OK public JSON API (index 0 is legal notice)."""

    source_key = "remoteok"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        try:
            status_code, final_url, raw, _ = await safe_fetch_bytes(
                client, "https://remoteok.com/api", timeout=15.0
            )
            if status_code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="rate_limited" if status_code == 429 else "failed",
                    http_status=status_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"RemoteOK HTTP {status_code}",
                )
            items = json.loads(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for item in items[1:] if isinstance(items, list) else []:
                title = str(item.get("position") or "")
                tags = [str(t) for t in (item.get("tags") or [])]
                if not _matches_role_keywords(f"{title} {' '.join(tags)}", query):
                    continue
                loc = str(item.get("location") or "")
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(item.get("id") or item.get("slug") or item.get("url")),
                        source_url=str(item.get("url") or final_url),
                        apply_url=str(item.get("apply_url") or item.get("url") or final_url),
                        title=title,
                        employer_name=str(item.get("company") or "Unknown"),
                        location_raw=f"Remote ({loc})" if loc else "Remote",
                        location_restrictions=[loc] if loc else [],
                        work_mode_hint="remote",
                        description_html_or_text=str(item.get("description") or ""),
                        skills_hint=tags,
                        salary_min=item.get("salary_min") or None,
                        salary_max=item.get("salary_max") or None,
                        salary_currency="USD" if item.get("salary_min") else "",
                        salary_period="annual" if item.get("salary_min") else "",
                        posted_at=_parse_iso_dt(item.get("date") or item.get("epoch")),
                        attribution_text="Remote OK (follow link required)",
                        raw_payload=item,
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=status_code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class WorkingNomadsAdapter:
    """Worker 3: Working Nomads public exposed_jobs API."""

    source_key = "workingnomads"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        try:
            status_code, final_url, raw, _ = await safe_fetch_bytes(
                client, "https://www.workingnomads.com/api/exposed_jobs/", timeout=15.0
            )
            if status_code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=status_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"WorkingNomads HTTP {status_code}",
                )
            items = json.loads(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for item in items if isinstance(items, list) else []:
                title = str(item.get("title") or "")
                desc = str(item.get("description") or "")
                if not _matches_role_keywords(f"{title} {item.get('category_name', '')}", query):
                    continue
                loc = str(item.get("location") or "")
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(item.get("url") or title),
                        source_url=str(item.get("url") or final_url),
                        apply_url=str(item.get("url") or final_url),
                        title=title,
                        employer_name=str(item.get("company_name") or "Unknown"),
                        location_raw=f"Remote ({loc})" if loc else "Remote",
                        location_restrictions=[loc] if loc else [],
                        work_mode_hint="remote",
                        description_html_or_text=desc,
                        posted_at=_parse_iso_dt(item.get("pub_date")),
                        attribution_text="Working Nomads",
                        raw_payload=item,
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=status_code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class WeWorkRemotelyRSSAdapter:
    """Worker 3: We Work Remotely public RSS parsed via XXE-safe defusedxml."""

    source_key = "weworkremotely"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        try:
            status_code, final_url, raw, _ = await safe_fetch_bytes(
                client,
                "https://weworkremotely.com/remote-jobs.rss",
                timeout=15.0,
                max_bytes=8 * 1024 * 1024,
            )
            if status_code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=status_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"WeWorkRemotely RSS HTTP {status_code}",
                )
            root = ET.fromstring(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for item in root.findall("./channel/item"):
                raw_title = (item.findtext("title") or "").strip()
                desc = item.findtext("description") or ""
                if not _matches_role_keywords(raw_title, query):
                    continue
                if ":" in raw_title:
                    company, title = [p.strip() for p in raw_title.split(":", 1)]
                else:
                    company, title = "Unknown", raw_title
                region = (item.findtext("region") or "").strip()
                link = (item.findtext("link") or final_url).strip()
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=link,
                        source_url=link,
                        apply_url=link,
                        title=title,
                        employer_name=company,
                        location_raw=f"Remote ({region})" if region else "Remote",
                        location_restrictions=[region] if region else [],
                        work_mode_hint="remote",
                        description_html_or_text=desc,
                        posted_at=_parse_iso_dt(item.findtext("pubDate")),
                        attribution_text="We Work Remotely RSS",
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=status_code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class ArbeitnowAdapter:
    """Worker 2: Arbeitnow public API (EU/Germany relocation & remote opportunities)."""

    source_key = "arbeitnow"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        try:
            status_code, final_url, raw, _ = await safe_fetch_bytes(
                client, "https://www.arbeitnow.com/api/job-board-api", timeout=15.0
            )
            if status_code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=status_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"Arbeitnow HTTP {status_code}",
                )
            data = json.loads(raw.decode("utf-8", errors="replace"))
            candidates: list[RawJobCandidate] = []
            for item in data.get("data", []):
                title = str(item.get("title") or "")
                tags = [str(t) for t in (item.get("tags") or [])]
                if not _matches_role_keywords(f"{title} {' '.join(tags)}", query):
                    continue
                loc = str(item.get("location") or "")
                is_remote = bool(item.get("remote"))
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=str(item.get("slug") or item.get("url")),
                        source_url=str(item.get("url") or final_url),
                        apply_url=str(item.get("url") or final_url),
                        title=title,
                        employer_name=str(item.get("company_name") or "Unknown"),
                        location_raw=f"{loc} (Remote)" if is_remote and loc else (loc or "Europe"),
                        work_mode_hint="remote" if is_remote else "onsite",
                        description_html_or_text=str(item.get("description") or ""),
                        skills_hint=tags,
                        posted_at=_parse_iso_dt(item.get("created_at")),
                        attribution_text="Arbeitnow (Tier 9 EU / Relocation)",
                        raw_payload=item,
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=status_code,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


DEFAULT_GREENHOUSE_BOARDS = [
    ("groww", "Groww"),
    ("databricks", "Databricks"),
    ("stripe", "Stripe"),
    ("anthropic", "Anthropic"),
    ("scaleai", "Scale AI"),
    ("airtable", "Airtable"),
    ("coinbase", "Coinbase"),
    ("cloudflare", "Cloudflare"),
    ("mongodb", "MongoDB"),
    ("gitlab", "GitLab"),
]

DEFAULT_LEVER_BOARDS = [
    ("meesho", "Meesho"),
    ("cred", "CRED"),
    ("paytm", "Paytm"),
    ("palantir", "Palantir"),
]

DEFAULT_ASHBY_BOARDS = [
    ("sarvam", "Sarvam AI"),
    ("elevenlabs", "ElevenLabs"),
    ("perplexity", "Perplexity AI"),
    ("cohere", "Cohere"),
]

DEFAULT_SMARTRECRUITERS_BOARDS = [
    ("BoschGroup", "Bosch Global India"),
    ("NielsenIQ", "NielsenIQ"),
]


DEFAULT_BOARDS = {
    "greenhouse": DEFAULT_GREENHOUSE_BOARDS,
    "lever": DEFAULT_LEVER_BOARDS,
    "ashby": DEFAULT_ASHBY_BOARDS,
    "smartrecruiters": DEFAULT_SMARTRECRUITERS_BOARDS,
    "workable": [],
}


def _board_list(platform: str, query: DiscoveryQuery) -> list[tuple[str, str]]:
    if query.ats_boards_override and platform in query.ats_boards_override:
        return [(s, s.title()) for s in query.ats_boards_override[platform]]
    watches = [(s, s) for s in query.watchlist.get(platform, [])]
    return watches + DEFAULT_BOARDS[platform]


class GreenhouseDirectAdapter:
    """Worker 4: Official public Greenhouse Job Board JSON API."""

    source_key = "greenhouse_direct"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        boards = _board_list("greenhouse", query)

        candidates: list[RawJobCandidate] = []
        errors: list[str] = []
        last_status = 200
        for slug, company in boards:
            try:
                status_code, final_url, raw, _ = await safe_fetch_bytes(
                    client,
                    f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
                    params={"content": "true"},
                    timeout=15.0,
                    max_bytes=24 * 1024 * 1024,
                )
                last_status = status_code
                if status_code >= 400:
                    errors.append(f"{slug}:HTTP {status_code}")
                    continue
                data = json.loads(raw.decode("utf-8", errors="replace"))
                for item in data["jobs"]:
                    title = str(item.get("title") or "")
                    if not _matches_role_keywords(title, query) and not (
                        re.search(r"engineer|analyst|research|scientist|intern", title, re.I)
                        and _matches_role_keywords(
                            str(item.get("descriptionPlain") or item.get("content") or "")[:850],
                            query,
                        )
                    ):
                        continue
                    loc_name = str((item.get("location") or {}).get("name") or "")
                    req_id = str(item.get("requisition_id") or item.get("id") or "")
                    job_url = str(item.get("absolute_url") or final_url)
                    candidates.append(
                        RawJobCandidate(
                            source_key=self.source_key,
                            external_id=str(item.get("id") or job_url),
                            requisition_id=req_id,
                            source_url=job_url,
                            apply_url=job_url,
                            title=title,
                            employer_name=company,
                            location_raw=loc_name,
                            description_html_or_text=unescape(str(item.get("content") or "")),
                            posted_at=_parse_iso_dt(item.get("first_published")),
                            is_direct_ats=True,
                            attribution_text=f"Greenhouse ATS ({company})",
                            raw_payload={"id": item.get("id"), "board": slug, "location": loc_name},
                        )
                    )
            except Exception as exc:
                errors.append(f"{slug}:{type(exc).__name__}")

        if not candidates and errors:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                http_status=last_status,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message="; ".join(errors[:3]),
            )
        return AdapterResult(
            source_key=self.source_key,
            status="partial" if errors else "success",
            error_message=" | ".join(errors)[:900],
            candidates=_select(candidates, query),
            http_status=200,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )


class LeverDirectAdapter:
    """Worker 4: Official public Lever Postings JSON API."""

    source_key = "lever_direct"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        boards = _board_list("lever", query)
        candidates: list[RawJobCandidate] = []
        errors: list[str] = []
        for slug, company in boards:
            try:
                status_code, final_url, raw, _ = await safe_fetch_bytes(
                    client,
                    f"https://api.lever.co/v0/postings/{slug}",
                    params={"mode": "json"},
                    timeout=12.0,
                    max_bytes=8 * 1024 * 1024,
                )
                if status_code >= 400:
                    errors.append(f"{slug}:HTTP {status_code}")
                    continue
                items = json.loads(raw.decode("utf-8", errors="replace"))
                for item in items if isinstance(items, list) else []:
                    title = str(item.get("text") or "")
                    if not _matches_role_keywords(title, query) and not (
                        re.search(r"engineer|analyst|research|scientist|intern", title, re.I)
                        and _matches_role_keywords(
                            str(item.get("descriptionPlain") or item.get("content") or "")[:850],
                            query,
                        )
                    ):
                        continue
                    cats = item.get("categories") or {}
                    loc = str(cats.get("location") or "")
                    wtype = str(item.get("workplaceType") or "")
                    job_url = str(item.get("hostedUrl") or final_url)
                    candidates.append(
                        RawJobCandidate(
                            source_key=self.source_key,
                            external_id=str(item.get("id") or job_url),
                            requisition_id=str(item.get("id") or ""),
                            source_url=job_url,
                            apply_url=str(item.get("applyUrl") or job_url),
                            title=title,
                            employer_name=company,
                            location_raw=loc,
                            work_mode_hint=wtype,
                            employment_type_hint=str(cats.get("commitment") or ""),
                            description_html_or_text=str(
                                item.get("descriptionPlain") or item.get("description") or ""
                            )
                            + " "
                            + " ".join(str(x.get("content") or "") for x in item.get("lists", [])),
                            posted_at=_parse_iso_dt(item.get("createdAt")),
                            is_direct_ats=True,
                            attribution_text=f"Lever ATS ({company})",
                            raw_payload={"id": item.get("id"), "board": slug},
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
            error_message=" | ".join(errors)[:900],
            candidates=_select(candidates, query),
            http_status=200,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )


class AshbyDirectAdapter:
    """Worker 4: Official public Ashby Job Board JSON API."""

    source_key = "ashby_direct"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        boards = _board_list("ashby", query)
        candidates: list[RawJobCandidate] = []
        errors: list[str] = []
        for slug, company in boards:
            try:
                status_code, final_url, raw, _ = await safe_fetch_bytes(
                    client,
                    f"https://api.ashbyhq.com/posting-api/job-board/{slug}",
                    timeout=12.0,
                    max_bytes=8 * 1024 * 1024,
                )
                if status_code >= 400:
                    errors.append(f"{slug}:HTTP {status_code}")
                    continue
                data = json.loads(raw.decode("utf-8", errors="replace"))
                for item in data["jobs"]:
                    title = str(item.get("title") or "")
                    if not _matches_role_keywords(title, query) and not (
                        re.search(r"engineer|analyst|research|scientist|intern", title, re.I)
                        and _matches_role_keywords(
                            str(item.get("descriptionPlain") or item.get("content") or "")[:850],
                            query,
                        )
                    ):
                        continue
                    loc = str(item.get("location") or "")
                    if item.get("isListed") is False:
                        continue
                    is_remote = bool(item.get("isRemote"))
                    job_url = str(item.get("jobUrl") or item.get("applyUrl") or final_url)
                    candidates.append(
                        RawJobCandidate(
                            source_key=self.source_key,
                            external_id=str(item.get("id") or job_url),
                            requisition_id=str(item.get("id") or ""),
                            source_url=job_url,
                            apply_url=str(item.get("applyUrl") or job_url),
                            title=title,
                            employer_name=company,
                            location_raw=f"{loc} (Remote)"
                            if is_remote and loc
                            else (loc or ("Remote" if is_remote else "")),
                            work_mode_hint="remote"
                            if is_remote
                            else str(item.get("workplaceType") or ""),
                            employment_type_hint=str(item.get("employmentType") or ""),
                            description_html_or_text=str(
                                item.get("descriptionPlain") or item.get("descriptionHtml") or ""
                            ),
                            posted_at=_parse_iso_dt(item.get("publishedAt")),
                            is_direct_ats=True,
                            attribution_text=f"Ashby ATS ({company})",
                            raw_payload={"id": item.get("id"), "board": slug},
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
            error_message=" | ".join(errors)[:900],
            candidates=_select(candidates, query),
            http_status=200,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )


class SmartRecruitersDirectAdapter:
    """Worker 4: Official public SmartRecruiters Posting API filtered for India (country=in)."""

    source_key = "smartrecruiters_direct"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        boards = _board_list("smartrecruiters", query)
        candidates: list[RawJobCandidate] = []
        errors: list[str] = []
        for slug, company in boards:
            try:
                status_code, final_url, raw, _ = await safe_fetch_bytes(
                    client,
                    f"https://api.smartrecruiters.com/v1/companies/{slug}/postings",
                    params={"country": "in", "limit": 100},
                    timeout=12.0,
                )
                if status_code >= 400:
                    errors.append(f"{slug}:HTTP {status_code}")
                    continue
                data = json.loads(raw.decode("utf-8", errors="replace"))
                for item in data["content"]:
                    title = str(item.get("name") or "")
                    if not _matches_role_keywords(title, query) and not (
                        re.search(r"engineer|analyst|research|scientist|intern", title, re.I)
                        and _matches_role_keywords(
                            str(item.get("descriptionPlain") or item.get("content") or "")[:850],
                            query,
                        )
                    ):
                        continue
                    loc = item.get("location") or {}
                    city = str(loc.get("city") or "")
                    country = str(loc.get("country") or "").upper()
                    loc_raw = ", ".join(
                        filter(None, [city, "India" if country == "IN" else country])
                    )
                    pid = str(item.get("id") or "")
                    job_url = f"https://jobs.smartrecruiters.com/{slug}/{pid}" if pid else final_url
                    candidates.append(
                        RawJobCandidate(
                            source_key=self.source_key,
                            external_id=pid or job_url,
                            requisition_id=str(item.get("refNumber") or pid),
                            source_url=job_url,
                            apply_url=job_url,
                            title=title,
                            employer_name=company,
                            location_raw=loc_raw,
                            countries=[country.lower()],
                            work_mode_hint="remote" if loc.get("remote") else "",
                            employment_type_hint=str(
                                (item.get("typeOfEmployment") or {}).get("label") or ""
                            ),
                            posted_at=_parse_iso_dt(item.get("releasedDate")),
                            is_direct_ats=True,
                            attribution_text=f"SmartRecruiters ({company})",
                            raw_payload={"id": pid, "board": slug},
                        )
                    )
            except Exception as exc:
                errors.append(f"{slug}:{type(exc).__name__}")

        # Index rows omit mandatory qualifications. Hydrate the strongest title
        # matches using only the documented public posting resource.
        selected = _select(candidates, query)
        for row in selected:
            slug = row.raw_payload["board"]
            pid = str(row.raw_payload["id"])
            if not re.fullmatch(r"[A-Za-z0-9_-]+", pid):
                continue
            try:
                code, _, body, _ = await safe_fetch_bytes(
                    client,
                    f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{pid}",
                    timeout=6.0,
                )
                if code != 200:
                    errors.append(f"{slug}:detail HTTP {code}")
                    if code in {401, 403, 429}:
                        break
                    if code in {404, 410}:
                        row.is_closed = True
                    continue
                sections = json.loads(body)["jobAd"]["sections"]
                row.description_html_or_text = " ".join(
                    str((sections.get(k) or {}).get("text") or "")
                    for k in ("jobDescription", "qualifications", "additionalInformation")
                )
            except Exception as exc:
                errors.append(f"{slug}:detail {type(exc).__name__}")
                break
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
            error_message=" | ".join(errors)[:900],
            candidates=_select(candidates, query),
            http_status=200,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )


class HNHiringAdapter:
    """Worker 5: Startup & AI engineering hiring threads via public Algolia Hacker News API."""

    source_key = "hn_hiring"

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        try:
            status_code, final_url, raw, _ = await safe_fetch_bytes(
                client,
                "https://hn.algolia.com/api/v1/search_by_date",
                params={
                    "query": "Ask HN: Who is hiring",
                    "tags": "story,author_whoishiring",
                    "hitsPerPage": 5,
                },
                timeout=12.0,
            )
            if status_code >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=status_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"HN Algolia HTTP {status_code}",
                )
            stories = json.loads(raw.decode("utf-8", errors="replace")).get("hits", [])
            stories = [
                x
                for x in stories
                if (x.get("title") or "").lower().startswith("ask hn: who is hiring?")
            ]
            if not stories:
                return AdapterResult(source_key=self.source_key, status="success", http_status=200)
            story_id = stories[0].get("objectID")
            c_status, _, c_raw, _ = await safe_fetch_bytes(
                client,
                "https://hn.algolia.com/api/v1/search_by_date",
                params={"tags": f"comment,story_{story_id}", "hitsPerPage": 200},
                timeout=12.0,
            )
            if c_status >= 400:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    http_status=c_status,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=f"HN comments HTTP {c_status}",
                )
            comments = json.loads(c_raw.decode("utf-8", errors="replace")).get("hits", [])
            candidates: list[RawJobCandidate] = []
            for item in comments:
                text = str(item.get("comment_text") or "")
                if str(item.get("parent_id")) != str(story_id) or not _matches_role_keywords(
                    text, query
                ):
                    continue
                from careeros.security.sanitizer import sanitize_untrusted_text

                first_line = sanitize_untrusted_text(text.split("<p>")[0]).clean_text
                parts = [p.strip() for p in first_line.split("|")]
                company = parts[0][:120] if parts else "HN Startup"
                role = next(
                    (part[:180] for part in parts[1:] if _matches_role_keywords(part, query)), ""
                )
                if not role:
                    continue
                loc = " | ".join(p for p in parts[1:] if p != role)[:120]
                oid = str(item.get("objectID") or "")
                hn_url = f"https://news.ycombinator.com/item?id={oid}"
                candidates.append(
                    RawJobCandidate(
                        source_key=self.source_key,
                        external_id=oid,
                        source_url=hn_url,
                        apply_url=hn_url,
                        title=role,
                        employer_name=company,
                        location_raw=loc,
                        description_html_or_text=text,
                        posted_at=_parse_iso_dt(item.get("created_at")),
                        attribution_text="Hacker News Who Is Hiring",
                    )
                )
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                candidates=_select(candidates, query),
                http_status=c_status,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )
        except Exception as exc:
            return AdapterResult(
                source_key=self.source_key,
                status="failed",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=type(exc).__name__,
            )


class OptionalKeyedAdapter:
    """Gated adapter template for optional keyed providers (Adzuna, Exa, Brave, JSearch, TheirStack)."""

    def __init__(self, source_key: str, settings: Settings | None = None) -> None:
        self.source_key = source_key
        self.settings = settings or get_settings()

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        t0 = time.perf_counter()
        flags = self.settings.capability_flags()
        if not flags.get(self.source_key, False):
            return AdapterResult(
                source_key=self.source_key,
                status="blocked_auth",
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=f"Credentials missing for {self.source_key}; add key in .env to enable.",
            )

        if self.source_key == "adzuna":
            currency_by_country = {
                "in": "INR",
                "gb": "GBP",
                "de": "EUR",
                "nl": "EUR",
                "fr": "EUR",
                "ca": "CAD",
                "au": "AUD",
                "sg": "SGD",
                "us": "USD",
                "ch": "CHF",
            }
            countries = [
                c.strip().lower()
                for c in (self.settings.careeros_adzuna_countries or "in").split(",")
                if c.strip().lower() in currency_by_country
            ][:4] or ["in"]
            try:
                q_str = " ".join(query.target_roles[:2]) or "Data Scientist"
                candidates = []
                last_code = 200
                for cc in countries:
                    status_code, final_url, raw, _ = await safe_fetch_bytes(
                        client,
                        f"https://api.adzuna.com/v1/api/jobs/{cc}/search/1",
                        params={
                            "app_id": self.settings.adzuna_app_id,
                            "app_key": self.settings.adzuna_app_key,
                            "what": q_str,
                            "results_per_page": min(25, query.max_per_source),
                        },
                        timeout=15.0,
                    )
                    last_code = status_code
                    if status_code >= 400:
                        continue
                    data = json.loads(raw.decode("utf-8", errors="replace"))
                    curr = currency_by_country[cc]
                    for item in data.get("results", []):
                        candidates.append(
                            RawJobCandidate(
                                source_key=self.source_key,
                                external_id=f"{cc}:{item.get('id')}",
                                source_url=str(item.get("redirect_url") or final_url),
                                apply_url=str(item.get("redirect_url") or final_url),
                                title=str(item.get("title") or ""),
                                employer_name=str(
                                    (item.get("company") or {}).get("display_name") or "Unknown"
                                ),
                                location_raw=str(
                                    (item.get("location") or {}).get("display_name") or cc.upper()
                                ),
                                countries=[cc],
                                description_html_or_text=str(item.get("description") or ""),
                                salary_min=item.get("salary_min"),
                                salary_max=item.get("salary_max"),
                                salary_currency=curr if item.get("salary_min") else "",
                                salary_period="annual" if item.get("salary_min") else "",
                                posted_at=_parse_iso_dt(item.get("created")),
                                attribution_text=f"Adzuna {cc.upper()} API",
                            )
                        )
                if not candidates and last_code >= 400:
                    return AdapterResult(
                        source_key=self.source_key,
                        status="failed",
                        http_status=last_code,
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                        error_message=f"Adzuna HTTP {last_code}",
                    )
                return AdapterResult(
                    source_key=self.source_key,
                    status="success",
                    candidates=candidates,
                    http_status=last_code,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                )
            except Exception as exc:
                return AdapterResult(
                    source_key=self.source_key,
                    status="failed",
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    error_message=type(exc).__name__,
                )

        # Keyed search adapters (Exa, Brave, JSearch, TheirStack) remain safe & budget-gated
        return AdapterResult(
            source_key=self.source_key,
            status="blocked_auth",
            duration_ms=int((time.perf_counter() - t0) * 1000),
            error_message=f"Optional paid provider {self.source_key} requires explicit user spend approval > $0.00.",
        )


def build_adapter_registry(settings: Settings | None = None) -> dict[str, DiscoveryAdapter]:
    from careeros.agents.discovery.adapters_intl import (
        JoobleAdapter,
        NorwayNAVAdapter,
        ReedUKAdapter,
        SwedenJobSearchAdapter,
        USAJOBSAdapter,
        WorkableDirectAdapter,
    )

    cfg = settings or get_settings()
    return {
        "freehire": FreehireIndiaAdapter(),
        "freehire_remote": FreehireRemoteAdapter(),
        "jobsforce_india": JobsForceIndiaAdapter(),
        "himalayas": HimalayasAdapter(),
        "remotive": RemotiveAdapter(),
        "jobicy": JobicyAdapter(),
        "remoteok": RemoteOKAdapter(),
        "workingnomads": WorkingNomadsAdapter(),
        "weworkremotely": WeWorkRemotelyRSSAdapter(),
        "arbeitnow": ArbeitnowAdapter(),
        "sweden_jobsearch": SwedenJobSearchAdapter(),
        "norway_nav": NorwayNAVAdapter(cfg),
        "greenhouse_direct": GreenhouseDirectAdapter(),
        "lever_direct": LeverDirectAdapter(),
        "ashby_direct": AshbyDirectAdapter(),
        "smartrecruiters_direct": SmartRecruitersDirectAdapter(),
        "workable_direct": WorkableDirectAdapter(),
        "hn_hiring": HNHiringAdapter(),
        "adzuna": OptionalKeyedAdapter("adzuna", cfg),
        "jooble": JoobleAdapter(cfg),
        "usajobs": USAJOBSAdapter(cfg),
        "reed_uk": ReedUKAdapter(cfg),
        "exa": OptionalKeyedAdapter("exa", cfg),
        "brave_search": OptionalKeyedAdapter("brave_search", cfg),
        "jsearch": OptionalKeyedAdapter("jsearch", cfg),
        "theirstack": OptionalKeyedAdapter("theirstack", cfg),
    }
