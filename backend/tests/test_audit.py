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
    return RawJobCandidate("freehire","one","https://example.org/jobs/1","https://example.org/apply/1",
                            "Data Scientist","Example",**kwargs)


@pytest.mark.parametrize("location,restrictions,expected", [
    ("Remote Indiana",[], "unknown"),
    ("Remote",["Worldwide except India"],"country_restricted"),
    ("Remote",["India","Germany"],"global_remote_india_eligible"),
    ("Remote",["Asia"],"unknown"),
    ("Remote US",[], "country_restricted"),
])
def test_geo_boundaries(location,restrictions,expected):
    assert normalize_candidate(candidate(location_raw=location,location_restrictions=restrictions)).remote_scope==expected


def test_links_origin_and_no_false_verification(client):
    assert client.post("/api/profile/demo-seed",headers={"Origin":"https://example.org"}).status_code==403
    for bad in ("javascript:alert(1)","https://127.0.0.1/job","https://user@host.test"):
        assert not client.post("/api/discovery/inspect-url",json={"url":bad,"manual_description":"India"}).json()["ok"]
    assert not client.post("/api/discovery/inspect-url",json={"url":"https://www.linkedin.com/jobs/1"}).json()["ok"]
    result=client.post("/api/discovery/inspect-url",json={"url":"https://example.org/1","manual_description":"Expired. Job is closed"}).json()
    assert result["verification_status"]=="expired"
    assert client.get("/api/jobs").json()["total"]==0


async def test_bounded_fetch(monkeypatch):
    monkeypatch.setattr("careeros.security.url_guard.socket.getaddrinfo",lambda *args:[(0,0,0,0,("93.184.216.34",443))])
    for response in (httpx.Response(200,content=b"a"*101),httpx.Response(302,headers={"Location":"https://other.example.org/"})):
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:response)) as client:
            with pytest.raises(UnsafeURLError):
                await safe_fetch_bytes(client,"https://example.org",max_bytes=100)


async def test_concurrent_runs_and_bad_record(isolated_env):
    class Partial:
        async def fetch_jobs(self,client,query):
            await asyncio.sleep(0.05)
            unsafe=candidate()
            unsafe.apply_url="file:///private"
            return AdapterResult("freehire","success",[unsafe,candidate(location_raw="India")])
    async def run():
        with get_session_factory()() as db:
            return await run_discovery_orchestration(db,adapters_override={"freehire":Partial()})
    outcomes=await asyncio.gather(run(),run())
    assert {r["status"] for r in outcomes}=={"busy","partial"}
    with get_session_factory()() as db:
        assert db.query(JobCanonical).count()==1


def test_distinct_locations_and_dates():
    a=normalize_candidate(candidate(location_raw="Chennai", requisition_id="X"))
    b=normalize_candidate(candidate(location_raw="Kolkata", requisition_id="X"))
    assert a.dedup_fingerprint != b.dedup_fingerprint
    assert normalize_candidate(candidate(expires_at=utcnow()-timedelta(days=1),is_direct_ats=True)).verification_status=="expired"


def test_resume_overlap_and_draft(client):
    from careeros.services.resume_parser import parse_resume_facts
    parsed=parse_resume_facts("## Experience\nAnalyst | International Co\nJan 2024 - Jun 2024\nScientist | Lab | Mar 2024 - Jul 2024\n## Projects\nResearch | Jan 2020 - Jul 2024\nSkills: Python, SQL")
    assert parsed["experience_months_employment_only"]==7
    assert len(parsed["employment"])==2
    assert "SQL" in parsed["skills"]
    client.put("/api/profile",json={"full_name":"Private Example","confirm":True})
    assert client.post("/api/profile/demo-seed").status_code==409
    assert client.put("/api/profile",json={"full_name":"Draft"}).json()["confirmed_by_user_at"] is None
    assert client.post("/api/ops/restore",json={"snapshot":{}}).status_code==400
    assert client.get("/api/profile").json()["full_name"]=="Draft"


def test_revisions_approval_and_erase(client):
    from pathlib import Path
    from careeros.db.models import Artifact
    from careeros.config import get_settings
    client.post("/api/profile/demo-seed")
    jid=client.get("/api/jobs").json()["items"][0]["id"]
    app=client.post("/api/applications/shortlist",json={"job_canonical_id":jid}).json()["id"]
    url=f"/api/applications/{app}"
    assert client.post(url+"/approval-request",json={}).status_code==400
    assert client.patch(url+"/status",json={"status":"approved"}).status_code==400
    for _ in range(2):
        assert client.post(url+"/prepare").status_code==200
    with get_session_factory()() as db:
        files=[Path(a.file_path) for a in db.query(Artifact).order_by(Artifact.id)]
    assert len(set(files))==6 and all(f.exists() for f in files)
    assert client.post(url+"/answers",json={"answers":{"current_ctc":" "}}).status_code!=200
    client.post(url+"/answers",json={"answers":{"current_ctc":"Review privately"}})
    aid=client.post(url+"/approval-request",json={}).json()["approval_id"]
    assert client.post(f"/api/discovery/sources/approvals/{aid}/decide?approve=true").status_code==403
    client.post(f"/api/applications/approvals/{aid}/decide",json={"approve":True})
    files[-1].write_bytes(b"modified")
    assert client.post(url+"/submit",json={"approval_id":aid}).status_code==403
    client.delete("/api/profile")
    assert not list(get_settings().exports_dir.iterdir())


def test_integration_previews_are_read_only(client,monkeypatch):
    from careeros.config import get_settings
    from careeros.api import routes_integrations as mod
    async def fake(client,url,params,token=""):
        if "github" in url:
            return [{"name":"sample","html_url":"https://github.com/example/sample"},{"fork":True}]
        if "calendar" in url:
            return {"items":[{"summary":"Interview","start":{"dateTime":"2026-12-17"}}]}
        if url.endswith("/messages"):
            return {"messages":[{"id":"abc"}]}
        return {"payload":{"headers":[{"name":"Subject","value":"<b>Application</b>"}]}}
    monkeypatch.setattr(mod,"read_json",fake)
    for key in ("gmail_readonly_token","calendar_readonly_token"):
        monkeypatch.setattr(get_settings(),key,"test")
    assert client.post("/api/integrations/github",json={"url":"https://github.com.example.org/x"}).status_code==422
    assert len(client.post("/api/integrations/github",json={"url":"https://github.com/example"}).json())==1
    for service,title in [("gmail","Application"),("calendar","Interview")]:
        url="/api/integrations/google/"+service
        assert client.post(url,json={"confirm_read":False}).status_code==422
        assert client.post(url,json={"confirm_read":True}).json()[0]["subject"]==title
    assert not client.get("/api/profile").json()["skill_evidence"]
    assert not client.get("/api/applications/communications").json()
