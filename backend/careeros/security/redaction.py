"""Secret and PII redaction utilities for logs and audit records."""

from __future__ import annotations

import logging
import re
from typing import Any

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)([?&](?:code|state|code_verifier)=)[^&\s]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b"), "[EMAIL]"),
    (re.compile(r"(?i)(app_key|access_token|refresh_token)=[^&\s]+"), r"\1=[REDACTED]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[REDACTED_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\bghp_[0-9A-Za-z]{20,}\b"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{12,}\b"), "[REDACTED_SLACK_TOKEN]"),
    (
        re.compile(
            r"(?i)(api[_-]?key|token|secret|password|authorization|client_secret)\s*([:=])\s*['\"]?([^\s'\",;}]+)['\"]?"
        ),
        r"\1\2[REDACTED]",
    ),
]

_SENSITIVE_DICT_KEYS = {
    "api_key",
    "token",
    "secret",
    "password",
    "authorization",
    "access_token",
    "refresh_token",
    "client_secret",
    "openai_api_key",
    "anthropic_api_key",
    "gemini_api_key",
    "exa_api_key",
    "brave_search_api_key",
    "jsearch_api_key",
    "theirstack_api_key",
    "adzuna_app_key",
    "jooble_api_key",
    "usajobs_api_key",
    "reed_api_key",
    "norway_nav_token",
    "tavily_api_key",
    "gmail_readonly_token",
    "calendar_readonly_token",
    "pkce_verifier",
    "pkce_verifier_enc",
    "sync_resume_enc",
    "access_token_enc",
    "refresh_token_enc",
    "careeros_auth_token",
    "careeros_secret_key",
}


def redact_text(value: str) -> str:
    """Scrub secret patterns from plain text."""
    result = value
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def redact_structure(data: Any) -> Any:
    """Recursively redact secret keys and patterns from JSON-serializable structures."""
    if isinstance(data, dict):
        sanitized: dict[str, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if key_lower in _SENSITIVE_DICT_KEYS or any(
                frag in key_lower for frag in ("_secret", "_token", "_password", "api_key")
            ):
                sanitized[k] = "[REDACTED]" if v else ""
            else:
                sanitized[k] = redact_structure(v)
        return sanitized
    if isinstance(data, list):
        return [redact_structure(item) for item in data]
    if isinstance(data, str):
        return redact_text(data)
    return data


class SecretRedactingFilter(logging.Filter):
    """Logging filter that strips accidental secrets before log handlers emit records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_text(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = redact_structure(record.args)
        return True
