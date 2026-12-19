"""Shared, fail-closed rules for preview, scheduled runs and manual runs."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from careeros.agents.discovery.inventory import MARKET_CITY_PRESETS
from careeros.config import get_settings
from careeros.db.models import RequestLog, Source, TaskRun, utcnow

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


def city_rotation(
    db: Session, scope: str, preferences: list[str], size: int = 3, index: int | None = None,
) -> dict:
    """Rotate local preferences only after a successful read. Never fan out paid queries."""
    if scope == "remote_worldwide":
        return {"batch_index": 0, "selected_cities": [], "next_batch_cities": [], "city_mode": "remote"}
    international = scope == "international"
    pool = [city for city in preferences if city.endswith(", India") != international]
    mode = "local_priority" if pool else "suggestions"
    if not pool:
        pool = [
            f"{city}, {market}"
            for market, meta in MARKET_CITY_PRESETS.items()
            if (market != "India") == international
            for city in meta["cities"]
        ]
    if index is None:
        scopes = ("international",) if international else ("all", "india")
        previous = (
            db.query(TaskRun.checkpoint_json)
            .filter(TaskRun.task_type == "discovery_run", TaskRun.workflow_scope.in_(scopes),
                    TaskRun.status.in_(("completed", "partial")))
            .order_by(TaskRun.id.desc()).first()
        )
        last = (previous[0] or {}).get("rotation", {}) if previous else {}
        index = last.get("batch_index", -1) + 1 if last.get("city_mode") == mode else 0
    size = min(max(1, size), len(pool))
    batches = (len(pool) + size - 1) // size

    def batch(n: int) -> list[str]:
        start = (n % batches) * size
        return pool[start:start + size]

    return {
        "batch_index": index % batches,
        "selected_cities": batch(index),
        "next_batch_cities": batch(index + 1) if batches > 1 else [],
        "city_mode": mode,
    }
