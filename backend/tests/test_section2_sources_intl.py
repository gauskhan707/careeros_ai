"""Section 2 regression suite: S01-S10 source inventory, international adapters, Workable/Workday, JSON-LD, geography, rotation, ambiguous merges."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from careeros.agents.discovery.adapters import OptionalKeyedAdapter
from careeros.agents.discovery.adapters_intl import (
    JoobleAdapter,
    NorwayNAVAdapter,
    ReedUKAdapter,
    SwedenJobSearchAdapter,
    USAJOBSAdapter,
    WorkableDirectAdapter,
)
from careeros.agents.discovery.base import DiscoveryQuery
from careeros.agents.discovery.inventory import compute_city_distance_from_mumbai
from careeros.agents.discovery.normalizer import RawJobCandidate, normalize_candidate
from careeros.agents.discovery.persistence import upsert_normalized_job
from careeros.agents.discovery.workers import (
    ensure_default_sources,
    extract_jsonld_job_posting,
    verify_employer_careers_link,
)
from careeros.config import Settings
from careeros.db.base import get_session_factory


def _fake_public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "careeros.security.url_guard.socket.getaddrinfo",
        lambda *args: [(0, 0, 0, 0, ("93.184.216.34", 443))],
    )


def test_inventory_completeness_manual_links_and_safe_import(client: TestClient) -> None:
    inv = client.get("/api/discovery/inventory?role=ML%20Engineer&city=Pune")
    assert inv.status_code == 200
    items = inv.json()["items"]
    names = " ".join(i["name"] for i in items)
    for required_board in (
        "Internshala",
        "LinkedIn Jobs",
        "Indeed India",
        "Naukri",
        "Glassdoor India",
        "foundit",
        "Shine",
        "TimesJobs",
        "Wellfound",
        "National Career Service",
        "Apna",
        "Freelancer",
        "WorkIndia",
        "Freshersworld",
        "Cutshort",
        "Youth4work",
        "Sweden JobSearch",
        "Norway NAV",
        "Workable",
        "USAJOBS",
        "Reed UK",
        "Jooble",
        "Job Bank Canada",
        "EURES",
        "Make it in Germany",
        "SEEK",
        "Careerjet",
    ):
        assert required_board in names, f"Missing inventory item: {required_board}"

    naukri = next(i for i in items if i["source_id"] == "S02.04")
    assert naukri["access_method"] == "index_search_via_provider"
    assert "pune" in naukri["manual_search_url"].lower()

    y4w = next(i for i in items if i["source_id"] == "S02.20")
    assert y4w["access_method"] == "manual_only"

    # Safe quarantine import accepts HTTPS and rejects local loopback SSRF
    bad = client.post(
        "/api/discovery/inventory/import",
        json={"name": "Bad Local", "url": "http://127.0.0.1/jobs"},
    )
    assert bad.status_code == 422

    ok = client.post(
        "/api/discovery/inventory/import",
        json={"name": "Startup AI Board", "url": "https://careers.example.org/jobs", "regions": ["IN"]},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "quarantined"


@pytest.mark.asyncio
async def test_s04_adapters_sweden_norway_workable_jooble_usajobs_reed_and_adzuna(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_public_dns(monkeypatch)
    q = DiscoveryQuery(target_roles=["Data Scientist", "ML Engineer"], max_per_source=10)

    # Unconfigured keyed adapters cleanly report blocked_auth without live network
    empty_cfg = Settings(
        norway_nav_token="",
        jooble_api_key="",
        usajobs_api_key="",
        usajobs_user_agent="",
        reed_api_key="",
        adzuna_app_id="",
        adzuna_app_key="",
    )
    async with httpx.AsyncClient() as dummy:
        assert (await NorwayNAVAdapter(empty_cfg).fetch_jobs(dummy, q)).status == "blocked_auth"
        assert (await JoobleAdapter(empty_cfg).fetch_jobs(dummy, q)).status == "blocked_auth"
        assert (await USAJOBSAdapter(empty_cfg).fetch_jobs(dummy, q)).status == "blocked_auth"
        assert (await ReedUKAdapter(empty_cfg).fetch_jobs(dummy, q)).status == "blocked_auth"
        assert (await OptionalKeyedAdapter("adzuna", empty_cfg).fetch_jobs(dummy, q)).status == "blocked_auth"

    # Configured mocked API responses
    cfg = Settings(
        norway_nav_token="nav-tok",
        jooble_api_key="jooble-k",
        usajobs_api_key="usa-k",
        usajobs_user_agent="dev@example.invalid",
        reed_api_key="reed-k",
        adzuna_app_id="adz-id",
        adzuna_app_key="adz-k",
        careeros_adzuna_countries="in,gb",
    )

    def router(req: httpx.Request) -> httpx.Response:
        host = req.url.host
        if host == "jobsearch.api.jobtechdev.se":
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "id": "se-1",
                            "headline": "Junior Data Scientist",
                            "employer": {"name": "Nordic AI AB"},
                            "workplace_address": {"city": "Stockholm", "country": "Sweden"},
                            "description": {"text": "Full-time junior ML & Python role with visa sponsorship."},
                            "working_hours_type": {"label": "Full-time"},
                            "webpage_url": "https://arbetsformedlingen.se/platsbanken/annonser/1",
                        }
                    ]
                },
            )
        if host == "arbeidsplassen.nav.no":
            return httpx.Response(
                200,
                json={
                    "content": [
                        {
                            "uuid": "no-1",
                            "title": "ML Engineer",
                            "employer": {"name": "Oslo Labs"},
                            "workLocations": [{"city": "Oslo"}],
                            "description": "Full-time Python and PyTorch engineer.",
                            "link": "https://arbeidsplassen.nav.no/stillinger/no-1",
                        }
                    ]
                },
            )
        if host == "apply.workable.com":
            return httpx.Response(
                200,
                json={
                    "name": "Example AI",
                    "jobs": [
                        {
                            "shortcode": "WK101",
                            "title": "Junior ML Engineer",
                            "employment_type": "Full-time",
                            "remote": True,
                            "address": {"city": "Bengaluru", "country": "India"},
                            "url": "https://apply.workable.com/exampleai/j/WK101/",
                            "application_url": "https://apply.workable.com/exampleai/j/WK101/apply/",
                            "description": "Full-time India remote role in Python and RAG.",
                        }
                    ],
                },
            )
        if host == "data.usajobs.gov":
            return httpx.Response(
                200,
                json={
                    "SearchResult": {
                        "SearchResultItems": [
                            {
                                "MatchedObjectId": "usa-1",
                                "MatchedObjectDescriptor": {
                                    "PositionTitle": "Data Scientist",
                                    "OrganizationName": "Federal Agency",
                                    "PositionLocationDisplay": "Washington, DC",
                                    "PositionURI": "https://www.usajobs.gov/job/1",
                                    "PositionRemuneration": [{"MinimumRange": "90000", "MaximumRange": "120000"}],
                                },
                            }
                        ]
                    }
                },
            )
        if host == "www.reed.co.uk":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "jobId": 77,
                            "jobTitle": "Junior Data Scientist",
                            "employerName": "London FinTech",
                            "locationName": "London",
                            "minimumSalary": 45000,
                            "maximumSalary": 55000,
                            "currency": "GBP",
                            "jobUrl": "https://www.reed.co.uk/jobs/77",
                            "jobDescription": "Full-time London Python ML Scientist.",
                        }
                    ]
                },
            )
        if host == "jooble.org":
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 91,
                            "title": "ML Engineer",
                            "location": "Pune, India",
                            "company": "Pune Robotics",
                            "type": "Full-time",
                            "snippet": "Full-time Python and PyTorch.",
                            "link": "https://jooble.org/j/91",
                        }
                    ]
                },
            )
        if host == "api.adzuna.com":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "adz-1",
                            "title": "Junior Data Scientist",
                            "company": {"display_name": "Adzuna Demo Co"},
                            "location": {"display_name": "London"},
                            "salary_min": 50000,
                            "salary_max": 60000,
                            "description": "Full-time ML Engineer.",
                            "redirect_url": "https://www.adzuna.co.uk/jobs/1",
                        }
                    ]
                },
            )
        raise AssertionError(f"Unexpected host: {host}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(router)) as client:
        se = await SwedenJobSearchAdapter().fetch_jobs(client, q)
        assert se.status == "success" and len(se.candidates) == 1

        no = await NorwayNAVAdapter(cfg).fetch_jobs(client, q)
        assert no.status == "success" and len(no.candidates) == 1

        wk = await WorkableDirectAdapter().fetch_jobs(
            client, DiscoveryQuery(target_roles=["ML Engineer"], ats_boards_override={"workable": ["exampleai"]})
        )
        assert wk.status == "success" and wk.candidates[0].is_direct_ats is True

        usa = await USAJOBSAdapter(cfg).fetch_jobs(client, q)
        assert usa.status == "success" and "US Citizens only" in usa.candidates[0].description_html_or_text
        usa_norm = normalize_candidate(usa.candidates[0])
        assert usa_norm.legal_eligibility["visa_sponsorship"]["status"] == "ruled_out"

        reed = await ReedUKAdapter(cfg).fetch_jobs(client, q)
        assert reed.status == "success" and reed.candidates[0].salary_currency == "GBP"

        joo = await JoobleAdapter(cfg).fetch_jobs(client, q)
        assert joo.status == "success" and joo.candidates[0].employer_name == "Pune Robotics"

        adz = await OptionalKeyedAdapter("adzuna", cfg).fetch_jobs(client, q)
        assert adz.status == "success" and {c.countries[0] for c in adz.candidates} == {"in", "gb"}


@pytest.mark.asyncio
async def test_s06_workable_workday_boards_jsonld_and_career_verification(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_public_dns(monkeypatch)
    # Workable board proposal & Workday reviewed-only quarantine
    wk = client.post("/api/discovery/boards", json={"url": "https://apply.workable.com/huggingface"})
    assert wk.status_code == 200 and wk.json()["status"] == "quarantined"

    wd = client.post("/api/discovery/boards", json={"url": "https://acme.wd3.myworkdayjobs.com/careers"})
    assert wd.status_code == 200 and wd.json()["status"] == "quarantined"

    # JSON-LD JobPosting extraction
    html = """
    <html><head><script type="application/ld+json">
    {"@context": "https://schema.org/", "@type": "JobPosting",
     "title": "Junior ML Engineer", "hiringOrganization": {"name": "SchemaAI"},
     "employmentType": "FULL_TIME",
     "jobLocationType": "TELECOMMUTE",
     "description": "Full-time remote Python RAG engineer in India."}
    </script></head><body>Apply now</body></html>
    """
    parsed = extract_jsonld_job_posting(html)
    assert parsed["title"] == "Junior ML Engineer"
    assert parsed["employer_name"] == "SchemaAI"
    assert "Remote" in parsed["location_raw"]

    # Employer careers page links cleanly to verified tenant
    def fake_site(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text='<a href="https://boards.greenhouse.io/sarvam">Open roles</a>',
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(fake_site)) as hc:
        res = await verify_employer_careers_link(
            hc, "https://sarvam.example.org/careers", "https://boards.greenhouse.io/sarvam"
        )
        assert res["verified"] is True


def test_s07_s08_s10_geography_rotation_plan_and_ambiguous_merges(client: TestClient) -> None:
    # Haversine distance & unknown disclosure
    d_navi, note_navi = compute_city_distance_from_mumbai("Navi Mumbai")
    assert d_navi is not None and d_navi <= 45
    d_pune, _ = compute_city_distance_from_mumbai("Pune")
    assert d_pune is not None and d_pune > 100
    d_unk, note_unk = compute_city_distance_from_mumbai("UnknownHamlet")
    assert d_unk is None and "unknown" in note_unk.lower()

    geo = client.get("/api/discovery/geography/presets?city=Navi%20Mumbai").json()
    assert len(geo["markets"]) == 13
    assert geo["distance_check"]["distance_km"] <= 45

    # Batch rotation plan without NxM explosion
    b0 = client.get("/api/discovery/plan/preview?workflow_scope=india&batch_index=0&max_cities=3").json()
    b1 = client.get("/api/discovery/plan/preview?workflow_scope=india&batch_index=1&max_cities=3").json()
    assert len(b0["channels_plan"]) == 3
    assert b0["selected_cities"] != b1["selected_cities"]
    assert b0["monthly_template_reference"]["total_monthly_credits"] == 1000
    assert b0["pay_as_you_go"] is False

    # Ambiguous merge detection preserves both cities distinctly while flagging for review
    with get_session_factory()() as db:
        src = ensure_default_sources(db)[0]
        c1 = RawJobCandidate("freehire", "a1", "https://ex.org/a1", "https://ex.org/a1", "Junior ML Engineer", "Amb Labs", "Mumbai, India")
        c2 = RawJobCandidate("freehire", "a2", "https://ex.org/a2", "https://ex.org/a2", "Junior ML Engineer", "Amb Labs", "Pune, India")
        upsert_normalized_job(db, source=src, provider_run_id=None, cand=c1, norm=normalize_candidate(c1))
        upsert_normalized_job(db, source=src, provider_run_id=None, cand=c2, norm=normalize_candidate(c2))
        db.commit()

    merges = client.get("/api/discovery/ambiguous-merges").json()
    assert any(m["employer_slug"] == "amb-labs" for m in merges)
