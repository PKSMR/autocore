from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
import socket
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import unquote, urlparse

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, update
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import Settings, validate_runtime_security

DEMO_SESSION_COOKIE_NAME = "autocore_demo_session"
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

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


# Catch 1-, 2-, or 3-part shortened IPv4 (e.g. 2130706433, 127.1, 127.0.1, 0x7f.1)
# and 4-part dotted IPv4 containing hex (0x..) or leading-zero octal (0..) segments.
_NON_STANDARD_IPV4_RE = re.compile(
    r"^(?:"
    r"(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+)){0,2}"
    r"|(?:0x[0-9a-f]+|0\d+)(?:\.(?:0x[0-9a-f]+|\d+)){3}"
    r"|(?:\d+\.){1,3}(?:0x[0-9a-f]+|0\d+)(?:\.(?:0x[0-9a-f]+|\d+))*"
    r")$",
    re.IGNORECASE,
)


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

    # Reject local hostnames & non-decimal/hex/octal/shortened IPv4 obfuscations on HTTPS SSRF targets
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


def _is_trusted_proxy_peer(peer_host: str, settings: Settings) -> bool:
    """Return True only when the immediate TCP peer is an explicitly trusted or private/loopback proxy."""
    if not peer_host:
        return False
    if peer_host in settings.trusted_proxies:
        return True
    if peer_host == "testclient" and settings.env != "production":
        return True
    try:
        ip = ipaddress.ip_address(peer_host.split("%")[0])
        return bool(ip.is_loopback or ip.is_private)
    except ValueError:
        return False


def _parse_valid_ip_header(raw: str) -> str | None:
    candidate = raw.strip()
    if not candidate or len(candidate) > 64:
        return None
    if candidate.startswith("[") and "]" in candidate:
        candidate = candidate[1 : candidate.find("]")]
    elif candidate.count(":") == 1 and "." in candidate:
        candidate = candidate.split(":", 1)[0]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def get_client_ip(request: Request, settings: Settings) -> str:
    """Resolve client IP safely, honoring proxy headers only from trusted proxy peers."""
    peer_host = request.client.host if request.client else ""
    if settings.trusted_proxy_headers and _is_trusted_proxy_peer(peer_host, settings):
        cf_ip = _parse_valid_ip_header(request.headers.get("cf-connecting-ip") or "")
        xff_raw = (request.headers.get("x-forwarded-for") or "").split(",")[0]
        xff_ip = _parse_valid_ip_header(xff_raw)
        if cf_ip or xff_ip:
            return cf_ip or xff_ip  # type: ignore[return-value]
    return peer_host or "local"


