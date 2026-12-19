"""Phase 2 tests: 9-tier geo classification, remote ambiguity, dedup, partial failures, quarantine, budgets, and live smoke."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from careeros.agents.discovery.base import AdapterResult, DiscoveryQuery
from careeros.agents.discovery.normalizer import RawJobCandidate, normalize_candidate
from careeros.agents.discovery.workers import ensure_default_sources
from careeros.config import get_settings
from careeros.db.base import get_session_factory
from careeros.db.models import JobCanonical, JobSourceEvidence, Source
from careeros.orchestrator.engine import run_discovery_orchestration


def test_geo_tiers_and_strict_remote_classification() -> None:
    cases = [
        ("Remote (India)", "Work remotely from anywhere in India (IST).", ["India"], 1, "india_remote"),
        ("Remote", "Open worldwide including India via EOR.", ["Worldwide"], 2, "global_remote_india_eligible"),
        ("Remote", "Must reside in the United States. US work authorization required.", [], 2, "country_restricted"),
        ("Remote", "Looking for Python engineer. Flexible hours.", [], 2, "unknown"),
        ("Navi Mumbai, India", "Hybrid 3 days", [], 3, "not_remote"),
        ("Pune, Maharashtra", "Onsite ML Engineer", [], 4, "not_remote"),
        ("Hyderabad, Telangana", "Onsite Data Analyst", [], 5, "not_remote"),
        ("Bengaluru, Karnataka", "Onsite AI Engineer", [], 6, "not_remote"),
        ("Gurugram, Haryana", "Hybrid Data Scientist", [], 7, "not_remote"),
        ("Jaipur, Rajasthan", "Onsite Python Dev", [], 8, "not_remote"),
        ("Berlin, Germany", "Visa sponsorship & relocation provided.", [], 9, "not_remote"),
    ]
    for loc, desc, restr, exp_tier, exp_scope in cases:
        norm = normalize_candidate(
            RawJobCandidate(
                source_key="test",
                external_id=loc + desc[:10],
                source_url="https://example.com/job/1",
                apply_url="https://example.com/job/1",
                title="Data Scientist",
                employer_name="Test Corp",
                location_raw=loc,
                location_restrictions=restr,
                description_html_or_text=desc,
            )
        )
        assert norm.geo_tier == exp_tier, f"Failed tier for {loc}: got {norm.geo_tier}"
        assert norm.remote_scope == exp_scope, f"Failed scope for {loc} ({desc}): got {norm.remote_scope}"
        # Unknown posting date remains None
        assert norm.posted_at is None


def test_closed_posting_never_marked_verified_open() -> None:
    norm = normalize_candidate(
        RawJobCandidate(
            source_key="greenhouse_direct",
            external_id="closed-1",
            source_url="https://boards.greenhouse.io/acme/jobs/1",
            apply_url="https://boards.greenhouse.io/acme/jobs/1",
            title="AI Engineer",
            employer_name="Acme",
            location_raw="Bengaluru, India",
            description_html_or_text="This position has been filled and is no longer accepting applications.",
            is_direct_ats=True,
            is_closed=True,
        )
    )
    assert norm.verification_status == "expired"


async def test_dedup_multi_source_retention_distinct_locations_and_partial_failures(
    isolated_env: Path,
) -> None:
    factory = get_session_factory()

    class MockFreehireOk:
        source_key = "freehire"

        async def fetch_jobs(self, _client: httpx.AsyncClient, _query: DiscoveryQuery) -> AdapterResult:
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                http_status=200,
                candidates=[
                    RawJobCandidate(
                        source_key="freehire",
                        external_id="fh-101",
                        requisition_id="REQ-AI-99",
                        source_url="https://freehire.me/jobs/req-ai-99",
                        apply_url="https://freehire.me/go/req-ai-99",
                        title="Junior AI Engineer",
                        employer_name="Sarvam Test Labs",
                        location_raw="Bengaluru, India",
                        description_html_or_text="Build LLM RAG pipelines in Python.",
                        posted_at=datetime(2026, 12, 14, tzinfo=timezone.utc),
                    ),
                    # Same title & company, DIFFERENT city -> must NOT be merged!
                    RawJobCandidate(
                        source_key="freehire",
                        external_id="fh-102",
                        requisition_id="",
                        source_url="https://freehire.me/jobs/sarvam-mumbai",
                        apply_url="https://freehire.me/go/sarvam-mumbai",
                        title="Junior AI Engineer",
                        employer_name="Sarvam Test Labs",
                        location_raw="Mumbai, India",
                        description_html_or_text="Build LLM RAG pipelines in Mumbai.",
                    ),
                    # New unknown domain triggers quarantine discovery!
                    RawJobCandidate(
                        source_key="freehire",
                        external_id="fh-103",
                        source_url="https://careers.newstartup-example.com/jobs/1",
                        apply_url="https://careers.newstartup-example.com/apply/1",
                        title="Data Analyst",
                        employer_name="NewStartup",
                        location_raw="Pune, India",
                        description_html_or_text="SQL and Python analyst role.",
                    ),
                ],
            )

    class MockDirectAtsDuplicate:
        source_key = "ashby_direct"

        async def fetch_jobs(self, _client: httpx.AsyncClient, _query: DiscoveryQuery) -> AdapterResult:
            return AdapterResult(
                source_key=self.source_key,
                status="success",
                http_status=200,
                candidates=[
                    RawJobCandidate(
                        source_key="ashby_direct",
                        external_id="ash-99",
                        requisition_id="REQ-AI-99",
                        source_url="https://jobs.ashbyhq.com/sarvam/req-ai-99",
                        apply_url="https://jobs.ashbyhq.com/sarvam/req-ai-99/application",
                        title="Junior AI Engineer",
                        employer_name="Sarvam Test Labs",
                        location_raw="Bengaluru, India",
                        description_html_or_text="Build LLM RAG pipelines in Python and FastAPI (updated JD).",
                        is_direct_ats=True,
                        attribution_text="Ashby Direct",
                    )
                ],
            )

    class MockFailingProvider:
        source_key = "himalayas"

        async def fetch_jobs(self, _client: httpx.AsyncClient, _query: DiscoveryQuery) -> AdapterResult:
            return AdapterResult(
                source_key=self.source_key,
                status="rate_limited",
                http_status=429,
                error_message="HTTP 429 rate limited",
            )

    with factory() as db:
        ensure_default_sources(db)
        out = await run_discovery_orchestration(
            db,
            source_keys=["freehire", "ashby_direct", "himalayas"],
            adapters_override={
                "freehire": MockFreehireOk(),
                "ashby_direct": MockDirectAtsDuplicate(),
                "himalayas": MockFailingProvider(),
            },
        )
        assert out["status"] == "partial"
        assert out["summary"]["coverage_complete"] is False
        assert len(out["summary"]["partial_failures"]) == 1
        assert out["summary"]["total_new_canonical"] == 3
        assert out["summary"]["total_deduped"] == 1

        # Verify REQ-AI-99 merged into 1 canonical job with 2 source evidence rows and upgraded apply URL
        req_jobs = db.query(JobCanonical).filter(JobCanonical.requisition_id == "REQ-AI-99").all()
        assert len(req_jobs) == 1
        assert "jobs.ashbyhq.com" in req_jobs[0].official_apply_url
        assert req_jobs[0].content_version == 2
        evs = db.query(JobSourceEvidence).filter(JobSourceEvidence.job_canonical_id == req_jobs[0].id).all()
        assert len(evs) == 2

        # Verify Mumbai & Bengaluru jobs stayed distinct
        all_sarvam = db.query(JobCanonical).filter(JobCanonical.employer_name == "Sarvam Test Labs").all()
        assert len(all_sarvam) == 2

        # Verify newly discovered domain was placed in quarantine (NOT active)
        q_src = db.query(Source).filter(Source.status == "quarantined").all()
        assert len(q_src) >= 1
        assert q_src[0].approved_by_user is False


async def test_budget_limits_halt_excess_calls(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CAREEROS_MAX_DAILY_PROVIDER_CALLS", "1")
    get_settings.cache_clear()
    factory = get_session_factory()

    class MockOk:
        def __init__(self, key: str) -> None:
            self.source_key = key

        async def fetch_jobs(self, _client: httpx.AsyncClient, _query: DiscoveryQuery) -> AdapterResult:
            return AdapterResult(source_key=self.source_key, status="success", http_status=200)

    with factory() as db:
        out = await run_discovery_orchestration(
            db,
            source_keys=["freehire", "himalayas"],
            adapters_override={"freehire": MockOk("freehire"), "himalayas": MockOk("himalayas")},
        )
        statuses = {p["source"]: p["status"] for p in out["summary"]["providers"]}
        assert "skipped_budget" in statuses.values()


def test_quarantined_source_cannot_be_enabled_without_approval(client: TestClient) -> None:
    factory = get_session_factory()
    with factory() as db:
        q = Source(
            name="Quarantined Test",
            adapter_key="quarantined_test",
            category="discovered",
            base_url="https://careers.example.com",
            access_method="quarantined",
            status="quarantined",
            approved_by_user=False,
        )
        db.add(q)
        db.commit()
        qid = q.id

    # Direct enable must be rejected
    resp = client.post(f"/api/discovery/sources/{qid}/status", json={"action": "enable"})
    assert resp.status_code == 403

    # Approve flow requires ApprovalGate decision
    req_app = client.post(f"/api/discovery/sources/{qid}/status", json={"action": "approve_quarantined"})
    assert req_app.status_code == 200
    app_id = req_app.json()["approval_id"]

    dec = client.post(f"/api/discovery/sources/approvals/{app_id}/decide?approve=true")
    assert dec.status_code == 200

    promote = client.post(
        f"/api/discovery/sources/{qid}/status",
        json={"action": "approve_quarantined", "approval_id": app_id},
    )
    assert promote.status_code == 200
    assert promote.json()["status"] == "active"


@pytest.mark.live
async def test_live_discovery_smoke_freehire_himalayas_and_ashby(isolated_env: Path) -> None:
    """Live smoke test hitting permitted public APIs (Freehire India, Himalayas, Ashby Sarvam AI)."""
    factory = get_session_factory()
    with factory() as db:
        res = await run_discovery_orchestration(
            db,
            source_keys=["freehire", "himalayas", "ashby_direct"],
            max_per_source=5,
        )
        assert res["status"] in {"completed", "partial"}
        assert res["summary"]["total_fetched"] >= 1
        assert res["summary"]["total_new_canonical"] >= 1
        live_jobs = db.query(JobCanonical).filter(JobCanonical.is_demo.is_(False)).all()
        assert len(live_jobs) >= 1
