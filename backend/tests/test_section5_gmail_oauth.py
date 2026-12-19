"""Offline verification for G01-G04 (OAuth PKCE, Gmail sync, 10-class classifier, Calendar, Q04.11)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from careeros.agents.applications.comms_interviews import (
    record_inbound_communication,
    translate_to_ist,
)
from careeros.agents.applications.email_classifier import EMAIL_CATEGORIES, classify_email
from careeros.agents.applications.engine import shortlist_job
from careeros.agents.applications.gmail_sync import (
    sync_calendar_connection,
    sync_gmail_connection,
)
from careeros.db.base import get_session_factory
from careeros.db.models import Communication, JobCanonical, OAuthConnection, utcnow
from careeros.services.google_oauth import (
    OAuthFlowError,
    complete_google_oauth_callback,
    start_google_oauth,
)


def test_g01_oauth_pkce_negative_guards_and_revocation(client: TestClient) -> None:
    client.post("/api/profile/demo-seed")
    # 1. Start minimal gmail_metadata PKCE
    st = client.post("/api/integrations/google/oauth/start", json={"scope_mode": "gmail_metadata"})
    assert st.status_code == 200
    sdata = st.json()
    assert "code_challenge=" in sdata["authorization_url"]
    assert "gmail.metadata" in sdata["authorization_url"]
    state = sdata["state"]

    # Negative: missing/wrong state -> 403
    assert (
        client.post(
            "/api/integrations/google/oauth/callback",
            json={"state": "invalid_state_1234", "code": "abc"},
        ).status_code
        == 403
    )
    # Negative: provider error -> 403
    assert (
        client.post(
            "/api/integrations/google/oauth/callback",
            json={"state": state, "error": "access_denied"},
        ).status_code
        == 403
    )
    # Negative: escalated write scope rejected -> 403 & marks revoked
    assert (
        client.post(
            "/api/integrations/google/oauth/callback",
            json={
                "state": state,
                "code": "auth_code_1",
                "scope": "https://www.googleapis.com/auth/gmail.send",
            },
        ).status_code
        == 403
    )

    # Valid PKCE exchange via mocked token exchanger
    st2 = client.post("/api/integrations/google/oauth/start", json={"scope_mode": "gmail_readonly"})
    state2 = st2.json()["state"]
    factory = get_session_factory()

    async def fake_exchange(payload: dict[str, str]) -> dict[str, Any]:
        assert payload["code"] == "good_code_99"
        assert len(payload["code_verifier"]) >= 43
        return {
            "access_token": "ya29.test-access-token",
            "refresh_token": "1//test-refresh-token",
            "expires_in": 3600,
            "scope": "https://www.googleapis.com/auth/gmail.readonly",
            "email": "candidate@example.invalid",
        }

    import asyncio

    with factory() as db:
        raw_conn = db.query(OAuthConnection).filter_by(state_token=state2).one()
        assert raw_conn.pkce_verifier_enc
        conn = asyncio.run(
            complete_google_oauth_callback(
                db,
                state=state2,
                code="good_code_99",
                granted_scopes="https://www.googleapis.com/auth/gmail.readonly",
                _token_exchanger=fake_exchange,
            )
        )
        assert conn.status == "connected"
        assert conn.access_token_enc != "ya29.test-access-token"  # Fernet encrypted!
        conn_id = conn.id

    # Replaying state2 MUST fail
    with factory() as db:
        with pytest.raises(OAuthFlowError):
            asyncio.run(
                complete_google_oauth_callback(
                    db, state=state2, code="good_code_99", _token_exchanger=fake_exchange
                )
            )

    # Status never reveals tokens
    status_json = client.get("/api/integrations/google/oauth/status").json()
    assert "ya29.test-access-token" not in str(status_json)

    # Expired state (>15m) rejected cleanly
    with factory() as db:
        started = start_google_oauth(db, scope_mode="calendar_readonly")
        c_exp = db.get(OAuthConnection, started["connection_id"])
        assert c_exp is not None
        c_exp.created_at = utcnow() - timedelta(minutes=25)
        db.commit()
        with pytest.raises(OAuthFlowError, match="expired"):
            asyncio.run(
                complete_google_oauth_callback(
                    db, state=started["state"], code="x", _token_exchanger=fake_exchange
                )
            )

    # Pause & Revoke/Delete wipe credentials cleanly
    assert client.post(f"/api/integrations/google/oauth/{conn_id}/pause", json={"paused": True}).json()["sync_paused"] is True
    assert client.delete(f"/api/integrations/google/oauth/{conn_id}").json()["deleted"] is True


@pytest.mark.asyncio
async def test_g02_g04_incremental_gmail_cursor_reset_relink_and_calendar_ist(
    client: TestClient,
) -> None:
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()

    with factory() as db:
        job = db.query(JobCanonical).filter_by(is_demo=True).first()
        assert job is not None
        app = shortlist_job(db, job.id)
        app.status = "submitted"
        app.submitted_at = utcnow()
        app_id = app.id
        emp_name = job.employer_name
        req_id = job.requisition_id

        started = start_google_oauth(db, scope_mode="gmail_readonly")

        async def ok_exchanger(_: dict[str, str]) -> dict[str, Any]:
            return {
                "access_token": "tok-gmail",
                "refresh_token": "ref-gmail",
                "expires_in": 3600,
                "scope": "https://www.googleapis.com/auth/gmail.readonly",
            }

        conn = await complete_google_oauth_callback(
            db,
            state=started["state"],
            code="ok",
            _token_exchanger=ok_exchanger,
        )
        conn.history_id = "stale-cursor-1"
        db.commit()
        conn_id = conn.id

    import base64

    body_encoded = base64.urlsafe_b64encode(
        f"Hi, please schedule your technical interview for {emp_name} ({req_id}) at 09:30 AM ET.".encode()
    ).decode()

    async def fake_gmail_fetch(url: str, params: dict[str, Any], token: str) -> tuple[int, dict[str, Any]]:
        assert token == "tok-gmail"
        if url.endswith("/history"):
            return 404, {"error": {"message": "Start history id too old"}}
        if url.endswith("/profile"):
            return 200, {"emailAddress": "test@example.invalid", "historyId": "9007"}
        if url.endswith("/messages"):
            assert "subject:interview" in params["q"]
            return 200, {"messages": [{"id": "msg_001"}, {"id": "msg_002"}]}
        if url.endswith("/msg_001"):
            if params.get("format") == "metadata":
                return 200, {
                    "id": "msg_001",
                    "threadId": "thr_101",
                    "historyId": "9005",
                    "snippet": "Interview invitation from recruiting team",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": f"Interview invitation — {emp_name}"},
                            {"name": "From", "value": "recruiting@sarvam-demo.invalid"},
                        ]
                    },
                }
            return 200, {"id": "msg_001", "payload": {"body": {"data": body_encoded}}}
        return 200, {
            "id": "msg_002",
            "threadId": "thr_spam",
            "historyId": "9006",
            "snippet": "Weekly shopping flash sale unsubscribe",
            "payload": {
                "headers": [
                    {"name": "Subject", "value": "Weekly newsletter flash sale"},
                    {"name": "From", "value": "news@store.invalid"},
                ]
            },
        }

    with factory() as db:
        res1 = await sync_gmail_connection(db, conn_id=conn_id, _http_fetcher=fake_gmail_fetch)
        assert res1["cursor_reset"] is True
        assert res1["history_id"] == "9007"
        assert res1["ingested"] >= 1

        # Running again with new cursor deduplicates msg_001 cleanly
        res2 = await sync_gmail_connection(db, conn_id=conn_id, _http_fetcher=fake_gmail_fetch)
        assert res2["ingested"] == 0 and res2["deduped"] == 1

        linked = db.query(Communication).filter(Communication.external_message_id.endswith(":msg_001")).one()
        assert db.query(Communication).filter(Communication.external_message_id.endswith(":msg_002")).count() == 0
        assert linked.application_id == app_id
        assert linked.classification == "interview_invite"
        comm_id = linked.id

    # Relink / detach / undo + Draft approval reply
    detach = client.post(
        f"/api/applications/communications/{comm_id}/relink",
        json={"application_id": None, "undo": False},
    )
    assert detach.status_code == 200 and detach.json()["application_id"] is None
    undo = client.post(
        f"/api/applications/communications/{comm_id}/relink",
        json={"application_id": None, "undo": True},
    )
    assert undo.status_code == 200 and undo.json()["application_id"] == app_id
    draft = client.post(f"/api/applications/communications/{comm_id}/draft-reply")
    assert draft.status_code == 200 and draft.json()["status"] == "pending_approval"

    # G04: Practice vs Confirmed separation & TZ->IST conversion + Calendar separate consent
    practice_iv = client.post(
        f"/api/applications/{app_id}/interviews",
        json={"round_name": "Mock Warmup", "mode": "video", "is_practice": True},
    )
    assert practice_iv.status_code == 200
    assert practice_iv.json()["is_practice"] is True
    assert practice_iv.json()["invite_status"] == "unconfirmed"

    confirmed_iv = client.post(
        f"/api/applications/{app_id}/interviews",
        json={
            "round_name": "Technical Panel",
            "scheduled_at": "2027-01-15T09:30:00-05:00",
            "source_timezone": "America/New_York",
            "is_practice": False,
        },
    )
    assert confirmed_iv.status_code == 200
    assert confirmed_iv.json()["is_practice"] is False
    assert confirmed_iv.json()["scheduled_at_ist"] == "2027-01-15 20:00 IST"
    assert translate_to_ist(datetime(2027, 1, 15, 14, 30), "UTC") == "2027-01-15 20:00 IST"

    # Separate Calendar Consent enforcement: Gmail connection MUST NOT read Calendar
    with factory() as db:
        with pytest.raises(ValueError, match="separate calendar.readonly"):
            await sync_calendar_connection(db, conn_id=conn_id)

        cal_start = start_google_oauth(db, scope_mode="calendar_readonly")

        async def cal_ex(_: dict[str, str]) -> dict[str, Any]:
            return {
                "access_token": "tok-cal",
                "expires_in": 3600,
                "scope": "https://www.googleapis.com/auth/calendar.readonly",
            }

        cal_conn = await complete_google_oauth_callback(
            db, state=cal_start["state"], code="cal_ok", _token_exchanger=cal_ex
        )

        async def fake_cal_fetch(_u: str, _p: dict[str, Any], tok: str) -> tuple[int, dict[str, Any]]:
            assert tok == "tok-cal"
            return 200, {
                "items": [
                    {
                        "id": "cal_evt_1",
                        "summary": f"Technical Interview - {emp_name}",
                        "status": "confirmed",
                        "start": {"dateTime": "2027-01-16T08:00:00+00:00", "timeZone": "UTC"},
                    }
                ]
            }

        cal_res = await sync_calendar_connection(db, conn_id=cal_conn.id, _http_fetcher=fake_cal_fetch)
        assert cal_res["supports_rsvp"] is False
        assert cal_res["events_count"] == 1
        assert cal_res["events"][0]["scheduled_at_ist"] == "2027-01-16 13:30 IST"
        assert cal_res["events"][0]["auto_rsvp_performed"] is False


def test_q04_11_200_message_classification_and_100_invite_evaluation(client: TestClient) -> None:
    """Release Gate Q04.11: >=98% linkage accuracy, >=0.95 macro F1 across 10 classes, >=99% invite recall."""
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()

    employers = [
        ("KrishiAI Analytics", "krishiai.example", "REQ-KR-101"),
        ("Nayan Vision Labs", "nayanvision.example", "REQ-NV-202"),
        ("VayuML Systems", "vayuml.example", "REQ-VM-303"),
        ("Indus Compute", "induscompute.example", "REQ-IC-404"),
        ("Setu Data Tech", "setudata.example", "REQ-SD-505"),
        ("Prana Intelligence", "pranaintel.example", "REQ-PI-606"),
        ("Dhruva Robotics", "dhruvarobotics.example", "REQ-DR-707"),
        ("Tarang Neural", "tarangneural.example", "REQ-TN-808"),
        ("Mitra Speech AI", "mitraspeech.example", "REQ-MS-909"),
        ("Surya Tensor Inc", "suryatensor.example", "REQ-ST-010"),
    ]
    app_map: dict[int, int] = {}
    with factory() as db:
        for idx, (emp, dom, req) in enumerate(employers):
            job = JobCanonical(
                employer_name=emp,
                canonical_title=f"Junior ML Engineer {idx}",
                normalized_role_family="ml_engineer",
                requisition_id=req,
                canonical_url=f"https://careers.{dom}/jobs/{req}",
                official_apply_url=f"https://careers.{dom}/jobs/{req}/apply",
                location_raw="Mumbai, India",
                city="Mumbai",
                country="India",
                geo_tier=1,
                work_mode="onsite",
                employment_type="full_time",
                verification_status="verified",
                is_demo=True,
                dedup_fingerprint=f"q04-11-job-{idx}",
            )
            db.add(job)
            db.flush()
            app = shortlist_job(db, job.id)
            app.status = "submitted"
            app.submitted_at = utcnow()
            app_map[idx] = app.id
        db.commit()

    templates: dict[str, list[tuple[str, str]]] = {
        "submission_confirmation": [
            ("Thank you for applying to {emp} ({req})", "We received your application for {req}."),
            ("Application received — {emp}", "Thanks for applying to the Junior ML Engineer role ({req})."),
        ],
        "assessment_coding_test": [
            ("Online Assessment Invite — {emp} ({req})", "Complete your HackerRank coding challenge for {req}."),
            ("Codility technical test from {emp}", "Please finish the coding assessment for requisition {req}."),
        ],
        "recruiter_outreach": [
            ("Quick call regarding {emp} ML opportunity ({req})", "Your profile caught our eye; interested in an introductory chat."),
            ("Recruiter screen — {emp}", "Could you share your availability for a quick recruiter screen regarding {req}?"),
        ],
        "interview_invite": [
            ("Interview Invitation: Technical Round with {emp} ({req})", "Please join meet.google.com/abc-defg-hij for your panel interview."),
            ("Schedule your interview with {emp}", "We invite you to an interview via zoom.us/j/99887766 for {req}."),
        ],
        "reschedule_cancellation": [
            ("Reschedule interview with {emp} ({req})", "Your panel interview has been moved to Thursday and postponed 24h."),
            ("Interview cancelled / rescheduled — {emp}", "We need to reschedule to a new interview time for {req}."),
        ],
        "offer": [
            ("Formal Offer of Employment — {emp} ({req})", "We are pleased to offer you our compensation package and offer letter."),
            ("Welcome aboard! Offer letter from {emp}", "We would like to extend an offer for requisition {req}."),
        ],
        "rejection": [
            ("Update on your application at {emp} ({req})", "Unfortunately we are not moving forward with your candidacy and pursuing other applicants."),
            ("Thank you for your interest in {emp}", "We regret to inform you that you were not selected for {req}."),
        ],
        "role_closed_hold": [
            ("Requisition closed — {emp} ({req})", "This role has been closed due to a hiring freeze."),
            ("Position on hold at {emp} ({req})", "We are no longer recruiting for this role as the position is on hold."),
        ],
        "follow_up_needed": [
            ("Action required: confirm notice period — {emp} ({req})", "Please reply with missing document and expected CTC."),
            ("Waiting for your response — {emp}", "Additional information needed for requisition {req}; confirm your notice period."),
        ],
        "unrelated_spam": [
            ("Weekly digest: top tech deals", "Flash sale discount — click unsubscribe anytime."),
            ("Your credit card billing statement", "Verification code alert; manage newsletter preferences."),
        ],
    }

    y_true: list[str] = []
    y_pred: list[str] = []
    link_correct = 0
    link_total = 0

    with factory() as db:
        for i in range(200):
            cat = EMAIL_CATEGORIES[i % len(EMAIL_CATEGORIES)]
            emp_idx = i % len(employers)
            emp, dom, req = employers[emp_idx]
            tmpl_subj, tmpl_body = templates[cat][(i // 10) % 2]
            subj = tmpl_subj.format(emp=emp, req=req)
            body = tmpl_body.format(emp=emp, req=req)
            sender = f"noreply@mail-{emp_idx}.invalid" if cat == "unrelated_spam" else f"recruiting@{dom}"

            pred_cat = classify_email(subject=subj, body_text=body, sender=sender)["category"]
            y_true.append(cat)
            y_pred.append(pred_cat)

            if cat != "unrelated_spam":
                link_total += 1
                comm = record_inbound_communication(
                    db,
                    subject=subj,
                    counterparty=sender,
                    body_text=body,
                    external_message_id=f"bench_200_{i}",
                )
                if comm.application_id == app_map[emp_idx]:
                    link_correct += 1

    # Compute per-class F1 & Macro F1 across all 10 classes
    f1s: list[float] = []
    for cat in EMAIL_CATEGORIES:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == cat and p == cat)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != cat and p == cat)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == cat and p != cat)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        f1s.append(f1)

    macro_f1 = sum(f1s) / len(f1s)
    linkage_rate = link_correct / link_total
    assert linkage_rate >= 0.98, f"Linkage accuracy {linkage_rate:.3f} < 0.98"
    assert macro_f1 >= 0.95, f"Macro F1 {macro_f1:.3f} < 0.95 ({dict(zip(EMAIL_CATEGORIES, f1s))})"

    # 100 varied interview invites recall check
    invite_hits = 0
    for j in range(100):
        emp, dom, req = employers[j % len(employers)]
        variants = [
            f"Interview invitation for ML role at {emp}",
            f"Schedule your interview via Calendly ({req})",
            "Technical round invite — meet.google.com/xyz-123",
            f"Hiring manager interview with {emp}",
            f"Panel interview link zoom.us/j/{100000 + j}",
        ]
        res = classify_email(
            subject=variants[j % len(variants)],
            body_text=f"We would like to invite you to an interview with {emp}.",
            sender=f"talent@{dom}",
        )
        if res["category"] == "interview_invite":
            invite_hits += 1
    assert invite_hits / 100 >= 0.99, f"Interview recall {invite_hits}/100 < 99%"
