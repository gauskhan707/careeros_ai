"""Offline tests for S07 custom geo/aliases/pause, S08 yield rotation, S09 funnel reconciliation, and O02 non-credential backup."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from careeros.agents.discovery.adapters import matches_search_city
from careeros.agents.discovery.base import AdapterResult
from careeros.agents.discovery.normalizer import RawJobCandidate
from careeros.agents.discovery.workers import ensure_default_sources
from careeros.db.base import get_session_factory
from careeros.db.models import AuditEvent, Budget, OAuthConnection, Source, TaskRun
from careeros.orchestrator.engine import reconcile_task_run_funnel, run_discovery_orchestration
from careeros.orchestrator.planner import build_rotation_plan
from careeros.security.crypto import encrypt_secret
from careeros.services.audit_service import log_audit_event
from careeros.services.backup_service import (
    create_full_encrypted_backup,
    read_full_encrypted_backup,
    restore_full_encrypted_backup,
)
from careeros.services.product_improvements import get_feature_flags, set_feature_flags
from careeros.services.profile_service import get_geo_overrides, get_or_create_active_profile


def _cand(ext_id: str, title: str, loc: str, *, countries: list[str] | None = None, emp_hint: str = "full_time", posted_days_ago: int = 1, raw_url_suffix: str = "") -> RawJobCandidate:
    url = f"https://jobs.example.invalid/post/{ext_id}{raw_url_suffix}"
    return RawJobCandidate(
        source_key="freehire",
        external_id=ext_id,
        source_url=url,
        apply_url=url,
        title=title,
        employer_name=f"SynthCorp {ext_id}",
        location_raw=loc,
        countries=countries or [],
        employment_type_hint=emp_hint,
        description_html_or_text="Python ML PyTorch SQL junior role full-time.",
        posted_at=datetime.now(timezone.utc) - timedelta(days=posted_days_ago),
    )


def test_s07_custom_cities_aliases_and_per_city_pause(client: TestClient) -> None:
    assert client.put("/api/profile", json={"preferences": {"search_cities": ["Tokyo"]}}).status_code == 422

    resp = client.put(
        "/api/profile",
        json={
            "preferences": {
                "search_cities": ["Bengaluru, India", "Tokyo, Japan"],
                "paused_search_cities": ["Bengaluru, India"],
                "city_aliases": {
                    "Bengaluru, India": ["Electronic City"],
                    "Tokyo, Japan": ["Shibuya"],
                },
            }
        },
    )
    assert resp.status_code == 200, resp.text
    prefs = resp.json()["preferences"]
    assert prefs["search_cities"] == ["Bengaluru, India", "Tokyo, Japan"]
    assert prefs["paused_search_cities"] == ["Bengaluru, India"]
    assert prefs["city_aliases"] == {
        "Bengaluru, India": ["Electronic City"],
        "Tokyo, Japan": ["Shibuya"],
    }

    # Paused India city causes all_paused in india preview cleanly.
    india_plan = client.get("/api/discovery/plan/preview?workflow_scope=india").json()
    assert india_plan["city_mode"] == "all_paused"
    assert india_plan["selected_cities"] == []
    assert india_plan["paused_cities"] == ["Bengaluru, India"]

    # Custom city + alias works in international preview and city matcher.
    intl_plan = client.get("/api/discovery/plan/preview?workflow_scope=international").json()
    assert intl_plan["selected_cities"] == ["Tokyo, Japan"]

    aliases = prefs["city_aliases"]
    assert matches_search_city(_cand("1", "ML", "Shibuya, Japan"), "Tokyo, Japan", custom_aliases=aliases)
    assert not matches_search_city(_cand("2", "ML", "Shibuya Street, Ohio, USA"), "Tokyo, Japan", custom_aliases=aliases)
    assert matches_search_city(_cand("3", "ML", "Electronic City, India"), "Bengaluru, India", custom_aliases=aliases)

    # Deleting profile removes geo overrides cleanly.
    client.delete("/api/profile")
    fresh = client.get("/api/profile").json()
    assert fresh["preferences"]["paused_search_cities"] == []
    assert fresh["preferences"]["city_aliases"] == {}


def test_s08_yield_weighted_city_and_source_rotation(client: TestClient) -> None:
    cities = ["Noida, India", "Pune, India", "Hyderabad, India", "Mumbai, India"]
    assert client.put("/api/profile", json={"preferences": {"search_cities": cities}}).status_code == 200

    class HitOnceAdapter:
        def __init__(self, target_loc: str, hit_loc: str) -> None:
            self.target_loc = target_loc
            self.hit_loc = hit_loc

        async def fetch_jobs(self, _, query):
            rows = []
            if self.target_loc in query.search_cities:
                rows = [_cand("m1", "Junior ML Engineer", self.hit_loc), _cand("m2", "Data Scientist", self.hit_loc)]
            return AdapterResult("freehire", "success", rows)

    with get_session_factory()() as db:
        # Pass 1 covers batch 0 (Noida, Pune, Hyderabad) with Pune getting 2 hits; pass 2 covers Mumbai.
        r1 = asyncio.run(
            run_discovery_orchestration(
                db,
                workflow_scope="india",
                source_keys=["freehire"],
                adapters_override={"freehire": HitOnceAdapter("Pune, India", "Pune, India")},
            )
        )
        assert r1["summary"]["rotation"]["selected_cities"] == ["Noida, India", "Pune, India", "Hyderabad, India"]
        r2 = asyncio.run(
            run_discovery_orchestration(
                db,
                workflow_scope="india",
                source_keys=["freehire"],
                adapters_override={"freehire": HitOnceAdapter("Mumbai, India", "Mumbai, India")},
            )
        )
        assert r2["summary"]["rotation"]["selected_cities"] == ["Mumbai, India"]

        # Boost jobsforce_india below freehire yield to inspect source ranking too.
        free_src = db.query(Source).filter_by(adapter_key="freehire").one()
        free_src.yield_count = 10
        jf_src = db.query(Source).filter_by(adapter_key="jobsforce_india").one()
        jf_src.yield_count = 1
        db.commit()

        plan = build_rotation_plan(db, workflow_scope="india", max_cities_per_batch=3)
        assert plan["yield_weighted"] is True
        # Both Pune and Mumbai had 2 hits each and sort cleanly before zero-hit cities.
        assert set(plan["selected_cities"][:2]) == {"Pune, India", "Mumbai, India"}
        assert plan["active_sources_planned"][0] == "freehire"


def test_ineligible_target_does_not_break_discovery_response(client: TestClient, monkeypatch) -> None:
    """Previously committed the jobs, then failed building the final summary."""
    class Restricted:
        async def fetch_jobs(self, _, query):
            job = _cand("restricted", "ML Engineer", "Mumbai, India")
            job.description_html_or_text = "Python. Minimum 5 years of experience required. Full time."
            return AdapterResult("freehire", "success", [job])

    monkeypatch.setattr("careeros.orchestrator.engine.build_adapter_registry", lambda: {"freehire": Restricted()})
    result = client.post("/api/discovery/run", json={"source_keys": ["freehire"]})
    assert result.status_code == 200
    summary = result.json()["summary"]["reconciliation"]
    assert summary["ineligible"] == summary["accounted_total"] == 1
    assert summary["disqualifier_breakdown"]
    assert client.get("/api/discovery/runs").json()[0]["summary"]["reconciliation"] == summary


def test_s09_discovery_funnel_reconciliation_accounts_all_outcomes(client: TestClient) -> None:
    client.put(
        "/api/profile",
        json={
            "city": "Mumbai",
            "country": "India",
            "authorized_countries": ["India"],
            "experience_months_verified": 6,
            "confirm": True,
            "skill_evidence": [
                {
                    "category": "employment",
                    "title": "Junior ML Engineer",
                    "organization": "Prior Co",
                    "duration_months": 6,
                    "skills": ["Python", "PyTorch", "SQL"],
                    "verified_by_user": True,
                }
            ],
        },
    )

    class MixedAdapter:
        async def fetch_jobs(self, _, query):
            expired = _cand("exp1", "Junior Data Scientist", "Mumbai, India", posted_days_ago=25)
            expired.expires_at = datetime.now(timezone.utc) - timedelta(days=2)
            analyst = _cand("an1", "Senior Reporting Analyst", "Mumbai, India")
            eligible = _cand("ok1", "Junior ML Engineer", "Mumbai, India")
            eligible.is_direct_ats = True
            dup1 = _cand("dup", "Junior Data Scientist", "Remote, India", raw_url_suffix="?utm_source=x")
            dup2 = _cand("dup2", "Junior Data Scientist", "Remote, India", raw_url_suffix="?utm_medium=y")
            dup2.employer_name = dup1.employer_name
            dup2.source_url = dup1.source_url.split("?")[0]
            dup2.apply_url = dup2.source_url
            invalid = RawJobCandidate("freehire", "", "", "", "", "BadCo", "Mumbai")
            return AdapterResult("freehire", "success", [expired, analyst, eligible, dup1, dup2, invalid])

    with get_session_factory()() as db:
        res = asyncio.run(
            run_discovery_orchestration(
                db,
                workflow_scope="india",
                source_keys=["freehire"],
                adapters_override={"freehire": MixedAdapter()},
            )
        )
        from careeros.agents.matching.engine import run_matching_for_active_profile

        run_matching_for_active_profile(db)
        rec = reconcile_task_run_funnel(db, res["task_run_id"])
        assert rec["raw_fetched"] == 6
        assert rec["invalid_rejected"] == 1
        assert rec["duplicates_merged"] == 1
        assert rec["unique_canonical_touched"] == 4
        assert rec["unassessed"] == 0
        assert rec["expired_or_stale"] >= 1
        assert rec["preset_excluded"] >= 1
        assert rec["eligible"] >= 1
        assert rec["accounted_total"] == rec["unique_canonical_touched"]

    runs = client.get("/api/discovery/runs?limit=5").json()
    assert runs[0]["summary"]["reconciliation"]["accounted_total"] == 4


def test_o02_non_credential_operational_backup_excludes_secrets(client: TestClient) -> None:
    set_feature_flags(daily_decision_brief=True, learning_loop=True, interview_brief=False)
    client.put(
        "/api/profile",
        json={
            "full_name": "Backup Audit Candidate",
            "preferences": {
                "search_cities": ["Mumbai, India", "Pune, India"],
                "paused_search_cities": ["Pune, India"],
                "city_aliases": {"Mumbai, India": ["Bombay"]},
            },
        },
    )

    with get_session_factory()() as db:
        ensure_default_sources(db)
        profile = get_or_create_active_profile(db)
        src = db.query(Source).filter_by(adapter_key="freehire").one()
        src.yield_count = 42
        src.last_error = "api_key=should-never-leak"
        cred_src = db.query(Source).filter_by(adapter_key="jooble").one()
        cred_src.status = "disabled"
        b = db.query(Budget).filter_by(scope="daily_provider_calls").first()
        if b is None:
            from careeros.orchestrator.ledger import ensure_ledger_scopes

            b = ensure_ledger_scopes(db)["daily_provider_calls"]
        b.used_calls = 17
        db.add(
            TaskRun(
                task_type="discovery_run",
                workflow_scope="india",
                status="running",
                summary_json={"total_new_canonical": 3},
            )
        )
        db.add(
            OAuthConnection(
                profile_id=profile.id,
                provider="google",
                service="gmail",
                account_email="private@example.invalid",
                scope_mode="gmail_metadata",
                scopes_json=["https://www.googleapis.com/auth/gmail.metadata"],
                status="connected",
                sync_paused=False,
                access_token_enc=encrypt_secret("secret-access-tok-999"),
                refresh_token_enc=encrypt_secret("secret-refresh-tok-888"),
                pkce_verifier_enc=encrypt_secret("secret-pkce-777"),
                state_token="secret-state-666",
            )
        )
        db.commit()
        log_audit_event(db, event_type="test_op", actor="user", action="verify", outcome="allowed")

        backup_meta = create_full_encrypted_backup(db)
        with open(backup_meta["path"], "rb") as fh:
            raw_zip = fh.read()

    bundle = read_full_encrypted_backup(raw_zip)
    serialized = str(bundle)
    for forbidden in ("secret-access-tok-999", "secret-refresh-tok-888", "secret-pkce-777", "secret-state-666", "should-never-leak"):
        assert forbidden not in serialized
    assert bundle["operational_state"]["credentials_excluded"] is True

    # Mutate live state before restoring and verify non-credential operational state recovers cleanly.
    set_feature_flags(daily_decision_brief=False, learning_loop=False, interview_brief=False)
    with get_session_factory()() as db:
        profile = get_or_create_active_profile(db)
        src = db.query(Source).filter_by(adapter_key="freehire").one()
        src.yield_count = 0
        src.config_json = {}
        b = db.query(Budget).filter_by(scope="daily_provider_calls").one()
        b.used_calls = 0
        db.query(TaskRun).delete()
        db.commit()

        restored = restore_full_encrypted_backup(db, raw_zip)
        assert restored["operational_restored"]["credentials_excluded"] is True
        restored_free = db.query(Source).filter_by(adapter_key="freehire").one()
        assert restored_free.yield_count == 42
        assert "should-never-leak" not in restored_free.last_error
        assert db.query(Source).filter_by(adapter_key="jooble").one().status == "disabled"
        assert db.query(Budget).filter_by(scope="daily_provider_calls").one().used_calls == 17
        tr = db.query(TaskRun).first()
        assert tr is not None and tr.status == "cancelled"
        assert db.query(AuditEvent).count() >= 1
        restored_oc = db.query(OAuthConnection).filter_by(profile_id=profile.id).one()
        assert restored_oc.status == "paused" and restored_oc.sync_paused is True and restored_oc.access_token_enc == ""

        ovr = get_geo_overrides(profile.id)
        assert ovr["paused_search_cities"] == ["Pune, India"]
        assert ovr["city_aliases"] == {"Mumbai, India": ["Bombay"]}
        assert get_feature_flags() == {
            "daily_decision_brief": True,
            "learning_loop": True,
            "interview_brief": False,
        }
