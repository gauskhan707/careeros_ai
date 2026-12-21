"""First-party desktop Google OAuth Authorization Code + PKCE lifecycle and token management."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from datetime import timedelta, timezone
from typing import Any, Awaitable, Callable
from urllib.parse import urlencode

import httpx
from sqlalchemy import func, update
from sqlalchemy.orm import Session

from careeros.config import get_settings
from careeros.db.models import AuditEvent, OAuthConnection, utcnow
from careeros.security.crypto import decrypt_secret, encrypt_secret
from careeros.security.url_guard import validate_outbound_url
from careeros.services.audit_service import log_audit_event
from careeros.services.profile_service import get_or_create_active_profile

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"

SCOPE_MODES: dict[str, dict[str, Any]] = {
    "gmail_metadata": {
        "service": "gmail",
        "scopes": ["https://www.googleapis.com/auth/gmail.metadata"],
        "tradeoff_note": (
            "Minimum header-only scope (Subject, From, Date, Thread-Id). Protects full message bodies, "
            "though classification accuracy is higher when gmail.readonly is explicitly chosen."
        ),
    },
    "gmail_readonly": {
        "service": "gmail",
        "scopes": ["https://www.googleapis.com/auth/gmail.readonly"],
        "tradeoff_note": (
            "Read-only Gmail scope required for body snippets, requisition IDs, and interview logistics. "
            "Never grants send, modify, compose, or delete permissions."
        ),
    },
    "calendar_readonly": {
        "service": "calendar",
        "scopes": ["https://www.googleapis.com/auth/calendar.readonly"],
        "tradeoff_note": (
            "Separate read-only Google Calendar scope for upcoming interview verification and reschedules. "
            "Never auto-accepts invitations or writes calendar events."
        ),
    },
}

_STATE_TTL_MINUTES = 15


class OAuthFlowError(ValueError):
    """Raised when OAuth state, PKCE, scope, or token exchange validation fails."""


def google_client() -> tuple[str, str]:
    """Use deployment settings first, otherwise the locally imported Desktop client."""
    settings = get_settings()
    if settings.google_client_id.strip():
        return settings.google_client_id.strip(), settings.google_client_secret.strip()
    file = settings.data_dir / ".google-client.enc"
    if not file.exists():
        return "", ""
    try:
        data = json.loads(decrypt_secret(file.read_text(encoding="ascii")))
        return data["client_id"], data["client_secret"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise OAuthFlowError("Unable to unlock the local Google client. Check the backup key.") from exc


def install_desktop_client(raw: bytes) -> None:
    """Only retain the two credential fields. Never use URLs supplied by an uploaded file."""
    if not 0 < len(raw) <= 16_384:
        raise OAuthFlowError("Choose a Google Desktop client JSON file under 16 KiB.")
    try:
        data = json.loads(raw.decode("utf-8-sig"))["installed"]
        client_id, secret = data["client_id"], data["client_secret"]
        if not (isinstance(client_id, str) and isinstance(secret, str)
                and re.fullmatch(r"[A-Za-z0-9_-]{5,180}\.apps\.googleusercontent\.com", client_id)
                and re.fullmatch(r"[A-Za-z0-9_-]{8,256}", secret)):
            raise ValueError
    except (TypeError, KeyError, ValueError, RecursionError):
        raise OAuthFlowError("Choose the JSON for a Desktop app from Google Auth Platform.") from None
    settings = get_settings()
    if settings.google_client_id.strip() or settings.careeros_env == "production":
        raise OAuthFlowError("Google client configuration is managed by this installation.")
    sealed = encrypt_secret(json.dumps({"client_id": client_id, "client_secret": secret}))
    try:
        with (settings.data_dir / ".google-client.enc").open("x", encoding="ascii") as out:
            out.write(sealed)
    except FileExistsError:
        raise OAuthFlowError("A client is already installed. Existing connections were preserved.") from None


async def _request_token(payload: dict[str, str]) -> dict[str, Any]:
    try:
        url = validate_outbound_url(GOOGLE_TOKEN_URL)
        async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
            resp = await client.post(url, data=payload)
            data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise OAuthFlowError("Google sign-in is unavailable. Try again later.") from exc
    if not isinstance(data, dict):
        raise OAuthFlowError("Unexpected token response from Google.")
    if resp.status_code != 200:
        if data.get("error") == "invalid_grant":
            raise OAuthFlowError("Google authorization expired or was revoked. Reconnect to Google.")
        raise OAuthFlowError(f"Google token request failed (HTTP {resp.status_code}).")
    return data


async def refresh_google_access(db: Session, conn: OAuthConnection, *, verify_renewal: bool = False) -> None:
    """Refresh only while an explicit read is pending. Do not restart a paused connection."""
    if (conn.status != "connected" or conn.sync_paused
            or conn.profile_id != get_or_create_active_profile(db).id):
        raise OAuthFlowError("Google connection is paused or disconnected.")
    if not verify_renewal and (
        not conn.token_expires_at or conn.token_expires_at.replace(tzinfo=timezone.utc) > utcnow() + timedelta(seconds=60)
    ):
        return
    client_id, secret = google_client()
    token = decrypt_secret(conn.refresh_token_enc)
    if not token or not client_id:
        raise OAuthFlowError("Google authorization expired. Reconnect before syncing.")
    request = {"client_id": client_id, "grant_type": "refresh_token", "refresh_token": token}
    if secret:
        request["client_secret"] = secret
    old_cipher = conn.refresh_token_enc
    data = await _request_token(request)
    db.refresh(conn)
    if (conn.status != "connected" or conn.sync_paused or conn.refresh_token_enc != old_cipher
            or conn.profile_id != get_or_create_active_profile(db).id):
        raise OAuthFlowError("Google connection changed during refresh.")
    if data.get("scope") and set(data["scope"].split()) != set(conn.scopes_json):
        raise OAuthFlowError("Google returned different access permissions. Reconnect to continue.")
    if not isinstance(data.get("access_token"), str) or not data["access_token"].strip():
        raise OAuthFlowError("Missing refreshed Google token.")
    conn.token_expires_at = utcnow() + timedelta(seconds=int(data.get("expires_in") or 3600))
    conn.access_token_enc = encrypt_secret(data["access_token"])
    if data.get("refresh_token"):
        conn.refresh_token_enc = encrypt_secret(data["refresh_token"])
    db.commit()
    log_audit_event(db, event_type="oauth_renewed", actor="worker",
                    action="refresh_google_access", outcome="allowed",
                    entity_type="oauth_connection", entity_id=str(conn.id),
                    details={"service": conn.service, "scope_mode": conn.scope_mode})


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 code_verifier and S256 code_challenge."""
    raw = secrets.token_urlsafe(48)
    verifier = raw[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def serialize_oauth_connection(conn: OAuthConnection) -> dict[str, Any]:
    """Mask all secrets and expose safe operational state only."""
    return {
        "id": conn.id,
        "provider": conn.provider,
        "service": conn.service,
        "account_email": conn.account_email,
        "scope_mode": conn.scope_mode,
        "scopes": conn.scopes_json,
        "status": conn.status,
        "sync_paused": conn.sync_paused,
        "history_id": conn.history_id,
        "more_pending": bool(conn.sync_resume_enc),
        "has_access_token": bool(conn.access_token_enc),
        "has_refresh_token": bool(conn.refresh_token_enc),
        "token_expires_at": conn.token_expires_at,
        "last_synced_at": conn.last_synced_at,
        "error_message": conn.error_message,
        "created_at": conn.created_at,
        "updated_at": conn.updated_at,
    }


def list_oauth_connections(db: Session) -> dict[str, Any]:
    profile = get_or_create_active_profile(db)
    settings = get_settings()
    hosted = settings.careeros_env == "production"
    client_id, secret = google_client()
    configured = bool(client_id and (not hosted or (secret and settings.google_redirect_uri.startswith("https://"))))
    rows = (
        db.query(OAuthConnection)
        .filter(OAuthConnection.profile_id == profile.id)
        .order_by(OAuthConnection.id.desc())
        .all()
    )
    if not rows:
        return {
            "google_client_configured": configured,
            "web_client_required": hosted,
            "redirect_uri": settings.google_redirect_uri,
            "scope_options": SCOPE_MODES,
            "connections": [],
        }
    # Use successful reads as evidence. A completed login by itself only proves consent.
    recent_ids = db.query(func.max(AuditEvent.id)).filter(
        AuditEvent.entity_type == "oauth_connection",
        AuditEvent.entity_id.in_([str(row.id) for row in rows]),
        AuditEvent.event_type.in_(("gmail_connection_verified", "gmail_sync", "oauth_renewed")),
        AuditEvent.outcome == "allowed",
    ).group_by(AuditEvent.entity_id, AuditEvent.event_type)
    latest = {(event.entity_id, event.event_type): event for event in
              db.query(AuditEvent).filter(AuditEvent.id.in_(recent_ids))}
    connections = []
    for row in rows:
        def recent(kind: str, connection=row):
            event = latest.get((str(connection.id), kind))
            # SQLite may recycle the id of a deleted connection.
            if (event and connection.status == "connected" and not connection.sync_paused
                    and event.created_at.replace(tzinfo=timezone.utc) >= connection.created_at.replace(tzinfo=timezone.utc)):
                return event
            return None

        verified = recent("gmail_connection_verified")
        renewed = recent("oauth_renewed")
        synced = recent("gmail_sync")
        counts = {
            name: value for name, value in ((synced.details_json if synced else {}) or {}).items()
            if name in {"fetched", "ingested", "deduped"} and type(value) is int and value >= 0
        }
        connections.append({
            **serialize_oauth_connection(row),
            "last_verified_at": verified.created_at.replace(tzinfo=timezone.utc) if verified else None,
            "last_renewed_at": renewed.created_at.replace(tzinfo=timezone.utc) if renewed else None,
            "last_sync_counts": counts if len(counts) == 3 else None,
            "last_synced_at": row.last_synced_at.replace(tzinfo=timezone.utc) if row.last_synced_at else None,
        })
    return {
        "google_client_configured": configured,
        "web_client_required": hosted,
        "redirect_uri": settings.google_redirect_uri,
        "scope_options": SCOPE_MODES,
        "connections": connections,
    }


def start_google_oauth(
    db: Session,
    *,
    scope_mode: str,
    client_id_override: str = "",
) -> dict[str, Any]:
    if scope_mode not in SCOPE_MODES:
        raise OAuthFlowError(f"Unsupported OAuth scope mode: {scope_mode}")
    client_id, client_secret = google_client()
    if client_id_override.strip() and client_id_override.strip() != client_id:
        raise OAuthFlowError("Use the locally configured OAuth client.")

    settings = get_settings()
    if settings.careeros_env == "production" and (
        not client_id or not client_secret or not settings.google_redirect_uri.startswith("https://")
    ):
        raise OAuthFlowError("Configure a Google Web application client and HTTPS callback first.")
    spec = SCOPE_MODES[scope_mode]
    profile = get_or_create_active_profile(db)
    verifier, challenge = generate_pkce_pair()
    state = secrets.token_urlsafe(32)

    conn = OAuthConnection(
        profile_id=profile.id,
        provider="google",
        service=spec["service"],
        scope_mode=scope_mode,
        scopes_json=list(spec["scopes"]),
        state_token=state,
        pkce_verifier_enc=encrypt_secret(verifier),
        status="pending",
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)

    params = {
        "client_id": client_id or "CONFIGURE_GOOGLE_CLIENT_ID",
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(spec["scopes"]),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    auth_url = f"{GOOGLE_AUTH_URL}?{urlencode(params)}"
    log_audit_event(
        db,
        event_type="oauth_started",
        actor="user",
        action="start_google_oauth",
        outcome="allowed",
        entity_type="oauth_connection",
        entity_id=str(conn.id),
        details={"service": spec["service"], "scope_mode": scope_mode},
    )
    return {
        "connection_id": conn.id,
        "service": spec["service"],
        "scope_mode": scope_mode,
        "scopes": spec["scopes"],
        "tradeoff_note": spec["tradeoff_note"],
        "state": state,
        "code_challenge": challenge,
        "authorization_url": auth_url,
        "requires_live_credentials": not bool(client_id),
    }


async def complete_google_oauth_callback(
    db: Session,
    *,
    state: str,
    code: str = "",
    granted_scopes: str = "",
    error: str = "",
    account_email: str = "",
    _token_exchanger: Callable[[dict[str, str]], Awaitable[dict[str, Any]]] | None = None,
) -> OAuthConnection:
    if not state.strip():
        raise OAuthFlowError("Missing OAuth CSRF state parameter")

    conn = (
        db.query(OAuthConnection)
        .filter(OAuthConnection.state_token == state.strip(), OAuthConnection.status == "pending")
        .first()
    )
    if conn is None:
        raise OAuthFlowError("Invalid, expired, or already-used OAuth state")
    if conn.profile_id != get_or_create_active_profile(db).id:
        raise OAuthFlowError("OAuth profile changed")

    # Claim before awaiting the token endpoint. Concurrent callbacks must never exchange twice.
    verifier = decrypt_secret(conn.pkce_verifier_enc)
    claim = db.execute(
        update(OAuthConnection)
        .where(
            OAuthConnection.id == conn.id, OAuthConnection.state_token == state.strip(),
            OAuthConnection.status == "pending",
        )
        .values(status="authorization_required", state_token="", pkce_verifier_enc="", sync_paused=True)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise OAuthFlowError("Invalid, expired, or already-used OAuth state")
    db.commit()
    if error:
        conn.status = "revoked"
        db.commit()
        raise OAuthFlowError("Google authorization declined. Start a new connection to retry.")

    created = conn.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if utcnow() - created > timedelta(minutes=_STATE_TTL_MINUTES):
        conn.status = "revoked"
        conn.state_token = ""
        conn.pkce_verifier_enc = ""
        conn.error_message = "OAuth state expired"
        db.commit()
        raise OAuthFlowError("OAuth state expired; restart authorization")

    if not code.strip():
        raise OAuthFlowError("Missing authorization code")

    requested = set(conn.scopes_json or [])
    if granted_scopes.strip():
        granted = set(granted_scopes.strip().split())
        disallowed_writes = {
            s
            for s in granted
            if any(bad in s.lower() for bad in ("gmail.send", "gmail.modify", "gmail.compose", "calendar.events"))
        }
        if disallowed_writes or not granted.issubset(requested):
            conn.status = "revoked"
            conn.state_token = ""
            conn.pkce_verifier_enc = ""
            conn.error_message = "Scope mismatch or unauthorized write scope rejected"
            db.commit()
            raise OAuthFlowError(
                f"Unauthorized or mismatched scopes granted: {sorted(granted)} vs requested {sorted(requested)}"
            )

    if not verifier:
        raise OAuthFlowError("Missing PKCE verifier")

    settings = get_settings()
    client_id, client_secret = google_client()
    token_payload = {
        "grant_type": "authorization_code",
        "code": code.strip(),
        "redirect_uri": settings.google_redirect_uri,
        "code_verifier": verifier,
        "client_id": client_id,
    }
    if client_secret:
        token_payload["client_secret"] = client_secret

    if _token_exchanger is not None:
        token_data = await _token_exchanger(token_payload)
    else:
        if not client_id:
            raise OAuthFlowError(
                "GOOGLE_CLIENT_ID is not configured on this server; configure OAuth client credentials first"
            )
        token_data = await _request_token(token_payload)

    access_token = str(token_data.get("access_token") or "").strip()
    if not access_token:
        raise OAuthFlowError("OAuth token response missing access_token")

    refresh_token = str(token_data.get("refresh_token") or "").strip()
    expires_in = int(token_data.get("expires_in") or 3600)
    resp_scope = str(token_data.get("scope") or "").strip()
    if resp_scope:
        resp_scopes = set(resp_scope.split())
        if not resp_scopes.issubset(requested):
            raise OAuthFlowError("Token response contained unrequested scopes")

    db.refresh(conn)
    if conn.status != "authorization_required":
        raise OAuthFlowError("OAuth connection is no longer active")
    conn.access_token_enc = encrypt_secret(access_token)
    if refresh_token:
        conn.refresh_token_enc = encrypt_secret(refresh_token)
    conn.token_expires_at = utcnow() + timedelta(seconds=expires_in)
    conn.account_email = account_email or str(token_data.get("email") or conn.account_email or "")
    conn.state_token = ""
    conn.pkce_verifier_enc = ""
    conn.status = "connected"
    conn.sync_paused = False
    conn.error_message = ""
    db.commit()
    db.refresh(conn)

    log_audit_event(
        db,
        event_type="oauth_connected",
        actor="user",
        action="complete_google_oauth_callback",
        outcome="allowed",
        entity_type="oauth_connection",
        entity_id=str(conn.id),
        details={"service": conn.service, "scope_mode": conn.scope_mode},
    )
    return conn


def set_oauth_pause(db: Session, *, conn_id: int, paused: bool) -> OAuthConnection:
    profile = get_or_create_active_profile(db)
    conn = db.get(OAuthConnection, conn_id)
    if conn is None or conn.profile_id != profile.id:
        raise OAuthFlowError("OAuth connection not found")
    if conn.status not in {"paused", "connected"} or not conn.access_token_enc:
        raise OAuthFlowError("Sign in to Google before resuming this connection")
    conn.sync_paused = paused
    conn.status = "paused" if paused else "connected"
    db.commit()
    db.refresh(conn)
    return conn


async def revoke_oauth_connection(
    db: Session,
    *,
    conn_id: int,
    delete_record: bool = False,
    _remote_revoker: Callable[[str], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    profile = get_or_create_active_profile(db)
    conn = db.get(OAuthConnection, conn_id)
    if conn is None or conn.profile_id != profile.id:
        raise OAuthFlowError("OAuth connection not found")

    token_to_revoke = ""
    try:
        token_to_revoke = decrypt_secret(conn.refresh_token_enc) or decrypt_secret(
            conn.access_token_enc
        )
    except ValueError:
        token_to_revoke = ""

    remote_revoked = False
    if token_to_revoke:
        if _remote_revoker is not None:
            await _remote_revoker(token_to_revoke)
            remote_revoked = True
        elif google_client()[0]:
            try:
                async with httpx.AsyncClient(trust_env=False, timeout=8.0) as client:
                    r = await client.post(validate_outbound_url(GOOGLE_REVOKE_URL), data={"token": token_to_revoke})
                    remote_revoked = r.status_code == 200
            except Exception:
                remote_revoked = False

    cid = conn.id
    if delete_record:
        db.delete(conn)
    else:
        conn.access_token_enc = ""
        conn.refresh_token_enc = ""
        conn.pkce_verifier_enc = ""
        conn.state_token = ""
        conn.history_id = ""
        conn.sync_resume_enc = ""
        conn.sync_paused = True
        conn.status = "revoked"
        conn.token_expires_at = None
    db.commit()
    log_audit_event(
        db,
        event_type="oauth_revoked",
        actor="user",
        action="revoke_oauth_connection",
        outcome="allowed",
        entity_type="oauth_connection",
        entity_id=str(cid),
        details={"deleted": delete_record, "remote_revoked": remote_revoked},
    )
    return {"connection_id": cid, "revoked": True, "deleted": delete_record, "remote_revoked": remote_revoked}
