"""Shared, fail-closed rules for preview, scheduled runs and manual runs."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from careeros.agents.discovery.inventory import MARKET_CITY_PRESETS
from careeros.config import get_settings
from careeros.db.models import ProviderRun, RequestLog, Source, TaskRun, utcnow

WORKFLOW_SOURCE_PLANS = {
    "india": (
        "freehire", "jobsforce_india", "greenhouse_direct",
        "lever_direct", "ashby_direct", "smartrecruiters_direct",
    ),
    "remote_worldwide": (
        "himalayas", "freehire_remote", "weworkremotely", "hn_hiring",
        "remotive", "remoteok", "workingnomads", "jobicy",
    ),
    "international": (
        "arbeitnow", "adzuna", "jooble", "usajobs", "reed_uk",
        "sweden_jobsearch", "norway_nav", "workable_direct",
    ),
}
# The combined daily workflow has always been labelled "India & Remote" in the UI.
WORKFLOW_SOURCE_PLANS["all"] = WORKFLOW_SOURCE_PLANS["india"] + WORKFLOW_SOURCE_PLANS["remote_worldwide"]


def select_sources(
    db: Session, sources: list[Source], registry: dict, scope: str,
    requested: list[str] | None = None,
) -> tuple[list[Source], list[dict[str, str]]]:
    allowed = WORKFLOW_SOURCE_PLANS[scope]
    indexed = {s.adapter_key: s for s in sources}
    selected, skipped = [], []
    for key in dict.fromkeys(allowed if requested is None else requested):
        src = indexed.get(key)
        if key not in allowed:
            reason = "outside_workflow"
        elif scope == "international" and not get_settings().international_discovery_enabled:
            reason = "workflow_disabled"
        elif src is None or key not in registry:
            reason = "unavailable"
        elif src.requires_credentials or src.cost_per_call_usd:
            reason = "separate_authorization_required"
        elif src.status != "active" or not src.approved_by_user:
            reason = "disabled_or_unapproved"
        elif key == "remotive" and db.query(RequestLog).filter(
            RequestLog.provider == key, RequestLog.requested_at >= utcnow() - timedelta(hours=6)
        ).first():
            reason = "cooldown_6h"
        else:
            selected.append(src)
            continue
        skipped.append({"adapter_key": key, "reason": reason})
    return selected, skipped


def measured_city_yields(db: Session, *, limit_runs: int = 30) -> dict[str, int]:
    """Aggregate empirical city hit counts from recent ProviderRun diagnostics."""
    rows = (
        db.query(ProviderRun.funnel_json)
        .filter(ProviderRun.status.in_(("success", "partial")))
        .order_by(ProviderRun.id.desc())
        .limit(limit_runs)
        .all()
    )
    totals: dict[str, int] = {}
    for (funnel,) in rows:
        hits = (funnel or {}).get("city_hits")
        if isinstance(hits, dict):
            for city, count in hits.items():
                if isinstance(count, int) and count >= 0:
                    totals[str(city)] = totals.get(str(city), 0) + count
    return totals


def city_rotation(
    db: Session,
    scope: str,
    preferences: list[str],
    size: int = 3,
    index: int | None = None,
    *,
    paused_cities: list[str] | tuple[str, ...] = (),
) -> dict:
    """Rotate active cities sequentially first, then prioritize measured yield (S07, S08)."""
    if scope == "remote_worldwide":
        return {
            "batch_index": 0,
            "selected_cities": [],
            "next_batch_cities": [],
            "city_mode": "remote",
            "paused_cities": list(paused_cities),
            "yield_weighted": False,
            "city_yield_scores": {},
        }
    international = scope == "international"
    paused_set = set(paused_cities)
    scoped_prefs = [
        city for city in preferences if city.casefold().endswith(", india") != international
    ]
    pool = [city for city in scoped_prefs if city not in paused_set]
    paused_in_scope = [city for city in scoped_prefs if city in paused_set]
    if scoped_prefs and not pool:
        return {
            "batch_index": 0,
            "selected_cities": [],
            "next_batch_cities": [],
            "city_mode": "all_paused",
            "paused_cities": paused_in_scope,
            "yield_weighted": False,
            "city_yield_scores": {},
        }
    mode = "local_priority" if pool else "suggestions"
    if not pool:
        pool = [
            f"{city}, {market}"
            for market, meta in MARKET_CITY_PRESETS.items()
            if (market != "India") == international
            for city in meta["cities"]
            if f"{city}, {market}" not in paused_set
        ]
    yield_scores = measured_city_yields(db)
    scopes = ("international",) if international else ("all", "india")
    history_rows = (
        db.query(TaskRun.checkpoint_json)
        .filter(
            TaskRun.task_type == "discovery_run",
            TaskRun.workflow_scope.in_(scopes),
            TaskRun.status.in_(("completed", "partial")),
        )
        .order_by(TaskRun.id.desc())
        .limit(20)
        .all()
    )
    covered: set[str] = set()
    for (cp,) in history_rows:
        rot = (cp or {}).get("rotation") or {}
        for item in rot.get("selected_cities", []) or []:
            covered.add(str(item))
    yield_weighted = False
    if pool and all(c in covered for c in pool) and any(yield_scores.get(c, 0) > 0 for c in pool):
        pool = [
            city
            for _, city in sorted(
                enumerate(pool),
                key=lambda pair: (-yield_scores.get(pair[1], 0), pair[0]),
            )
        ]
        yield_weighted = True
    if index is None:
        last = (history_rows[0][0] or {}).get("rotation", {}) if history_rows else {}
        index = last.get("batch_index", -1) + 1 if last.get("city_mode") == mode else 0
    size = min(max(1, size), max(1, len(pool)))
    batches = max(1, (len(pool) + size - 1) // size)

    def batch(n: int) -> list[str]:
        start = (n % batches) * size
        return pool[start:start + size]

    return {
        "batch_index": index % batches,
        "selected_cities": batch(index),
        "next_batch_cities": batch(index + 1) if batches > 1 else [],
        "city_mode": mode,
        "paused_cities": paused_in_scope,
        "yield_weighted": yield_weighted,
        "city_yield_scores": {city: yield_scores.get(city, 0) for city in pool},
    }
