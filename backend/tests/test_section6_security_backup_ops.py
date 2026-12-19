"""Offline verification for O01-O04 security, encrypted full backup/restore, scheduler, and Q04.12."""

from __future__ import annotations

import asyncio
import json
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from careeros.agents.discovery.base import AdapterResult, RawJobCandidate
from careeros.agents.discovery.normalizer import normalize_candidate
from careeros.config import get_settings
from careeros.db.base import get_session_factory
from careeros.db.models import (
    Application,
    Approval,
    Artifact,
    DailyBriefing,
    Feedback,
    JobCanonical,
    RunLease,
    TaskRun,
    utcnow,
)
from careeros.orchestrator.engine import (
    cancel_all_running_discovery,
    execute_with_retry_backoff,
    parse_retry_after_seconds,
    renew_discovery_lease,
)
from careeros.orchestrator.scheduler import (
    IST,
    evaluate_missed_runs_on_startup,
    generate_daily_briefing,
    pause_scheduler_runtime,
    resume_scheduler_runtime,
    run_scheduled_window,
    stop_scheduler,
)
from careeros.security.approval_gate import create_approval_request
from careeros.security.redaction import redact_structure
from careeros.security.sanitizer import detect_suspicious_job_signals
from careeros.security.url_guard import (
    UnsafeURLError,
    _build_pinned_request_target,
    resolve_and_pin_public_ips,
    safe_fetch_bytes,
)


def test_o01_dns_pinning_scam_flags_and_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. DNS TOCTOU resolver pins public IPs and rejects private resolution
    monkeypatch.setattr(
        "careeros.security.url_guard.socket.getaddrinfo",
        lambda *args: [(0, 0, 0, 0, ("93.184.216.34", 443))],
    )
    cleaned, ips = resolve_and_pin_public_ips("https://boards.greenhouse.io/company/jobs/1")
    assert cleaned.startswith("https://boards.greenhouse.io")
    assert ips == ["93.184.216.34"]
    pin_url, hdrs, ext = _build_pinned_request_target(cleaned, ips[0])
    assert pin_url.startswith("https://93.184.216.34/")
    assert hdrs["Host"] == "boards.greenhouse.io"
    assert ext["sni_hostname"] == "boards.greenhouse.io"

    monkeypatch.setattr(
        "careeros.security.url_guard.socket.getaddrinfo",
        lambda *args: [(0, 0, 0, 0, ("10.0.0.5", 443))],
    )
    with pytest.raises(UnsafeURLError, match="non-public IP"):
        resolve_and_pin_public_ips("https://rebind-attacker.example/apply")

    # 2. Peer socket rebinding blocked inside safe_fetch_bytes even after initial URL check
    class _FakeStream:
        def get_extra_info(self, key: str) -> Any:
            return ("127.0.0.1", 443) if key == "peername" else None

    monkeypatch.setattr(
        "careeros.security.url_guard.socket.getaddrinfo",
        lambda *args: [(0, 0, 0, 0, ("93.184.216.34", 443))],
    )

    def _rebinding_transport(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{}", extensions={"network_stream": _FakeStream()})

    async def _run_peer_check() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_rebinding_transport)) as client:
            with pytest.raises(UnsafeURLError, match="rebinding"):
                await safe_fetch_bytes(client, "https://example.org/api")

    asyncio.run(_run_peer_check())

    # 3. Scam/payment/punycode detection wired into normalization
    flags = detect_suspicious_job_signals(
        "Pay registration fee via WhatsApp only and send Aadhaar",
        "http://xn--pple-43d.example/apply",
    )
    assert "scam_upfront_fee" in flags
    assert "scam_offplatform_handle" in flags
    assert "scam_sensitive_id_request" in flags
    assert "insecure_http_apply_url" in flags
    assert "punycode_lookalike_domain" in flags

    norm = normalize_candidate(
        RawJobCandidate(
            source_key="freehire",
            external_id="scam-1",
            source_url="https://jobs.example.com/1",
            apply_url="http://xn--fake-7ba.example/apply",
            title="ML Engineer",
            employer_name="Sketchy LLC",
            location_raw="Mumbai, India",
            description_html_or_text="Refundable security deposit required; contact on Telegram HR.",
        )
    )
    assert "scam_upfront_fee" in norm.injection_flags

    # 4. Extended secret redaction coverage
    red = redact_structure(
        {
            "jooble_api_key": "secret-jooble-1",
            "norway_nav_token": "tok-nav-1",
            "pkce_verifier_enc": "enc-ver-1",
            "note": "Contact user@example.com with bearer abcdefghij123456",
        }
    )
    assert red["jooble_api_key"] == "[REDACTED]"
    assert red["norway_nav_token"] == "[REDACTED]"
    assert red["pkce_verifier_enc"] == "[REDACTED]"
    assert "[EMAIL]" in red["note"]
    assert "[REDACTED]" in red["note"]


