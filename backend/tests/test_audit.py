"""Independent regressions using isolated databases and synthetic inputs."""

import asyncio
from datetime import timedelta
import httpx
import pytest
from careeros.agents.discovery.base import AdapterResult
from careeros.agents.discovery.normalizer import RawJobCandidate, normalize_candidate
from careeros.db.base import get_session_factory
from careeros.db.models import JobCanonical, utcnow
from careeros.orchestrator.engine import run_discovery_orchestration
from careeros.security.url_guard import UnsafeURLError, safe_fetch_bytes


def candidate(**kwargs):
    return RawJobCandidate(
        "freehire",
        "one",
        "https://example.org/jobs/1",
        "https://example.org/apply/1",
        "Data Scientist",
        "Example",
        **kwargs,
    )


@pytest.mark.parametrize(
    "location,restrictions,expected",
    [
        ("Remote Indiana", [], "unknown"),
        ("Remote", ["Worldwide except India"], "country_restricted"),
        ("Remote", ["India", "Germany"], "global_remote_india_eligible"),
        ("Remote", ["Asia"], "unknown"),
        ("Remote US", [], "country_restricted"),
    ],
)
def test_geo_boundaries(location, restrictions, expected):
    assert (
        normalize_candidate(
            candidate(location_raw=location, location_restrictions=restrictions)
        ).remote_scope
        == expected
    )


def test_links_origin_and_no_false_verification(client):
    assert (
        client.post("/api/profile/demo-seed", headers={"Origin": "https://example.org"}).status_code
        == 403
    )
    for bad in ("javascript:alert(1)", "https://127.0.0.1/job", "https://user@host.test"):
        assert not client.post(
            "/api/discovery/inspect-url", json={"url": bad, "manual_description": "India"}
        ).json()["ok"]
    assert not client.post(
        "/api/discovery/inspect-url", json={"url": "https://www.linkedin.com/jobs/1"}
    ).json()["ok"]
    result = client.post(
        "/api/discovery/inspect-url",
        json={"url": "https://example.org/1", "manual_description": "Expired. Job is closed"},
    ).json()
    assert result["verification_status"] == "expired"
    assert client.get("/api/jobs").json()["total"] == 0


async def test_bounded_fetch(monkeypatch):
    monkeypatch.setattr(
        "careeros.security.url_guard.socket.getaddrinfo",
        lambda *args: [(0, 0, 0, 0, ("93.184.216.34", 443))],
    )
    for response in (
        httpx.Response(200, content=b"a" * 101),
        httpx.Response(302, headers={"Location": "https://other.example.org/"}),
    ):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: response)) as client:
            with pytest.raises(UnsafeURLError):
                await safe_fetch_bytes(client, "https://example.org", max_bytes=100)


async def test_concurrent_runs_and_bad_record(isolated_env):
    class Partial:
        async def fetch_jobs(self, client, query):
            await asyncio.sleep(0.05)
            unsafe = candidate()
            unsafe.apply_url = "file:///private"
            return AdapterResult("freehire", "success", [unsafe, candidate(location_raw="India")])

    async def run():
        with get_session_factory()() as db:
            return await run_discovery_orchestration(db, adapters_override={"freehire": Partial()})

    outcomes = await asyncio.gather(run(), run())
    assert {r["status"] for r in outcomes} == {"busy", "partial"}
    with get_session_factory()() as db:
        assert db.query(JobCanonical).count() == 1


def test_distinct_locations_and_dates():
    a = normalize_candidate(candidate(location_raw="Chennai", requisition_id="X"))
    b = normalize_candidate(candidate(location_raw="Kolkata", requisition_id="X"))
    assert a.dedup_fingerprint != b.dedup_fingerprint
    assert (
        normalize_candidate(
            candidate(expires_at=utcnow() - timedelta(days=1), is_direct_ats=True)
        ).verification_status
        == "expired"
    )


