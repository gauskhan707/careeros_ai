"""Deterministic cryptographic approval gate enforced outside agent prompts."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from careeros.db.models import Approval, AuditEvent, utcnow
from careeros.security.redaction import redact_structure


class ApprovalError(ValueError):
    """Raised when an external action lacks a valid, matching, unconsumed approval."""


def compute_payload_hash(
    *,
    action_type: str,
    target_destination: str,
    artifact_hashes: dict[str, str] | None = None,
    screening_answers: dict[str, Any] | None = None,
    dry_run: bool = True,
    extra: dict[str, Any] | None = None,
) -> str:
    """Compute canonical SHA-256 hash binding exact destination, artifacts, answers, and mode."""
    canonical = {
        "action_type": action_type,
        "target_destination": target_destination.strip(),
        "artifact_hashes": dict(sorted((artifact_hashes or {}).items())),
        "screening_answers": screening_answers or {},
        "dry_run": bool(dry_run),
        "extra": extra or {},
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _record_gate_audit(
    db: Session,
    *,
    action: str,
    outcome: str,
    entity_id: str,
    details: dict[str, Any],
) -> None:
    db.add(
        AuditEvent(
            event_type="approval_gate",
            actor="auth_gate",
            entity_type="approval",
            entity_id=entity_id,
            action=action,
            outcome=outcome,
            details_json=redact_structure(details),
        )
    )


def create_approval_request(
    db: Session,
    *,
    profile_id: int,
    application_id: int | None,
    action_type: str,
    target_destination: str,
    artifact_hashes: dict[str, str] | None = None,
    screening_answers: dict[str, Any] | None = None,
    dry_run: bool = True,
    ttl_hours: int = 24,
    extra: dict[str, Any] | None = None,
) -> Approval:
    """Create a pending human approval bound to exact artifacts and destination."""
    payload_hash = compute_payload_hash(
        action_type=action_type,
        target_destination=target_destination,
        artifact_hashes=artifact_hashes,
        screening_answers=screening_answers,
        dry_run=dry_run,
        extra=extra,
    )
    now = utcnow()
    approval = Approval(
        profile_id=profile_id,
        application_id=application_id,
        action_type=action_type,
        target_destination=target_destination.strip(),
        payload_hash=payload_hash,
        artifact_hashes_json=artifact_hashes or {},
        status="pending",
        dry_run=dry_run,
        nonce=secrets.token_hex(24),
        created_at=now,
        expires_at=now + timedelta(hours=ttl_hours),
    )
    db.add(approval)
    db.flush()
    _record_gate_audit(
        db,
        action="create_approval_request",
        outcome="info",
        entity_id=str(approval.id),
        details={"action_type": action_type, "application_id": application_id, "dry_run": dry_run},
    )
    db.commit()
    db.refresh(approval)
    return approval


def decide_approval(
    db: Session,
    *,
    approval_id: int,
    approve: bool,
    decision_note: str = "",
) -> Approval:
    """Record explicit user approval or rejection."""
    approval = db.get(Approval, approval_id)
    if approval is None:
        raise ApprovalError(f"Approval {approval_id} not found")
    if approval.status != "pending":
        raise ApprovalError(f"Approval {approval_id} is {approval.status}, cannot decide")

    now = utcnow()
    expires_at = approval.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if now >= expires_at:
        approval.status = "expired"
        db.commit()
        raise ApprovalError(f"Approval {approval_id} has expired")

    changed = (
        db.query(Approval)
        .filter_by(id=approval_id, status="pending")
        .update(
            {
                "status": "approved" if approve else "rejected",
                "decided_at": now,
                "decision_note": decision_note.strip(),
            },
            synchronize_session=False,
        )
    )
    if changed != 1:
        db.rollback()
        raise ApprovalError("Decision already recorded")
    db.refresh(approval)
    _record_gate_audit(
        db,
        action="decide_approval",
        outcome="allowed" if approve else "denied",
        entity_id=str(approval.id),
        details={"decision": approval.status, "action_type": approval.action_type},
    )
    db.commit()
    db.refresh(approval)
    return approval


def invalidate_application_approvals(db: Session, *, application_id: int, reason: str) -> int:
    """Invalidate pending/approved approvals whenever materials or answers change."""
    approvals = (
        db.query(Approval)
        .filter(
            Approval.application_id == application_id, Approval.status.in_(["pending", "approved"])
        )
        .all()
    )
    for app in approvals:
        app.status = "invalidated"
        app.decision_note = f"{app.decision_note} [invalidated: {reason}]".strip()
    if approvals:
        _record_gate_audit(
            db,
            action="invalidate_approvals",
            outcome="info",
            entity_id=str(application_id),
            details={"count": len(approvals), "reason": reason},
        )
        db.commit()
    return len(approvals)


def verify_and_consume_approval(
    db: Session,
    *,
    approval_id: int,
    expected_action_type: str,
    expected_destination: str,
    expected_artifact_hashes: dict[str, str] | None = None,
    expected_screening_answers: dict[str, Any] | None = None,
    expected_dry_run: bool = True,
    extra: dict[str, Any] | None = None,
) -> Approval:
    """Verify exact approval validity, expiry, payload binding, and atomically consume nonce."""
    approval = db.get(Approval, approval_id)
    if approval is None:
        _record_gate_audit(
            db,
            action="verify_approval",
            outcome="denied",
            entity_id=str(approval_id),
            details={"reason": "not_found"},
        )
        db.commit()
        raise ApprovalError("Approval record not found")

    if approval.status != "approved":
        _record_gate_audit(
            db,
            action="verify_approval",
            outcome="denied",
            entity_id=str(approval.id),
            details={"reason": f"invalid_status:{approval.status}"},
        )
        db.commit()
        raise ApprovalError(f"Approval is {approval.status}; explicit approved status required")

    now = utcnow()
    expires_at = approval.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if now >= expires_at:
        approval.status = "expired"
        _record_gate_audit(
            db,
            action="verify_approval",
            outcome="denied",
            entity_id=str(approval.id),
            details={"reason": "expired"},
        )
        db.commit()
        raise ApprovalError("Approval has expired")

    expected_hash = compute_payload_hash(
        action_type=expected_action_type,
        target_destination=expected_destination,
        artifact_hashes=expected_artifact_hashes,
        screening_answers=expected_screening_answers,
        dry_run=expected_dry_run,
        extra=extra,
    )
    if (
        approval.payload_hash != expected_hash
        or approval.target_destination != expected_destination.strip()
    ):
        approval.status = "invalidated"
        _record_gate_audit(
            db,
            action="verify_approval",
            outcome="denied",
            entity_id=str(approval.id),
            details={"reason": "payload_or_destination_mismatch"},
        )
        db.commit()
        raise ApprovalError(
            "Approval invalidated: destination, artifacts, or answers changed after approval"
        )

    changed = (
        db.query(Approval)
        .filter(
            Approval.id == approval_id,
            Approval.status == "approved",
            Approval.nonce == approval.nonce,
            Approval.expires_at > now,
            Approval.action_type == expected_action_type,
            Approval.target_destination == expected_destination.strip(),
            Approval.dry_run == expected_dry_run,
            Approval.payload_hash == expected_hash,
        )
        .update({"status": "consumed", "consumed_at": now}, synchronize_session=False)
    )
    if changed != 1:
        db.rollback()
        raise ApprovalError("Approval changed, expired or already consumed")
    _record_gate_audit(
        db,
        action="consume_approval",
        outcome="allowed",
        entity_id=str(approval.id),
        details={"action_type": expected_action_type, "dry_run": expected_dry_run},
    )
    db.commit()
    db.refresh(approval)
    return approval
