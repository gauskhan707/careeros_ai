"""Rotation, 3-channel city planner, and pre-run cost/credit preview (S07, S08)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from careeros.agents.discovery.inventory import MARKET_CITY_PRESETS
from careeros.config import get_settings
from careeros.db.models import Source, utcnow
from careeros.orchestrator.ledger import get_budget_snapshot
from careeros.services.profile_service import get_or_create_active_profile

# Advisory ceiling only when user leaves pay-as-you-go off (never spending permission!)
OPTIONAL_1000_CREDIT_TEMPLATE = {
    "total_monthly_credits": 1000,
    "allocations": {
        "india_cities": 300,
        "international_cities": 250,
        "remote_worldwide": 150,
        "new_employers": 100,
        "verification_rechecks": 100,
        "manual_reserve": 100,
    },
    "note": "Reference budget split only — never grants spending permission; pay-as-you-go stays OFF.",
}


def build_rotation_plan(
    db: Session,
    *,
    workflow_scope: str = "india",
    max_cities_per_batch: int = 3,
    batch_index: int = 0,
) -> dict[str, Any]:
    """Select fair rotated cities with 3 channels/city (no NxM explosion) + pre-approval preview."""
    settings = get_settings()
    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    sources = db.query(Source).order_by(Source.id.asc()).all()
    budgets = get_budget_snapshot(db)

    if workflow_scope == "international":
        cities_pool = [
            f"{city}, {country}"
            for country, meta in MARKET_CITY_PRESETS.items()
            if country != "India"
            for city in meta["cities"]
        ]
    elif workflow_scope == "remote_worldwide":
        cities_pool = ["Remote (India-Eligible Global)"]
    else:
        cities_pool = list(MARKET_CITY_PRESETS["India"]["cities"])

    batch_size = max(1, min(len(cities_pool), max_cities_per_batch))
    start = (batch_index * batch_size) % len(cities_pool)
    selected_cities = [
        cities_pool[(start + i) % len(cities_pool)] for i in range(batch_size)
    ]
    next_start = (start + batch_size) % len(cities_pool)
    next_cities = [
        cities_pool[(next_start + i) % len(cities_pool)] for i in range(batch_size)
    ]

    now = utcnow()
    active_sources = []
    skipped_sources = []
    for s in sources:
        if s.status != "active" or not s.approved_by_user or s.requires_credentials or s.cost_per_call_usd:
            reason = (
                "requires_credentials"
                if s.requires_credentials
                else ("disabled" if s.status != "active" else "unapproved")
            )
            skipped_sources.append({"adapter_key": s.adapter_key, "reason": reason})
            continue
        if workflow_scope == "remote_worldwide" and s.category != "remote_board" and s.adapter_key != "hn_hiring":
            continue
        if workflow_scope == "india" and s.category == "international_portal":
            continue
        # Remotive cooldown visibility
        if s.adapter_key == "remotive" and s.last_successful_run_at:
            ls = s.last_successful_run_at.replace(tzinfo=timezone.utc) if s.last_successful_run_at.tzinfo is None else s.last_successful_run_at
            if (now - ls).total_seconds() < 6 * 3600:
                skipped_sources.append({"adapter_key": s.adapter_key, "reason": "cooldown_6h"})
                continue
        active_sources.append(s)

    # Sort sources by least recently checked, then health/yield so none starve
    active_sources.sort(
        key=lambda s: (
            s.last_successful_run_at or datetime(1970, 1, 1, tzinfo=timezone.utc),
            -(s.health_score or 0.0),
        )
    )

    channels_per_city = [
        {
            "city": city,
            "channels": [
                {"channel": "portals_and_feeds", "method": "public_api / rss"},
                {"channel": "direct_employer_ats", "method": "greenhouse/lever/ashby/smartrecruiters/workable"},
                {"channel": "public_web_index", "method": "on-demand review (Tavily/Brave if approved)"},
            ],
        }
        for city in selected_cities
    ]

    est_free_calls = len(active_sources)
    est_index_credits = 16 if (workflow_scope == "india" and settings.tavily_api_key.strip()) else 0
    est_max_usd = 0.0
    if workflow_scope == "india" and not settings.tavily_api_key.strip() and settings.brave_search_api_key.strip():
        est_max_usd = round((settings.careeros_brave_max_cost_per_request_usd or 0.0) * 16, 6)

    roles = list(pref.target_roles_json or ["Data Scientist", "ML Engineer"]) + list(
        pref.related_roles_json or []
    )
    return {
        "workflow_scope": workflow_scope,
        "workflow_enabled": workflow_scope != "international" or settings.international_discovery_enabled,
        "selected_cities": selected_cities,
        "next_batch_cities": next_cities,
        "channels_plan": channels_per_city,
        "active_sources_planned": [s.adapter_key for s in active_sources],
        "skipped_sources": skipped_sources,
        "titles": roles,
        "estimated_free_api_calls": est_free_calls,
        "estimated_shortlist_credits_per_city": est_index_credits,
        "estimated_shortlist_max_usd": est_max_usd,
        "pay_as_you_go": False,
        "monthly_template_reference": OPTIONAL_1000_CREDIT_TEMPLATE,
        "current_budget": budgets,
    }
