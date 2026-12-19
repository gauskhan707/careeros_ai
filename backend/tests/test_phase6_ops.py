"""Phase 6 tests: IST daily schedule idempotency, missed-run recovery, no repeat notifications, partial warnings, backup/restore."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

from careeros.agents.discovery.base import AdapterResult, DiscoveryQuery
from careeros.agents.discovery.normalizer import RawJobCandidate
from careeros.agents.discovery.workers import ensure_default_sources
from careeros.db.base import get_session_factory
from careeros.db.models import DailyBriefing
from careeros.orchestrator.scheduler import (
    evaluate_missed_runs_on_startup,
    run_scheduled_window,
)
from careeros.services.profile_service import seed_sample_profile_and_demo_jobs

IST = ZoneInfo("Asia/Kolkata")


async def test_wake_defers_briefing_and_preserves_one_report_across_restart(isolated_env):
    from careeros.db.models import EligibilityAssessment, TaskRun
    from careeros.services.profile_service import get_or_create_active_profile

    morning = datetime(2027, 2, 14, 7, 5, tzinfo=IST)
    factory = get_session_factory()
    with factory() as db:
        pref = get_or_create_active_profile(db).preferences
        pref.cron_briefing = "30 8 * * *"
        db.commit()
        result = await evaluate_missed_runs_on_startup(
            db, now_ist=morning,
            adapters_override={"freehire": _SingleJobAdapter("freehire", "EARLY", "Junior ML Engineer")},
        )
        assert result["result"]["briefing_status"] == "scheduled"
        assert db.query(DailyBriefing).count() == 0
    with factory() as db:
        await evaluate_missed_runs_on_startup(db, now_ist=morning.replace(hour=8, minute=29))
        assert db.query(DailyBriefing).count() == 0
        due = morning.replace(hour=8, minute=30)
        await evaluate_missed_runs_on_startup(db, now_ist=due)
        await evaluate_missed_runs_on_startup(db, now_ist=due)
        assert db.query(TaskRun).filter_by(window_key="2027-02-14:daily_discovery").count() == 1
        report = db.query(DailyBriefing).one()
        from careeros.orchestrator.scheduler import generate_daily_briefing
        row = db.query(EligibilityAssessment).one()
        report.highlights_json = {"top_matches": [{"job_id": row.job_canonical_id}]}
        report.notified_job_ids_json = [row.job_canonical_id]
        row.status = "ineligible"
        db.commit()
        updated = await generate_daily_briefing(db, now_ist=due)
        assert updated.id == report.id and updated.highlights_json["top_matches"] == []
        assert updated.notified_job_ids_json == [row.job_canonical_id]


def test_resume_uses_event_loop_and_pause_survives_restart(client, monkeypatch):
    from careeros.orchestrator import scheduler

    async def no_external_reads():
        pass

    monkeypatch.setattr(scheduler, "_recover", no_external_reads)
    state = client.post("/api/ops/scheduler/resume").json()
    assert state["scheduler_running"] and "wake_recovery" in state["jobs"]
    assert "intl_rotation_daily" not in state["next_runs_ist"]
    state = client.post("/api/ops/scheduler/pause").json()
    assert state["scheduler_paused"] and not state["next_runs_ist"]
    assert not client.get("/api/system/status").json()["scheduler_enabled"]
    assert client.put("/api/profile", json={"preferences": {"cron_discovery": "* * * * *"}}).status_code == 422


async def test_daily_coverage_distinguishes_missed_from_zero_yield(isolated_env):
    from careeros.orchestrator.scheduler import weekly_source_insights

    with get_session_factory()() as db:
        before = weekly_source_insights(db)["daily_history"]
        assert len(before) == 7 and all(day["new_listings"] is None for day in before)
        now = datetime.now(IST)
        fixture = {"freehire": _SingleJobAdapter("freehire", "REPEAT", "Junior ML Engineer")}
        await run_scheduled_window(db, now_ist=now, adapters_override=fixture)
        await run_scheduled_window(db, now_ist=now, adapters_override=fixture)
        report = weekly_source_insights(db)["daily_history"][0]
        assert report["windows"] == 1 and report["briefing"] == "ready"
        assert report["sources_successful"] == report["sources_read"] == 1
        assert report["new_listings"] == 1


class _SingleJobAdapter:
    def __init__(self, key: str, req_id: str, title: str, fail: bool = False) -> None:
        self.source_key = key
        self.req_id = req_id
        self.title = title
        self.fail = fail

    async def fetch_jobs(self, _client: httpx.AsyncClient, _query: DiscoveryQuery) -> AdapterResult:
        if self.fail:
            return AdapterResult(source_key=self.source_key, status="failed", error_message="Simulated timeout")
        return AdapterResult(
            source_key=self.source_key,
            status="success",
            http_status=200,
            candidates=[
                RawJobCandidate(
                    source_key=self.source_key,
                    external_id=self.req_id,
                    requisition_id=self.req_id,
                    source_url=f"https://example.com/{self.req_id}",
                    apply_url=f"https://example.com/{self.req_id}",
                    title=self.title,
                    employer_name="India AI Labs",
                    location_raw="Remote (India)",
                    countries=["in"],
                    work_mode_hint="remote",
                    employment_type_hint="full_time",
                    description_html_or_text="Full-time role, 0-2 years Python RAG FastAPI SQL remote from India.",
                    is_direct_ats=True,
                )
            ],
        )


async def test_daily_schedule_runs_once_surfaces_partial_and_avoids_duplicate_notifications(
    isolated_env: Path,
) -> None:
    factory = get_session_factory()
    with factory() as db:
        seed_sample_profile_and_demo_jobs(db)
        ensure_default_sources(db)

        day1 = datetime(2026, 12, 15, 6, 5, tzinfo=IST)
        res1 = await run_scheduled_window(
            db,
            now_ist=day1,
            adapters_override={
                "freehire": _SingleJobAdapter("freehire", "DAY1-001", "Junior AI Engineer"),
                "himalayas": _SingleJobAdapter("himalayas", "", "", fail=True),
            },
        )
        assert res1["briefing_status"] == "partial"
        b1 = db.get(DailyBriefing, res1["briefing_id"])
        assert b1 is not None
        assert len(b1.partial_warnings_json) >= 1
        assert len(b1.notified_job_ids_json) >= 1

        # Re-running within same IST window must NOT duplicate discovery or notifications
        res1_dup = await run_scheduled_window(
            db,
            now_ist=datetime(2026, 12, 15, 7, 30, tzinfo=IST),
            adapters_override={
                "freehire": _SingleJobAdapter("freehire", "DAY1-001", "Junior AI Engineer"),
            },
        )
        assert res1_dup["discovery"]["status"] == "skipped_duplicate_window"
        assert res1_dup["briefing_id"] == b1.id

        # Next day finds only ONE new job -> earlier notified jobs must NOT repeat!
        day2 = datetime(2026, 12, 16, 6, 5, tzinfo=IST)
        res2 = await run_scheduled_window(
            db,
            now_ist=day2,
            adapters_override={
                "freehire": _SingleJobAdapter("freehire", "DAY2-002", "Junior GenAI Engineer"),
            },
        )
        b2 = db.get(DailyBriefing, res2["briefing_id"])
        assert b2 is not None
        assert set(b2.notified_job_ids_json).isdisjoint(set(b1.notified_job_ids_json))
        assert len(b2.notified_job_ids_json) == 1


async def test_missed_run_recovery_policies(isolated_env: Path) -> None:
    factory = get_session_factory()
    with factory() as db:
        seed_sample_profile_and_demo_jobs(db)
        ensure_default_sources(db)

        # Policy 1: run_once_on_startup recovers missed 06:00 run at 08:15 IST
        missed_morning = datetime(2026, 12, 17, 8, 15, tzinfo=IST)
        rec = await evaluate_missed_runs_on_startup(
            db,
            now_ist=missed_morning,
            adapters_override={"freehire": _SingleJobAdapter("freehire", "REC-001", "Junior ML Engineer")},
        )
        assert rec["action"] == "recovered_missed_window"

        # Second startup check on same day sees it already ran
        rec2 = await evaluate_missed_runs_on_startup(db, now_ist=missed_morning)
        assert rec2["action"] == "already_ran_for_window"

        # Policy 2: skip_until_next_window skips recovery
        from careeros.services.profile_service import get_or_create_active_profile

        prof = get_or_create_active_profile(db)
        prof.preferences.missed_run_policy = "skip_until_next_window"
        db.commit()
        next_day = datetime(2026, 12, 18, 9, 0, tzinfo=IST)
        skipped = await evaluate_missed_runs_on_startup(db, now_ist=next_day)
        assert skipped["action"] == "skipped_per_policy"


def test_backup_and_restore_round_trip(client: TestClient) -> None:
    client.post("/api/profile/demo-seed")
    client.put(
        "/api/profile",
        json={"full_name": "Backup Test Candidate", "city": "Pune", "confirm": True},
    )

    backup = client.post("/api/ops/backup")
    assert backup.status_code == 200
    data = backup.json()
    assert data["bytes"] > 100
    assert Path(data["path"]).exists()
    snapshot = data["snapshot"]

    # Delete profile completely
    client.delete("/api/profile")
    assert client.get("/api/profile").json()["full_name"] == ""

    # Restore from snapshot
    restored = client.post("/api/ops/restore", json={"snapshot": snapshot})
    assert restored.status_code == 200
    assert restored.json()["restored"] is True
    assert client.get("/api/profile").json()["full_name"] == "Backup Test Candidate"
    assert client.get("/api/profile").json()["city"] == "Pune"
