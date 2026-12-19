"""No Google account is contacted. All exchanges, cursors and messages are synthetic."""

import logging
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
