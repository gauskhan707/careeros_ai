"""Rotation, 3-channel city planner, and pre-run cost/credit preview (S07, S08)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from careeros.agents.discovery.adapters import _board_list, _terms, build_adapter_registry
from careeros.agents.discovery.base import DiscoveryQuery
from careeros.agents.discovery.workers import active_boards, ensure_default_sources
from careeros.config import get_settings
from careeros.orchestrator.workflows import city_rotation, select_sources
from careeros.orchestrator.ledger import get_budget_snapshot
from careeros.services.profile_service import get_geo_overrides, get_or_create_active_profile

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
    batch_index: int | None = None,
) -> dict[str, Any]:
    """Select fair rotated cities with 3 channels/city (no NxM explosion) + pre-approval preview."""
    settings = get_settings()
    profile = get_or_create_active_profile(db)
    pref = profile.preferences
    sources = ensure_default_sources(db)
    budgets = get_budget_snapshot(db)
    geo_ovr = get_geo_overrides(profile.id, db)
    rotation = city_rotation(
        db,
        workflow_scope,
        pref.search_cities_json,
        max_cities_per_batch,
        batch_index,
        paused_cities=geo_ovr["paused_search_cities"],
    )
    active_sources, skipped_sources = select_sources(
        db, sources, build_adapter_registry(), workflow_scope
    )
    active_sources = [
        src
        for _, src in sorted(
            enumerate(active_sources),
            key=lambda pair: (-(pair[1].yield_count or 0), -(pair[1].health_score or 0.0), pair[0]),
        )
    ]
    source_yield_metrics = [
        {
            "adapter_key": s.adapter_key,
            "yield_count": int(s.yield_count or 0),
            "health_score": round(float(s.health_score or 0.0), 2),
            "avg_latency_ms": int(s.avg_latency_ms or 0),
        }
        for s in active_sources
    ]
    channels_per_city = [
        {
            "city": city,
            "channels": [
                {"channel": "portals_and_feeds", "method": "public_api / rss"},
                {"channel": "direct_employer_ats", "method": "greenhouse/lever/ashby/smartrecruiters/workable"},
                {"channel": "public_web_index", "method": "on-demand review (Tavily/Brave if approved)"},
            ],
        }
        for city in rotation["selected_cities"]
    ]
    roles = list(pref.target_roles_json or []) + list(pref.related_roles_json or [])
    query = DiscoveryQuery(target_roles=roles, watchlist=active_boards(sources))
    calls = 0
    for src in active_sources:
        key = src.adapter_key
        if key in {"freehire", "freehire_remote", "himalayas"}:
            calls += len(_terms(query))
        elif key.endswith("_direct"):
            calls += len(_board_list(key.removesuffix("_direct"), query))
        else:
            calls += 2 if key == "hn_hiring" else 1
    return {
        "workflow_scope": workflow_scope,
        "workflow_enabled": workflow_scope != "international" or settings.international_discovery_enabled,
        **rotation,
        "channels_plan": channels_per_city,
        "active_sources_planned": [s.adapter_key for s in active_sources],
        "source_yield_metrics": source_yield_metrics,
        "city_aliases": geo_ovr["city_aliases"],
        "skipped_sources": skipped_sources,
        "titles": roles,
        "estimated_free_api_calls": calls,
        "estimated_shortlist_credits_per_city": 0,
        "estimated_shortlist_max_usd": 0.0,
        "pay_as_you_go": False,
        "monthly_template_reference": OPTIONAL_1000_CREDIT_TEMPLATE,
        "current_budget": budgets,
    }
