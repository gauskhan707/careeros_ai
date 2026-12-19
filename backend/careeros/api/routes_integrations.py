"""Deliberate read-only previews and first-party Google OAuth PKCE + Gmail/Calendar sync routes."""

from __future__ import annotations

from datetime import timedelta
import json
import re
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from careeros.agents.applications.gmail_sync import (
    sync_calendar_connection,
    sync_gmail_connection,
    verify_gmail_access,
)
from careeros.api.deps import google_callback_proof, verify_api_access
from careeros.config import get_settings
from careeros.db.base import get_db
from careeros.db.models import utcnow
from careeros.security.sanitizer import sanitize_untrusted_text
from careeros.security.url_guard import safe_fetch_bytes, validate_link
from careeros.services.google_oauth import (
    OAuthFlowError,
    complete_google_oauth_callback,
    install_desktop_client,
    list_oauth_connections,
    revoke_oauth_connection,
    serialize_oauth_connection,
    set_oauth_pause,
    start_google_oauth,
)

router = APIRouter(
    prefix="/api/integrations", tags=["previews"], dependencies=[Depends(verify_api_access)]
)


def clean(value: Any, limit: int = 240) -> str:
    return sanitize_untrusted_text(str(value or ""), max_chars=limit).clean_text


async def read_json(client: httpx.AsyncClient, url: str, params: dict[str, Any], token: str = "") -> Any:
    try:
        code, _, body, _ = await safe_fetch_bytes(
            client,
            url,
            params=params,
            headers={"Authorization": f"Bearer {token}"} if token else None,
            max_hops=0,
            max_bytes=1024 * 1024,
        )
        if code != 200:
            raise HTTPException(502, f"Provider returned HTTP {code}")
        return json.loads(body)
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Cannot read integration response") from exc


class Portfolio(BaseModel):
    url: str = Field(max_length=200)


@router.post("/github")
async def github_preview(request: Portfolio) -> list[dict[str, Any]]:
    link = urlparse(request.url)
    username = link.path.strip("/")
    if (
        link.scheme != "https"
        or link.netloc != "github.com"
        or not re.fullmatch("[A-Za-z0-9-]{1,39}", username)
    ):
        raise HTTPException(422, "Provide a public profile URL such as https://github.com/username")
    async with httpx.AsyncClient(trust_env=False) as client:
        repos = await read_json(
            client,
            f"https://api.github.com/users/{username}/repos",
            {"type": "owner", "sort": "pushed", "per_page": 30},
        )
    return [
        {
            "title": clean(repo["name"]),
            "description": clean(repo.get("description"), 450),
            "evidence_url": validate_link(repo["html_url"]),
            "language": clean(repo.get("language")),
            "topics": [clean(t, 60) for t in repo.get("topics", [])[:10]],
            "updated": repo.get("pushed_at"),
        }
        for repo in repos
        if not repo.get("fork") and not repo.get("private") and not repo.get("archived")
    ]


class ReadConsent(BaseModel):
    confirm_read: Literal[True]


@router.post("/google/{service}")
async def google_preview(service: Literal["gmail", "calendar"], request: ReadConsent) -> list[dict[str, str]]:
    """Fetch only headers for recent job mail, or upcoming interview event summaries."""
    settings = get_settings()
    token = (
        settings.gmail_readonly_token if service == "gmail" else settings.calendar_readonly_token
    )
    if not token:
        raise HTTPException(409, "No separately authorized read-only token is configured")
    async with httpx.AsyncClient(trust_env=False) as client:
        if service == "calendar":
            start = utcnow()
            data = await read_json(
                client,
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                {
                    "timeMin": start.isoformat(),
                    "timeMax": (start + timedelta(days=30)).isoformat(),
                    "q": "interview",
                    "singleEvents": "true",
                    "maxResults": 10,
                    "fields": "items(summary,start)",
                },
                token,
            )
            return [
                {
                    "subject": clean(event.get("summary")),
                    "when": clean(event.get("start", {}).get("dateTime")),
                }
                for event in data.get("items", [])
            ]
        url = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
        data = await read_json(
            client,
            url,
            {
                "q": "newer_than:30d {subject:interview subject:application subject:recruiter}",
                "maxResults": 5,
            },
            token,
        )
        rows = []
        for message in data.get("messages", [])[:5]:
            if not re.fullmatch("[a-zA-Z0-9_-]+", message["id"]):
                continue
            item = await read_json(
                client,
                url + "/" + message["id"],
                {"format": "metadata", "fields": "threadId,payload(headers)"},
                token,
            )
            headers = {
                h["name"].lower(): clean(h.get("value"))
                for h in item.get("payload", {}).get("headers", [])
                if h["name"].lower() in {"subject", "from", "date"}
            }
            rows.append(
                {
                    "subject": headers.get("subject", ""),
                    "counterparty": headers.get("from", ""),
                    "when": headers.get("date", ""),
                    "external_thread_id": clean(item.get("threadId"), 160),
                }
            )
        return rows


