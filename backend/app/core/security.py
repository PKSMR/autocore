from __future__ import annotations

import hmac
import ipaddress
import re
import socket
import time
from collections import defaultdict, deque
from typing import Callable
from urllib.parse import urlparse

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import Settings

# Header injection guard for email subjects/recipients/bodies
_CRLF_RE = re.compile(r"[\r\n\x00]")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_single_line_text(value: str, max_length: int = 300) -> str:
    """Strip CR/LF/NUL and unsafe control characters for single-line fields."""
    cleaned = _CRLF_RE.sub(" ", value)
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    return cleaned.strip()[:max_length]


def sanitize_multiline_text(value: str, max_length: int = 4000) -> str:
    """Strip NUL and unsafe control characters while preserving normal newlines."""
    cleaned = _CONTROL_CHARS_RE.sub("", value)
    return cleaned.strip()[:max_length]


_NON_STANDARD_IPV4_RE = re.compile(r"^(?:\d+|0x[0-9a-f]+|0\d+(?:\.\d+){1,3}|(?:\d+\.)*0x[0-9a-f]+(?:\.\d+)*)$", re.IGNORECASE)


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        mapped = ip.ipv4_mapped
        if mapped.is_private or mapped.is_loopback or mapped.is_link_local or mapped.is_reserved or mapped.is_unspecified:
            return True
    return bool(ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified or ip.is_multicast)


def is_safe_local_or_https_url(url: str, allow_http_local: bool = True) -> bool:
    """Validate URLs to prevent SSRF (including alternate IP formats & local DNS resolution) or dangerous schemes."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False

    if parsed.scheme == "http":
        return bool(allow_http_local and host in {"127.0.0.1", "localhost", "llm"})

    if parsed.scheme != "https":
        return False

    # Reject local hostnames & non-decimal/hex/octal IPv4 obfuscations on HTTPS SSRF targets
    if host in {"localhost", "localtest.me"} or host.endswith((".localhost", ".local", ".internal")):
        return False
    if _NON_STANDARD_IPV4_RE.match(host):
        return False

    try:
        ip = ipaddress.ip_address(host)
        return not _is_disallowed_ip(ip)
    except ValueError:
        pass

    # If DNS resolution succeeds locally, reject any hostname resolving to loopback/private/link-local IPs
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
        for info in infos:
            addr = info[4][0].split("%")[0]
            try:
                if _is_disallowed_ip(ipaddress.ip_address(addr)):
                    return False
            except ValueError:
                continue
    except OSError:
        # Offline environments cannot resolve public domains; literal/local checks above remain strict
        pass
    return True


def _extract_host_hostname(raw_host: str) -> str:
    """Extract lowercase hostname from HTTP Host header supporting bracketed IPv6 literals ([::1]:8000)."""
    host = raw_host.strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end != -1 else host
    return host.split(":", 1)[0]


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach baseline HTTP security headers without breaking legitimate SPA/API usage."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), geolocation=(), payment=(), usb=()",
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
        )
        return response


class OriginAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Protect local APIs from DNS rebinding, cross-origin CSRF, and request floods."""

    _ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver", "backend", "::1"}
    _MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
    _RATE_LIMIT_EXEMPT_PATHS = {"/api/v1/health", "/api/v1/ready"}

    def __init__(self, app, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings
        self._allowed_origins = set(settings.cors_origins)
        extra_hosts = {
            _extract_host_hostname(urlparse(origin).netloc)
            for origin in self._allowed_origins
            if urlparse(origin).netloc
        }
        self._allowed_hosts = self._ALLOWED_HOSTS | {h for h in extra_hosts if h}
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # 1. Host header check to prevent DNS-rebinding attacks against localhost (supports IPv6 [::1])
        host_header = _extract_host_hostname(request.headers.get("host") or "")
        if host_header and host_header not in self._allowed_hosts:
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "HOST_FORBIDDEN",
                        "message": "Request Host header rejected by local security policy.",
                        "details": {},
                        "recoverable": False,
                    }
                },
            )

        # 2. Origin & Sec-Fetch-Site check for cross-origin / cross-site browser requests
        origin = request.headers.get("origin")
        if origin and origin not in self._allowed_origins:
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "ORIGIN_FORBIDDEN",
                        "message": "Cross-origin request rejected by local security policy.",
                        "details": {},
                        "recoverable": False,
                    }
                },
            )
        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if request.method in self._MUTATING_METHODS and sec_fetch_site == "cross-site":
            return JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "CSRF_FORBIDDEN",
                        "message": "Cross-site state-changing request rejected.",
                        "details": {},
                        "recoverable": False,
                    }
                },
            )

        # 3. Bounded sliding-window per-client rate limiting (skip read-only liveness/readiness probes)
        if request.method == "GET" and request.url.path in self._RATE_LIMIT_EXEMPT_PATHS:
            return await call_next(request)

        if self.settings.trusted_proxy_headers:
            cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
            xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
            client_ip = cf_ip or xff or (request.client.host if request.client else "local")
        else:
            client_ip = request.client.host if request.client else "local"
        now = time.monotonic()
        if client_ip not in self._buckets and len(self._buckets) >= 1024:
            # Evict stale buckets to keep memory strictly bounded
            stale_keys = [k for k, q in self._buckets.items() if not q or (now - q[-1]) > 60.0]
            for k in stale_keys[:256]:
                self._buckets.pop(k, None)
            if len(self._buckets) >= 1024:
                self._buckets.pop(next(iter(self._buckets)))

        window = self._buckets[client_ip]
        while window and (now - window[0]) > 60.0:
            window.popleft()
        if len(window) >= self.settings.rate_limit_per_minute:
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "RATE_LIMITED",
                        "message": "Too many requests. Please wait a moment before trying again.",
                        "details": {"limit_per_minute": self.settings.rate_limit_per_minute},
                        "recoverable": True,
                    }
                },
            )
        window.append(now)

        # 4. Optional protected-demo bearer/token authentication gate when AUTOCORE_DEMO_ACCESS_TOKEN is configured
        if self.settings.demo_access_token:
            path = request.url.path
            is_public_probe = (request.method == "GET") and (
                path in self._RATE_LIMIT_EXEMPT_PATHS
                or (not path.startswith("/api/"))
            )
            if not is_public_probe and request.method != "OPTIONS":
                auth_header = (request.headers.get("authorization") or "").strip()
                bearer = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else ""
                alt_tok = (request.headers.get("x-autocore-demo-token") or "").strip()
                provided = bearer or alt_tok
                if not provided or not hmac.compare_digest(provided, self.settings.demo_access_token):
                    return JSONResponse(
                        status_code=401,
                        content={
                            "error": {
                                "code": "UNAUTHENTICATED",
                                "message": "Valid demo access token required in protected demo mode.",
                                "details": {},
                                "recoverable": True,
                            }
                        },
                    )

        return await call_next(request)
