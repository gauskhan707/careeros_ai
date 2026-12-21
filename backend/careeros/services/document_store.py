"""Keep hosted documents recoverable without trusting changed files or paths."""

from __future__ import annotations

import hashlib
from pathlib import Path

from cryptography.fernet import InvalidToken
from sqlalchemy.orm import Session

from careeros.config import get_settings
from careeros.db.models import Artifact, DocumentCopy, ResumeVersion
from careeros.security.crypto import get_fernet

Document = ResumeVersion | Artifact
MAX_BYTES = 30 * 1024**2


def _identity(record: Document) -> tuple[Path, Path, str, dict[str, int]]:
    settings = get_settings()
    if isinstance(record, ResumeVersion):
        return Path(record.stored_path), settings.uploads_dir, record.file_hash_sha256, {"resume_id": record.id}
    return Path(record.file_path), settings.exports_dir, record.sha256, {"artifact_id": record.id}


def _hosted(db: Session) -> bool:
    return get_settings().careeros_env == "production" and db.get_bind().dialect.name == "postgresql"


def read_document(db: Session, record: Document) -> bytes:
    """Recover only missing bytes. Fail closed if a present file has changed."""
    path, root, digest, owner = _identity(record)
    if path.is_symlink() or path.resolve().parent != root.resolve():
        raise ValueError("Invalid document location")
    if path.is_file():
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Document exceeds size limit")
        raw = path.read_bytes()
    elif not path.exists() and _hosted(db):
        saved = db.query(DocumentCopy).filter_by(**owner).one_or_none()
        if not saved:
            raise ValueError("Original file unavailable. Re-upload the résumé or regenerate the package.")
        try:
            raw = get_fernet().decrypt(saved.encrypted)
        except InvalidToken as exc:
            raise ValueError("Cannot decrypt this document with the current workspace key") from exc
    else:
        raise ValueError("A referenced file is missing or outside the profile directory")
    if len(raw) > MAX_BYTES or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("A stored file differs from its recorded checksum")
    return raw


def keep_documents(db: Session, *records: Document) -> None:
    """Attach to the current transaction so a failure cannot publish a partial package."""
    if not _hosted(db):
        return
    db.flush()
    cipher = get_fernet()
    for record in records:
        path, _, _, owner = _identity(record)
        if not path.name:
            continue
        saved = db.query(DocumentCopy).filter_by(**owner).one_or_none()
        if saved is None:
            saved = DocumentCopy(**owner)
            db.add(saved)
        saved.encrypted = cipher.encrypt(read_document(db, record))
