"""Offline verification for F01-F03 switchable product improvements."""

from __future__ import annotations

from fastapi.testclient import TestClient

from careeros.agents.matching.engine import run_matching_for_active_profile
from careeros.db.base import get_session_factory
from careeros.db.models import DailyBriefing, Feedback, JobCanonical, SkillEvidence
from careeros.services.product_improvements import (
    evaluate_daily_decision_brief_quality,
    evaluate_learning_loop_gain,
)


def test_f01_decision_brief_snooze_undo_and_precision_repeat_gate(client: TestClient) -> None:
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    with factory() as db:
        prior = JobCanonical(
            employer_name="Prior Brief Labs",
            canonical_title="Junior Data Scientist",
            normalized_role_family="data_scientist",
            requisition_id="F01-PRIOR-1",
            canonical_url="https://prior.example.invalid/jobs/1",
            official_apply_url="https://prior.example.invalid/jobs/1/apply",
            location_raw="Mumbai, India",
            city="Mumbai",
            country="India",
            geo_tier=1,
            work_mode="onsite",
            employment_type="full_time",
            verification_status="verified_open",
            is_demo=True,
            dedup_fingerprint="f01-prior-1",
        )
        repost = JobCanonical(
            employer_name="Prior Brief Labs",
            canonical_title="Junior Data Scientist (Repost)",
            normalized_role_family="data_scientist",
            requisition_id="F01-REPOST-2",
            canonical_url="https://prior.example.invalid/jobs/2",
            official_apply_url="https://prior.example.invalid/jobs/2/apply",
            location_raw="Mumbai, India",
            city="Mumbai",
            country="India",
            geo_tier=1,
            work_mode="onsite",
            employment_type="full_time",
            verification_status="verified_open",
            is_demo=True,
            dedup_fingerprint="f01-repost-2",
        )
        fresh = JobCanonical(
            employer_name="Fresh Vector AI",
            canonical_title="Junior ML Engineer",
            normalized_role_family="ml_engineer",
            requisition_id="F01-FRESH-1",
            canonical_url="https://freshvector.example.invalid/jobs/1",
            official_apply_url="https://freshvector.example.invalid/jobs/1/apply",
            location_raw="Mumbai, India",
            city="Mumbai",
            country="India",
            geo_tier=1,
            work_mode="onsite",
            employment_type="full_time",
            required_skills_json=["Python", "FastAPI", "RAG"],
            description_sanitized="Junior ML Engineer building Python & RAG APIs.",
            verification_status="verified_open",
            is_demo=True,
            dedup_fingerprint="f01-fresh-1",
        )
        db.add_all([prior, repost, fresh])
        db.flush()
        db.add(
            DailyBriefing(
                profile_id=1,
                briefing_date="2027-02-01",
                status="ready",
                summary_text="Prior day",
                notified_job_ids_json=[prior.id],
            )
        )
        db.commit()
        prior_id, repost_id, fresh_id = prior.id, repost.id, fresh.id
        run_matching_for_active_profile(db)

    # Default OFF
    assert client.get("/api/ops/decision-brief").json()["enabled"] is False
    # Enable F01
    assert (
        client.put("/api/ops/features", json={"daily_decision_brief": True}).json()[
            "daily_decision_brief"
        ]
        is True
    )
    res = client.get("/api/ops/decision-brief").json()
    assert res["enabled"] is True
    ids = {it["job_id"] for it in res["items"]}
    assert fresh_id in ids
    assert prior_id not in ids
    assert repost_id not in ids  # Repost from same employer+family+city excluded!

    q = evaluate_daily_decision_brief_quality(res, {prior_id, repost_id})
    assert q["actionable_precision"] >= 0.80
    assert q["repeat_rate"] <= 0.02

    # Snooze then Undo
    client.post("/api/ops/decision-brief/action", json={"job_canonical_id": fresh_id, "action": "snooze"})
    ids_after_snooze = {it["job_id"] for it in client.get("/api/ops/decision-brief").json()["items"]}
    assert fresh_id not in ids_after_snooze

    client.post("/api/ops/decision-brief/action", json={"job_canonical_id": fresh_id, "action": "undo"})
    ids_after_undo = {it["job_id"] for it in client.get("/api/ops/decision-brief").json()["items"]}
    assert fresh_id in ids_after_undo


