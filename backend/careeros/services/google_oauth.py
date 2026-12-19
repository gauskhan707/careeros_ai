"""First-party desktop Google OAuth Authorization Code + PKCE lifecycle and token management."""

from __future__ import annotations

import base64
import hashlib
import secrets
from datetime import timedelta, timezone
from typing import Any, Awaitable, Callable
from urllib.parse import urlencode

import httpx
from sqlalchemy import update
from sqlalchemy.orm import Session

from careeros.config import get_settings
from careeros.db.models import OAuthConnection, utcnow
from careeros.security.crypto import decrypt_secret, encrypt_secret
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
    rows = (
        db.query(OAuthConnection)
        .filter(OAuthConnection.profile_id == profile.id)
        .order_by(OAuthConnection.id.desc())
        .all()
    )
    return {
        "google_client_configured": bool(settings.google_client_id.strip()),
        "redirect_uri": settings.google_redirect_uri,
        "scope_options": SCOPE_MODES,
        "connections": [serialize_oauth_connection(r) for r in rows],
    }


def start_google_oauth(
    db: Session,
    *,
    scope_mode: str,
    client_id_override: str = "",
) -> dict[str, Any]:
    if scope_mode not in SCOPE_MODES:
        raise OAuthFlowError(f"Unsupported OAuth scope mode: {scope_mode}")

    settings = get_settings()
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

    client_id = client_id_override.strip() or settings.google_client_id.strip()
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
    token_payload = {
        "grant_type": "authorization_code",
        "code": code.strip(),
        "redirect_uri": settings.google_redirect_uri,
        "code_verifier": verifier,
        "client_id": settings.google_client_id.strip(),
    }
    if settings.google_client_secret.strip():
        token_payload["client_secret"] = settings.google_client_secret.strip()

    if _token_exchanger is not None:
        token_data = await _token_exchanger(token_payload)
    else:
        if not settings.google_client_id.strip():
            raise OAuthFlowError(
                "GOOGLE_CLIENT_ID is not configured on this server; configure OAuth client credentials first"
            )
        async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data=token_payload)
            if resp.status_code != 200:
                raise OAuthFlowError(f"OAuth token exchange failed with HTTP {resp.status_code}")
            token_data = resp.json()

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
        elif get_settings().google_client_id.strip():
            try:
                async with httpx.AsyncClient(trust_env=False, timeout=8.0) as client:
                    r = await client.post(GOOGLE_REVOKE_URL, data={"token": token_to_revoke})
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
