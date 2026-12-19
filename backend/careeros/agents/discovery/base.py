"""Typed contracts for Agent 1 discovery source adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import httpx

from careeros.agents.discovery.normalizer import RawJobCandidate


@dataclass(slots=True)
class DiscoveryQuery:
    target_roles: list[str]
    role_synonyms: list[str] = field(default_factory=list)
    max_per_source: int = 25
    include_international_relocation: bool = True
    watchlist: dict[str, list[str]] = field(default_factory=dict)
    ats_boards_override: dict[str, list[str]] | None = None
    search_cities: tuple[str, ...] = ()
    city_aliases: dict[str, tuple[str, ...]] = field(default_factory=dict)
    employment_types: tuple[str, ...] = ("full_time",)
    excluded_title_keywords: tuple[str, ...] = ()


@dataclass(slots=True)
class AdapterResult:
    source_key: str
    status: str  # success | failed | rate_limited | blocked_auth | skipped_policy
    candidates: list[RawJobCandidate] = field(default_factory=list)
    http_status: int | None = None
    cost_usd: float = 0.0
    duration_ms: int = 0
    error_message: str = ""


class DiscoveryAdapter(Protocol):
    source_key: str

    async def fetch_jobs(self, client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
        """Fetch raw job postings using only permitted public APIs or user-authorized credentials."""
        ...
