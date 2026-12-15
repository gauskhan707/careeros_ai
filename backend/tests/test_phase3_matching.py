"""Phase 3 tests: mandatory eligibility constraints, stretch roles, unknown remote guard, heuristic scoring & calibration."""

from __future__ import annotations

from fastapi.testclient import TestClient

from careeros.db.base import get_session_factory
from careeros.db.models import JobCanonical


def test_six_month_profile_eligibility_and_geo_ranking(client: TestClient) -> None:
    seed = client.post("/api/profile/demo-seed")
    assert seed.status_code == 200

    m = client.post("/api/matching/run")
    assert m.status_code == 200
    assert m.json()["evaluated"] >= 6

    jobs = client.get("/api/jobs?include_demo=true&sort_by=geo_priority").json()["items"]
    by_req = {j["requisition_id"]: j for j in jobs}

    # Tier 1 Remote India 0-2 yrs -> eligible
    assert by_req["DEMO-IN-001"]["eligibility"]["status"] == "eligible"
    assert by_req["DEMO-IN-001"]["match"]["overall_score"] >= 75.0
    assert len(by_req["DEMO-IN-001"]["match"]["evidence_citations"]) >= 1

    # Tier 2 Global India-eligible -> eligible
    assert by_req["DEMO-REM-002"]["eligibility"]["status"] == "eligible"

    # US-only remote -> ineligible (never eligible for India!)
    assert by_req["DEMO-US-003"]["eligibility"]["status"] == "ineligible"
    assert "India" in by_req["DEMO-US-003"]["eligibility"]["mandatory_checks"][0]["evidence_quote"] or "United States" in by_req["DEMO-US-003"]["eligibility"]["mandatory_checks"][0]["evidence_quote"]

    # Strict 5+ years senior role -> ineligible for 6-month scenario
    assert by_req["DEMO-BLR-005"]["eligibility"]["status"] == "ineligible"
    assert any("5.0" in r for r in by_req["DEMO-BLR-005"]["eligibility"]["missing_requirements"])

    # Flexible 1-3 yrs stretch role -> potentially_eligible + is_stretch_role
    assert by_req["DEMO-PNQ-006"]["eligibility"]["status"] == "potentially_eligible"
    assert by_req["DEMO-PNQ-006"]["eligibility"]["is_stretch_role"] is True

    # Unknown salary is treated as unknown, not zero
    assert "unknown" in by_req["DEMO-PNQ-006"]["match"]["salary_uncertainty_note"].lower()
    assert by_req["DEMO-PNQ-006"]["match"]["alignment_score"] > 0


def test_ambiguous_remote_stays_unknown_despite_high_skill_match(client: TestClient) -> None:
    client.post("/api/profile/demo-seed")
    # Insert a job with high skill match (Python, RAG, LLM, FastAPI, SQL) but ambiguous "Remote" location
    resp = client.post(
        "/api/discovery/inspect-url",
        json={
            "url": "https://example.com/jobs/ambiguous-remote-rag",
            "title_override": "Generative AI RAG Engineer",
            "employer_override": "Ambiguous Remote Co",
            "location_override": "Remote",
            "manual_description": "Looking for Python, FastAPI, RAG, LLM, SQL engineer. Fully remote team.",
        },
    )
    assert resp.status_code == 200
    client.post("/api/matching/run")

    jobs = client.get("/api/jobs?q=Ambiguous%20Remote").json()["items"]
    assert len(jobs) == 1
    job = jobs[0]
    assert job["remote_scope"] == "unknown"
    # Even with strong skill score, eligibility MUST stay unknown
    assert job["match"]["skills_score"] >= 60.0
    assert job["eligibility"]["status"] == "unknown"


def test_project_experience_not_counted_as_employment_and_feedback_calibrates(client: TestClient) -> None:
    client.post("/api/profile/demo-seed")
    # Update profile to 0 verified employment months while keeping project evidence
    client.put(
        "/api/profile",
        json={"experience_months_verified": 0, "confirm": True},
    )
    # Add a strict 2+ year job
    factory = get_session_factory()
    with factory() as db:
        db.add(
            JobCanonical(
                employer_name="Strict Co",
                canonical_title="Data Scientist",
                normalized_role_family="data_scientist",
                canonical_url="https://example.com/strict-ds",
                official_apply_url="https://example.com/strict-ds",
                location_raw="Pune, India",
                city="Pune",
                country="India",
                geo_tier=4,
                work_mode="onsite",
                remote_scope="not_remote",
                employment_type="full_time",
                experience_min_years=2.0,
                experience_strict=True,
                required_skills_json=["Python", "SQL"],
                description_sanitized="Strictly minimum 2+ years full-time industry experience required.",
                verification_status="verified_open",
                is_demo=False,
                dedup_fingerprint="test-strict-2yr-ds",
            )
        )
        db.commit()

    client.post("/api/matching/run")
    items = client.get("/api/jobs?q=Strict%20Co").json()["items"]
    assert items[0]["eligibility"]["status"] == "ineligible"

    # Feedback signal calibrates alignment
    job_id = items[0]["id"]
    before_align = items[0]["match"]["alignment_score"]
    fb = client.post(
        "/api/matching/feedback",
        json={"job_canonical_id": job_id, "signal": "thumbs_down", "reason": "Strict experience gap"},
    )
    assert fb.status_code == 200
    client.post("/api/matching/run")
    after_items = client.get("/api/jobs?q=Strict%20Co").json()["items"]
    assert after_items[0]["match"]["alignment_score"] <= before_align
    assert client.get("/api/matching/metrics").json()["feedback_count"] >= 1


def test_senior_architect_title_and_foreign_remote_city_are_not_eligible_for_six_month_india(
    client: TestClient,
) -> None:
    client.post("/api/profile/demo-seed")
    client.post(
        "/api/discovery/inspect-url",
        json={
            "url": "https://example.com/jobs/senior-architect-global",
            "title_override": "Senior Independent AI Engineer / Architect",
            "employer_override": "Global Studio",
            "location_override": "Remote (Anywhere in the World)",
            "manual_description": "Design distributed LLM platforms in Python and RAG.",
        },
    )
    client.post(
        "/api/discovery/inspect-url",
        json={
            "url": "https://example.com/jobs/remote-sweden-genai",
            "title_override": "Generative AI Engineer",
            "employer_override": "Nordic Co",
            "location_override": "Remote - Sweden",
            "manual_description": "Work remotely from Sweden building Python AI systems.",
        },
    )
    client.post("/api/matching/run")

    arch = client.get("/api/jobs?q=Architect").json()["items"][0]
    assert arch["eligibility"]["status"] == "ineligible"

    sweden = client.get("/api/jobs?q=Nordic%20Co").json()["items"][0]
    assert sweden["remote_scope"] == "country_restricted"
    assert sweden["eligibility"]["status"] == "ineligible"

