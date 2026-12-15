"""Structured audit trail persistence with mandatory secret redaction."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from careeros.db.models import AuditEvent
from careeros.security.redaction import redact_structure


def log_audit_event(
    db: Session,
    *,
    event_type: str,
    actor: str,
    action: str,
    outcome: str = "info",
    entity_type: str = "",
    entity_id: str = "",
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        event_type=event_type,
        actor=actor,
        entity_type=entity_type,
        entity_id=str(entity_id),
        action=action,
        outcome=outcome,
        details_json=redact_structure(details or {}),
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event