def test_resume_overlap_and_draft(client):
    from careeros.services.resume_parser import parse_resume_facts

    parsed = parse_resume_facts(
        "## Experience\nAnalyst | International Co\nJan 2024 - Jun 2024\nScientist | Lab | Mar 2024 - Jul 2024\n## Projects\nResearch | Jan 2020 - Jul 2024\nSkills: Python, SQL"
    )
    assert parsed["experience_months_employment_only"] == 7
    assert len(parsed["employment"]) == 2
    assert "SQL" in parsed["skills"]
    client.put("/api/profile", json={"full_name": "Private Example", "confirm": True})
    assert client.post("/api/profile/demo-seed").status_code == 409
    assert (
        client.put("/api/profile", json={"full_name": "Draft"}).json()["confirmed_by_user_at"]
        is None
    )
    assert client.post("/api/ops/restore", json={"snapshot": {}}).status_code == 400
    assert client.get("/api/profile").json()["full_name"] == "Draft"


def test_revisions_approval_and_erase(client):
    from pathlib import Path
    from careeros.db.models import Artifact
    from careeros.config import get_settings

    client.post("/api/profile/demo-seed")
    jid = client.get("/api/jobs").json()["items"][0]["id"]
    app = client.post("/api/applications/shortlist", json={"job_canonical_id": jid}).json()["id"]
    url = f"/api/applications/{app}"
    assert client.post(url + "/approval-request", json={}).status_code == 400
    assert client.patch(url + "/status", json={"status": "approved"}).status_code == 400
    for _ in range(2):
        assert client.post(url + "/prepare").status_code == 200
    with get_session_factory()() as db:
        files = [Path(a.file_path) for a in db.query(Artifact).order_by(Artifact.id)]
    assert len(set(files)) == 6 and all(f.exists() for f in files)
    assert client.post(url + "/answers", json={"answers": {"current_ctc": " "}}).status_code != 200
    client.post(url + "/answers", json={"answers": {"current_ctc": "Review privately"}})
    aid = client.post(url + "/approval-request", json={}).json()["approval_id"]
    assert (
        client.post(f"/api/discovery/sources/approvals/{aid}/decide?approve=true").status_code
        == 403
    )
    client.post(f"/api/applications/approvals/{aid}/decide", json={"approve": True})
    files[-1].write_bytes(b"modified")
    assert client.post(url + "/submit", json={"approval_id": aid}).status_code == 403
    client.delete("/api/profile")
    assert not list(get_settings().exports_dir.iterdir())


def test_integration_previews_are_read_only(client, monkeypatch):
    from careeros.config import get_settings
    from careeros.api import routes_integrations as mod

    async def fake(client, url, params, token=""):
        if "github" in url:
            return [
                {"name": "sample", "html_url": "https://github.com/example/sample"},
                {"fork": True},
            ]
        if "calendar" in url:
            return {"items": [{"summary": "Interview", "start": {"dateTime": "2026-12-17"}}]}
        if url.endswith("/messages"):
            return {"messages": [{"id": "abc"}]}
        return {"payload": {"headers": [{"name": "Subject", "value": "<b>Application</b>"}]}}

    monkeypatch.setattr(mod, "read_json", fake)
    for key in ("gmail_readonly_token", "calendar_readonly_token"):
        monkeypatch.setattr(get_settings(), key, "test")
    assert (
        client.post(
            "/api/integrations/github", json={"url": "https://github.com.example.org/x"}
        ).status_code
        == 422
    )
    assert (
        len(
            client.post(
                "/api/integrations/github", json={"url": "https://github.com/example"}
            ).json()
        )
        == 1
    )
    for service, title in [("gmail", "Application"), ("calendar", "Interview")]:
        url = "/api/integrations/google/" + service
        assert client.post(url, json={"confirm_read": False}).status_code == 422
        assert client.post(url, json={"confirm_read": True}).json()[0]["subject"] == title
    assert not client.get("/api/profile").json()["skill_evidence"]
    assert not client.get("/api/applications/communications").json()


