from __future__ import annotations

import ipaddress
import re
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


def is_safe_local_or_https_url(url: str, allow_http_local: bool = True) -> bool:
    """Validate URLs to prevent SSRF or dangerous schemes (javascript:, file:, data:)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False

    if parsed.scheme == "https":
        host = parsed.hostname or ""
        if not host:
            return False
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        except ValueError:
            pass
        return True

    if allow_http_local and parsed.scheme == "http":
        return parsed.hostname in {"127.0.0.1", "localhost", "llm"}

    return False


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
        return response


class OriginAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Protect local APIs from DNS rebinding, cross-origin CSRF, and request floods."""

    _ALLOWED_HOSTS = {"127.0.0.1", "localhost", "testserver", "backend"}
    _MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

    def __init__(self, app, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings
        self._allowed_origins = set(settings.cors_origins)
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # 1. Host header check to prevent DNS-rebinding attacks against localhost
        host_header = (request.headers.get("host") or "").split(":")[0].strip().lower()
        if host_header and host_header not in self._ALLOWED_HOSTS:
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

        # 3. Bounded sliding-window per-client rate limiting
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
        return await call_next(request)