def test_o02_full_encrypted_backup_restore_and_negative_validation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()
    with factory() as db:
        job = db.query(JobCanonical).filter_by(is_demo=True).first()
        assert job is not None
        job.experience_min_years = 1.5
        job.experience_strict = True
        job.injection_flags_json = ["review"]
        db.add(Feedback(profile_id=1, job_canonical_id=job.id, signal="save", expected_eligibility="stretch"))
        db.add(DailyBriefing(
            profile_id=1, briefing_date="2026-12-01", notified_job_ids_json=[job.id],
            highlights_json={"top_matches": [{"job_id": job.id}]},
        ))
        app = Application(
            profile_id=1,
            job_canonical_id=job.id,
            status="prepared",
            idempotency_key="o02-backup-app-1",
        )
        db.add(app)
        db.flush()
        create_approval_request(
            db,
            profile_id=1,
            application_id=app.id,
            action_type="submit_application",
            target_destination=job.official_apply_url,
            dry_run=True,
        )
        db.commit()
    client.post("/api/applications/1/prepare")

    # Create & download full v2.0 encrypted backup archive
    bk = client.post("/api/ops/backup/full")
    assert bk.status_code == 200, bk.text
    bjson = bk.json()
    assert bjson["manifest"]["counts"]["artifacts"] >= 3
    dl = client.get(f"/api/ops/backup/full/{bjson['filename']}/download")
    assert dl.status_code == 200
    good_zip = dl.content

    # Negative 1: Corrupt ZIP rejected cleanly
    assert client.post("/api/ops/restore-full", files={"file": ("bad.zip", b"not-a-zip", "application/zip")}).status_code == 400

    # Negative 2: Incomplete ZIP missing manifest rejected cleanly
    buf_inc = BytesIO()
    with zipfile.ZipFile(buf_inc, "w") as zf:
        zf.writestr("full_bundle.fernet", "gAAAA...")
    assert client.post("/api/ops/restore-full", files={"file": ("inc.zip", buf_inc.getvalue(), "application/zip")}).status_code == 400

    # Negative 3: Corrupt checksum / wrong secret key fails without mutating live data
    buf_tamper = BytesIO()
    with zipfile.ZipFile(BytesIO(good_zip), "r") as src_z, zipfile.ZipFile(buf_tamper, "w") as dst_z:
        manifest = json.loads(src_z.read("manifest.json").decode("utf-8"))
        manifest["payload_sha256"] = "0" * 64
        dst_z.writestr("manifest.json", json.dumps(manifest))
        dst_z.writestr("full_bundle.fernet", src_z.read("full_bundle.fernet"))
    assert client.post("/api/ops/restore-full", files={"file": ("tamper.zip", buf_tamper.getvalue(), "application/zip")}).status_code == 400

    old_secret = get_settings().careeros_secret_key
    monkeypatch.setattr(get_settings(), "careeros_secret_key", "completely-different-secret-key-value-32chars")
    assert client.post("/api/ops/restore-full", files={"file": ("wrongkey.zip", good_zip, "application/zip")}).status_code == 400
    monkeypatch.setattr(get_settings(), "careeros_secret_key", old_secret)

    # Wipe profile + artifacts, then restore full encrypted bundle cleanly
    client.delete("/api/profile?delete_demo_jobs=true")
    rest = client.post("/api/ops/restore-full", files={"file": ("full.zip", good_zip, "application/zip")})
    assert rest.status_code == 200, rest.text
    rdata = rest.json()
    assert rdata["restored"] is True
    assert rdata["dry_run_default"] is True
    assert rdata["scheduler_paused"] is True
    assert rdata["approvals_invalidated"] is True
    assert rdata["applications_restored"] >= 1
    assert rdata["files_restored"] >= 3

    with factory() as db:
        assert db.query(Approval).filter(Approval.status.in_(["pending", "approved"])).count() == 0
        art = db.query(Artifact).first()
        assert art is not None and Path(art.file_path).is_file()
        restored_app = db.query(Application).one()
        assert restored_app.cover_letter_artifact_id and restored_app.tailored_resume_artifact_id
        target_id = restored_app.job_canonical_id
        restored_job = db.get(JobCanonical, target_id)
        assert restored_job.experience_min_years == 1.5 and restored_job.experience_strict
        assert restored_job.injection_flags_json == ["review"]
        assert db.query(Feedback).filter_by(job_canonical_id=target_id, expected_eligibility="stretch").one()
        restored = db.query(DailyBriefing).filter_by(briefing_date="2026-12-01").one()
        assert restored.highlights_json["top_matches"][0]["job_id"] == target_id
        assert restored.notified_job_ids_json == [target_id]


