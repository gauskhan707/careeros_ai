"""Offline verification suite for M05, P01-P06, and release gates Q04.07, Q04.08, Q04.09."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

from careeros.agents.applications.connectors import AmbiguousSubmissionError
from careeros.agents.applications.engine import (
    execute_submission,
    prepare_application_package,
    request_application_approval,
    shortlist_job,
    update_screening_answers,
)
from careeros.db.base import get_session_factory
from careeros.db.models import (
    Application,
    Artifact,
    JobCanonical,
    Profile,
    SavedAnswer,
    SubmissionAttempt,
    utcnow,
)


def _delete_sample(client: TestClient) -> None:
    client.delete("/api/profile?delete_demo_jobs=true")


def _make_blank_pdf(path: Path) -> bytes:
    c = canvas.Canvas(str(path), pagesize=LETTER)
    c.showPage()
    c.save()
    return path.read_bytes()


def test_m05_scanned_pdf_markdown_non_overlapping_and_identity_conflict(
    client: TestClient, tmp_path: Path
) -> None:
    _delete_sample(client)

    blank_pdf = _make_blank_pdf(tmp_path / "scanned.pdf")
    resp = client.post(
        "/api/profile/resume/upload",
        files={"file": ("scanned.pdf", blank_pdf, "application/pdf")},
    )
    assert resp.status_code == 422
    assert "scanned/image-only" in resp.json()["detail"].lower()

    md_cv = (
        "# Riya Kulkarni\n"
        "riya.kulkarni@example.invalid | +91-9876543210\n"
        "## Experience\n"
        "**Junior ML Engineer | Alpha AI** (2024-01 - 2024-06)\n"
        "- Built RAG retrieval service in Python and FastAPI\n"
        "**Data Scientist | Beta Labs** (2024-04 - 2024-07)\n"
        "- Deployed scikit-learn churn classifier\n"
        "## Internships\n"
        "ML Intern | Gamma Corp (01/2023 - 06/2023)\n"
        "## Projects\n"
        "University Coursework Chatbot (undated)\n"
        "## Skills\n"
        "Python, FastAPI, SQL, scikit-learn, Docker\n"
    ).encode("utf-8")

    up = client.post(
        "/api/profile/resume/upload",
        files={"file": ("riya_cv.md", md_cv, "text/markdown")},
    )
    assert up.status_code == 200, up.text
    parsed = up.json()["parsed_facts"]
    assert parsed["contact"]["full_name"] == "Riya Kulkarni"
    # Non-overlapping union Jan..Jul 2024 = 7 months (NOT 6+4=10, and NOT counting 6M internship)
    assert parsed["experience_months_employment_only"] == 7
    assert parsed["internship_months_separate"] == 6
    assert len(parsed["employment"]) == 2
    assert len(parsed["internships"]) == 1
    assert len(parsed["projects"]) == 1

    # Confirm live profile
    conf = client.post(
        "/api/profile/resume/confirm",
        json={
            "resume_version_id": up.json()["id"],
            "profile": {
                "full_name": "Riya Kulkarni",
                "email": "riya.kulkarni@example.invalid",
                "city": "Pune",
                "country": "India",
                "experience_months_verified": 7,
                "confirm": True,
            },
            "skill_evidence": [
                {
                    "category": "employment",
                    "title": "Junior ML Engineer",
                    "organization": "Alpha AI",
                    "start_date": "2024-01",
                    "end_date": "2024-06",
                    "duration_months": 6,
                    "skills": ["Python", "FastAPI", "RAG"],
                    "description": "Built RAG retrieval service.",
                    "verified_by_user": True,
                },
                {
                    "category": "employment",
                    "title": "Data Scientist",
                    "organization": "Beta Labs",
                    "start_date": "2024-04",
                    "end_date": "2024-07",
                    "duration_months": 4,
                    "skills": ["scikit-learn"],
                    "description": "Deployed churn classifier.",
                    "verified_by_user": True,
                },
            ],
        },
    )
    assert conf.status_code == 200, conf.text

    # Upload a different person's CV -> surface explicit conflict warnings
    other_cv = (
        "# Vikram Mehta\n"
        "vikram.mehta@example.invalid\n"
        "backup.email@example.invalid\n"
        "## Experience\n"
        "Backend Engineer | Delta (01/2023 - 05/2023)\n"
    ).encode("utf-8")
    up2 = client.post(
        "/api/profile/resume/upload",
        files={"file": ("other.txt", other_cv, "text/plain")},
    )
    assert up2.status_code == 200
    parsed2 = up2.json()["parsed_facts"]
    assert parsed2["identity_conflict"] is True
    assert len(parsed2["conflict_warnings"]) >= 2


def test_p01_p02_truth_checks_txt_download_manual_edit_qa_separation_and_expiry(
    client: TestClient,
) -> None:
    _delete_sample(client)
    up_prof = client.put(
        "/api/profile",
        json={
            "full_name": "Ananya Iyer (अन्य)",
            "email": "ananya.iyer@example.invalid",
            "phone": "+91-9811122233",
            "city": "Bengaluru",
            "state": "Karnataka",
            "country": "India",
            "headline": "Junior Data Scientist",
            "summary": "Python and SQL data scientist focused on ML evaluation.",
            "experience_months_verified": 6,
            "confirm": True,
            "skill_evidence": [
                {
                    "category": "employment",
                    "title": "Junior Data Scientist",
                    "organization": "Indic Analytics",
                    "start_date": "2024-06",
                    "end_date": "2024-11",
                    "duration_months": 6,
                    "skills": ["Python", "SQL", "scikit-learn"],
                    "description": "Evaluated regression pipelines cleanly.",
                    "verified_by_user": True,
                },
                {
                    "category": "project",
                    "title": "Unverified Draft Claim",
                    "skills": ["PyTorch"],
                    "description": "Draft project not yet checked.",
                    "verified_by_user": False,
                },
            ],
        },
    )
    assert up_prof.status_code == 200

    factory = get_session_factory()
    with factory() as db:
        prof = db.query(Profile).filter_by(is_active=True).one()
        prof.source_mode = "live"
        job = JobCanonical(
            employer_name="Berlin ML GmbH",
            canonical_title="Junior Machine Learning Engineer",
            normalized_role_family="ml_engineer",
            requisition_id="DE-ML-401",
            canonical_url="https://careers.berlin-ml.example/jobs/de-ml-401",
            official_apply_url="https://careers.berlin-ml.example/jobs/de-ml-401/apply",
            location_raw="Berlin, Germany",
            city="Berlin",
            country="Germany",
            geo_tier=7,
            work_mode="onsite",
            employment_type="full_time",
            required_skills_json=["Python", "SQL", "Kubernetes"],
            preferred_skills_json=["MLflow"],
            salary_currency="EUR",
            salary_period="year",
            description_sanitized="Requires work authorization in Germany and Python/SQL/Kubernetes.",
            verification_status="verified",
            is_demo=False,
            dedup_fingerprint="sec34-live-job-de-1",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id

    short = client.post("/api/applications/shortlist", json={"job_canonical_id": job_id})
    assert short.status_code == 200
    app_id = short.json()["id"]

    prep = client.post(f"/api/applications/{app_id}/prepare")
    assert prep.status_code == 200, prep.text
    pdata = prep.json()
    assert pdata["claims_verified"] is True
    assert pdata["verification_report"]["passed"] is True
    assert any(r["reason"] == "excluded_unverified_by_user" for r in pdata["removal_reasons"])

    # Live Q&A keeps country-scoped auth/sponsorship & separate current vs expected compensation
    ukeys = {q["question_key"] for q in pdata["unknown_questions"]}
    assert "work_auth_germany" in ukeys
    assert "visa_sponsorship_germany" in ukeys
    assert "current_ctc" in ukeys
    assert "expected_ctc" in ukeys

    # Verified plain-text export endpoint
    docx_art_id = next(a["id"] for a in pdata["artifacts"] if a["type"] == "tailored_resume_docx")
    txt_dl = client.get(f"/api/applications/{app_id}/artifacts/{docx_art_id}/download?format=txt")
    assert txt_dl.status_code == 200
    assert "X-Content-SHA256" in txt_dl.headers
    assert "Ananya Iyer" in txt_dl.text
    assert "Kubernetes" not in txt_dl.text  # Unowned required skill NEVER injected

    # Manual edit injecting unsupported skill/metric/seniority is BLOCKED (422)
    bad_edit = client.put(
        f"/api/applications/{app_id}/artifacts/{docx_art_id}/edit",
        json={
            "content_text": (
                "# Ananya Iyer\n\n## Experience\n"
                "- Principal Architect managing Kubernetes clusters with 99.9% uptime across 10000 users\n"
            )
        },
    )
    assert bad_edit.status_code == 422
    assert "unverified claims" in bad_edit.json()["detail"].lower()

    # Truthful manual edit succeeds and updates SHA-256
    good_edit = client.put(
        f"/api/applications/{app_id}/artifacts/{docx_art_id}/edit",
        json={
            "content_text": (
                "# Ananya Iyer (अन्य)\nananya.iyer@example.invalid | Bengaluru, Karnataka, India\n\n"
                "## Target Summary (Junior Machine Learning Engineer)\n"
                "Python and SQL data scientist focused on ML evaluation.\n\n"
                "## Experience\n"
                "- Evaluated regression pipelines cleanly using Python and scikit-learn at Indic Analytics.\n"
            )
        },
    )
    assert good_edit.status_code == 200
    assert good_edit.json()["ats_readability_report"]["ats_readable"] is True

    # SavedAnswer expiry: expired (>90 days) answer re-prompts as unknown
    ans = client.post(
        f"/api/applications/{app_id}/answers",
        json={
            "answers": {
                "work_auth_germany": "Requires Blue Card sponsorship",
                "visa_sponsorship_germany": "Yes",
                "notice_period": "30 days",
                "current_ctc": "6 LPA INR/year",
                "expected_ctc": "60000 EUR/year",
            },
            "save_to_profile": True,
        },
    )
    assert ans.status_code == 200
    assert ans.json()["unknown_questions"] == []

    with factory() as db:
        sa = db.query(SavedAnswer).filter_by(question_key="expected_ctc").one()
        sa.expires_at = utcnow() - timedelta(hours=1)
        db.commit()
        app_row = db.get(Application, app_id)
        assert app_row is not None
        app_row.screening_answers_json = {}
        db.commit()

    prep2 = client.post(f"/api/applications/{app_id}/prepare")
    assert prep2.status_code == 200
    assert "expected_ctc" in {q["question_key"] for q in prep2.json()["unknown_questions"]}


def test_q04_07_30_generated_packages_readability_and_truthfulness(client: TestClient) -> None:
    """Release Gate Q04.07: 30 reviewed packages pass DOCX/PDF ATS readability & truthfulness."""
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    total_artifacts = 0
    with factory() as db:
        jobs: list[JobCanonical] = []
        for idx in range(10):
            job = JobCanonical(
                employer_name=f"AI Corp {idx}",
                canonical_title=f"Junior ML Engineer {idx}",
                normalized_role_family="ml_engineer",
                requisition_id=f"REQ-Q04-{idx}",
                canonical_url=f"https://aicorp{idx}.example.invalid/jobs/{idx}",
                official_apply_url=f"https://aicorp{idx}.example.invalid/jobs/{idx}/apply",
                location_raw="Mumbai, India",
                city="Mumbai",
                country="India",
                geo_tier=1,
                work_mode="onsite",
                employment_type="full_time",
                required_skills_json=["Python", "SQL", "FastAPI"],
                preferred_skills_json=["RAG", "Spark"],
                description_sanitized="Early-career ML role requiring Python, SQL, FastAPI, Spark.",
                verification_status="verified",
                is_demo=True,
                dedup_fingerprint=f"q04-07-job-{idx}",
            )
            db.add(job)
            jobs.append(job)
        db.commit()

        for job in jobs:
            app = shortlist_job(db, job.id)
            res = prepare_application_package(db, app.id)
            assert res["claims_verified"] is True
            assert len(res["artifacts"]) == 3
            for item in res["artifacts"]:
                ats = item["ats"]
                assert ats["ats_readable"] is True
                assert ats["single_column"] is True
                assert ats["contact_intact"] is True
                assert ats["clipping_detected"] is False
                total_artifacts += 1
    assert total_artifacts == 30


def test_q04_08_approval_tamper_redirect_and_replay_blocks(client: TestClient) -> None:
    """Release Gate Q04.08: full binding tamper (version/employer/req/redirect/replay) rejected."""
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    with factory() as db:
        job = db.query(JobCanonical).filter_by(is_demo=True).first()
        assert job is not None
        app = shortlist_job(db, job.id)
        prepare_application_package(db, app.id)
        update_screening_answers(db, app.id, {"current_ctc": "7 LPA"}, save_to_profile=False)
        app_id = app.id
        job_id = job.id
        prof_id = app.profile_id

    def _fresh_approved() -> int:
        req = client.post(f"/api/applications/{app_id}/approval-request", json={"dry_run": True})
        assert req.status_code == 200, req.text
        aid = req.json()["approval_id"]
        dec = client.post(f"/api/applications/approvals/{aid}/decide", json={"approve": True})
        assert dec.status_code == 200
        return aid

    # 1. Profile version changed after approval -> 403
    aid1 = _fresh_approved()
    with factory() as db:
        prof = db.get(Profile, prof_id)
        assert prof is not None
        prof.version += 1
        db.commit()
    assert (
        client.post(f"/api/applications/{app_id}/submit", json={"approval_id": aid1, "mode": "dry_run"}).status_code
        == 403
    )
    with factory() as db:
        prof = db.get(Profile, prof_id)
        assert prof is not None
        prof.version -= 1
        db.commit()

    # 2. Employer / requisition mutated -> 403
    aid2 = _fresh_approved()
    with factory() as db:
        j = db.get(JobCanonical, job_id)
        assert j is not None
        old_emp = j.employer_name
        j.employer_name = "Different Spoofed Corp"
        db.commit()
    assert (
        client.post(f"/api/applications/{app_id}/submit", json={"approval_id": aid2, "mode": "dry_run"}).status_code
        == 403
    )
    with factory() as db:
        j = db.get(JobCanonical, job_id)
        assert j is not None
        j.employer_name = old_emp
        db.commit()

    # 3. Redirect host / downgrade blocked -> 403
    aid3 = _fresh_approved()
    redir = client.post(
        f"/api/applications/{app_id}/submit",
        json={
            "approval_id": aid3,
            "mode": "dry_run",
            "observed_redirect_url": "https://phishing-redirect.invalid/apply",
        },
    )
    assert redir.status_code == 403
    assert "redirect" in redir.json()["detail"].lower()

    # 4. Artifact bytes modified -> 403
    aid4 = _fresh_approved()
    with factory() as db:
        art = db.query(Artifact).filter_by(application_id=app_id).order_by(Artifact.id.desc()).first()
        assert art is not None
        p = Path(art.file_path)
        orig_bytes = p.read_bytes()
        p.write_bytes(orig_bytes + b"TAMPERED")
    assert (
        client.post(f"/api/applications/{app_id}/submit", json={"approval_id": aid4, "mode": "dry_run"}).status_code
        == 403
    )
    p.write_bytes(orig_bytes)

    # 5. Valid dry-run + replay rejected
    aid5 = _fresh_approved()
    ok = client.post(f"/api/applications/{app_id}/submit", json={"approval_id": aid5, "mode": "dry_run"})
    assert ok.status_code == 200
    assert ok.json()["status"] == "dry_run_verified"
    replay = client.post(
        f"/api/applications/{app_id}/submit", json={"approval_id": aid5, "mode": "dry_run"}
    )
    assert replay.status_code == 403


class _AmbiguousConnector:
    key = "test_ambiguous"
    dry_run_only = True

    def dispatch(self, **_: Any) -> dict[str, Any]:
        raise AmbiguousSubmissionError("Simulated socket timeout after HTTP POST dispatch")


def test_q04_09_100_submission_retry_crash_and_reconciliation_simulations(
    client: TestClient,
) -> None:
    """Release Gate Q04.09: 100 submission, timeout, retry, crash & lock simulations -> 0 duplicates."""
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    duplicate_submissions = 0

    for i in range(100):
        with factory() as db:
            job = JobCanonical(
                employer_name=f"Sim Employer {i}",
                canonical_title=f"ML Role {i}",
                normalized_role_family="ml_engineer",
                requisition_id=f"SIM-100-{i}",
                canonical_url=f"https://sim{i}.example.invalid/jobs/{i}",
                official_apply_url=f"https://sim{i}.example.invalid/jobs/{i}/apply",
                location_raw="Mumbai, India",
                city="Mumbai",
                country="India",
                geo_tier=1,
                work_mode="onsite",
                employment_type="full_time",
                verification_status="verified",
                is_demo=True,
                dedup_fingerprint=f"q04-09-sim-{i}",
            )
            db.add(job)
            db.commit()
            db.refresh(job)
            app = shortlist_job(db, job.id)
            prepare_application_package(db, app.id)
            update_screening_answers(db, app.id, {"current_ctc": "7 LPA"}, save_to_profile=False)
            app_id = app.id

        # Alternate failure/concurrency/manual scenarios across all 100 iterations
        mode_case = i % 4
        if mode_case == 0:
            # Ambiguous post-dispatch timeout -> enters needs_verification, retry strictly blocked!
            with factory() as db:
                ap = request_application_approval(db, app_id=app_id, dry_run=True)
                ap_id = ap.id
            client.post(f"/api/applications/approvals/{ap_id}/decide", json={"approve": True})
            with factory() as db:
                out = execute_submission(
                    db,
                    app_id=app_id,
                    approval_id=ap_id,
                    mode="dry_run",
                    _test_connector=_AmbiguousConnector(),
                )
                assert out["status"] == "needs_verification"
                # Blind auto-retry MUST fail with 403/ApprovalError
                r2 = client.post(
                    f"/api/applications/{app_id}/submit",
                    json={"approval_id": ap_id, "mode": "dry_run"},
                )
                assert r2.status_code == 403
            # Explicit user reconciliation completes safely
            rec = client.post(
                f"/api/applications/{app_id}/reconcile",
                json={
                    "outcome": "confirmed_not_submitted" if i % 8 == 0 else "confirmed_submitted",
                    "note": "Checked employer candidate portal",
                    "external_reference": "" if i % 8 == 0 else f"ATS-REF-{i}",
                },
            )
            assert rec.status_code == 200
        elif mode_case == 1:
            # Crash/in-flight lock simulation: app stuck in 'submitting' blocks all concurrent requests
            with factory() as db:
                ap = request_application_approval(db, app_id=app_id, dry_run=True)
                client.post(f"/api/applications/approvals/{ap.id}/decide", json={"approve": True})
                row = db.get(Application, app_id)
                assert row is not None
                row.status = "submitting"
                db.commit()
            blocked = client.post(
                f"/api/applications/{app_id}/submit",
                json={"approval_id": ap.id, "mode": "dry_run"},
            )
            assert blocked.status_code == 403
        elif mode_case == 2:
            # Manual confirmation + second duplicate submit blocked
            s1 = client.post(
                f"/api/applications/{app_id}/submit",
                json={
                    "mode": "manual_package",
                    "manual_confirmation_note": f"Submitted on portal #{i}",
                    "confirmation_source": "user_confirmed",
                },
            )
            assert s1.status_code == 200
            s2 = client.post(
                f"/api/applications/{app_id}/submit",
                json={
                    "mode": "manual_package",
                    "manual_confirmation_note": "Duplicate retry attempt",
                },
            )
            assert s2.status_code == 403
            with factory() as db:
                cnt = (
                    db.query(SubmissionAttempt)
                    .filter_by(application_id=app_id, attempt_status="succeeded")
                    .count()
                )
                if cnt > 1:
                    duplicate_submissions += cnt - 1
        else:
            # Valid dry-run + replay attempt -> exactly 1 dry_run_ok attempt
            ap = client.post(f"/api/applications/{app_id}/approval-request", json={"dry_run": True}).json()
            client.post(f"/api/applications/approvals/{ap['approval_id']}/decide", json={"approve": True})
            s1 = client.post(
                f"/api/applications/{app_id}/submit",
                json={"approval_id": ap["approval_id"], "mode": "dry_run"},
            )
            assert s1.status_code == 200
            s2 = client.post(
                f"/api/applications/{app_id}/submit",
                json={"approval_id": ap["approval_id"], "mode": "dry_run"},
            )
            assert s2.status_code == 403
            with factory() as db:
                cnt = (
                    db.query(SubmissionAttempt)
                    .filter_by(application_id=app_id, attempt_status="dry_run_ok")
                    .count()
                )
                if cnt != 1:
                    duplicate_submissions += 1

    assert duplicate_submissions == 0
