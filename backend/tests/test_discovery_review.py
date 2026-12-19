"""Regression coverage for the city selector and the search boundary."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from careeros.agents.discovery.adapters import _select, matches_search_city
from careeros.agents.discovery.base import AdapterResult, DiscoveryQuery
from careeros.agents.discovery.normalizer import RawJobCandidate
from careeros.db.base import get_session_factory
from careeros.orchestrator.engine import run_discovery_orchestration
from careeros.orchestrator.ledger import ensure_ledger_scopes


def test_simultaneous_first_budget_previews_share_counters(client):
    factory = get_session_factory()
    barrier = Barrier(4)

    def preview(_):
        with factory() as db:
            barrier.wait(timeout=5)
            return tuple(b.id for b in ensure_ledger_scopes(db, provider="tavily").values())

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert len(set(pool.map(preview, range(4)))) == 1


def listing(identifier, location):
    url = f"https://example.org/{identifier}"
    return RawJobCandidate("freehire", identifier, url, url, "Junior ML Engineer", "Test", location)


def test_full_time_target_survives_preselection_even_with_many_other_results():
    rows = [listing(str(i), "Mumbai, India") for i in range(7)]
    for row, hint in zip(rows, ("internship", "part_time", "contract", "freelance", "", "full_time", "full_time")):
        row.employment_type_hint = hint
    rows[-2].title = "Junior ML Engineer / Reporting Analyst"
    query = DiscoveryQuery(["ML Engineer"], max_per_source=1, excluded_title_keywords=("analyst",))
    assert _select(rows, query) == [rows[-1]]
    query.employment_types = ("internship",)
    assert _select(rows, query) == [rows[0]]


def test_persisted_city_priority_applies_before_limit_and_rotates(client):
    targets = ["Bengaluru, India", "Pune, India", "Thane, India", "Mumbai, India", "London, UK"]
    client.put("/api/profile", json={"city": "Delhi", "authorized_countries": ["India"]})
    update = client.put("/api/profile", json={"preferences": {"search_cities": targets + targets}})
    assert update.status_code == 200
    saved = client.get("/api/profile").json()
    assert saved["preferences"]["search_cities"] == targets
    assert saved["city"] == "Delhi" and saved["authorized_countries"] == ["India"]
    assert client.put("/api/profile", json={"preferences": {"search_cities": ["Bogus"]}}).status_code == 422

    preview = "/api/discovery/plan/preview?workflow_scope="
    assert client.get(preview + "all").json()["selected_cities"] == targets[:3]
    assert client.get(preview + "international").json()["selected_cities"] == ["London, UK"]
    assert client.get(preview + "international").json()["active_sources_planned"] == []
    assert client.get(preview + "remote_worldwide").json()["selected_cities"] == []
    assert client.get(preview + "bad").status_code == 422
    assert not matches_search_city(listing("1", "London, Ontario, Canada"), "London, UK")
    assert not matches_search_city(listing("2", "Navi Mumbai, India"), "Mumbai, India")

    class Adapter:
        async def fetch_jobs(self, _, query):
            results = _select([listing("3", "Mumbai, India"), listing("4", "Bangalore, India")], query)
            assert [r.external_id for r in results] == ["4"]
            return AdapterResult("freehire", "success", results)

    with get_session_factory()() as db:
        run = asyncio.run(run_discovery_orchestration(
            db, workflow_scope="india", adapters_override={"freehire": Adapter()}, max_per_source=1,
        ))
    assert run["status"] == "completed"
    assert run["summary"]["providers"][0]["funnel"]["city_hits"]["Bengaluru, India"] == 1
    assert client.get(preview + "all").json()["selected_cities"] == ["Mumbai, India"]
    assert client.get(preview + "india").json()["selected_cities"] == ["Mumbai, India"]


def test_explicit_keys_never_expand_scope_and_run_cap_is_shared(client):
    seen = []

    class Adapter:
        async def fetch_jobs(self, _, query):
            seen.append(query)
            return AdapterResult("freehire", "success")

    with get_session_factory()() as db:
        adapters = dict.fromkeys(["freehire", "himalayas", "arbeitnow"], Adapter())
        for scope, keys in [("all", ["arbeitnow"]), ("india", ["himalayas"]),
                            ("remote_worldwide", ["freehire"]), ("india", [])]:
            result = asyncio.run(run_discovery_orchestration(
                db, workflow_scope=scope, source_keys=keys, adapters_override=adapters,
            ))
            assert result["summary"]["sources_attempted"] == 0
        assert not seen
        limited = asyncio.run(run_discovery_orchestration(
            db, source_keys=["freehire", "himalayas"], adapters_override=adapters, max_requests=1,
        ))
        assert len(seen) == limited["summary"]["sources_attempted"] == 1
        assert limited["summary"]["coverage_complete"] is False
