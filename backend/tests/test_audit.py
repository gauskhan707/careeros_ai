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
