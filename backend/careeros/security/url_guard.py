"""SSRF-safe outbound URL validation and bounded HTTP fetch helpers."""

from __future__ import annotations

import ipaddress
import socket
import asyncio
import re
from contextvars import ContextVar
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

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
        not ip_obj.is_global
        or ip_obj.is_private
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


# Installed per provider task so every request and redirect consumes its own slot.
before_request: ContextVar[Callable[[], Awaitable[None]] | None] = ContextVar(
    "before_request", default=None
)


def validate_link(url: str) -> str:
    """Check stored browser links without sending arbitrary listing hosts to DNS."""
    if not url or len(url) > 1000 or re.search(r"[\x00-\x20\\]", url):
        raise UnsafeURLError("Invalid link")
    parsed = urlparse(url)
    host = (parsed.hostname or "").rstrip(".").lower()
    if (
        parsed.scheme not in {"http", "https"}
        or not host
        or "@" in parsed.netloc
        or "%" in parsed.netloc
    ):
        raise UnsafeURLError("Invalid web destination")
    if parsed.port not in {None, 80, 443}:
        raise UnsafeURLError("Unexpected port")
    if host in _BLOCKED_HOSTNAMES or host.endswith((".internal", ".local", ".localhost")):
        raise UnsafeURLError("Private destination")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or re.fullmatch(r"(?:0x[a-f0-9]+|\d+)(?:\.(?:0x[a-f0-9]+|\d+))*", host):
            raise UnsafeURLError("Invalid host")
    else:
        if not _is_public_ip(literal):
            raise UnsafeURLError("Private address")
    return url


def resolve_and_pin_public_ips(url: str, *, allow_localhost_in_test: bool = False) -> tuple[str, list[str]]:
    """Validate URL, resolve DNS once, ensure every IP is public, and return pinned IP list."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if allow_localhost_in_test and host in {"127.0.0.1", "localhost"}:
        return url.strip(), ["127.0.0.1"]

    validate_link(url)
    try:
        addr_infos = socket.getaddrinfo(
            host, parsed.port or (443 if parsed.scheme == "https" else 80)
        )
    except socket.gaierror as exc:
        raise UnsafeURLError(f"Hostname resolution failed for {host}: {exc}") from exc

    resolved_ips = sorted({info[4][0] for info in addr_infos if info and info[4]})
    if not resolved_ips:
        raise UnsafeURLError(f"No IP addresses resolved for {host}")
    for ip_str in resolved_ips:
        ip_obj = ipaddress.ip_address(ip_str.split("%")[0])
        if not _is_public_ip(ip_obj):
            raise UnsafeURLError(f"Host {host} resolved to non-public IP {ip_obj}")

    return url.strip(), resolved_ips


def validate_outbound_url(url: str, *, allow_localhost_in_test: bool = False) -> str:
    cleaned, _ = resolve_and_pin_public_ips(
        url, allow_localhost_in_test=allow_localhost_in_test
    )
    return cleaned


def _build_pinned_request_target(url: str, pinned_ip: str) -> tuple[str, dict[str, str], dict[str, Any]]:
    parsed = urlparse(url)
    host = (parsed.hostname or "").rstrip(".")
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    netloc = f"{ip_host}:{parsed.port}" if parsed.port else ip_host
    pinned_url = urlunparse(parsed._replace(netloc=netloc))
    headers = {"Host": parsed.netloc}
    extensions: dict[str, Any] = {"sni_hostname": host} if parsed.scheme == "https" else {}
    return pinned_url, headers, extensions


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
    """Fetch an external URL with DNS IP-pinning, per-hop SSRF validation, and bounded payload size."""
    current_url = url
    base_headers = {"User-Agent": "CareerOS-AI/0.2 (personal job search)", **(headers or {})}
    pin_sockets = isinstance(getattr(client, "_transport", None), httpx.AsyncHTTPTransport)
    for hop in range(max_hops + 1):
        cleaned_url, pinned_ips = await asyncio.to_thread(resolve_and_pin_public_ips, current_url)
        request_url = cleaned_url
        req_headers = dict(base_headers)
        extensions: dict[str, Any] = {}
        if pin_sockets and pinned_ips:
            parsed_cur = urlparse(cleaned_url)
            try:
                ipaddress.ip_address((parsed_cur.hostname or "").strip("[]"))
                is_literal = True
            except ValueError:
                is_literal = False
            if not is_literal:
                request_url, pin_hdrs, extensions = _build_pinned_request_target(
                    cleaned_url, pinned_ips[0]
                )
                req_headers.update(pin_hdrs)

        reserve = before_request.get()
        if reserve:
            await reserve()
        async with client.stream(
            method,
            request_url,
            headers=req_headers,
            params=params if hop == 0 else None,
            timeout=timeout,
            follow_redirects=False,
            extensions=extensions or None,
        ) as resp:
            stream = resp.extensions.get("network_stream")
            if stream is not None and hasattr(stream, "get_extra_info"):
                peer = stream.get_extra_info("peername")
                if isinstance(peer, tuple) and peer:
                    peer_ip = ipaddress.ip_address(str(peer[0]).split("%")[0])
                    if not _is_public_ip(peer_ip):
                        raise UnsafeURLError(f"Blocked rebinding connection to non-public IP {peer_ip}")
            if resp.is_redirect:
                target = urljoin(current_url, resp.headers.get("location", ""))
                if (
                    headers
                    or urlparse(target).netloc != urlparse(url).netloc
                    or urlparse(target).scheme != "https"
                ):
                    raise UnsafeURLError("Refusing credentialed, cross-host or insecure redirect")
                current_url = target
                continue
            body = bytearray()
            async for chunk in resp.aiter_bytes(chunk_size=65536):
                if len(body) + len(chunk) > max_bytes:
                    raise UnsafeURLError("Response exceeds byte limit")
                body.extend(chunk)
            return resp.status_code, current_url, bytes(body), dict(resp.headers)
    raise UnsafeURLError("Too many redirects")
