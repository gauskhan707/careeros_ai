"""Deliberate, read-only previews. No implicit profile edits or mailbox synchronization."""

from datetime import timedelta
import json
from typing import Literal
from urllib.parse import urlparse
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from careeros.api.deps import verify_api_access
from careeros.config import get_settings
from careeros.db.models import utcnow
from careeros.security.sanitizer import sanitize_untrusted_text
from careeros.security.url_guard import safe_fetch_bytes, validate_link

router = APIRouter(
    prefix="/api/integrations", tags=["previews"], dependencies=[Depends(verify_api_access)]
)


def clean(value, limit=240):
    return sanitize_untrusted_text(str(value or ""), max_chars=limit).clean_text


async def read_json(client, url, params, token=""):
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
async def github_preview(request: Portfolio):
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
async def google_preview(service: Literal["gmail", "calendar"], request: ReadConsent):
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
