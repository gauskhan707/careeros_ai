"""Bounded header-first Gmail sync and separate-consent read-only Google Calendar sync."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import Session

from careeros.agents.applications.comms_interviews import (
    record_inbound_communication,
    translate_to_ist,
)
from careeros.agents.applications.email_classifier import EMAIL_CATEGORIES, classify_email
from careeros.db.models import Application, Communication, Interview, OAuthConnection, utcnow
from careeros.security.crypto import decrypt_secret, encrypt_secret
from careeros.security.url_guard import validate_outbound_url
from careeros.services.google_oauth import refresh_google_access
from careeros.services.profile_service import get_or_create_active_profile
from careeros.security.sanitizer import sanitize_untrusted_text
from careeros.services.audit_service import log_audit_event

_GMAIL_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
_CALENDAR_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

_HIRING_SUBJECT_HINT_RE = re.compile(
    r"\b(application|applied|interview|assessment|coding|recruiter|hiring|offer|opportunity|role|requisition|thank you for applying|unfortunately|shortlist)\b",
    re.IGNORECASE,
)


def _decode_b64_body(payload: dict[str, Any]) -> str:
    data = payload.get("body", {}).get("data")
    if isinstance(data, str) and data:
        try:
            padded = data + "=" * ((4 - len(data) % 4) % 4)
            return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="replace")
        except Exception:
            return ""
    for part in payload.get("parts", []) or []:
        mime = str(part.get("mimeType") or "").lower()
        if mime.startswith("text/plain"):
            found = _decode_b64_body(part)
            if found:
                return found
    return ""


def _check_access(db: Session, conn: OAuthConnection, *, live: bool, allow_refresh: bool = False) -> None:
    profile = get_or_create_active_profile(db)
    if profile.id != conn.profile_id or (live and profile.source_mode == "sample_fixture"):
        raise ValueError("Connect Google only from your own active profile")
    if conn.status != "connected" or conn.sync_paused:
        raise ValueError("Google connection is paused or disconnected")
    expiry = conn.token_expires_at
    if not allow_refresh and expiry and expiry.replace(tzinfo=timezone.utc) <= utcnow():
        raise ValueError("Google authorization expired. Reconnect before syncing.")


async def _prepare_read(db: Session, conn: OAuthConnection, *, live: bool) -> None:
    _check_access(db, conn, live=live, allow_refresh=live)
    if live:
        await refresh_google_access(db, conn)
        _check_access(db, conn, live=True)


async def verify_gmail_access(db: Session, conn_id: int) -> dict[str, bool]:
    """Check only that Google returns a mailbox history marker. Never fetch a message."""
    conn = db.get(OAuthConnection, conn_id)
    if conn is None or conn.service != "gmail":
        raise ValueError("Gmail OAuth connection not found")
    await _prepare_read(db, conn, live=True)
    token = decrypt_secret(conn.access_token_enc)
    if not token:
        raise ValueError("Reconnect Google before testing Gmail.")
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=12) as client:
            response = await client.get(
                validate_outbound_url(f"{_GMAIL_BASE}/profile"),
                params={"fields": "historyId"}, headers={"Authorization": f"Bearer {token}"},
            )
            ok = response.status_code == 200 and bool(response.json().get("historyId"))
    except (ValueError, httpx.HTTPError, AttributeError) as exc:
        raise RuntimeError("Could not reach Gmail. Check your connection and try again.") from exc
    if not ok:
        raise RuntimeError(f"Gmail check failed (HTTP {response.status_code}). Check Gmail API access and sign in again.")
    db.refresh(conn)
    _check_access(db, conn, live=True)
    log_audit_event(db, event_type="gmail_connection_verified", actor="user",
                    action="verify_gmail_access", outcome="allowed", entity_type="oauth_connection",
                    entity_id=str(conn_id), details={"messages_read": 0})
    return {"verified": True}


async def sync_gmail_connection(
    db: Session,
    *,
    conn_id: int,
    max_messages: int = 25,
    _http_fetcher: Callable[[str, dict[str, Any], str], Awaitable[tuple[int, dict[str, Any]]]]
    | None = None,
) -> dict[str, Any]:
    """Perform bounded header-first incremental Gmail sync using stored historyId cursor."""
    conn = db.get(OAuthConnection, conn_id)
    if conn is None or conn.service != "gmail":
        raise ValueError("Gmail OAuth connection not found")
    if conn.status != "connected" or conn.sync_paused:
        raise ValueError("Gmail sync is paused, revoked, or not connected")

    await _prepare_read(db, conn, live=_http_fetcher is None)
    max_messages = max(1, min(max_messages, 50))
    token = decrypt_secret(conn.access_token_enc)
    if not token:
        raise ValueError("No access token available; reconnect Google OAuth")

    async def _fetch(url: str, params: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        db.refresh(conn)
        _check_access(db, conn, live=_http_fetcher is None)
        if _http_fetcher is not None:
            return await _http_fetcher(url, params, token)
        async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
            resp = await client.get(
                validate_outbound_url(url), params=params, headers={"Authorization": f"Bearer {token}"}
            )
            try:
                body = resp.json()
            except ValueError as exc:
                raise RuntimeError("Invalid Gmail response. Sync progress retained.") from exc
            return resp.status_code, body

    # Request one bounded page per user action. Never commit the mailbox high-water
    # mark while a page or a group of added messages is still outstanding.
    resume = json.loads(decrypt_secret(conn.sync_resume_enc)) if conn.sync_resume_enc else {}
    cursor_reset = False
    cursor = conn.history_id
    next_page = resume.get("page", "")
    message_ids = list(resume.get("pending", []))
    new_history_id = resume.get("high_water", "")
    read_full_supported = conn.scope_mode == "gmail_readonly"
    if not message_ids and cursor:
        params = {
            "startHistoryId": cursor, "historyTypes": "messageAdded", "maxResults": max_messages,
            "fields": "historyId,nextPageToken,history(messagesAdded(message(id,labelIds)))",
        }
        if not read_full_supported:
            params["labelId"] = "INBOX"
        if next_page:
            params["pageToken"] = next_page
        code, hdata = await _fetch(f"{_GMAIL_BASE}/history", params)
        if code in {404, 410}:
            cursor_reset = True
            cursor, next_page = "", ""
        elif code != 200 or not hdata.get("historyId"):
            raise RuntimeError(f"Gmail history unavailable (HTTP {code}). Cursor retained.")
        else:
            next_page = hdata.get("nextPageToken", "")
            new_history_id = str(hdata["historyId"])
            message_ids = list(dict.fromkeys(
                str(added["message"]["id"])
                for event in hdata.get("history", []) for added in event.get("messagesAdded", [])
                if not {"SENT", "DRAFT", "SPAM", "TRASH"}.intersection(added["message"].get("labelIds") or [])
            ))

    if not cursor:
        # Capture a baseline BEFORE listing so newly arriving messages will be seen next time.
        code, mailbox = await _fetch(f"{_GMAIL_BASE}/profile", {"fields": "emailAddress,historyId"})
        if code != 200 or not mailbox.get("historyId") or not mailbox.get("emailAddress"):
            raise RuntimeError(f"Cannot initialize Gmail history (HTTP {code})")
        new_history_id = str(mailbox["historyId"])
        conn.account_email = str(mailbox["emailAddress"]).strip().casefold()
        db.commit()
        params = {"maxResults": max_messages, "fields": "messages(id)"}
        if read_full_supported:
            params["q"] = (
                "-in:sent -in:drafts newer_than:30d {subject:application subject:interview subject:assessment "
                "subject:recruiter subject:offer subject:hiring subject:shortlisted}"
            )
        else:
            # Gmail metadata access forbids the q parameter.
            params["labelIds"] = "INBOX"
        code, ldata = await _fetch(f"{_GMAIL_BASE}/messages", params)
        if code != 200:
            raise RuntimeError(f"Gmail list error HTTP {code}")
        message_ids = [str(m["id"]) for m in ldata.get("messages", [])][:max_messages]

    # Old connections may predate collection of the account identity.
    if not conn.account_email:
        code, mailbox = await _fetch(f"{_GMAIL_BASE}/profile", {"fields": "emailAddress"})
        if code != 200 or not mailbox.get("emailAddress"):
            raise RuntimeError("Cannot verify Gmail account")
        conn.account_email = str(mailbox["emailAddress"]).strip().casefold()
        db.commit()
    account = hashlib.sha256(conn.account_email.casefold().encode()).hexdigest()[:24]
    prefix = f"gmail:{account}:"
    ingested = 0
    deduped = 0
    skipped_unmatched = 0
    batch = message_ids[:max_messages]
    for mid in batch:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", mid):
            continue
        existing = (
            db.query(Communication)
            .filter_by(profile_id=conn.profile_id, external_message_id=prefix + mid)
            .first()
        )
        if existing is not None:
            deduped += 1
            continue

        code, meta = await _fetch(
            f"{_GMAIL_BASE}/messages/{mid}",
            {"format": "metadata", "metadataHeaders": ["From", "Subject", "Date", "Message-ID"],
             "fields": "id,threadId,payload(headers)" + (",snippet" if read_full_supported else "")},
        )
        if code == 404:
            continue
        if code != 200 or meta.get("id") != mid or not meta.get("payload"):
            raise RuntimeError(f"Gmail headers unavailable (HTTP {code}). Cursor retained.")

        headers = {
            h.get("name", "").lower(): str(h.get("value") or "")
            for h in meta.get("payload", {}).get("headers", [])
        }
        subject = headers.get("subject", "")
        counterparty = headers.get("from", "")
        thread_id = str(meta.get("threadId") or "")
        snippet = sanitize_untrusted_text(str(meta.get("snippet") or ""), max_chars=500).clean_text if read_full_supported else ""

        is_candidate = bool(
            _HIRING_SUBJECT_HINT_RE.search(f"{subject} {counterparty} {snippet}")
            or any(
                ats in counterparty.lower()
                for ats in ("greenhouse", "lever.co", "ashby", "workable", "myworkday", "hackerrank", "codility")
            )
        )
        if not is_candidate:
            skipped_unmatched += 1
            continue
        body_text = snippet
        if read_full_supported:
            fcode, full_msg = await _fetch(f"{_GMAIL_BASE}/messages/{mid}", {
                "format": "full", "fields": "payload(mimeType,body/data,parts(mimeType,body/data,parts(mimeType,body/data)))",
            })
            if fcode not in {200, 404}:
                raise RuntimeError(f"Gmail message unavailable (HTTP {fcode}). Cursor retained.")
            if fcode == 200:
                extracted = _decode_b64_body(full_msg.get("payload", {}))
                if extracted.strip():
                    body_text = extracted

        if classify_email(subject=subject, body_text=body_text, sender=counterparty)["category"] == "unrelated_spam":
            skipped_unmatched += 1
            continue
        db.refresh(conn)
        _check_access(db, conn, live=_http_fetcher is None)
        record_inbound_communication(
            db,
            subject=subject,
            counterparty=counterparty,
            body_text=body_text or subject,
            external_thread_id=prefix + thread_id if thread_id else "",
            external_message_id=prefix + mid,
            snippet=snippet,
        )
        ingested += 1

    remaining = message_ids[max_messages:]
    db.refresh(conn)
    _check_access(db, conn, live=_http_fetcher is None)
    if remaining or next_page:
        conn.sync_resume_enc = encrypt_secret(json.dumps({
            "pending": remaining, "page": next_page, "high_water": new_history_id,
        }))
    else:
        conn.sync_resume_enc = ""
        conn.history_id = new_history_id
    conn.last_synced_at = utcnow()
    conn.error_message = ""
    db.commit()

    log_audit_event(
        db,
        event_type="gmail_sync",
        actor="worker",
        action="sync_gmail_connection",
        outcome="allowed",
        entity_type="oauth_connection",
        entity_id=str(conn.id),
        details={
            "fetched": len(batch),
            "ingested": ingested,
            "deduped": deduped,
            "cursor_reset": cursor_reset,
            "scope_mode": conn.scope_mode,
        },
    )
    return {
        "connection_id": conn.id,
        "scope_mode": conn.scope_mode,
        "cursor_reset": cursor_reset,
        "history_id": conn.history_id,
        "fetched": len(batch),
        "more_pending": bool(conn.sync_resume_enc),
        "ingested": ingested,
        "deduped": deduped,
        "skipped_unrelated": skipped_unmatched,
    }


async def sync_calendar_connection(
    db: Session,
    *,
    conn_id: int,
    _http_fetcher: Callable[[str, dict[str, Any], str], Awaitable[tuple[int, dict[str, Any]]]]
    | None = None,
) -> dict[str, Any]:
    """Read upcoming interviews from Calendar using separate read-only consent (never auto-accepts)."""
    conn = db.get(OAuthConnection, conn_id)
    if conn is None or conn.service != "calendar":
        raise ValueError("Calendar OAuth connection requires separate calendar.readonly authorization")
    if conn.status != "connected" or conn.sync_paused:
        raise ValueError("Calendar sync is paused, revoked, or not connected")

    await _prepare_read(db, conn, live=_http_fetcher is None)
    token = decrypt_secret(conn.access_token_enc)
    if not token:
        raise ValueError("Missing calendar read token")

    start = utcnow()
    params = {
        "timeMin": start.isoformat(),
        "timeMax": (start + timedelta(days=30)).isoformat(),
        "q": "interview",
        "showDeleted": "true",
        "singleEvents": "true",
        "maxResults": 20,
    }
    if _http_fetcher is not None:
        code, data = await _http_fetcher(_CALENDAR_EVENTS_URL, params, token)
    else:
        async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
            resp = await client.get(
                validate_outbound_url(_CALENDAR_EVENTS_URL),
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            code = resp.status_code
            if code == 403:
                try:
                    disabled = any(
                        detail.get("reason") == "SERVICE_DISABLED"
                        for detail in resp.json().get("error", {}).get("details", [])
                        if isinstance(detail, dict)
                    )
                except (ValueError, AttributeError, TypeError):
                    disabled = False
                if disabled:
                    raise RuntimeError(
                        "Calendar API is disabled in this Google Cloud project. "
                        "Keep Calendar paused or enable the API before syncing. Gmail is separate."
                    )
            data = resp.json() if code == 200 else {}
    if code != 200:
        raise RuntimeError(f"Calendar read returned HTTP {code}")

    db.refresh(conn)
    _check_access(db, conn, live=_http_fetcher is None)
    events: list[dict[str, Any]] = []
    updated_interviews = 0
    for ev in data.get("items", []) or []:
        ev_id = str(ev.get("id") or "")
        summary = sanitize_untrusted_text(str(ev.get("summary") or ""), max_chars=240).clean_text
        start_obj = ev.get("start") or {}
        dt_raw = str(start_obj.get("dateTime") or "")
        tz_name = str(start_obj.get("timeZone") or "UTC")
        status_ev = str(ev.get("status") or "confirmed")
        dt_utc: datetime | None = None
        ist_str = ""
        if dt_raw:
            try:
                parsed = datetime.fromisoformat(dt_raw.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=ZoneInfo(tz_name))
                dt_utc = parsed.astimezone(timezone.utc)
                ist_str = translate_to_ist(parsed)
            except Exception:
                dt_utc = None
        events.append(
            {
                "event_id": ev_id,
                "summary": summary,
                "start_raw": dt_raw,
                "source_timezone": tz_name,
                "scheduled_at_ist": ist_str,
                "calendar_status": status_ev,
                "auto_rsvp_performed": False,
            }
        )
        if ev_id:
            iv = db.query(Interview).join(Application, Application.id == Interview.application_id).filter(
                Interview.calendar_event_id == ev_id,
                Application.profile_id == conn.profile_id,
                Interview.is_practice.is_(False),
            ).first()
            if iv is not None and (dt_utc is not None or status_ev == "cancelled"):
                if dt_utc is not None:
                    iv.scheduled_at = dt_utc
                    iv.source_timezone = tz_name
                    iv.scheduled_at_ist = ist_str
                iv.invite_status = status_ev if status_ev in {"cancelled", "confirmed", "tentative"} else "unconfirmed"
                updated_interviews += 1

    conn.last_synced_at = utcnow()
    db.commit()
    return {
        "connection_id": conn.id,
        "supports_rsvp": False,
        "events_count": len(events),
        "updated_interviews": updated_interviews,
        "events": events,
    }


__all__ = ["EMAIL_CATEGORIES", "sync_gmail_connection", "sync_calendar_connection"]