def test_f02_learning_loop_signals_reset_and_heldout_gain(client: TestClient) -> None:
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    client.post("/api/matching/run")

    # Disabled default
    assert client.get("/api/matching/learning/suggestion").json()["enabled"] is False
    client.put("/api/ops/features", json={"learning_loop": True})

    # Silence alone has sample_size == 0
    s0 = client.get("/api/matching/learning/suggestion").json()
    assert s0["sample_size"] == 0 and s0["uncertainty"] == "high_uncertainty_low_sample"

    with factory() as db:
        for k in range(2):
            db.add(
                JobCanonical(
                    employer_name=f"Calib Corp {k}",
                    canonical_title=f"Junior DS {k}",
                    normalized_role_family="data_scientist",
                    requisition_id=f"CAL-{k}",
                    canonical_url=f"https://calib{k}.example.invalid/jobs/{k}",
                    official_apply_url=f"https://calib{k}.example.invalid/jobs/{k}/apply",
                    location_raw="Mumbai, India",
                    city="Mumbai",
                    country="India",
                    geo_tier=1,
                    work_mode="onsite",
                    employment_type="full_time",
                    verification_status="verified_open",
                    is_demo=True,
                    dedup_fingerprint=f"f02-calib-extra-{k}",
                )
            )
        db.commit()
        run_matching_for_active_profile(db)
        jobs = db.query(JobCanonical).filter_by(is_demo=True).all()
        for idx, j in enumerate(jobs[:8]):
            db.add(
                Feedback(
                    profile_id=1,
                    job_canonical_id=j.id,
                    signal="shortlist" if idx % 2 == 0 else "dismiss",
                    reason="test calibration",
                )
            )
        db.commit()

    s1 = client.get("/api/matching/learning/suggestion").json()
    assert s1["sample_size"] >= 8
    assert s1["uncertainty"] == "calibrated"
    assert s1["hard_constraints_untouched"] is True

    ap = client.post("/api/matching/learning/apply", json={})
    assert ap.status_code == 200 and ap.json()["hard_constraints_untouched"] is True
    rst = client.post("/api/matching/learning/reset")
    assert rst.status_code == 200 and rst.json()["weights"]["portfolio"] == 0.20

    # Held-out offline Precision@5 lift >= +5pp without touching hard constraints
    train_rows = [
        {"hard_eligible": True, "relevant": True, "subscores": {"skills": 72, "experience": 35, "portfolio": 96, "alignment": 45, "freshness_employer": 30}},
        {"hard_eligible": True, "relevant": True, "subscores": {"skills": 70, "experience": 30, "portfolio": 92, "alignment": 42, "freshness_employer": 35}},
        {"hard_eligible": True, "relevant": False, "subscores": {"skills": 70, "experience": 96, "portfolio": 18, "alignment": 88, "freshness_employer": 95}},
        {"hard_eligible": True, "relevant": False, "subscores": {"skills": 68, "experience": 92, "portfolio": 15, "alignment": 85, "freshness_employer": 92}},
    ] * 4
    heldout_rows = [
        {"hard_eligible": True, "relevant": True, "subscores": {"skills": 72, "experience": 35, "portfolio": 96, "alignment": 44, "freshness_employer": 30}},
        {"hard_eligible": True, "relevant": True, "subscores": {"skills": 70, "experience": 32, "portfolio": 94, "alignment": 42, "freshness_employer": 32}},
        {"hard_eligible": True, "relevant": True, "subscores": {"skills": 68, "experience": 34, "portfolio": 90, "alignment": 45, "freshness_employer": 35}},
        {"hard_eligible": True, "relevant": False, "subscores": {"skills": 74, "experience": 95, "portfolio": 15, "alignment": 88, "freshness_employer": 95}},
        {"hard_eligible": True, "relevant": False, "subscores": {"skills": 72, "experience": 92, "portfolio": 18, "alignment": 85, "freshness_employer": 92}},
        {"hard_eligible": True, "relevant": False, "subscores": {"skills": 70, "experience": 90, "portfolio": 20, "alignment": 84, "freshness_employer": 90}},
    ]
    eval_res = evaluate_learning_loop_gain(train_rows=train_rows, heldout_rows=heldout_rows, k=5)
    assert eval_res["gain_pp"] >= 5.0


def test_f03_traceable_confirmed_only_interview_brief(client: TestClient) -> None:
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    with factory() as db:
        job = db.query(JobCanonical).filter_by(is_demo=True).first()
        assert job is not None
        job_id = job.id
        emp = job.employer_name
        ev_ids = [ev.id for ev in db.query(SkillEvidence).filter_by(profile_id=1, verified_by_user=True).all()]

    app_id = client.post("/api/applications/shortlist", json={"job_canonical_id": job_id}).json()["id"]
    comm = client.post(
        "/api/applications/communications/inbound",
        json={
            "subject": f"Interview invitation — {emp}",
            "counterparty": "talent@sarvam-demo.invalid",
            "body_text": "We invite you to an interview on zoom.us/j/12345.",
        },
    ).json()

    practice = client.post(
        f"/api/applications/{app_id}/interviews",
        json={"round_name": "Practice Prep", "is_practice": True},
    ).json()
    confirmed = client.post(
        f"/api/applications/{app_id}/interviews",
        json={
            "round_name": "Technical Round 1",
            "scheduled_at": "2027-02-10T10:00:00+00:00",
            "source_timezone": "UTC",
            "is_practice": False,
            "source_communication_id": comm["id"],
            "invite_status": "confirmed",
        },
    ).json()

    client.put("/api/ops/features", json={"interview_brief": True})
    # Practice session blocked from confirmed brief generator
    assert client.get(f"/api/applications/interviews/{practice['id']}/brief").status_code == 400

    brief = client.get(f"/api/applications/interviews/{confirmed['id']}/brief")
    assert brief.status_code == 200, brief.text
    b = brief.json()
    assert b["is_practice"] is False
    assert b["logistics"]["scheduled_at_ist"] == "2027-02-10 15:30 IST"
    assert b["traceability"]["invitation_communication_id"] == comm["id"]
    assert set(b["traceability"]["skill_evidence_ids"]).issubset(set(ev_ids))
    # Reset flags cleanly back to default OFF
    client.put(
        "/api/ops/features",
        json={"daily_decision_brief": False, "learning_loop": False, "interview_brief": False},
    )


def test_feature_flags_persist_across_app_restart(client: TestClient) -> None:
    from careeros.config import get_settings
    from careeros.main import create_app

    data_dir = get_settings().data_dir
    resp = client.put(
        "/api/ops/features",
        json={"daily_decision_brief": True, "learning_loop": True, "interview_brief": True},
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "daily_decision_brief": True,
        "learning_loop": True,
        "interview_brief": True,
    }

    get_settings.cache_clear()
    get_settings().data_dir = data_dir
    with TestClient(create_app()) as restarted:
        reloaded = restarted.get("/api/ops/features").json()
        assert reloaded == {
            "daily_decision_brief": True,
            "learning_loop": True,
            "interview_brief": True,
        }
        restarted.put(
            "/api/ops/features",
            json={"daily_decision_brief": False, "learning_loop": False, "interview_brief": False},
        )
