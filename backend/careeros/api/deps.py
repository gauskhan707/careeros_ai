"""Shared FastAPI dependencies including optional local token access control."""

from __future__ import annotations

import secrets

from fastapi import Header, HTTPException, status

from careeros.config import get_settings


def verify_api_access(
    authorization: str | None = Header(default=None),
    x_careeros_token: str | None = Header(default=None),
) -> None:
    """Enforce bearer/header token check whenever CAREEROS_AUTH_TOKEN is configured."""
    settings = get_settings()
    expected = settings.careeros_auth_token.strip()
    if not expected:
        return

    supplied = ""
    if x_careeros_token:
        supplied = x_careeros_token.strip()
    elif authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()

    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing CareerOS authentication token",
        )