class OAuthStartIn(BaseModel):
    scope_mode: Literal["gmail_metadata", "gmail_readonly", "calendar_readonly"]
    client_id_override: str = Field(default="", max_length=240)


class OAuthCallbackIn(BaseModel):
    state: str = Field(..., min_length=8, max_length=200)
    code: str = Field(default="", max_length=512)
    scope: str = Field(default="", max_length=500)
    error: str = Field(default="", max_length=200)
    account_email: str = Field(default="", max_length=240)


class OAuthPauseIn(BaseModel):
    paused: bool


class SyncRequestIn(BaseModel):
    connection_id: int
    max_messages: int = Field(default=25, ge=1, le=50)
    confirm_read: Literal[True]


@router.get("/google/oauth/status")
def oauth_status(db: Session = Depends(get_db)) -> dict[str, Any]:
    return list_oauth_connections(db)


@router.post("/google/oauth/desktop-client")
async def import_desktop_client(request: Request) -> dict[str, bool]:
    if (not request.client or request.client.host not in {"127.0.0.1", "::1", "testclient"}
            or request.headers.get("content-type") != "application/octet-stream"
            or request.headers.get("x-careeros-client-import") != "desktop"):
        raise HTTPException(403, "Use the local dashboard to import a Google Desktop client.")
    if int(request.headers.get("content-length", "0")) > 16_384:
        raise HTTPException(413, "Client file is too large.")
    try:
        install_desktop_client(await request.body())
    except OAuthFlowError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"configured": True}


@router.post("/google/oauth/start")
def oauth_start(payload: OAuthStartIn, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        start = start_google_oauth(
            db,
            scope_mode=payload.scope_mode,
            client_id_override=payload.client_id_override,
        )
        settings = get_settings()
        if settings.careeros_auth_token.strip():
            response.set_cookie(
                "careeros_google_return",
                google_callback_proof(start["state"], settings.careeros_auth_token.strip()),
                max_age=900, path="/api/integrations/google/", httponly=True, samesite="lax",
                secure=settings.google_redirect_uri.startswith("https://"),
            )
        return start
    except OAuthFlowError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/google/oauth/callback")
async def oauth_callback_post(payload: OAuthCallbackIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        conn = await complete_google_oauth_callback(
            db,
            state=payload.state,
            code=payload.code,
            granted_scopes=payload.scope,
            error=payload.error,
            account_email=payload.account_email,
        )
        return serialize_oauth_connection(conn)
    except OAuthFlowError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/google/callback")
@router.get("/google/oauth/callback")
async def oauth_callback_get(
    state: str = Query(default=""),
    code: str = Query(default=""),
    scope: str = Query(default=""),
    error: str = Query(default=""),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        await complete_google_oauth_callback(
            db, state=state, code=code, granted_scopes=scope, error=error
        )
        response = RedirectResponse("/?connected=google", status_code=303)
        response.delete_cookie("careeros_google_return", path="/api/integrations/google/")
        return response
    except OAuthFlowError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/google/oauth/{conn_id}/pause")
def oauth_pause(conn_id: int, payload: OAuthPauseIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return serialize_oauth_connection(
            set_oauth_pause(db, conn_id=conn_id, paused=payload.paused)
        )
    except OAuthFlowError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/google/oauth/{conn_id}/revoke")
async def oauth_revoke(conn_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return await revoke_oauth_connection(db, conn_id=conn_id, delete_record=False)
    except OAuthFlowError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/google/oauth/{conn_id}")
async def oauth_delete(conn_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return await revoke_oauth_connection(db, conn_id=conn_id, delete_record=True)
    except OAuthFlowError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/google/gmail/verify")
async def gmail_verify(payload: SyncRequestIn, db: Session = Depends(get_db)) -> dict[str, bool]:
    try:
        return await verify_gmail_access(db, payload.connection_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/google/gmail/sync")
async def gmail_sync(payload: SyncRequestIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return await sync_gmail_connection(
            db, conn_id=payload.connection_id, max_messages=payload.max_messages
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/google/calendar/sync")
async def calendar_sync(payload: SyncRequestIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return await sync_calendar_connection(db, conn_id=payload.connection_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
