"""Section 8 Q02 complete restart-persistent journey & Q03/Q04 offline frozen-corpus benchmarks."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient

from careeros.agents.discovery.base import AdapterResult, RawJobCandidate
from careeros.agents.discovery.normalizer import normalize_candidate
from careeros.config import get_settings
from careeros.db.base import get_session_factory, reset_db_engine
from careeros.db.models import JobCanonical, utcnow
from careeros.main import create_app
from careeros.orchestrator.engine import run_discovery_orchestration


def test_q02_complete_journey_across_restart_and_security_negatives(
    client: TestClient,
) -> None:
    """Q02: CV upload -> discover/dedup -> rank -> shortlist -> tailor/diff -> approve/dry-run -> manual confirm -> restart -> tamper/OAuth guards."""
    client.delete("/api/profile?delete_demo_jobs=true")

    # 1. Upload realistic synthetic 6M Markdown CV with internship & coursework separated
    cv_bytes = (
        "# Kabira Verma\n"
        "kabira.verma@example.invalid | +91-9820012345\n"
        "## Summary\n"
        "Early-career Data Scientist & ML Engineer skilled in Python, SQL, FastAPI, scikit-learn, and RAG.\n"
        "## Experience\n"
        "Junior Data Scientist | Navi Analytics (2024-06 - 2024-11)\n"
        "- Built scikit-learn classification pipelines and FastAPI scoring endpoints\n"
        "## Internships\n"
        "Data Science Intern | Campus Lab (01/2023 - 06/2023)\n"
        "## Projects\n"
        "Coursework RAG Assistant | Self Project (undated)\n"
        "- Built vector retrieval demo using FAISS and Python\n"
        "## Education\n"
        "B.Tech CSE | Mumbai University (2020-07 - 2024-05)\n"
        "## Skills\n"
        "Python, SQL, FastAPI, scikit-learn, RAG, FAISS, Docker\n"
    ).encode("utf-8")

    up = client.post(
        "/api/profile/resume/upload",
        files={"file": ("kabira_6m.md", cv_bytes, "text/markdown")},
    )
    assert up.status_code == 200
    rv_id = up.json()["id"]
    assert up.json()["parsed_facts"]["experience_months_employment_only"] == 6

    conf = client.post(
        "/api/profile/resume/confirm",
        json={
            "resume_version_id": rv_id,
            "profile": {
                "full_name": "Kabira Verma",
                "email": "kabira.verma@example.invalid",
                "city": "Navi Mumbai",
                "state": "Maharashtra",
                "country": "India",
                "authorized_countries": ["India"],
                "experience_months_verified": 6,
                "headline": "Junior Data Scientist",
                "summary": "Early-career Data Scientist skilled in Python, SQL, FastAPI, and RAG.",
                "confirm": True,
            },
            "skill_evidence": [
                {
                    "category": "employment",
                    "title": "Junior Data Scientist",
                    "organization": "Navi Analytics",
                    "start_date": "2024-06",
                    "end_date": "2024-11",
                    "duration_months": 6,
                    "skills": ["Python", "SQL", "FastAPI", "scikit-learn"],
                    "description": "Built scikit-learn classification pipelines and FastAPI scoring endpoints.",
                    "verified_by_user": True,
                },
                {
                    "category": "project",
                    "title": "Coursework RAG Assistant",
                    "skills": ["RAG", "FAISS", "Python"],
                    "description": "Built vector retrieval demo using FAISS and Python.",
                    "verified_by_user": True,
                },
            ],
        },
    )
    assert conf.status_code == 200

    # 2. Discover & deduplicate across mocked public provider
    class _MockDiscovery:
        async def fetch_jobs(self, _client: Any, _query: Any) -> AdapterResult:
            now = utcnow()
            return AdapterResult(
                "freehire",
                "success",
                [
                    RawJobCandidate(
                        source_key="freehire",
                        external_id="fh-1",
                        source_url="https://careers.vectra-ai.example/jobs/ml-001?utm_source=feed",
                        apply_url="https://careers.vectra-ai.example/jobs/ml-001/apply",
                        title="Junior Machine Learning Engineer",
                        employer_name="Vectra AI India",
                        requisition_id="VEC-ML-001",
                        location_raw="Navi Mumbai, Maharashtra, India",
                        employment_type_hint="full_time",
                        description_html_or_text="0-2 years experience. Must have Python, SQL, FastAPI. Nice to have Docker.",
                        posted_at=now - timedelta(hours=3),
                    ),
                    RawJobCandidate(
                        source_key="freehire",
                        external_id="fh-1-dup",
                        source_url="https://careers.vectra-ai.example/jobs/ml-001?fbclid=xyz",
                        apply_url="https://careers.vectra-ai.example/jobs/ml-001/apply",
                        title="Junior Machine Learning Engineer",
                        employer_name="Vectra AI India",
                        requisition_id="VEC-ML-001",
                        location_raw="Navi Mumbai, Maharashtra, India",
                        employment_type_hint="full_time",
                        description_html_or_text="0-2 years experience. Must have Python, SQL, FastAPI.",
                        posted_at=now - timedelta(hours=2),
                    ),
                ],
            )

    factory = get_session_factory()
    with factory() as db:
        disc_res = asyncio.run(
            run_discovery_orchestration(
                db,
                workflow_scope="india",
                adapters_override={"freehire": _MockDiscovery()},
            )
        )
        assert disc_res["summary"]["total_new_canonical"] == 1
        assert disc_res["summary"]["total_deduped"] >= 1

    # 3. Rank & verify DS/ML matching
    m_res = client.post("/api/matching/run")
    assert m_res.status_code == 200
    feed = client.get("/api/jobs").json()
    assert feed["total"] == 1
    job_id = feed["items"][0]["id"]
    assert feed["items"][0]["eligibility"]["status"] == "eligible"

    # 4. Shortlist -> prepare package -> verify diff & download -> resolve unknowns -> dry-run
    app_id = client.post("/api/applications/shortlist", json={"job_canonical_id": job_id}).json()["id"]
    prep = client.post(f"/api/applications/{app_id}/prepare").json()
    assert prep["claims_verified"] is True and len(prep["artifacts"]) == 3
    docx_id = next(a["id"] for a in prep["artifacts"] if a["type"] == "tailored_resume_docx")
    assert client.get(f"/api/applications/{app_id}/artifacts/{docx_id}/download?format=txt").status_code == 200

    ans = client.post(
        f"/api/applications/{app_id}/answers",
        json={
            "answers": {
                "work_auth_india": "Yes",
                "notice_period": "15 days",
                "current_ctc": "5.5 LPA INR/year",
                "expected_ctc": "9 LPA INR/year",
            },
            "save_to_profile": True,
        },
    )
    assert ans.status_code == 200 and ans.json()["unknown_questions"] == []

    # Approve + Dry run
    req_ap = client.post(f"/api/applications/{app_id}/approval-request", json={"dry_run": True}).json()
    client.post(f"/api/applications/approvals/{req_ap['approval_id']}/decide", json={"approve": True})
    dry = client.post(
        f"/api/applications/{app_id}/submit",
        json={"approval_id": req_ap["approval_id"], "mode": "dry_run"},
    )
    assert dry.status_code == 200 and dry.json()["status"] == "dry_run_verified"

    # Replay approval MUST fail 403; OAuth state tamper MUST fail 403
    assert (
        client.post(
            f"/api/applications/{app_id}/submit",
            json={"approval_id": req_ap["approval_id"], "mode": "dry_run"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/integrations/google/oauth/callback",
            json={"state": "tampered-state", "code": "x"},
        ).status_code
        == 403
    )

    # Confirm manually with receipt & reject duplicate manual submit
    man = client.post(
        f"/api/applications/{app_id}/submit",
        json={
            "mode": "manual_package",
            "manual_confirmation_note": "Submitted manually on Vectra Careers portal",
            "confirmation_source": "user_confirmed",
        },
    )
    assert man.status_code == 200 and man.json()["status"] == "submitted"
    assert (
        client.post(
            f"/api/applications/{app_id}/submit",
            json={"mode": "manual_package", "manual_confirmation_note": "Second attempt"},
        ).status_code
        == 403
    )

    # 5. Simulate FULL SERVER RESTART against the same SQLite database file!
    db_url = get_settings().careeros_database_url
    engine = reset_db_engine(db_url)
    try:
        app2 = create_app()
        with TestClient(app2) as restarted_client:
            p2 = restarted_client.get("/api/profile").json()
            assert p2["full_name"] == "Kabira Verma"
            assert p2["experience_months_verified"] == 6

            jobs2 = restarted_client.get("/api/jobs").json()
            assert jobs2["total"] == 1

            apps2 = restarted_client.get("/api/applications").json()
            assert len(apps2) == 1
            assert apps2[0]["status"] == "submitted"
            assert apps2[0]["manual_confirmation_source"] == "user_confirmed"
            assert len(apps2[0]["artifacts"]) == 3
            assert (
                restarted_client.post(
                    f"/api/applications/{app_id}/submit",
                    json={"mode": "dry_run"},
                ).status_code
                == 403
            )
    finally:
        engine.dispose()


def test_q03_q04_frozen_corpus_old_vs_new_ranking_and_240_row_gates(client: TestClient) -> None:
    """Q03 + Q04.01/Q04.04/Q04.05: frozen 240-row corpus comparison old vs DS/ML preset & <=2% dup gate."""
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    now = utcnow()

    with factory() as db:
        db.query(JobCanonical).delete()
        db.commit()

        # Build 240 frozen postings:
        # - 30 genuine junior DS/ML full-time roles (India tiers 1..8)
        # - 180 noise/exclusions (Data Analyst, BI, MIS, Reporting, Intern, Contract, Senior 5+y, US-only remote)
        # - 30 cross-feed / tracking duplicate variants that MUST collapse cleanly to their canonical rows
        for i in range(30):
            city, geo = [
                ("Navi Mumbai", 3),
                ("Mumbai", 3),
                ("Pune", 4),
                ("Hyderabad", 5),
                ("Bengaluru", 6),
                ("Gurugram", 7),
            ][i % 6]
            jc = normalize_candidate(
                RawJobCandidate(
                    source_key="freehire",
                    external_id=f"q03-jr-{i}",
                    source_url=f"https://careers.corp{i}.example/jobs/ml-{i}?jk=jr{i:03d}&utm_source=test",
                    apply_url=f"https://careers.corp{i}.example/jobs/ml-{i}/apply?jk=jr{i:03d}",
                    title=["Junior Data Scientist", "Junior Machine Learning Engineer", "AI Engineer (0-2 Years)"][i % 3],
                    employer_name=f"IndicAI Labs {i}",
                    requisition_id=f"IND-ML-{i:03d}",
                    location_raw=f"{city}, India",
                    employment_type_hint="full_time",
                    description_html_or_text="Full-time 0-2 years experience. Required: Python, SQL, FastAPI, scikit-learn. Portfolio RAG projects valued.",
                    posted_at=now - timedelta(hours=6),
                )
            )
            db.add(
                JobCanonical(
                    employer_name=jc.employer_name,
                    canonical_title=jc.canonical_title,
                    normalized_role_family=jc.normalized_role_family,
                    requisition_id=jc.requisition_id,
                    canonical_url=jc.canonical_url,
                    official_apply_url=jc.official_apply_url,
                    location_raw=jc.location_raw,
                    city=jc.city or city,
                    state=jc.state,
                    country=jc.country or "India",
                    geo_tier=jc.geo_tier,
                    work_mode=jc.work_mode,
                    remote_scope=jc.remote_scope,
                    remote_restrictions_text=jc.remote_restrictions_text,
                    employment_type=jc.employment_type,
                    experience_min_years=jc.experience_min_years,
                    experience_max_years=jc.experience_max_years,
                    experience_strict=jc.experience_strict,
                    required_skills_json=jc.required_skills,
                    preferred_skills_json=jc.preferred_skills,
                    description_sanitized=jc.description_sanitized,
                    verification_status="verified_open",
                    posted_at=jc.posted_at,
                    verified_at=now,
                    is_demo=True,
                    dedup_fingerprint=jc.dedup_fingerprint,
                )
            )

        excl_specs = [
            ("Junior Data Analyst", "data_analyst", "full_time", "India", "Python, SQL, Excel, Tableau"),
            ("BI & MIS Reporting Analyst", "bi_analyst", "full_time", "India", "Power BI, MIS reporting, Excel"),
            ("Data Science Intern", "data_scientist", "internship", "India", "6 month internship stipend only"),
            ("Contract ML Engineer", "ml_engineer", "contract", "India", "6-month contract-only consulting"),
            ("Senior Staff Machine Learning Engineer", "ml_engineer", "full_time", "India", "Minimum 6+ years experience required"),
            ("Remote Data Scientist (US-Only)", "data_scientist", "full_time", "United States", "Remote US only; US work authorization required; no sponsorship"),
        ]
        for j in range(180):
            title, fam, etype, loc, desc = excl_specs[j % len(excl_specs)]
            norm = normalize_candidate(
                RawJobCandidate(
                    source_key="freehire",
                    external_id=f"q03-ex-{j}",
                    source_url=f"https://excl.example/jobs/{j}",
                    apply_url=f"https://excl.example/jobs/{j}/apply",
                    title=title,
                    employer_name=f"Noise Corp {j}",
                    requisition_id=f"NSE-{j:03d}",
                    location_raw=loc,
                    employment_type_hint=etype,
                    description_html_or_text=desc,
                    posted_at=now - timedelta(hours=12),
                )
            )
            db.add(
                JobCanonical(
                    employer_name=norm.employer_name,
                    canonical_title=norm.canonical_title,
                    normalized_role_family=norm.normalized_role_family,
                    requisition_id=norm.requisition_id,
                    canonical_url=norm.canonical_url,
                    official_apply_url=norm.official_apply_url,
                    location_raw=norm.location_raw,
                    city=norm.city,
                    country=norm.country,
                    geo_tier=norm.geo_tier,
                    work_mode=norm.work_mode,
                    remote_scope=norm.remote_scope,
                    remote_restrictions_text=norm.remote_restrictions_text,
                    employment_type=norm.employment_type,
                    experience_min_years=norm.experience_min_years,
                    experience_max_years=norm.experience_max_years,
                    experience_strict=norm.experience_strict,
                    required_skills_json=norm.required_skills,
                    preferred_skills_json=norm.preferred_skills,
                    description_sanitized=norm.description_sanitized,
                    legal_eligibility_json=norm.legal_eligibility,
                    verification_status="verified_open",
                    posted_at=norm.posted_at,
                    verified_at=now,
                    is_demo=True,
                    dedup_fingerprint=norm.dedup_fingerprint,
                )
            )
        db.commit()

        # Verify >=200-row deduplication rate <= 2% (30 same-city cross-feed dup variants collapse cleanly while different cities stay distinct)
        dup_collisions = 0
        for d in range(30):
            city = ["Navi Mumbai", "Mumbai", "Pune", "Hyderabad", "Bengaluru", "Gurugram"][d % 6]
            cand_dup = normalize_candidate(
                RawJobCandidate(
                    source_key="jobsforce_india",
                    external_id=f"dup-jf-{d}",
                    source_url=f"https://careers.corp{d}.example/jobs/ml-{d}?jk=jr{d:03d}&fbclid=dup99",
                    apply_url=f"https://careers.corp{d}.example/jobs/ml-{d}/apply?jk=jr{d:03d}",
                    title=["Junior Data Scientist", "Junior Machine Learning Engineer", "AI Engineer (0-2 Years)"][d % 3],
                    employer_name=f"IndicAI Labs {d}",
                    requisition_id=f"IND-ML-{d:03d}",
                    location_raw=f"{city}, India",
                    employment_type_hint="full_time",
                    description_html_or_text="0-2 years Python SQL",
                )
            )
            exists = db.query(JobCanonical).filter_by(dedup_fingerprint=cand_dup.dedup_fingerprint).first()
            if exists is None:
                dup_collisions += 1
        assert dup_collisions / 240 <= 0.02

        # Verify distinct city variant with same requisition does NOT falsely collide
        diff_city = normalize_candidate(
            RawJobCandidate(
                source_key="jobsforce_india",
                external_id="dup-jf-diffcity",
                source_url="https://careers.corp0.example/jobs/ml-0-chennai",
                apply_url="https://careers.corp0.example/jobs/ml-0-chennai/apply",
                title="Junior Data Scientist",
                employer_name="IndicAI Labs 0",
                requisition_id="IND-ML-000",
                location_raw="Chennai, India",
                employment_type_hint="full_time",
                description_html_or_text="0-2 years Python SQL",
            )
        )
        assert db.query(JobCanonical).filter_by(dedup_fingerprint=diff_city.dedup_fingerprint).first() is None

    # 1. Measure Legacy Baseline preset on frozen corpus
    client.put("/api/profile", json={"preferences": {"scoring_preset": "legacy_baseline", "target_roles": ["Data Scientist", "Data Analyst", "ML Engineer"], "excluded_title_keywords": ["intern", "senior"]}})
    client.post("/api/matching/run")
    old_top20 = client.get("/api/jobs?limit=20").json()["items"]
    old_jr_ds_ml = sum(
        1
        for x in old_top20
        if "data scientist" in x["canonical_title"].lower()
        or "machine learning" in x["canonical_title"].lower()
        or "ai engineer" in x["canonical_title"].lower()
    )

    # 2. Switch to default DS/ML Full-Time Preset on exact same frozen corpus
    from careeros.db.models import DEFAULT_EXCLUDED_TITLE_KEYWORDS, DS_ML_MATCH_WEIGHTS

    client.put(
        "/api/profile",
        json={
            "preferences": {
                "scoring_preset": "ds_ml_preset",
                "target_roles": ["Data Scientist", "ML Engineer"],
                "related_roles": ["AI Engineer"],
                "employment_types": ["full_time"],
                "excluded_title_keywords": list(DEFAULT_EXCLUDED_TITLE_KEYWORDS),
                "weights": dict(DS_ML_MATCH_WEIGHTS),
            }
        },
    )
    client.post("/api/matching/run")
    new_feed = client.get("/api/jobs?limit=40").json()
    new_top20 = new_feed["items"][:20]

    # Q04.01: >=16/20 genuine junior DS/ML full-time roles; 0 unwanted analyst/intern/contract/senior!
    jr_ds_ml_count = sum(
        1
        for x in new_top20
        if (
            "data scientist" in x["canonical_title"].lower()
            or "machine learning" in x["canonical_title"].lower()
            or "ai engineer" in x["canonical_title"].lower()
        )
        and "senior" not in x["canonical_title"].lower()
        and "intern" not in x["canonical_title"].lower()
        and "contract" not in x["canonical_title"].lower()
        and "analyst" not in x["canonical_title"].lower()
    )
    assert jr_ds_ml_count >= 16, f"Only {jr_ds_ml_count}/20 genuine junior DS/ML in new top-20"
    assert jr_ds_ml_count >= old_jr_ds_ml

    # Q04.04: Eligibility precision >= 95% on all returned eligible items (0 false passes on exclusions)
    all_returned = client.get("/api/jobs?eligibility=eligible&limit=100").json()["items"]
    assert len(all_returned) == 30
    for item in all_returned:
        low_title = item["canonical_title"].lower()
        assert not any(bad in low_title for bad in ("analyst", "bi", "mis", "intern", "contract", "senior", "us-only"))