def test_private_file_restore_collision_and_late_rollback(client, monkeypatch):
    from careeros.services import backup_service
    from careeros.db.models import ResumeVersion

    data = b"Test Candidate\nData Science\nSkills: Python, SQL"
    upload = client.post("/api/profile/resume/upload", files={"file": ("test.txt", data, "text/plain")})
    assert upload.status_code == 200
    with get_session_factory()() as db:
        path = Path(db.query(ResumeVersion).one().stored_path)
        other = path.parent / "unrelated.txt"
        other.write_bytes(b"unrelated")
        raw = Path(backup_service.create_full_encrypted_backup(db)["path"]).read_bytes()
        bundle = backup_service.read_full_encrypted_backup(raw)
        assert len(bundle["files"]["uploads"]) == 1
        path.write_bytes(b"new, different local file")
        assert client.post("/api/ops/backup/full").status_code == 409
        original_files = set(path.parent.iterdir())
        # Simulate a late, invalid reference after writing a restored file.
        bundle["feedback"] = [{"old_job_id": 999999, "signal": "save", "reason": "", "notes": ""}]
        with monkeypatch.context() as m:
            m.setattr(backup_service, "read_full_encrypted_backup", lambda _: bundle)
            with pytest.raises(KeyError):
                backup_service.restore_full_encrypted_backup(db, raw)
        assert set(path.parent.iterdir()) == original_files
        assert path.read_bytes() == b"new, different local file"
        assert db.query(ResumeVersion).count() == 1
        backup_service.restore_full_encrypted_backup(db, raw)
        assert path.read_bytes() == b"new, different local file"
        assert Path(db.query(ResumeVersion).one().stored_path).read_bytes() == data
        assert other.read_bytes() == b"unrelated"


@pytest.mark.asyncio
async def test_q04_12_100_scheduler_recovery_lease_and_backoff_simulations(
    client: TestClient,
) -> None:
    """Release Gate Q04.12: 100 schedule, crash, missed-window, lease & Retry-After sims -> 0 dupes."""
    client.post("/api/profile/demo-seed")
    factory = get_session_factory()

    # Verify Retry-After parser & async backoff
    assert parse_retry_after_seconds("3", max_delay=2.0) == 2.0
    calls = 0

    async def _flaky_http() -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200)

    r_ok = await execute_with_retry_backoff(_flaky_http, max_attempts=3, base_delay=0.01)
    assert r_ok.status_code == 200 and calls == 2

    class _FastStub:
        async def fetch_jobs(self, client: httpx.AsyncClient, query: Any) -> AdapterResult:
            return AdapterResult("freehire", "success", [])

    # Test lease renewal + global kill switch + pause/resume
    with factory() as db:
        lease = RunLease(name="discovery", owner="lease-owner-1", expires_at=utcnow() + timedelta(minutes=1))
        tr = TaskRun(
            task_type="discovery_run",
            trigger="manual",
            window_key="lease-test-win",
            status="running",
            lease_owner="lease-owner-1",
            lease_expires_at=utcnow() + timedelta(minutes=1),
        )
        db.add_all([lease, tr])
        db.commit()
        tr_id = tr.id
        assert renew_discovery_lease(db, owner="lease-owner-1", task_run_id=tr_id, extend_minutes=20) is True
        db.refresh(lease)
        exp = lease.expires_at
        if exp.tzinfo is None:
            from datetime import timezone
            exp = exp.replace(tzinfo=timezone.utc)
        assert exp > utcnow() + timedelta(minutes=10)

        killed = cancel_all_running_discovery(db)
        assert tr_id in killed["cancelled_task_runs"]
        assert db.query(RunLease).count() == 0

        pause_state = pause_scheduler_runtime(db)
        assert pause_state["scheduler_paused"] is True
        resume_state = resume_scheduler_runtime(db)
        assert resume_state["scheduler_running"] is True
        assert {"daily_careeros_discovery", "intl_rotation_daily", "briefing_check", "verification_check_18h", "weekly_source_insights"} <= set(resume_state["jobs"])
        stop_scheduler()

    # Run 100 simulated IST windows & duplicate/missed-run checks -> 0 duplicate windows or alerts
    base_day = datetime(2027, 2, 1, 7, 30, tzinfo=IST)
    duplicate_windows = 0
    seen_alert_ids: set[int] = set()
    dup_alerts = 0

    with factory() as db:
        for i in range(100):
            day = base_day + timedelta(days=i // 2)
            win = f"{day.strftime('%Y-%m-%d')}:daily_discovery"
            if i % 4 == 0:
                await run_scheduled_window(
                    db, now_ist=day, trigger="scheduled", adapters_override={"freehire": _FastStub()}
                )
            elif i % 4 == 1:
                # Re-running same day MUST skip / stay idempotent
                rec = await evaluate_missed_runs_on_startup(
                    db, now_ist=day, adapters_override={"freehire": _FastStub()}
                )
                assert rec["action"] in {"already_ran_for_window", "recovered_missed_window", "skipped_per_policy"}
            elif i % 4 == 2:
                await evaluate_missed_runs_on_startup(
                    db,
                    now_ist=day.replace(hour=5, minute=0),
                    adapters_override={"freehire": _FastStub()},
                )
            else:
                b = await generate_daily_briefing(db, now_ist=day)
                for jid in b.notified_job_ids_json or []:
                    if jid in seen_alert_ids:
                        dup_alerts += 1
                    seen_alert_ids.add(jid)

            cnt = db.query(TaskRun).filter(TaskRun.window_key == win).count()
            if cnt > 1:
                duplicate_windows += cnt - 1

    assert duplicate_windows == 0
    assert dup_alerts == 0