def test_watchlist_requires_bound_approval(client):
    from careeros.agents.discovery.workers import active_boards, discover_new_sources_quarantined
    from careeros.db.models import Source

    for url in [
        "https://jobs.lever.co.example.org/evil",
        "https://jobs.lever.co/../evil",
        "https://jobs.lever.co/name%2fpath",
    ]:
        assert client.post("/api/discovery/boards", json={"url": url}).status_code == 422
    with get_session_factory()() as db:
        rows = discover_new_sources_quarantined(
            db, [candidate(description_html_or_text="Join https://jobs.lever.co/new-lab/one")]
        )
        assert rows == ["https://jobs.lever.co/new-lab"]
        assert active_boards(db.query(Source).all()) == {}
        sid = db.query(Source).filter_by(category="watchlist").one().id
    path = f"/api/discovery/sources/{sid}/status"
    assert client.post(path, json={"action": "enable"}).status_code == 403
    aid = client.post(path, json={"action": "approve_quarantined"}).json()["approval_id"]
    assert (
        client.post(f"/api/discovery/sources/approvals/{aid}/decide?approve=true").status_code
        == 200
    )
    assert (
        client.post(path, json={"action": "approve_quarantined", "approval_id": aid}).status_code
        == 200
    )
    with get_session_factory()() as db:
        assert active_boards(db.query(Source).all()) == {"lever": ["new-lab"]}


def test_employment_ceiling_requires_confirmed_facts(client):
    row = {"title": "Research", "category": "project", "duration_months": 48}
    body = {"confirm": True, "experience_months_verified": 6, "skill_evidence": [row]}
    assert client.put("/api/profile", json=body).status_code == 422
    row.update(category="employment", start_date="2024-01", end_date="2024-04")
    body["skill_evidence"].append(row.copy())
    assert client.put("/api/profile", json=body).status_code == 422
    body["experience_months_verified"] = 4
    assert client.put("/api/profile", json=body).status_code == 200


async def test_scheduler_installs_recovery_and_stops(isolated_env, monkeypatch):
    from careeros.orchestrator import scheduler
    from careeros.config import get_settings

    event = asyncio.Event()

    async def capture():
        event.set()

    monkeypatch.setattr(scheduler, "_recover", capture)
    monkeypatch.setattr(get_settings(), "careeros_scheduler_enabled", True)
    monkeypatch.setattr(get_settings(), "careeros_incremental_enabled", True)
    try:
        assert scheduler.start_scheduler_if_enabled()
        await asyncio.wait_for(event.wait(), 2)
        status = scheduler.scheduler_runtime_status()
        assert {"daily_careeros_discovery", "briefing_check", "incremental"} <= set(status["jobs"])
        assert status["next_run_time"].endswith("+05:30")
    finally:
        scheduler.stop_scheduler()
        await asyncio.sleep(0)
    assert not scheduler.scheduler_runtime_status()["scheduler_running"]


@pytest.mark.parametrize(
    "text,bounds",
    [
        ("3 yrs - 6 years", (3, 6, False)),
        ("0–1 yr", (0, 1, False)),
        ("Up to 2 years", (None, 2, False)),
        ("Minimum 5 years. Bonus skills include SQL. 1-2 years Git.", (5, None, True)),
        ("Experience 2-4 years required", (2, 4, True)),
        ("ML Engineer | 4–7+ YOE", (4, 7, True)),
        ("2+ YOE in Python", (2, None, True)),
        ("0-2+ years of experience", (0, 2, True)),
    ],
)
def test_experience_local_context(text, bounds):
    from careeros.agents.discovery.normalizer import extract_experience_bounds

    assert extract_experience_bounds(text) == bounds


async def test_direct_posting_detail_is_part_of_eligibility(monkeypatch):
    import json
    from careeros.agents.discovery import adapters
    from careeros.agents.discovery.base import DiscoveryQuery

    async def public(_client, url, **kwargs):
        if url.endswith("/postings"):
            payload = {
                "content": [
                    {
                        "id": "123",
                        "name": "Data Analyst",
                        "location": {"country": "in", "city": "Pune"},
                    }
                ]
            }
        else:
            assert url == "https://api.smartrecruiters.com/v1/companies/test/postings/123"
            payload = {
                "jobAd": {"sections": {"qualifications": {"text": "Minimum 5 years required"}}}
            }
        return 200, url, json.dumps(payload).encode(), {}

    monkeypatch.setattr(adapters, "safe_fetch_bytes", public)
    query = DiscoveryQuery(["Data Analyst"], ats_boards_override={"smartrecruiters": ["test"]})
    result = await adapters.SmartRecruitersDirectAdapter().fetch_jobs(None, query)
    assert result.status == "success"
    assert normalize_candidate(result.candidates[0]).experience_min_years == 5


