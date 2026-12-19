"""Milestone 1 regression suite: D01-D05 (workflows, shortlist, 8-result bug, ledger) and M01-M04."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from careeros.agents.discovery import india_shortlist
from careeros.agents.discovery.base import AdapterResult, DiscoveryQuery
from careeros.agents.discovery.normalizer import RawJobCandidate, canonicalize_url, normalize_candidate
from careeros.agents.discovery.persistence import upsert_normalized_job
from careeros.agents.discovery.workers import ensure_default_sources
from careeros.config import get_settings
from careeros.db.base import get_session_factory, reset_db_engine
from careeros.db.models import Approval, JobCanonical, utcnow
from careeros.main import create_app
from careeros.orchestrator.engine import run_discovery_orchestration
from careeros.orchestrator.ledger import reserve_batch_budget
from careeros.orchestrator.scheduler import generate_daily_briefing


# --- D01: Separate Discovery Workflows & Privacy ---


async def test_workflow_isolation_international_disabled_and_no_pii_in_discovery(
    isolated_env: Path,
) -> None:
    factory = get_session_factory()
    observed_queries: list[DiscoveryQuery] = []

    class RecordingAdapter:
        def __init__(self, key: str) -> None:
            self.source_key = key

        async def fetch_jobs(self, _client: httpx.AsyncClient, query: DiscoveryQuery) -> AdapterResult:
            observed_queries.append(query)
            return AdapterResult(source_key=self.source_key, status="success", http_status=200)

    with factory() as db:
        # 1. International Discovery starts disabled by default (D05)
        intl = await run_discovery_orchestration(db, workflow_scope="international")
        assert intl["status"] == "disabled"

        # 2. Seed private PII on profile and confirm DiscoveryQuery receives zero PII
        from careeros.schemas import ProfileUpdateIn
        from careeros.services.profile_service import update_profile

        update_profile(
            db,
            ProfileUpdateIn(
                full_name="Private Candidate",
                email="secret.candidate@example.invalid",
                phone="+91-99999-11111",
                visa_notes="Private visa declaration",
                confirm=True,
            ),
        )
        res = await run_discovery_orchestration(
            db,
            workflow_scope="india",
            adapters_override={
                "freehire": RecordingAdapter("freehire"),
                "himalayas": RecordingAdapter("himalayas"),
            },
        )
        assert res["status"] == "completed"
        assert res["workflow_scope"] == "india"
        # Himalayas belongs to remote_worldwide, NOT india workflow
        providers = {p["source"] for p in res["summary"]["providers"]}
        assert providers == {"freehire"}
        assert len(observed_queries) == 1
        q_dump = str(observed_queries[0]).lower()
        assert "secret.candidate" not in q_dump
        assert "99999" not in q_dump
        assert "private visa" not in q_dump


# --- D03: Eight-result bug, substantive query IDs, malformed/429/timeout/empty ---


@pytest.mark.asyncio
async def test_shortlist_keeps_all_eight_query_id_urls_and_handles_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(india_shortlist.asyncio, "sleep", no_wait)

    eight_plus_dup = [
        {"url": f"https://example.org/viewjob?jk=00{i}", "title": f"Junior ML Engineer {i}", "description": "Python ML"}
        for i in range(1, 9)
    ] + [
        # Tracking-only duplicate of jk=001 must merge cleanly without losing jk=002..008
        {"url": "https://example.org/viewjob?jk=001&utm_source=feed&fbclid=abc", "title": "Dup 1"},
        # Host restriction & localhost SSRF must be rejected
        {"url": "https://127.0.0.1/viewjob?jk=999", "title": "Local SSRF"},
    ]

    targets = (
        ("Allowed Board", "example.org"),
        ("Malformed JSON Board", "malformed.org"),
        ("Timeout Board", "timeout.org"),
        ("Empty Valid Board", "empty.org"),
    )

    def respond(request: httpx.Request) -> httpx.Response:
        q = request.url.params.get("q", "")
        if "site:malformed.org" in q:
            return httpx.Response(200, content=b"not valid json{{{")
        if "site:timeout.org" in q:
            raise httpx.ReadTimeout("simulated timeout")
        if "site:empty.org" in q:
            return httpx.Response(200, json={"web": {"results": []}})
        return httpx.Response(200, json={"web": {"results": eight_plus_dup}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        rows = await india_shortlist.search_shortlist(
            client,
            "test-token",
            "ML Engineer",
            "Mumbai",
            max_results=20,
            targets_override=targets,
        )

    by_name = {r["name"]: r for r in rows}
    assert by_name["Allowed Board"]["status"] == "ok"
    assert len(by_name["Allowed Board"]["leads"]) == 8
    kept_urls = [item["canonical_url"] for item in by_name["Allowed Board"]["leads"]]
    assert kept_urls == [f"https://example.org/viewjob?jk=00{i}" for i in range(1, 9)]
    assert by_name["Allowed Board"]["diagnostics"]["duplicate_crosspost_count"] == 1
    assert by_name["Allowed Board"]["diagnostics"]["rejected_host_count"] == 1

    assert by_name["Malformed JSON Board"]["status"] == "malformed_response"
    assert by_name["Malformed JSON Board"]["attempted"] is True

    assert by_name["Timeout Board"]["status"] == "timeout"
    assert by_name["Timeout Board"]["uncertain"] is True

    assert by_name["Empty Valid Board"]["status"] == "no_public_results"
    assert by_name["Empty Valid Board"]["leads"] == []
    # Also confirm substantive query param canonicalizer keeps sorted query args & drops trackers
    assert canonicalize_url("https://example.org/viewjob?utm_medium=x&jk=007&gclid=1") == "https://example.org/viewjob?jk=007"


# --- D04 + D02 + D05: Accounting Ledger, No Consumption on Declined Funding, Lead Persistence across Restart ---


def test_ledger_funding_check_before_consume_settlement_and_non_billable_isolation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "tavily_api_key", "test-tavily-key")
    monkeypatch.setattr(settings, "tavily_monthly_free_credits", 10)  # < 16 required!

    calls = []

    async def fail_search(*args, **kwargs):
        calls.append(1)
        return []

    monkeypatch.setattr(india_shortlist, "search_tavily", fail_search)

    url = "/api/discovery/india-shortlist/search"
    preview = client.post(url, json={"role": "Data Scientist", "location": "Pune"}).json()
    aid = preview["approval_id"]

    # Exceeds Tavily 10-credit cap -> HTTP 429, approval MUST stay unconsumed ("pending"), never consumed!
    declined = client.post(
        url, json={"role": "Data Scientist", "location": "Pune", "approval_id": aid}
    )
    assert declined.status_code == 429
    assert calls == []
    with get_session_factory()() as db:
        ap = db.get(Approval, aid)
        assert ap is not None and ap.status == "pending"

    # Now allow 100 Tavily credits and simulate 1st-call 429 -> 1 attempted, 15 skipped/released!
    monkeypatch.setattr(settings, "tavily_monthly_free_credits", 100)

    async def one_429_search(_client, _key, _role, _loc, **_kw):
        rows = [
            {
                "name": "Internshala",
                "domain": "internshala.com",
                "status": "provider_http_429",
                "leads": [],
                "diagnostics": {"raw_count": 0},
                "attempted": True,
                "uncertain": False,
            }
        ]
        for name, dom in [*india_shortlist.BOARDS[1:], ("Public web", "")]:
            rows.append(
                {
                    "name": name,
                    "domain": dom,
                    "status": "not_requested",
                    "leads": [],
                    "diagnostics": {"raw_count": 0},
                    "attempted": False,
                    "uncertain": False,
                }
            )
        return rows

    monkeypatch.setattr(india_shortlist, "search_tavily", one_429_search)
    res = client.post(
        url, json={"role": "Data Scientist", "location": "Pune", "approval_id": aid}
    )
    assert res.status_code == 200
    body = res.json()
    assert body["settlement"]["attempted_count"] == 1
    assert body["settlement"]["released_requests"] == 15
    assert body["funnel"]["attempted_queries"] == 1
    assert body["funnel"]["skipped_queries"] == 15

    # Check Tavily credits only charged 1, and local free feed does NOT consume Tavily credits
    snap = client.get("/api/discovery/budgets").json()
    tav = next(p for p in snap["providers"] if p["scope"] == "provider:tavily")
    assert tav["used_calls"] == 1


@pytest.mark.asyncio
async def test_concurrent_budget_reservations_prevent_overspend(isolated_env: Path) -> None:
    factory = get_session_factory()
    monkey = pytest.MonkeyPatch()
    settings = get_settings()
    monkey.setattr(settings, "careeros_max_monthly_usd_budget", 0.020)

    async def try_reserve():
        with factory() as db:
            return reserve_batch_budget(
                db,
                provider="brave_search",
                planned_requests=16,
                unit_cost_usd=0.001,
                unit_kind="usd",
                currency="USD",
            )

    r1, r2 = await asyncio.gather(try_reserve(), try_reserve())
    # Only ONE of the two concurrent $0.016 requests fits inside $0.020 cap!
    assert sum(1 for r in (r1, r2) if r.ok) == 1
    monkey.undo()


def test_shortlist_persists_leads_filters_generic_pages_and_survives_restart(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Step 1: Run approved shortlist -> persist specific lead, exclude generic listing hub -> shortlist job
    app1 = create_app()
    with TestClient(app1) as c1:
        c1.post("/api/profile/demo-seed")
        settings = get_settings()
        monkeypatch.setattr(settings, "tavily_api_key", "test-tavily-key")

        async def mock_leads(_client, _key, role, location, **_kw):
            return [
                {
                    "name": "Cutshort",
                    "domain": "cutshort.io",
                    "status": "ok",
                    "attempted": True,
                    "uncertain": False,
                    "diagnostics": {"raw_count": 2},
                    "leads": [
                        {
                            "title": "Junior Machine Learning Engineer",
                            "url": "https://cutshort.io/job/ml-eng-9001?utm_source=s",
                            "canonical_url": "https://cutshort.io/job/ml-eng-9001",
                            "summary": "Full-time 0-2 yrs Python, PyTorch, SQL in Bengaluru.",
                            "is_generic_page": False,
                            "board_name": "Cutshort",
                        },
                        {
                            "title": "45+ Machine Learning Jobs in Bengaluru",
                            "url": "https://cutshort.io/jobs-in-bengaluru",
                            "canonical_url": "https://cutshort.io/jobs-in-bengaluru",
                            "summary": "Browse listings",
                            "is_generic_page": True,
                            "board_name": "Cutshort",
                        },
                    ],
                }
            ]

        monkeypatch.setattr(india_shortlist, "search_tavily", mock_leads)
        req = {"role": "ML Engineer", "location": "Bengaluru"}
        preview = c1.post("/api/discovery/india-shortlist/search", json=req).json()
        res = c1.post(
            "/api/discovery/india-shortlist/search",
            json={**req, "approval_id": preview["approval_id"]},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["persisted"]["created_count"] == 1
        assert data["persisted"]["skipped_generic_pages"] == 1
        lead_id = data["persisted"]["persisted_lead_ids"][0]

        # Specific lead is persisted as is_lead=True, NEVER verified_open, visible in leads queue
        leads_feed = c1.get("/api/jobs?include_demo=false&queue=leads").json()["items"]
        assert len(leads_feed) == 1
        lead_item = leads_feed[0]
        assert lead_item["id"] == lead_id
        assert lead_item["is_lead"] is True
        assert lead_item["retention_mode"] == "metadata_and_link_only"
        assert lead_item["verification_status"] == "unknown"
        assert lead_item["eligibility"]["status"] == "unknown"

        # Can shortlist lead into Applications
        sl = c1.post("/api/applications/shortlist", json={"job_canonical_id": lead_id})
        assert sl.status_code == 200

    # Step 2: Simulated app restart -> verify lead + application persist cleanly
    get_settings.cache_clear()
    db_url = get_settings().careeros_database_url
    reset_db_engine(db_url)
    app2 = create_app()
    with TestClient(app2) as c2:
        leads_after = c2.get("/api/jobs?include_demo=false&queue=leads").json()["items"]
        assert len(leads_after) == 1
        apps_after = c2.get("/api/applications").json()
        assert any(a["job_canonical_id"] == lead_id for a in apps_after)


# --- M01-M04: Preset Exclusions, Mandatory Skills, Visa Negations, Full-Time Inference, Staleness, Weights ---


def test_m01_ds_ml_preset_exclusions_and_preview(client: TestClient) -> None:
    prof = client.get("/api/profile").json()
    assert prof["preferences"]["target_roles"] == ["Data Scientist", "ML Engineer"]
    assert prof["preferences"]["employment_types"] == ["full_time"]
    assert prof["preferences"]["scoring_preset"] == "ds_ml_preset"
    assert prof["preferences"]["weights"]["portfolio"] == pytest.approx(0.20)
    assert prof["preferences"]["weights"]["freshness_employer"] == pytest.approx(0.10)

    client.post("/api/profile/demo-seed")
    with get_session_factory()() as db:
        for title, emp_type, desc, fp in [
            ("Junior Data Scientist I", "full_time", "Full-time Python SQL scikit-learn.", "m01-ds1"),
            ("Graduate ML Engineer", "full_time", "Permanent graduate role in Python PyTorch.", "m01-grad"),
            ("Data Analyst", "full_time", "Full-time SQL Power BI dashboarding.", "m01-da"),
            ("BI Developer", "full_time", "MIS and reporting role.", "m01-bi"),
            ("Machine Learning Intern", "internship", "6-month paid internship.", "m01-int"),
            ("ML Contractor", "contract", "Contract-only ML role.", "m01-con"),
            ("Unspecified Hours ML Eng", "unknown", "Python and PyTorch engineering team.", "m01-unk"),
        ]:
            db.add(
                JobCanonical(
                    canonical_title=title,
                    normalized_role_family="data_scientist" if "Scientist" in title else ("data_analyst" if "Analyst" in title else "ml_engineer"),
                    employer_name="M01 Corp",
                    canonical_url=f"https://example.org/{fp}",
                    official_apply_url=f"https://example.org/{fp}",
                    location_raw="Bengaluru, India",
                    city="Bengaluru",
                    country="India",
                    geo_tier=6,
                    work_mode="onsite",
                    employment_type=emp_type,
                    required_skills_json=["Python", "SQL"],
                    description_sanitized=desc,
                    verification_status="verified_open",
                    verified_at=utcnow(),
                    is_demo=False,
                    dedup_fingerprint=fp,
                )
            )
        db.commit()

    client.post("/api/matching/run")
    items = {j["canonical_title"]: j for j in client.get("/api/jobs?q=M01%20Corp&include_demo=false").json()["items"]}
    assert items["Junior Data Scientist I"]["eligibility"]["status"] == "eligible"
    assert items["Graduate ML Engineer"]["eligibility"]["status"] == "eligible"
    assert items["Data Analyst"]["eligibility"]["status"] == "ineligible"
    assert items["BI Developer"]["eligibility"]["status"] == "ineligible"
    assert items["Machine Learning Intern"]["eligibility"]["status"] == "ineligible"
    assert items["ML Contractor"]["eligibility"]["status"] == "ineligible"
    # Unknown employment type stays in review ("unknown"), never "eligible"
    assert items["Unspecified Hours ML Eng"]["eligibility"]["status"] == "unknown"

    # Preview changes for existing profile without mutating preferences
    prev = client.post(
        "/api/profile/preset/preview",
        json={
            "scoring_preset": "legacy_baseline",
            "related_roles": ["AI Engineer", "Generative AI / LLM / RAG Engineer", "Data Analyst"],
        },
    )
    assert prev.status_code == 200
    assert prev.json()["proposed"]["matching_job_count"] > prev.json()["current"]["matching_job_count"]


def test_m03_visa_negations_mandatory_skills_full_time_and_staleness_invalidation(
    client: TestClient,
) -> None:
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    with factory() as db:
        src = ensure_default_sources(db)[0]
        # 1. Negation vs conditional vs relocation-only vs inconsistent vs silent
        jobs = [
            RawJobCandidate("freehire", "v1", "https://ex.com/v1", "https://ex.com/v1", "Junior ML Engineer", "Reloc NoSponsor", "Berlin, Germany", description_html_or_text="Full-time role. Relocation package offered. However we do not offer visa sponsorship.", is_direct_ats=True),
            RawJobCandidate("freehire", "v2", "https://ex.com/v2", "https://ex.com/v2", "Junior ML Engineer", "Reloc Only", "Amsterdam, Netherlands", description_html_or_text="Full-time role. Relocation assistance offered for candidates.", is_direct_ats=True),
            RawJobCandidate("freehire", "v3", "https://ex.com/v3", "https://ex.com/v3", "Junior ML Engineer", "Conflict Visa", "London, UK", description_html_or_text="Full-time role. Visa sponsorship provided for engineers. Applicants must already hold work authorization without sponsorship.", is_direct_ats=True),
            # 2. Mandatory Rust + CUDA -> ineligible vs Nice to have -> eligible
            RawJobCandidate("freehire", "m1", "https://ex.com/m1", "https://ex.com/m1", "Junior ML Engineer", "Rust Co", "Pune, India", description_html_or_text="Full-time role. Must have Rust and CUDA experience.", is_direct_ats=True),
            RawJobCandidate("freehire", "m2", "https://ex.com/m2", "https://ex.com/m2", "Junior ML Engineer", "Bonus Rust Co", "Pune, India", description_html_or_text="Full-time role in Python and SQL. Rust and CUDA are nice to have.", is_direct_ats=True),
            # 3. Empty structured hint + full-time in text -> full_time recognized
            RawJobCandidate("freehire", "ft1", "https://ex.com/ft1", "https://ex.com/ft1", "Junior Data Scientist", "Desc FullTime Co", "Pune, India", employment_type_hint="", description_html_or_text="This is a full-time permanent position building Python models.", is_direct_ats=True),
        ]
        for cand in jobs:
            upsert_normalized_job(db, source=src, provider_run_id=None, cand=cand, norm=normalize_candidate(cand))
        db.commit()

    client.post("/api/matching/run")
    by_emp = {j["employer_name"]: j for j in client.get("/api/jobs?include_demo=false").json()["items"]}

    # Visa checks
    assert by_emp["Reloc NoSponsor"]["legal_eligibility"]["visa_sponsorship"]["status"] == "ruled_out"
    assert by_emp["Reloc NoSponsor"]["eligibility"]["status"] == "ineligible"
    assert by_emp["Reloc Only"]["legal_eligibility"]["visa_sponsorship"]["status"] == "unknown"
    assert by_emp["Reloc Only"]["eligibility"]["status"] == "unknown"
    assert by_emp["Conflict Visa"]["legal_eligibility"]["visa_sponsorship"]["status"] == "conflicting"
    assert by_emp["Conflict Visa"]["eligibility"]["status"] == "unknown"

    # Mandatory vs Preferred skills
    assert by_emp["Rust Co"]["eligibility"]["status"] == "ineligible"
    assert by_emp["Bonus Rust Co"]["eligibility"]["status"] == "eligible"

    # Full-time detected from description with empty structured hint
    assert by_emp["Desc FullTime Co"]["employment_type"] == "full_time"
    assert by_emp["Desc FullTime Co"]["eligibility"]["status"] == "eligible"

    # 4. Staleness >48h direct check & cached briefing invalidation + aggregator must NOT bump verified_at
    with factory() as db:
        loop = asyncio.new_event_loop()
        try:
            brief = loop.run_until_complete(generate_daily_briefing(db))
        finally:
            loop.close()
        assert any(m["employer"] == "Desc FullTime Co" for m in brief.highlights_json["top_matches"])

        job = db.query(JobCanonical).filter(JobCanonical.employer_name == "Desc FullTime Co").first()
        assert job is not None and job.verified_at is not None
        old_verified = utcnow() - timedelta(hours=49)
        job.verified_at = old_verified
        db.commit()

        # Newer aggregator observation MUST NOT refresh direct verified_at!
        src = ensure_default_sources(db)[0]
        agg_cand = RawJobCandidate("freehire", "ft1", "https://ex.com/ft1", "https://ex.com/ft1", "Junior Data Scientist", "Desc FullTime Co", "Pune, India", description_html_or_text="Full-time role", is_direct_ats=False)
        upsert_normalized_job(db, source=src, provider_run_id=None, cand=agg_cand, norm=normalize_candidate(agg_cand))
        db.commit()
        db.refresh(job)
        assert job.verified_at == old_verified.replace(tzinfo=None) or job.verified_at == old_verified

    # Reading briefings / jobs runs refresh_expiry -> invalidates stale >48h job & cached brief!
    briefs_after = client.get("/api/ops/briefings").json()
    assert not any(
        m["employer"] == "Desc FullTime Co" for m in briefs_after[0]["highlights"].get("top_matches", [])
    )
    stale_job = client.get("/api/jobs?q=Desc%20FullTime%20Co&include_demo=false").json()["items"][0]
    assert stale_job["verification_status"] == "unknown"
    assert stale_job["eligibility"]["status"] == "unknown"
