"""Shared FastAPI dependencies including optional local token access control."""

from __future__ import annotations

import secrets
import hmac

from fastapi import Header, HTTPException, Request, status

from careeros.config import get_settings


GOOGLE_CALLBACKS = {"/api/integrations/google/callback", "/api/integrations/google/oauth/callback"}

# Keep the authenticated cloud board separate from private profile, OAuth,
# application, paid research and recovery operations. Match registered routes.
BOARD_ROUTES = {
    "GET": {
        "/api/system/status", "/api/system/health", "/api/jobs",
        "/api/discovery/sources", "/api/discovery/runs", "/api/discovery/budgets",
        "/api/discovery/plan/preview", "/api/discovery/inventory",
    },
    "POST": {
        "/api/discovery/run", "/api/discovery/runs/{run_id}/cancel",
        "/api/discovery/sources/{source_id}/status",
    },
}


def google_callback_proof(state: str, token: str) -> str:
    return hmac.digest(token.encode(), ("google-callback:" + state).encode(), "sha256").hex()


def verify_api_access(
    request: Request,
    authorization: str | None = Header(default=None),
    x_careeros_token: str | None = Header(default=None),
) -> None:
    """Enforce bearer/header token check whenever CAREEROS_AUTH_TOKEN is configured."""
    settings = get_settings()
    if settings.careeros_jobs_only:
        route = getattr(request.scope.get("route"), "path", "")
        if route not in BOARD_ROUTES.get(request.method, set()):
            raise HTTPException(403, "This workspace is restricted to public job discovery.")
    expected = settings.careeros_auth_token.strip()
    if not expected:
        return

    # A top-level OAuth return cannot attach a bearer header. Only the browser that
    # authenticated /start receives proof for this one pending, expiring PKCE state.
    if request.method == "GET" and request.url.path in GOOGLE_CALLBACKS:
        state = request.query_params.get("state", "")
        proof = request.cookies.get("careeros_google_return", "")
        if state and proof.isascii() and secrets.compare_digest(proof, google_callback_proof(state, expected)):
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
