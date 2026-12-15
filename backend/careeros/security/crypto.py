"""Local symmetric encryption helper for sensitive integration tokens and stored PII fields."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from careeros.config import get_settings


def _derive_fernet_key(secret: str, data_dir: Path) -> bytes:
    """Derive a stable Fernet key from configured secret or an auto-generated local key file."""
    cleaned = secret.strip()
    if cleaned and cleaned != "dev-local-only-secret-change-me" and cleaned != "replace-with-local-random-secret-before-production":
        digest = hashlib.sha256(cleaned.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest)

    key_file = data_dir / ".local_fernet.key"
    if key_file.exists():
        raw = key_file.read_bytes().strip()
        if len(raw) == 44:
            return raw
    data_dir.mkdir(parents=True, exist_ok=True)
    generated = Fernet.generate_key()
    key_file.write_bytes(generated)
    return generated


def get_fernet() -> Fernet:
    settings = get_settings()
    key = _derive_fernet_key(settings.careeros_secret_key, settings.data_dir)
    return Fernet(key)


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    return get_fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return get_fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken:
        raise ValueError("Unable to decrypt stored secret with current secret key")
