"""Bounded, on-demand public-index search and lead conversion for the India shortlist."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

from careeros.agents.discovery.normalizer import (
    RawJobCandidate,
    canonicalize_url,
    normalize_candidate,
)
from careeros.agents.discovery.persistence import upsert_normalized_job
from careeros.config import get_settings
from careeros.db.models import Source
from careeros.security.sanitizer import sanitize_untrusted_text
from careeros.security.url_guard import validate_link

SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"
TAVILY_URL = "https://api.tavily.com/search"
ACTION = "india_shortlist_search"
BOARDS = (
    ("Internshala", "internshala.com"),
    ("LinkedIn", "linkedin.com/jobs"),
    ("Indeed", "in.indeed.com"),
    ("Naukri", "naukri.com"),
    ("Glassdoor", "glassdoor.co.in"),
    ("foundit", "foundit.in"),
    ("Shine", "shine.com"),
    ("TimesJobs", "timesjobs.com"),
    ("Wellfound", "wellfound.com"),
    ("National Career Service", "ncs.gov.in"),
    ("Apna", "apna.co"),
    ("Freelancer", "freelancer.com"),
    ("WorkIndia", "workindia.in"),
    ("Freshersworld", "freshersworld.com"),
    ("Cutshort", "cutshort.io"),
)


def on_board(url: str, scope: str) -> bool:
    try:
        validate_link(url)
        parsed = urlsplit(url)
        if not scope:
            return parsed.scheme == "https"
        host, _, prefix = scope.partition("/")
        name = (parsed.hostname or "").lower()
        return (
            parsed.scheme == "https"
            and not parsed.username
            and not parsed.password
            and (name == host or name.endswith("." + host))
            and (not prefix or parsed.path.startswith("/" + prefix + "/") or parsed.path == "/" + prefix)
        )
    except ValueError:
        return False


def clean(text: object, size: int) -> str:
    return sanitize_untrusted_text(str(text or "")[:size], max_chars=size).clean_text


def is_generic_listing_page(url: str, title: str = "") -> bool:
    """Distinguish generic search/directory pages from single-job posting URLs."""
    parsed = urlsplit(url or "")
    path_low = parsed.path.lower().rstrip("/")
    query_low = parsed.query.lower()
    if any(
        hint in query_low
        for hint in ("jk=", "jobid=", "gh_jid=", "ashby_jid=", "posting_id=", "vacancy=")
    ):
        return False
    if path_low in {"", "/jobs", "/search", "/careers"}:
        return True
    if re.search(r"/(?:jobs-in-[a-z-]+|[a-z-]+-jobs|job-search|jobs/search)$", path_low):
        return True
    if re.search(r"\b\d{2,}\+?\s+.{0,30}\bjobs\s+in\b", (title or "").lower()):
        return True
    return False


async def search_shortlist(
    client: httpx.AsyncClient,
    key: str,
    role: str,
    location: str,
    *,
    max_results: int | None = None,
    page: int = 1,
    targets_override: tuple[tuple[str, str], ...] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> list[dict[str, Any]]:
    return await _search(
        client,
        key,
        role,
        location,
        use_tavily=False,
        max_results=max_results,
        page=page,
        targets_override=targets_override,
        cancelled=cancelled,
    )


async def search_tavily(
    client: httpx.AsyncClient,
    key: str,
    role: str,
    location: str,
    *,
    max_results: int | None = None,
    page: int = 1,
    targets_override: tuple[tuple[str, str], ...] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> list[dict[str, Any]]:
    return await _search(
        client,
        key,
        role,
        location,
        use_tavily=True,
        max_results=max_results,
        page=page,
        targets_override=targets_override,
        cancelled=cancelled,
    )


async def _search(
    client: httpx.AsyncClient,
    key: str,
    role: str,
    location: str,
    *,
    use_tavily: bool,
    max_results: int | None = None,
    page: int = 1,
    targets_override: tuple[tuple[str, str], ...] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> list[dict[str, Any]]:
    settings = get_settings()
    cap = max(1, min(20, max_results or settings.careeros_india_shortlist_max_results))
    if use_tavily and page != 1:
        raise ValueError("This search supports one page per query")
    page_num = max(1, min(5, page))
    results: list[dict[str, Any]] = []
    targets = targets_override if targets_override is not None else (*BOARDS, ("Public web", ""))
    seen: set[str] = set()

    for name, domain in targets:
        diag: dict[str, Any] = {
            "raw_count": 0,
            "kept_count": 0,
            "rejected_host_count": 0,
            "invalid_url_count": 0,
            "duplicate_crosspost_count": 0,
            "generic_page_count": 0,
            "max_results_limit": cap,
            "page": page_num,
        }
        row: dict[str, Any] = {
            "name": name,
            "domain": domain,
            "status": "ok",
            "leads": [],
            "diagnostics": diag,
            "attempted": True,
            "uncertain": False,
        }
        results.append(row)
        if cancelled and cancelled():
            row.update(status="cancelled", attempted=False)
            continue
        try:
            query = f"{role} {location} job opening"
            if use_tavily:
                request: dict[str, Any] = {
                    "method": "POST",
                    "url": TAVILY_URL,
                    "headers": {"Authorization": f"Bearer {key}"},
                    "json": {
                        "query": query,
                        "search_depth": "basic",
                        "max_results": min(20, cap),
                        "include_answer": False,
                        "include_raw_content": False,
                        "include_images": False,
                        "time_range": "month",
                        "country": "india",
                        "auto_parameters": False,
                        **({"include_domains": [domain.partition("/")[0]]} if domain else {}),
                    },
                }
            else:
                request = {
                    "method": "GET",
                    "url": SEARCH_URL,
                    "headers": {"X-Subscription-Token": key, "Accept": "application/json"},
                    "params": {
                        "q": (f"site:{domain} " if domain else "") + query,
                        "country": "IN",
                        "search_lang": "en",
                        "count": min(20, cap),
                        "offset": (page_num - 1) if page_num > 1 else 0,
                        "freshness": "pm",
                        "text_decorations": "false",
                        "result_filter": "web",
                    },
                }
            async with client.stream(**request) as response:
                if response.status_code in {401, 402, 403, 429, 432, 433}:
                    row["status"] = f"provider_http_{response.status_code}"
                    for rem_name, rem_domain in targets[len(results) :]:
                        results.append(
                            {
                                "name": rem_name,
                                "domain": rem_domain,
                                "status": "not_requested",
                                "leads": [],
                                "diagnostics": {
                                    "raw_count": 0,
                                    "kept_count": 0,
                                    "rejected_host_count": 0,
                                    "invalid_url_count": 0,
                                    "duplicate_crosspost_count": 0,
                                    "generic_page_count": 0,
                                    "max_results_limit": cap,
                                    "page": page_num,
                                },
                                "attempted": False,
                                "uncertain": False,
                            }
                        )
                    break
                response.raise_for_status()
                raw = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=16384):
                    raw.extend(chunk)
                    if len(raw) > 512_000:
                        raise ValueError("Search response exceeded size boundary")
            body = json.loads(raw)
            if not isinstance(body, dict):
                row["status"] = "malformed_response"
                continue
            content = body if use_tavily else body.get("web")
            entries = content.get("results") if isinstance(content, dict) else None
            if not isinstance(entries, list):
                row["status"] = "malformed_response"
                continue

            diag["raw_count"] = len(entries)
            for item in entries[:cap]:
                if not isinstance(item, dict):
                    diag["invalid_url_count"] += 1
                    continue
                url = str(item.get("url", "")).strip()
                title = clean(item.get("title"), 220)
                if not url or len(url) > 1500 or not title:
                    diag["invalid_url_count"] += 1
                    continue
                if not on_board(url, domain):
                    diag["rejected_host_count"] += 1
                    continue
                canonical = canonicalize_url(url)
                if canonical in seen:
                    diag["duplicate_crosspost_count"] += 1
                    continue
                seen.add(canonical)
                generic = is_generic_listing_page(canonical, title)
                if generic:
                    diag["generic_page_count"] += 1
                summary = clean(item.get("content" if use_tavily else "description"), 450)
                row["leads"].append(
                    {
                        "title": title,
                        "url": url,
                        "canonical_url": canonical,
                        "summary": summary,
                        "is_generic_page": generic,
                        "board_name": name,
                    }
                )
            diag["kept_count"] = len(row["leads"])
            if not row["leads"]:
                row["status"] = "no_public_results"
        except httpx.TimeoutException:
            row["status"] = "timeout"
            row["uncertain"] = True
        except json.JSONDecodeError:
            row["status"] = "malformed_response"
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            row["status"] = "provider_error"
        if len(results) < len(targets):
            await asyncio.sleep(1)
    return results


def ensure_shortlist_source(db: Session, provider: str) -> Source:
    key = f"{provider.lower().replace(' ', '_')}_india_shortlist"
    src = db.query(Source).filter(Source.adapter_key == key).first()
    if src is not None:
        return src
    src = Source(
        name=f"India Shortlist Index ({provider})",
        adapter_key=key,
        category="india_board",
        base_url=TAVILY_URL if "tavily" in key else SEARCH_URL,
        regions_json=["IN"],
        capabilities_json=["index_search_via_provider", "metadata_and_link_only", "on_demand"],
        access_method="index_search_via_provider",
        status="active",
        requires_credentials=True,
        credentials_configured=True,
        cost_per_call_usd=0.0,
        rate_limit_rpm=30,
        attribution_required=True,
        retention_allowed=False,
        terms_notes="Index checked via search provider on demand. Stores public links + brief metadata leads only (never verified open).",
        approved_by_user=True,
    )
    db.add(src)
    db.flush()
    return src


def persist_shortlist_leads(
    db: Session,
    *,
    provider: str,
    role: str,
    location: str,
    boards: list[dict[str, Any]],
    provider_run_id: int | None = None,
    transient_only: bool = False,
) -> dict[str, Any]:
    """Convert usable non-generic shortlist hits into typed JobCanonical leads."""
    # No persisted result rights are assumed for Brave.
    transient_only = transient_only or provider != "Tavily"
    src = ensure_shortlist_source(db, provider)
    summary = {
        "persisted_lead_ids": [],
        "created_count": 0,
        "deduped_count": 0,
        "skipped_generic_pages": 0,
        "invalid_rejected": 0,
        "transient_only": transient_only,
    }
    if transient_only:
        return summary

    for board in boards:
        board_name = str(board.get("name") or "Public web")
        for lead in board.get("leads", []):
            url = str(lead.get("canonical_url") or lead.get("url") or "").strip()
            title = str(lead.get("title") or "").strip()
            if not url or not title:
                summary["invalid_rejected"] += 1
                continue
            if lead.get("is_generic_page") or is_generic_listing_page(url, title):
                summary["skipped_generic_pages"] += 1
                continue
            ext_id = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
            loc_str = f"{location}, India" if "india" not in location.lower() else location
            cand = RawJobCandidate(
                source_key="india_shortlist",
                external_id=f"lead-{ext_id}",
                source_url=url,
                apply_url=url,
                title=title,
                employer_name=f"{board_name} Index Lead",
                location_raw=loc_str,
                countries=["in"],
                description_html_or_text="",
                is_direct_ats=False,
                is_lead=True,
                retention_mode="metadata_and_link_only",
                attribution_text=f"Index checked via {provider} · {board_name}",
                raw_payload={"title": title, "url": url, "board": board_name, "city": location},
            )
            try:
                with db.begin_nested():
                    norm = normalize_candidate(cand)
                    job, created = upsert_normalized_job(
                        db,
                        source=src,
                        provider_run_id=provider_run_id,
                        cand=cand,
                        norm=norm,
                    )
                summary["persisted_lead_ids"].append(job.id)
                if created:
                    summary["created_count"] += 1
                else:
                    summary["deduped_count"] += 1
            except Exception:
                summary["invalid_rejected"] += 1

    db.flush()
    return summary
