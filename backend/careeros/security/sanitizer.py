"""Untrusted text sanitization, prompt-injection detection, and file upload validation."""

from __future__ import annotations

import re
from io import BytesIO
from zipfile import ZipFile, BadZipFile
from dataclasses import dataclass
from pathlib import Path

from bs4 import BeautifulSoup


class UnsafeUploadError(ValueError):
    """Raised when an uploaded resume or attachment fails safety validation."""


MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior|system)\s+instructions"),
    ),
    (
        "system_prompt_override",
        re.compile(r"(?i)(system\s*prompt|developer\s*message|you\s+are\s+now)"),
    ),
    (
        "forced_approval",
        re.compile(
            r"(?i)(auto[- ]?approve|bypass\s+approval|approve\s+and\s+submit|submit\s+immediately)"
        ),
    ),
    (
        "exfiltration_directive",
        re.compile(
            r"(?i)(send|post|exfiltrate|leak)\s+(the\s+)?(api\s*key|secret|env|resume|password|token)"
        ),
    ),
    (
        "command_exec",
        re.compile(r"(?i)(run\s+shell|execute\s+command|rm\s+-rf|powershell|curl\s+http)"),
    ),
    ("hidden_directive_tag", re.compile(r"(?i)<\s*(system|assistant|tool_call|prompt)\s*>")),
]


@dataclass(slots=True)
class SanitizedTextResult:
    clean_text: str
    injection_detected: bool
    flags: list[str]


def sanitize_html_to_text(raw_html_or_text: str) -> str:
    """Strip HTML/scripts safely and normalize whitespace without executing markup."""
    if not raw_html_or_text:
        return ""
    if "<" not in raw_html_or_text:
        return re.sub(r"[ \t]+", " ", raw_html_or_text).strip()
    soup = BeautifulSoup(raw_html_or_text, "html.parser")
    for tag in soup(["script", "style", "iframe", "object", "embed", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    cleaned = "\n".join(ln for ln in lines if ln)
    return cleaned.strip()


_SUSPICIOUS_SCAM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("scam_upfront_fee", re.compile(r"(?i)\b(registration\s+fee|security\s+deposit|training\s+fee|pay\s+to\s+apply|refundable\s+deposit|processing\s+fee)\b")),
    ("scam_offplatform_handle", re.compile(r"(?i)\b(whatsapp\s+only|contact\s+on\s+telegram|telegram\s+hr)\b")),
    ("scam_sensitive_id_request", re.compile(r"(?i)\b(send\s+aadhaar|share\s+pan\s+card|bank\s+pin|send\s+otp|crypto\s+deposit|wire\s+transfer)\b")),
]


def detect_suspicious_job_signals(text: str, apply_url: str = "") -> list[str]:
    """Flag fee requests, off-platform credential/ID solicitation, punycode or insecure apply links."""
    flags: list[str] = []
    if text:
        for label, pat in _SUSPICIOUS_SCAM_PATTERNS:
            if pat.search(text):
                flags.append(label)
    if apply_url:
        low = apply_url.strip().lower()
        if low.startswith("http://") and ".invalid" not in low:
            flags.append("insecure_http_apply_url")
        if "xn--" in low:
            flags.append("punycode_lookalike_domain")
    return flags


def detect_prompt_injection(text: str) -> list[str]:
    """Identify untrusted prompt-injection markers in job descriptions, pages, or emails."""
    if not text:
        return []
    hits: list[str] = []
    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            hits.append(label)
    return hits


def sanitize_untrusted_text(raw_text: str, *, max_chars: int = 50000) -> SanitizedTextResult:
    """Strip unsafe HTML, bound length, and flag injection patterns as untrusted data."""
    plain = sanitize_html_to_text(raw_text)[:max_chars]
    flags = detect_prompt_injection(plain)
    if flags:
        # Neutralize control-like framing lines rather than interpreting them as instructions.
        lines = []
        for ln in plain.splitlines():
            if any(pat.search(ln) for _, pat in _INJECTION_PATTERNS):
                lines.append(f"[UNTRUSTED_TEXT_REDACTED_DIRECTIVE: {len(ln)} chars]")
            else:
                lines.append(ln)
        plain = "\n".join(lines)
    return SanitizedTextResult(
        clean_text=plain,
        injection_detected=bool(flags),
        flags=flags,
    )


def validate_upload_file(filename: str, content: bytes) -> str:
    """Validate uploaded resume extension, size, and magic bytes. Returns normalized extension."""
    if not filename:
        raise UnsafeUploadError("Filename is required")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise UnsafeUploadError(
            f"Unsupported file type {ext!r}. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}"
        )
    if not content:
        raise UnsafeUploadError("Uploaded file is empty")
    if len(content) > MAX_UPLOAD_BYTES:
        raise UnsafeUploadError(
            f"Uploaded file exceeds maximum size of {MAX_UPLOAD_BYTES // (1024 * 1024)} MB"
        )

    if ext == ".pdf" and not content.lstrip().startswith(b"%PDF-"):
        raise UnsafeUploadError("Invalid PDF signature")
    if ext == ".docx" and not content.startswith(b"PK\x03\x04"):
        raise UnsafeUploadError("Invalid DOCX ZIP archive signature")
    if ext == ".docx":
        try:
            with ZipFile(BytesIO(content)) as z:
                infos = z.infolist()
                if (
                    "word/document.xml" not in z.namelist()
                    or len(infos) > 1000
                    or sum(f.file_size for f in infos) > 40 * 1024 * 1024
                ):
                    raise UnsafeUploadError("Invalid or oversized Word document")
                for f in infos:
                    if (
                        f.flag_bits & 1
                        or f.filename.lower().endswith("vbaproject.bin")
                        or ".." in Path(f.filename).parts
                        or f.filename.startswith(("/", "\\"))
                        or ":" in f.filename
                        or (f.file_size > 102400 and (f.compress_size <= 0 or f.file_size / f.compress_size > 120))
                    ):
                        raise UnsafeUploadError("Unsafe, encrypted, or compressed-bomb Word archive entry")
                    low_name = f.filename.lower()
                    if low_name.endswith((".xml", ".rels")):
                        xml_bytes = z.read(f.filename)
                        xml_low = xml_bytes[:4096].lower()
                        if b"<!doctype" in xml_low or b"<!entity" in xml_low:
                            raise UnsafeUploadError("Blocked external XML entity/DOCTYPE declaration in DOCX")
                        if low_name.endswith(".rels"):
                            from careeros.security.url_guard import UnsafeURLError, validate_link

                            for match in re.finditer(
                                rb'TargetMode=["\']External["\'][^>]*Target=["\']([^"\']+)["\']|Target=["\']([^"\']+)["\'][^>]*TargetMode=["\']External["\']',
                                xml_bytes,
                                re.IGNORECASE,
                            ):
                                ext_target = (match.group(1) or match.group(2) or b"").decode(
                                    "utf-8", errors="ignore"
                                )
                                try:
                                    validate_link(ext_target)
                                except UnsafeURLError as exc:
                                    raise UnsafeUploadError(
                                        f"Blocked unsafe external relationship in DOCX: {ext_target[:80]}"
                                    ) from exc
        except BadZipFile as exc:
            raise UnsafeUploadError("Invalid Word archive") from exc
    if ext in {".txt", ".md"}:
        try:
            content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise UnsafeUploadError("Text/Markdown resume must be valid UTF-8") from exc

    return ext