def test_timezone_and_scheduler_settings(client):
    posting = normalize_candidate(
        candidate(
            location_raw="Remote worldwide",
            description_html_or_text="Must accommodate U.S. working hours.",
        )
    )
    assert posting.remote_scope == "timezone_restricted"
    payload = {
        "enabled": False,
        "discovery": "05:30",
        "briefing": "08:45",
        "missed": "skip_until_next_window",
    }
    assert client.put("/api/ops/scheduler", json=payload).status_code == 200
    pref = client.get("/api/profile").json()["preferences"]
    assert pref["cron_discovery"] == "30 5 * * *" and pref["cron_briefing"] == "45 8 * * *"
    assert (
        client.put("/api/ops/scheduler", json={**payload, "discovery": "25:00"}).status_code == 422
    )
    assert client.get("/api/ops/scheduler").json()["requests_today"] == 0


def test_authenticated_archive_restore_and_bad_input(client):
    from pathlib import Path

    client.put("/api/profile", json={"full_name": "Private Archive", "confirm": True})
    path = Path(client.post("/api/ops/backup").json()["path"])
    payload = path.read_bytes()
    from zipfile import ZipFile

    with ZipFile(path) as arc:
        assert b"Private Archive" not in arc.read("snapshot.fernet")
    client.put("/api/profile", json={"full_name": "Changed"})

    def restore(raw):
        return client.post("/api/ops/restore-archive", files={"file": ("backup.zip", raw)})

    assert restore(b"invalid").status_code == 400
    assert client.get("/api/profile").json()["full_name"] == "Changed"
    assert restore(payload).status_code == 200
    result = client.get("/api/profile").json()
    assert result["full_name"] == "Private Archive" and not result["confirmed_by_user_at"]


def test_one_application_per_employer_requisition(client):
    client.post("/api/profile/demo-seed")
    with get_session_factory()() as db:
        first, second = db.query(JobCanonical).order_by(JobCanonical.id).limit(2).all()
        second.employer_name = first.employer_name
        second.requisition_id = first.requisition_id
        db.commit()
        assert first.requisition_id
        ids = first.id, second.id

    def shortlist(i):
        return client.post("/api/applications/shortlist", json={"job_canonical_id": i})

    assert shortlist(ids[0]).status_code == 200
    assert shortlist(ids[1]).status_code == 409
    assert len(client.get("/api/applications").json()) == 1


def test_all_nine_tiers_and_related_toggle(client):
    client.post("/api/profile/demo-seed")
    with get_session_factory()() as db:
        for tier in reversed(range(1, 10)):
            db.add(
                JobCanonical(
                    canonical_title="Junior Data Scientist",
                    normalized_role_family="data_scientist",
                    employer_name="Role Filter",
                    canonical_url=f"https://example.org/ds/{tier}",
                    official_apply_url=f"https://example.org/ds/{tier}",
                    dedup_fingerprint=f"filter-ds-{tier}",
                    geo_tier=tier,
                    employment_type="full_time",
                    verification_status="probably_open",
                )
            )
            db.add(
                JobCanonical(
                    canonical_title="Junior Data Analyst",
                    normalized_role_family="data_analyst",
                    employer_name="Analyst Excluded",
                    canonical_url=f"https://example.org/da/{tier}",
                    official_apply_url=f"https://example.org/da/{tier}",
                    dedup_fingerprint=f"filter-da-{tier}",
                    geo_tier=tier,
                    employment_type="full_time",
                    verification_status="probably_open",
                )
            )
        db.add(
            JobCanonical(
                canonical_title="Creative Survey",
                normalized_role_family="other",
                employer_name="Role Filter",
                canonical_url="https://example.org/s",
                official_apply_url="https://example.org/s",
                dedup_fingerprint="filter-s",
                geo_tier=1,
            )
        )
        db.commit()
    path = "/api/jobs?q=Role%20Filter"
    assert client.get(path).json()["total"] == 10
    filtered = client.get(path + "&target_only=true").json()
    assert [r["geo_tier"] for r in filtered["items"]] == list(range(1, 10))
    # Default DS/ML preset excludes Analyst until explicitly opted in
    assert client.get("/api/jobs?q=Analyst%20Excluded&target_only=true").json()["total"] == 0
    client.put("/api/profile", json={"preferences": {"related_roles": ["Data Analyst"]}})
    assert client.get("/api/jobs?q=Analyst%20Excluded&target_only=true").json()["total"] == 9
