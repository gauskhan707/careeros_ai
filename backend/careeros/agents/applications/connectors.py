"""Typed ATS submission connectors, redirect/host validation, and explicit read-only ATS posture."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

from careeros.db.models import JobCanonical, utcnow
from careeros.security.approval_gate import ApprovalError
from careeros.security.url_guard import validate_link


class AmbiguousSubmissionError(RuntimeError):
    """Raised when a transport/timeout occurred after dispatch and external state is unknown."""


@dataclass(frozen=True)
class ConnectorDescriptor:
    key: str
    label: str
    supports_auto_submit: bool
    requires_manual_fallback: bool
    tenant_host: str
    notes: str


class BaseSubmissionConnector(Protocol):
    key: str
    dry_run_only: bool

    def dispatch(
        self,
        *,
        application_id: int,
        target_url: str,
        payload_hash: str,
        approval_id: int,
        dry_run: bool,
        screening_answers: dict[str, Any],
    ) -> dict[str, Any]: ...


class DryRunConnector:
    key = "dry_run"
    dry_run_only = True

    def dispatch(
        self,
        *,
        application_id: int,
        target_url: str,
        payload_hash: str,
        approval_id: int,
        dry_run: bool,
        screening_answers: dict[str, Any],
    ) -> dict[str, Any]:
        if not dry_run:
            raise ApprovalError("DryRunConnector refuses non-dry-run submission")
        return {
            "mode": "dry_run",
            "connector": self.key,
            "receipt_id": f"DRY-{secrets.token_hex(6).upper()}",
            "approval_id": approval_id,
            "application_id": application_id,
            "destination": target_url,
            "payload_hash": payload_hash,
            "external_side_effects": False,
            "timestamp": utcnow().isoformat(),
        }


class ManualFallbackConnector:
    """Explicit manual submission posture for Greenhouse, Lever, Ashby, Workable, Workday, etc."""

    def __init__(self, key: str = "manual_package") -> None:
        self.key = key
        self.dry_run_only = True

    def dispatch(
        self,
        *,
        application_id: int,
        target_url: str,
        payload_hash: str,
        approval_id: int,
        dry_run: bool,
        screening_answers: dict[str, Any],
    ) -> dict[str, Any]:
        raise ApprovalError(
            f"Connector '{self.key}' is read-only / requires manual handoff via official ATS link. "
            "No automated write or CAPTCHA/WAF bypass is permitted."
        )


def resolve_connector_descriptor(job: JobCanonical, mode: str = "dry_run") -> ConnectorDescriptor:
    url = job.official_apply_url or job.canonical_url or ""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if mode == "dry_run":
        return ConnectorDescriptor(
            key="dry_run",
            label="Deterministic Dry-Run Verifier",
            supports_auto_submit=False,
            requires_manual_fallback=False,
            tenant_host=host,
            notes="Validates package integrity, answers, and SHA-256 approval with zero side effects.",
        )
    if "greenhouse.io" in host:
        key = "greenhouse_readonly"
    elif "lever.co" in host:
        key = "lever_readonly"
    elif "ashbyhq.com" in host:
        key = "ashby_readonly"
    elif "workable.com" in host:
        key = "workable_readonly"
    elif "myworkdayjobs.com" in host:
        key = "workday_readonly"
    else:
        key = "manual_package"
    return ConnectorDescriptor(
        key=key,
        label=f"{key.replace('_', ' ').title()}",
        supports_auto_submit=False,
        requires_manual_fallback=True,
        tenant_host=host,
        notes="Read-only ATS board without employer write authorization; use manual package handoff.",
    )


def get_submission_connector(job: JobCanonical, mode: str) -> BaseSubmissionConnector:
    if mode == "dry_run":
        return DryRunConnector()
    desc = resolve_connector_descriptor(job, mode)
    return ManualFallbackConnector(key=desc.key)


def validate_submission_target(
    target_url: str,
    *,
    expected_host: str | None = None,
    observed_redirect_url: str | None = None,
) -> str:
    """Validate submission URL via SSRF guard and enforce strict host & scheme stability."""
    validate_link(target_url)
    parsed = urlparse(target_url)
    host = (parsed.hostname or "").lower()
    if expected_host and host != expected_host.lower():
        raise ApprovalError("Submission target host changed after verification")
    if observed_redirect_url:
        validate_link(observed_redirect_url)
        redir = urlparse(observed_redirect_url)
        if parsed.scheme == "https" and redir.scheme != "https":
            raise ApprovalError("Blocked HTTPS downgrade redirect prior to submission")
        if (redir.hostname or "").lower() != host:
            raise ApprovalError("Blocked cross-host redirect prior to submission")
    return host
