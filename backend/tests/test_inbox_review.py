"""No Google account is contacted. All exchanges, cursors and messages are synthetic."""

import logging
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from careeros.agents.applications.gmail_sync import sync_gmail_connection
from careeros.agents.applications.comms_interviews import record_inbound_communication
from careeros.agents.applications.engine import shortlist_job
from careeros.db.base import get_session_factory
from careeros.db.models import Communication, JobCanonical, OAuthConnection, utcnow
from careeros.main import _AccessPathFilter
from careeros.security.crypto import encrypt_secret
from careeros.services.google_oauth import (
    OAuthFlowError,
    complete_google_oauth_callback,
    start_google_oauth,
)
from careeros.services.profile_service import get_or_create_active_profile


def test_local_desktop_import_and_private_oauth_return(client, monkeypatch):
    from careeros.config import get_settings
    from careeros.services.google_oauth import google_client

    settings = get_settings()
    monkeypatch.setattr(settings, "careeros_auth_token", "test-auth" * 5)
    auth = {"Authorization": "Bearer " + settings.careeros_auth_token}
    headers = {**auth, "Content-Type": "application/octet-stream", "X-CareerOS-Client-Import": "desktop"}
    install = "/api/integrations/google/oauth/desktop-client"
    sample = {"client_id": "fake123.apps.googleusercontent.com", "client_secret": "fake-secret-value",
              "auth_uri": "https://invalid.example"}
    data = json.dumps({"installed": sample})
    assert client.post(install, content=data).status_code == 401
    assert client.post(install, content=data, headers=auth).status_code == 403
    bad = client.post(install, content=json.dumps({"web": sample}), headers=headers)
    assert bad.status_code == 400 and sample["client_secret"] not in bad.text
    assert client.post(install, content=data, headers=headers).json() == {"configured": True}
    assert client.post(install, content=data, headers=headers).status_code == 400
    assert sample["client_secret"] not in (settings.data_dir / ".google-client.enc").read_text()
    assert google_client() == (sample["client_id"], sample["client_secret"])
    start = client.post("/api/integrations/google/oauth/start",
                        json={"scope_mode": "gmail_metadata"}, headers=auth)
    assert start.json()["authorization_url"].startswith("https://accounts.google.com/")
    assert sample["client_secret"] not in start.text and "HttpOnly" in start.headers["set-cookie"]
    state = start.json()["state"]
    path = "/api/integrations/google/callback"
    assert client.get(path, params={"state": "other", "error": "access_denied"}).status_code == 401
    assert client.get("/api/integrations/google/oauth/status").status_code == 401
    response = client.get(path, params={"state": state, "error": "access_denied"})
    assert response.status_code == 403 and "declined" in response.text
    assert "already-used" in client.get(path, params={"state": state, "code": "again"}).text


def test_gmail_verification_refreshes_only_with_consent_and_does_not_read_mail(client, monkeypatch):
    from careeros.config import get_settings
    from careeros.services import google_oauth
    from careeros.agents.applications import gmail_sync
    import httpx

    monkeypatch.setattr(get_settings(), "google_client_id", "example.apps.googleusercontent.com")
    monkeypatch.setattr(gmail_sync, "validate_outbound_url", lambda url: url)
    calls = []
    with get_session_factory()() as db:
        profile = get_or_create_active_profile(db)
        conn = OAuthConnection(profile_id=profile.id, service="gmail", scope_mode="gmail_metadata",
                               status="connected", sync_paused=False, scopes_json=["gmail.metadata"],
                               refresh_token_enc=encrypt_secret("test-renewal"),
                               access_token_enc=encrypt_secret("old"),
                               token_expires_at=utcnow() - timedelta(minutes=1))
        db.add(conn)
        db.commit()
        cid = conn.id

    async def token_request(payload):
        calls.append("refresh")
        assert payload["grant_type"] == "refresh_token"
        return {"access_token": "replacement", "scope": "gmail.metadata", "expires_in": 3600}

    async def get_profile(self, url, params, headers):
        assert url == "https://gmail.googleapis.com/gmail/v1/users/me/profile"
        assert params == {"fields": "historyId"} and headers == {"Authorization": "Bearer replacement"}
        calls.append("marker")
        return httpx.Response(200, json={"historyId": "do-not-return"})

    monkeypatch.setattr(google_oauth, "_request_token", token_request)
    monkeypatch.setattr(httpx.AsyncClient, "get", get_profile)
    verify = "/api/integrations/google/gmail/verify"
    payload = {"connection_id": cid, "confirm_read": True}
    assert client.post(verify, json={"connection_id": cid}).status_code == 422
    assert not calls
    assert client.post(verify, json=payload).json() == {"verified": True}
    assert client.post(verify, json=payload).json() == {"verified": True}
    client.post(f"/api/integrations/google/oauth/{cid}/pause", json={"paused": True})
    assert client.post(verify, json=payload).status_code == 400
    assert calls == ["refresh", "marker", "marker"]
    with get_session_factory()() as db:
        assert not db.get(OAuthConnection, cid).history_id
        assert not db.query(Communication).count()


async def test_token_refresh_rejects_unrequested_permissions(isolated_env, monkeypatch):
    from careeros.config import get_settings
    from careeros.services import google_oauth

    monkeypatch.setattr(get_settings(), "google_client_id", "example.apps.googleusercontent.com")

    async def bad_refresh(_payload):
        return {"access_token": "never-stored", "scope": "gmail.send"}

    monkeypatch.setattr(google_oauth, "_request_token", bad_refresh)
    with get_session_factory()() as db:
        conn = OAuthConnection(profile_id=get_or_create_active_profile(db).id, service="gmail",
                               scope_mode="gmail_metadata", status="connected", sync_paused=False,
                               scopes_json=["gmail.metadata"], refresh_token_enc=encrypt_secret("test"),
                               token_expires_at=utcnow() - timedelta(minutes=1))
        db.add(conn)
        db.commit()
        with pytest.raises(OAuthFlowError, match="different access"):
            await google_oauth.refresh_google_access(db, conn)
        assert not conn.access_token_enc


