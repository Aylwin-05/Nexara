# ==========================================================
# Security middleware
# ==========================================================
import logging
import secrets
import time
from collections import defaultdict

from app.core.ip_utils import resolve_client_ip
from app.core.rate_limit import RateLimitExceeded, get_limiter
from fastapi import Request
from starlette.responses import JSONResponse

logger = logging.getLogger("app.core.middleware")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": ("camera=(), microphone=(), geolocation=()"),
    "Cross-Origin-Opener-Policy": "same-origin",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains; preload",
}

CSP_HEADER = (
    "default-src 'self'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' blob:; "
    "connect-src 'self' wss: ws:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'nonce-{nonce}'; "
    "font-src 'self' data:"
)


class SecurityHeadersMiddleware:
    """
    Adds hardening headers to every response.
    CSP stays modest so the SPA keeps working over the proxy.
    """

    def __init__(self, app, enable_csp: bool = True):
        self.app = app
        self.enable_csp = enable_csp

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        nonce = secrets.token_urlsafe(16)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = message.get("headers", [])
                headers = [(k.lower(), v) for (k, v) in headers]
                for name, value in SECURITY_HEADERS.items():
                    headers.append((name.lower().encode(), value.encode()))
                if self.enable_csp:
                    csp = CSP_HEADER.replace("{nonce}", nonce)
                    headers.append(
                        (
                            b"content-security-policy",
                            csp.encode(),
                        )
                    )
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)


class RequestIdMiddleware:
    """
    Give every request an ID, echo it back and log it.
    """

    def __init__(self, app, logger=None):
        self.app = app
        self.logger = logger

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        request_id = request.headers.get("x-request-id")
        if not request_id:
            import uuid

            request_id = uuid.uuid4().hex[:16]

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = message.get("headers", [])
                headers.append((b"x-request-id", request_id.encode()))
                message["headers"] = headers
            await send(message)

        if self.logger:
            self.logger.info(
                "%s %s -> request_id=%s",
                request.method,
                request.url.path,
                request_id,
            )

        await self.app(scope, receive, send_wrapper)


# ==========================================================
# Request body size limit (memory-DoS backstop)
# ==========================================================


class RequestBodySizeLimitMiddleware:
    """
    Rejects HTTP requests whose ``Content-Length`` exceeds the
    configured ceiling.  The rejection is immediate — no body
    bytes are consumed — so a malicious oversized JSON payload
    never reaches the application.

    File-upload routes already enforce per-type size caps via
    their own streamed checks; this middleware is a final
    defence-in-depth for endpoints that only accept small JSON
    bodies (auth, friends, messages, etc.).
    """

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_length = 0
        for header_name, header_value in scope.get("headers", []):
            if header_name == b"content-length":
                try:
                    content_length = int(header_value)
                except (TypeError, ValueError):
                    content_length = 0
                break

        if content_length > self.max_bytes:
            response = JSONResponse(
                status_code=413,
                content={
                    "detail": "Request body too large.",
                },
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


# Global counters — reset on process restart.
_metrics = {
    "requests_total": 0,
    "errors_total": 0,
    "status_codes": defaultdict(int),
    "latencies_ms": [],
}
_MAX_LATENCY_SAMPLES = 1000

# Per-IP safety-net limit for routes without their own rate_limit()
# dependency. Endpoint-specific limits still apply on top of this.
RATE_LIMIT_MAX_REQUESTS = 100
RATE_LIMIT_WINDOW_SECONDS = 60


class RateLimitMiddleware:
    """Per-IP rate-limit safety net for every HTTP route.

    Uses the app's shared limiter (Redis when available, in-process
    otherwise) and reads get_limiter() per request so test resets and
    degraded-mode switches take effect. If the limiter itself fails,
    the request proceeds: availability beats a hard failure here,
    while endpoint-specific limits remain authoritative.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        try:
            limiter = get_limiter()
            key = f"ip:{resolve_client_ip(Request(scope, receive))}"
        except Exception as exc:
            logger.warning("Rate limit middleware unavailable (best-effort): %s", exc)
            await self.app(scope, receive, send)
            return

        try:
            await limiter.check(
                key,
                RATE_LIMIT_MAX_REQUESTS,
                RATE_LIMIT_WINDOW_SECONDS,
            )
        except RateLimitExceeded as exc:
            response = JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Try again later."},
                headers={"Retry-After": str(exc.retry_after)},
            )
            await response(scope, receive, send)
            return
        except Exception as exc:
            logger.warning("Rate limit check failed (best-effort): %s", exc)

        await self.app(scope, receive, send)


class MetricsMiddleware:
    """
    Lightweight request metrics.  Data is exposed via the
    ``/metrics`` endpoint (see ``app.main``).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 0

        async def send_wrapper(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message.get("status", 0)
            await send(message)

        await self.app(scope, receive, send_wrapper)

        elapsed_ms = (time.perf_counter() - start) * 1000

        _metrics["requests_total"] += 1
        _metrics["status_codes"][status_code] += 1
        if status_code >= 500:
            _metrics["errors_total"] += 1
        if len(_metrics["latencies_ms"]) < _MAX_LATENCY_SAMPLES:
            _metrics["latencies_ms"].append(round(elapsed_ms, 2))

        from app.metrics import inc_counter

        inc_counter("http_requests_total")
        inc_counter(f"http_requests_{status_code}")
        if status_code >= 400:
            inc_counter("http_errors_total")
            if status_code >= 500:
                route = getattr(scope.get("route"), "path", None) or scope.get("path", "unknown")
                inc_counter(f"http_errors_route:{route}")


def get_metrics():
    """Return a snapshot of the current metrics."""
    latencies = sorted(_metrics["latencies_ms"])
    n = len(latencies)
    return {
        "requests_total": _metrics["requests_total"],
        "errors_total": _metrics["errors_total"],
        "status_codes": dict(_metrics["status_codes"]),
        "latency": {
            "samples": n,
            "p50_ms": latencies[n // 2] if n else 0,
            "p95_ms": latencies[int(n * 0.95)] if n else 0,
            "p99_ms": latencies[int(n * 0.99)] if n else 0,
        },
    }
