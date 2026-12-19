import httpx
import pytest

from careeros.agents.discovery import india_shortlist


@pytest.mark.asyncio
async def test_one_request_per_board_and_rejects_foreign_hosts(monkeypatch):
    calls = []

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(india_shortlist.asyncio, "sleep", no_wait)

    def respond(request):
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [
                        {
                            "url": "https://www.naukri.com/job-listings-data-scientist",
                            "title": "Data Scientist",
                        },
                        {"url": "https://127.0.0.1/fake", "title": "Impostor"},
                    ]
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        results = await india_shortlist.search_shortlist(
            client, "test-token", "Data Scientist", "Mumbai"
        )

    assert len(calls) == len(results) == 16
    assert sum(len(row["leads"]) for row in results) == 1
    assert [row["name"] for row in results if row["leads"]] == ["Naukri"]
    assert all("Mumbai" in req.url.params["q"] for req in calls)
    assert all(req.url.host == "api.search.brave.com" for req in calls)


def test_search_without_key_is_disabled(client):
    result = client.post(
        "/api/discovery/india-shortlist/search",
        json={"role": "Data Scientist", "location": "India"},
    )
    assert result.status_code == 503


def test_preview_approval_executes_once_with_same_query(client, monkeypatch):
    from careeros.agents.discovery import india_shortlist
    from careeros.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "brave_search_api_key", "test-only-token")
    monkeypatch.setattr(settings, "careeros_brave_max_cost_per_request_usd", 0.001)
    monkeypatch.setattr(settings, "careeros_max_monthly_usd_budget", 1.0)
    calls = []

    async def fake_search(_http, _key, role, location):
        calls.append((role, location))
        return [{"name": "Test-only", "status": "ok", "leads": []}]

    monkeypatch.setattr(india_shortlist, "search_shortlist", fake_search)
    url = "/api/discovery/india-shortlist/search"
    request = {"role": "Data Scientist", "location": "Noida"}
    preview = client.post(url, json=request)
    assert preview.status_code == 200
    assert preview.json()["request_count"] == 16
    assert preview.json()["maximum_usd"] == pytest.approx(0.016)
    assert calls == []

    request["approval_id"] = preview.json()["approval_id"]
    wrong_city = client.post(url, json={**request, "location": "Pune"})
    assert wrong_city.status_code == 403
    assert calls == []

    result = client.post(url, json=request)
    assert result.status_code == 200
    assert calls == [("Data Scientist", "Noida")]
    assert client.post(url, json=request).status_code == 403
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_tavily_uses_basic_search_per_board_without_retries(monkeypatch):
    import json

    requests = []

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(india_shortlist.asyncio, "sleep", no_wait)

    def respond(request):
        assert request.method == "POST"
        assert request.url.host == "api.tavily.com"
        assert request.headers.get("Authorization") == "Bearer test-only"
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://www.naukri.com/job-listings-data-scientist",
                        "title": "Data Scientist",
                        "content": "Pune",
                    },
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        results = await india_shortlist.search_tavily(client, "test-only", "Data Scientist", "Pune")

    assert len(requests) == len(results) == 16
    assert all(req["search_depth"] == "basic" and not req["auto_parameters"] for req in requests)
    assert requests[3]["include_domains"] == ["naukri.com"]
    assert "include_domains" not in requests[-1]
    assert [row["name"] for row in results if row["leads"]] == ["Naukri"]


def test_free_tavily_is_preferred_and_not_fallback(client, monkeypatch):
    from careeros.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "tavily_api_key", "test-only")
    monkeypatch.setattr(settings, "brave_search_api_key", "also-test-only")
    monkeypatch.setattr(settings, "careeros_brave_max_cost_per_request_usd", 1.0)
    monkeypatch.setattr(settings, "careeros_max_monthly_usd_budget", 0.0)
    calls = []

    async def fake_tavily(_http, _key, role, city):
        calls.append((role, city))
        return []

    monkeypatch.setattr(india_shortlist, "search_tavily", fake_tavily)
    url = "/api/discovery/india-shortlist/search"
    body = {"role": "Data Scientist", "location": "Pune"}
    preview = client.post(url, json=body)
    assert preview.status_code == 200
    approval = preview.json()
    assert approval["provider"] == "Tavily"
    assert approval["credits"] == 16
    assert approval["maximum_usd"] == 0
    assert not calls
    result = client.post(url, json={**body, "approval_id": approval["approval_id"]})
    assert result.status_code == 200
    assert calls == [("Data Scientist", "Pune")]