def is_https_request(request: Request, settings: Settings) -> bool:
    """Determine whether the external request arrived over HTTPS."""
    if request.url.scheme == "https":
        return True
    peer_host = request.client.host if request.client else ""
    if settings.trusted_proxy_headers and _is_trusted_proxy_peer(peer_host, settings):
        proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
        return proto == "https"
    return False


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_token_fingerprint(demo_access_token: str) -> str:
    """Compute a deterministic HMAC-SHA256 fingerprint of demo_access_token without storing the secret."""
    return hmac.new(
        b"autocore-demo-token-fingerprint-v1",
        demo_access_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


class DemoSessionManager:
    """HMAC-signed opaque demo session cookie manager with durable SQLite persistence and revocation."""

    def __init__(
        self,
        demo_access_token: str,
        ttl_seconds: int = 8 * 3600,
        session_factory: sessionmaker[Session] | None = None,
    ) -> None:
        self._ttl_seconds = max(60, ttl_seconds)
        self._enabled = bool(demo_access_token)
        self._session_factory = session_factory
        self._token_fingerprint = (
            compute_token_fingerprint(demo_access_token) if demo_access_token else ""
        )
        self._signing_key = (
            hmac.new(
                demo_access_token.encode("utf-8"),
                b"autocore-demo-session-signing-key-v1",
                hashlib.sha256,
            ).digest()
            if demo_access_token
            else b""
        )
        self._revoked_sids: dict[str, int] = {}
        self._lock = threading.Lock()

    def _get_db_session_factory(self) -> sessionmaker[Session] | None:
        if self._session_factory is not None:
            return self._session_factory
        from app.persistence import database as db_mod

        return db_mod._SessionLocal

    def _sign(self, sid: str, exp: int) -> str:
        mac = hmac.new(self._signing_key, f"{sid}.{exp}".encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")

    def create_session_cookie(self, now: int | None = None) -> tuple[str, str, int]:
        """Issue a new signed cookie value containing only an opaque sid and expiry timestamp."""
        if not self._enabled:
            raise RuntimeError("Demo session auth is not enabled.")
        current = int(time.time()) if now is None else int(now)
        sid = secrets.token_urlsafe(18)
        exp = current + self._ttl_seconds
        sig = self._sign(sid, exp)

        factory = self._get_db_session_factory()
        if factory is not None:
            from app.persistence.database import transactional_session
            from app.persistence.models import DemoSessionRecord

            created_dt = datetime.fromtimestamp(current, tz=UTC)
            expires_dt = datetime.fromtimestamp(exp, tz=UTC)
            with factory() as db:
                if inspect(db.get_bind()).has_table("demo_sessions"):
                    with transactional_session(db):
                        db.add(
                            DemoSessionRecord(
                                sid=sid,
                                token_fingerprint=self._token_fingerprint,
                                created_at_utc=created_dt,
                                expires_at_utc=expires_dt,
                                revoked_at_utc=None,
                            )
                        )
                        db.flush()

        return f"{sid}.{exp}.{sig}", sid, exp

    def _parse_and_verify_signature(self, cookie_value: str) -> tuple[str, int] | None:
        if not self._enabled or not cookie_value or len(cookie_value) > 256:
            return None
        parts = cookie_value.split(".")
        if len(parts) != 3:
            return None
        sid, exp_raw, sig = parts
        if not _SESSION_ID_RE.match(sid) or not exp_raw.isdigit():
            return None
        exp = int(exp_raw)
        expected_sig = self._sign(sid, exp)
        if not hmac.compare_digest(sig, expected_sig):
            return None
        return sid, exp

    def verify_session_cookie(self, cookie_value: str, now: int | None = None) -> tuple[bool, str | None]:
        parsed = self._parse_and_verify_signature(cookie_value)
        if parsed is None:
            return False, None
        sid, exp = parsed
        current = int(time.time()) if now is None else int(now)
        if exp <= current:
            return False, None
        with self._lock:
            if sid in self._revoked_sids:
                return False, None

        factory = self._get_db_session_factory()
        if factory is not None:
            from app.persistence.models import DemoSessionRecord

            current_dt = datetime.fromtimestamp(current, tz=UTC)
            with factory() as db:
                if inspect(db.get_bind()).has_table("demo_sessions"):
                    row = db.get(DemoSessionRecord, sid)
                    if row is None:
                        return False, None
                    if row.revoked_at_utc is not None:
                        return False, None
                    if not hmac.compare_digest(row.token_fingerprint, self._token_fingerprint):
                        return False, None
                    if _ensure_utc(row.expires_at_utc) <= current_dt:
                        return False, None

        return True, sid

    def revoke_session_cookie(self, cookie_value: str, now: int | None = None) -> bool:
        parsed = self._parse_and_verify_signature(cookie_value)
        if parsed is None:
            return False
        sid, exp = parsed
        current = int(time.time()) if now is None else int(now)
        with self._lock:
            if len(self._revoked_sids) >= 4096:
                expired = [k for k, v in self._revoked_sids.items() if v <= current]
                for k in expired:
                    self._revoked_sids.pop(k, None)
                if len(self._revoked_sids) >= 4096:
                    self._revoked_sids.pop(next(iter(self._revoked_sids)))
            self._revoked_sids[sid] = exp

        factory = self._get_db_session_factory()
        if factory is not None:
            from app.persistence.database import transactional_session
            from app.persistence.models import (
                ConfirmationProposalRecord,
                DemoSessionRecord,
            )

            revoked_dt = datetime.fromtimestamp(current, tz=UTC)
            with factory() as db:
                bind = db.get_bind()
                insp = inspect(bind)
                if insp.has_table("demo_sessions"):
                    with transactional_session(db):
                        db.execute(
                            update(DemoSessionRecord)
                            .where(
                                DemoSessionRecord.sid == sid,
                                DemoSessionRecord.revoked_at_utc.is_(None),
                            )
                            .values(revoked_at_utc=revoked_dt)
                        )
                        if insp.has_table("confirmation_proposals"):
                            db.execute(
                                update(ConfirmationProposalRecord)
                                .where(
                                    ConfirmationProposalRecord.session_scope == sid,
                                    ConfirmationProposalRecord.status == "pending",
                                )
                                .values(status="invalidated")
                            )

        return True


def resolve_session_scope(
    request: Request,
    settings: Settings,
    demo_auth: DemoSessionManager | None = None,
) -> str:
    """Resolve the authoritative session scope ('<sid>' for cookie sessions, else 'local')."""
    if settings.demo_access_token and demo_auth is not None:
        cookie_val = (request.cookies.get(DEMO_SESSION_COOKIE_NAME) or "").strip()
        if cookie_val:
            valid, sid = demo_auth.verify_session_cookie(cookie_val)
            if valid and sid:
                return sid
    return "local"


def extract_header_demo_token(request: Request) -> str:
    """Extract explicit Authorization Bearer or X-AutoCore-Demo-Token header value if present."""
    auth_header = (request.headers.get("authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return (request.headers.get("x-autocore-demo-token") or "").strip()


def is_request_authenticated(
    request: Request,
    settings: Settings,
    demo_auth: DemoSessionManager | None = None,
) -> bool:
    """Verify either explicit demo token header or valid unrevoked HMAC session cookie."""
    if not settings.demo_access_token:
        return True

    provided_header = extract_header_demo_token(request)
    if provided_header:
        return hmac.compare_digest(provided_header, settings.demo_access_token)

    # Also fail closed if an invalid Authorization scheme was explicitly supplied
    if (request.headers.get("authorization") or "").strip():
        return False

    cookie_val = (request.cookies.get(DEMO_SESSION_COOKIE_NAME) or "").strip()
    if cookie_val and demo_auth is not None:
        valid, _ = demo_auth.verify_session_cookie(cookie_val)
        return valid
    return False


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach baseline HTTP security headers to every response including early auth/rate rejections."""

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
    """Protect local APIs from DNS rebinding, cross-origin CSRF, diagnostic leaks, and request floods."""

    _DEV_ALLOWED_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "testserver", "backend", "::1"})
    _PROD_ALLOWED_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
    _MUTATING_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
    _RATE_LIMIT_EXEMPT_PATHS: frozenset[str] = frozenset({"/api/v1/health", "/api/v1/ready"})
    _DIAGNOSTIC_PATHS: frozenset[str] = frozenset({"/docs", "/redoc", "/openapi.json", "/harness"})
    _PUBLIC_PWA_PATHS = frozenset(
        {
            "/",
            "/index.html",
            "/favicon.ico",
            "/manifest.webmanifest",
            "/sw.js",
            "/icons/icon-192.png",
            "/icons/icon-512.png",
            "/icons/icon.svg",
        }
    )
    _PUBLIC_SPA_PATHS = _PUBLIC_PWA_PATHS

    def __init__(
        self,
        app,
        settings: Settings,
        demo_auth: DemoSessionManager | None = None,
        has_frontend_dist: bool = False,
    ) -> None:
        super().__init__(app)
        validate_runtime_security(settings)
        self.settings = settings
        self.demo_auth = demo_auth or DemoSessionManager(
            settings.demo_access_token,
            ttl_seconds=settings.demo_session_ttl_seconds,
        )
        self._has_frontend_dist = has_frontend_dist
        self._allowed_origins = set(settings.cors_origins)
        extra_hosts = {
            _extract_host_hostname(urlparse(origin).netloc)
            for origin in self._allowed_origins
            if urlparse(origin).netloc
        }
        base_hosts = self._PROD_ALLOWED_HOSTS if settings.env == "production" else self._DEV_ALLOWED_HOSTS
        self._allowed_hosts = base_hosts | {h for h in extra_hosts if h}
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._auth_buckets: dict[str, deque[float]] = defaultdict(deque)
        self._rate_lock = threading.Lock()

    def _consume_rate_limit(self, buckets: dict[str, deque[float]], key: str, limit: int) -> bool:
        now = time.monotonic()
        with self._rate_lock:
            if key not in buckets and len(buckets) >= 1024:
                stale_keys = [k for k, q in buckets.items() if not q or (now - q[-1]) > 60.0]
                for k in stale_keys[:256]:
                    buckets.pop(k, None)
                if len(buckets) >= 1024:
                    buckets.pop(next(iter(buckets)))
            window = buckets[key]
            while window and (now - window[0]) > 60.0:
                window.popleft()
            if len(window) >= limit:
                return False
            window.append(now)
            return True

    @staticmethod
    def _has_path_traversal(path: str, raw_path: str | None = None) -> bool:
        candidates = [path]
        if raw_path:
            candidates.append(raw_path)
        for candidate in candidates:
            if not candidate or "\\" in candidate or "\x00" in candidate or "//" in candidate:
                return True
            low = candidate.lower()
            if "%2e" in low or "%5c" in low or "%00" in low or "%2f" in low:
                return True
            decoded = candidate
            for _ in range(2):
                decoded = unquote(decoded)
                if "\\" in decoded or "\x00" in decoded or "//" in decoded:
                    return True
                if ".." in decoded.split("/"):
                    return True
        return False

    def _is_public_when_protected(self, method: str, path: str, raw_path: str | None = None) -> bool:
        if method == "OPTIONS":
            return True
        if self._has_path_traversal(path, raw_path):
            return False
        if method == "GET" and (path in self._RATE_LIMIT_EXEMPT_PATHS or path == "/api/v1/auth/session"):
            return True
        if method == "POST" and path in {"/api/v1/auth/session", "/api/v1/auth/logout"}:
            return True
        return bool(
            method == "GET"
            and self._has_frontend_dist
            and (
                path in self._PUBLIC_PWA_PATHS
                or (
                    path.startswith("/assets/")
                    and len(path) > len("/assets/")
                    and not path.endswith("/")
                    and not path.lower().endswith(".ics")
                )
            )
        )

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        raw_path_bytes = request.scope.get("raw_path")
        raw_path = raw_path_bytes.decode("latin-1") if isinstance(raw_path_bytes, (bytes, bytearray)) else None

        # 0. Strictly block diagnostic routes when expose_diagnostics=False (even if SPA/StaticFiles is mounted)
        if not self.settings.expose_diagnostics and (
            path in self._DIAGNOSTIC_PATHS or path.startswith("/harness/")
        ):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})

        # 1. Host header check to prevent DNS-rebinding attacks against localhost (supports IPv6 [::1])
        host_header = _extract_host_hostname(request.headers.get("host") or "")
        if (not host_header and self.settings.env == "production") or (
            host_header and host_header not in self._allowed_hosts
        ):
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
        if request.method == "GET" and path in self._RATE_LIMIT_EXEMPT_PATHS:
            return await call_next(request)

        client_ip = get_client_ip(request, self.settings)
        if (
            request.method == "POST"
            and path == "/api/v1/auth/session"
            and not self._consume_rate_limit(
                self._auth_buckets, client_ip, self.settings.demo_auth_rate_limit_per_minute
            )
        ):
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "60"},
                content={
                    "error": {
                        "code": "RATE_LIMITED",
                        "message": "Too many authentication attempts. Please wait a moment before trying again.",
                        "details": {"limit_per_minute": self.settings.demo_auth_rate_limit_per_minute},
                        "recoverable": True,
                    }
                },
            )

        if not self._consume_rate_limit(self._buckets, client_ip, self.settings.rate_limit_per_minute):
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": "60"},
                content={
                    "error": {
                        "code": "RATE_LIMITED",
                        "message": "Too many requests. Please wait a moment before trying again.",
                        "details": {"limit_per_minute": self.settings.rate_limit_per_minute},
                        "recoverable": True,
                    }
                },
            )

        # 4. Protected-demo authentication gate (cookie session OR Bearer / X-AutoCore-Demo-Token header)
        if (
            self.settings.demo_access_token
            and not self._is_public_when_protected(request.method, path, raw_path)
            and not is_request_authenticated(request, self.settings, self.demo_auth)
        ):
            return JSONResponse(
                status_code=401,
                content={
                    "error": {
                        "code": "UNAUTHENTICATED",
                        "message": "Valid demo access token or session required in protected demo mode.",
                        "details": {},
                        "recoverable": True,
                    }
                },
            )

        return await call_next(request)