def test_configured_callback_is_wired_and_log_drops_query(client):
    start = client.post("/api/integrations/google/oauth/start", json={"scope_mode": "gmail_metadata"}).json()
    uri = parse_qs(urlparse(start["authorization_url"]).query)["redirect_uri"][0]
    path = urlparse(uri).path
    assert client.get(path, params={"state": start["state"], "error": "access_denied"}).status_code == 403
    with get_session_factory()() as db:
        assert db.get(OAuthConnection, start["connection_id"]).status == "revoked"
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 1, "%s %s %s %s %s",
                            ("client", "GET", path + "?code=private&state=hidden", "1.1", 403), None)
    _AccessPathFilter().filter(rec)
    assert path in rec.getMessage() and "private" not in rec.getMessage() and "hidden" not in rec.getMessage()


def test_conflicting_sender_and_unsubmitted_status_are_protected(client):
    client.post("/api/profile/demo-seed")
    with get_session_factory()() as db:
        job = db.query(JobCanonical).filter_by(is_demo=True).first()
        job.official_apply_url = "https://careers.acme.example/open"
        app = shortlist_job(db, job.id)
        app.status = "prepared"
        db.commit()

        def inbound(sender, mid):
            return record_inbound_communication(
                db, subject=f"Interview invitation {job.employer_name} {job.requisition_id}",
                counterparty=sender, body_text="Schedule your interview",
                external_message_id=f"gmail:test:{mid}",
            )

        assert not inbound("jobs@acme.unrelated.example", 1).application_id
        assert not inbound('"jobs@acme.example" <spam@other.example>', 2).application_id
        assert inbound("jobs@acme.example", 3).application_id == app.id
        assert app.status == "prepared"
        app.status = "submitted"
        db.commit()
        inbound("jobs@acme.example", 4)
        assert app.status == "interview"


@pytest.mark.asyncio
async def test_callback_is_consumed_before_any_network_wait(client):
    factory = get_session_factory()
    with factory() as db:
        state = start_google_oauth(db, scope_mode="gmail_metadata")["state"]

        async def exchange(payload):
            with factory() as concurrent:
                with pytest.raises(OAuthFlowError, match="already-used"):
                    await complete_google_oauth_callback(
                        concurrent, state=state, code="repeat", _token_exchanger=exchange,
                    )
            return {"access_token": "fake-only"}

        result = await complete_google_oauth_callback(db, state=state, code="first", _token_exchanger=exchange)
        assert result.status == "connected"


@pytest.mark.asyncio
async def test_header_only_paginated_history_recovery_and_account_isolation(client):
    factory = get_session_factory()
    error = False
    calls = []
    mailbox = "one@example.invalid"

    async def fetch(url, params, token):
        calls.append(url)
        if url.endswith("/profile"):
            return 200, {"emailAddress": mailbox, "historyId": "10"}
        if url.endswith("/messages"):
            assert "q" not in params and params["labelIds"] == "INBOX"
            return 200, {"messages": [{"id": "first"}]}
        if url.endswith("/history"):
            assert params["startHistoryId"] == "10"
            if params.get("pageToken"):
                assert params["pageToken"] == "private-page"
                ids, extra = ["last"], {}
            else:
                ids, extra = ["second", "third"], {"nextPageToken": "private-page"}
            return 200, {"historyId": "20", **extra, "history": [
                {"messagesAdded": [{"message": {"id": mid}} for mid in ids]}
            ]}
        assert params["format"] == "metadata" and "Subject" in params["metadataHeaders"]
        if error:
            return 429, {}
        return 200, {"id": url.split("/")[-1], "snippet": "unread private preview",
                     "payload": {"headers": [{"name": "Subject", "value": "Interview invitation"}]}}

    def new_connection(db):
        conn = OAuthConnection(
            profile_id=get_or_create_active_profile(db).id, service="gmail", status="connected",
            scope_mode="gmail_metadata", access_token_enc=encrypt_secret("synthetic"),
        )
        db.add(conn)
        db.commit()
        return conn.id

    async def sync(db, cid):
        return await sync_gmail_connection(db, conn_id=cid, max_messages=1, _http_fetcher=fetch)

    with factory() as db:
        cid = new_connection(db)
        assert (await sync(db, cid))["history_id"] == "10"
        result = await sync(db, cid)
        assert result["more_pending"] and result["history_id"] == "10"
        assert "private-page" not in db.get(OAuthConnection, cid).sync_resume_enc
    with factory() as db:
        # A failed page must survive a new SQL session without skipping a message.
        error = True
        with pytest.raises(RuntimeError, match="429"):
            await sync(db, cid)
        assert db.get(OAuthConnection, cid).history_id == "10"
        error = False
        assert (await sync(db, cid))["more_pending"]
        final = await sync(db, cid)
        assert not final["more_pending"] and final["history_id"] == "20"
        assert db.query(Communication).count() == 4
        assert all("private preview" not in c.snippet for c in db.query(Communication))
        assert (await sync(db, new_connection(db)))["deduped"] == 1
        mailbox = "two@example.invalid"
        assert (await sync(db, new_connection(db)))["ingested"] == 1
        db.get(OAuthConnection, cid).token_expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
        before = len(calls)
        with pytest.raises(ValueError, match="expired"):
            await sync(db, cid)
        assert len(calls) == before
