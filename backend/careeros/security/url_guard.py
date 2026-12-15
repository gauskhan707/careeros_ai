"""SSRF-safe outbound URL validation and bounded HTTP fetch helpers."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx


class UnsafeURLError(ValueError):
    """Raised when an outbound URL fails SSRF, scheme, or redirect checks."""


_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
    "169.254.169.254",
}


def _is_public_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return False
    # Handle IPv4-mapped IPv6 addresses explicitly
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        return _is_public_ip(ip_obj.ipv4_mapped)
    return True


def validate_outbound_url(url: str, *, allow_localhost_in_test: bool = False) -> str:
    """Validate URL scheme, hostname, and resolved IP addresses against SSRF targets."""
    if not url or not isinstance(url, str):
        raise UnsafeURLError("URL must be a non-empty string")
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        raise UnsafeURLError(f"Disallowed URL scheme: {parsed.scheme!r}")
    if not parsed.netloc or not parsed.hostname:
        raise UnsafeURLError("URL missing valid hostname")
    if parsed.username or parsed.password:
        raise UnsafeURLError("Embedded URL credentials are not permitted")

    host = parsed.hostname.lower()
    if allow_localhost_in_test and host in {"127.0.0.1", "localhost"}:
        return url.strip()

    if host in _BLOCKED_HOSTNAMES or host.endswith(".internal") or host.endswith(".local"):
        raise UnsafeURLError(f"Blocked internal hostname: {host}")

    # Direct IP literal check
    try:
        ip_literal = ipaddress.ip_address(host)
        if not _is_public_ip(ip_literal):
            raise UnsafeURLError(f"Blocked non-public IP address: {host}")
        return url.strip()
    except ValueError:
        pass

    # DNS resolution check
    try:
        addr_infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Hostname resolution failed for {host}: {exc}") from exc

    resolved_ips = {info[4][0] for info in addr_infos if info and info[4]}
    if not resolved_ips:
        raise UnsafeURLError(f"No IP addresses resolved for {host}")
    for ip_str in resolved_ips:
        ip_obj = ipaddress.ip_address(ip_str.split("%")[0])
        if not _is_public_ip(ip_obj):
            raise UnsafeURLError(f"Host {host} resolved to non-public IP {ip_obj}")

    return url.strip()


async def safe_fetch_bytes(
    client: httpx.AsyncClient,
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    params: dict[str, str | int | float] | None = None,
    timeout: float = 15.0,
    max_bytes: int = 5 * 1024 * 1024,
    max_hops: int = 5,
) -> tuple[int, str, bytes, dict[str, str]]:
    """Fetch an external URL with per-hop SSRF validation and bounded payload size."""
    current_url = validate_outbound_url(url)
    req_headers = {"User-Agent": "CareerOS-AI/0.1 (+https://github.com/local/careeros-ai)"}
    if headers:
        req_headers.update(headers)

    for hop in range(max_hops + 1):
        resp = await client.request(
            method,
            current_url,
            headers=req_headers,
            params=params if hop == 0 else None,
            timeout=timeout,
            follow_redirects=False,
        )
        if resp.status_code in {301, 302, 303, 307, 308} and "location" in resp.headers:
            next_url = urljoin(current_url, resp.headers["location"])
            current_url = validate_outbound_url(next_url)
            continue
        content = resp.content[: max_bytes + 1]
        if len(content) > max_bytes:
            raise UnsafeURLError(f"Response from {current_url} exceeded max size {max_bytes} bytes")
        return resp.status_code, str(current_url), content, dict(resp.headers)

    raise UnsafeURLError(f"Exceeded max redirect hops ({max_hops})")
