"""Bounded header-first Gmail sync and separate-consent read-only Google Calendar sync."""

from __future__ import annotations

import base64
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
from careeros.agents.applications.email_classifier import EMAIL_CATEGORIES
from careeros.db.models import Communication, Interview, OAuthConnection, utcnow
from careeros.security.crypto import decrypt_secret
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

    token = decrypt_secret(conn.access_token_enc)
    if not token:
        raise ValueError("No access token available; reconnect Google OAuth")

    async def _fetch(url: str, params: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        if _http_fetcher is not None:
            return await _http_fetcher(url, params, token)
        async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
            resp = await client.get(
                url, params=params, headers={"Authorization": f"Bearer {token}"}
            )
            try:
                body = resp.json()
            except ValueError:
                body = {}
            return resp.status_code, body

    cursor_reset = False
    message_ids: list[str] = []
    new_history_id = conn.history_id

    if conn.history_id:
        code, hdata = await _fetch(
            f"{_GMAIL_BASE}/history",
            {"startHistoryId": conn.history_id, "historyTypes": "messageAdded", "maxResults": max_messages},
        )
        if code in {404, 410}:
            cursor_reset = True
            conn.history_id = ""
            new_history_id = ""
        elif code == 200:
            new_history_id = str(hdata.get("historyId") or new_history_id)
            for h in hdata.get("history", []) or []:
                for added in h.get("messagesAdded", []) or []:
                    mid = str((added.get("message") or {}).get("id") or "")
                    if mid and mid not in message_ids:
                        message_ids.append(mid)
        else:
            conn.error_message = f"Gmail history error HTTP {code}"
            db.commit()
            raise RuntimeError(conn.error_message)

    if not conn.history_id or cursor_reset:
        code, ldata = await _fetch(
            f"{_GMAIL_BASE}/messages",
            {
                "q": "newer_than:30d -category:promotions -category:social",
                "maxResults": min(max_messages, 50),
            },
        )
        if code != 200:
            conn.error_message = f"Gmail list error HTTP {code}"
            db.commit()
            raise RuntimeError(conn.error_message)
        for m in (ldata.get("messages") or [])[:max_messages]:
            mid = str(m.get("id") or "")
            if mid and mid not in message_ids:
                message_ids.append(mid)

    ingested = 0
    deduped = 0
    skipped_unmatched = 0
    read_full_supported = conn.scope_mode == "gmail_readonly"

    for mid in message_ids[:max_messages]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", mid):
            continue
        existing = (
            db.query(Communication)
            .filter_by(profile_id=conn.profile_id, external_message_id=mid)
            .first()
        )
        if existing is not None:
            deduped += 1
            continue

        code, meta = await _fetch(
            f"{_GMAIL_BASE}/messages/{mid}",
            {"format": "metadata", "metadataHeaders": "From,Subject,Date,Message-ID"},
        )
        if code != 200:
            continue
        if meta.get("historyId") and not new_history_id:
            new_history_id = str(meta["historyId"])

        headers = {
            h.get("name", "").lower(): str(h.get("value") or "")
            for h in meta.get("payload", {}).get("headers", [])
        }
        subject = headers.get("subject", "")
        counterparty = headers.get("from", "")
        thread_id = str(meta.get("threadId") or "")
        snippet = sanitize_untrusted_text(str(meta.get("snippet") or ""), max_chars=500).clean_text

        is_candidate = bool(
            _HIRING_SUBJECT_HINT_RE.search(f"{subject} {counterparty} {snippet}")
            or any(
                ats in counterparty.lower()
                for ats in ("greenhouse", "lever.co", "ashby", "workable", "myworkday", "hackerrank", "codility")
            )
        )
        body_text = snippet
        if read_full_supported and is_candidate:
            fcode, full_msg = await _fetch(f"{_GMAIL_BASE}/messages/{mid}", {"format": "full"})
            if fcode == 200:
                extracted = _decode_b64_body(full_msg.get("payload", {}))
                if extracted.strip():
                    body_text = extracted

        comm = record_inbound_communication(
            db,
            subject=subject,
            counterparty=counterparty,
            body_text=body_text or subject,
            external_thread_id=thread_id,
            external_message_id=mid,
            snippet=snippet,
        )
        if comm.classification == "unrelated_spam" and comm.application_id is None:
            skipped_unmatched += 1
        else:
            ingested += 1

    conn.history_id = new_history_id or conn.history_id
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
            "fetched": len(message_ids),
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
        "fetched": len(message_ids),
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

    token = decrypt_secret(conn.access_token_enc)
    if not token:
        raise ValueError("Missing calendar read token")

    start = utcnow()
    params = {
        "timeMin": start.isoformat(),
        "timeMax": (start + timedelta(days=30)).isoformat(),
        "q": "interview",
        "singleEvents": "true",
        "maxResults": 20,
    }
    if _http_fetcher is not None:
        code, data = await _http_fetcher(_CALENDAR_EVENTS_URL, params, token)
    else:
        async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
            resp = await client.get(
                _CALENDAR_EVENTS_URL,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            code = resp.status_code
            data = resp.json() if code == 200 else {}
    if code != 200:
        raise RuntimeError(f"Calendar read returned HTTP {code}")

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
            iv = db.query(Interview).filter(Interview.calendar_event_id == ev_id).first()
            if iv is not None and dt_utc is not None:
                iv.scheduled_at = dt_utc
                iv.source_timezone = tz_name
                iv.scheduled_at_ist = ist_str
                iv.invite_status = "cancelled" if status_ev == "cancelled" else "confirmed"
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
