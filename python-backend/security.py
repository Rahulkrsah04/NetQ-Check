"""
NetQ Check — Production Security Controls
Provides:
  - Configurable CORS origin allowlist (never blind wildcard in production)
  - Thread-safe sliding-window rate limiter for auth & heavy upload/OCR routes
  - HTTP security response headers
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from functools import wraps
from typing import Callable, Deque, Dict, List

from flask import Response, jsonify, request


def get_allowed_origins() -> List[str]:
    """
    Resolve allowed CORS origins from ALLOWED_ORIGINS env var.
    Same-origin requests (when Flask serves the Vite bundle) do not require CORS,
    while explicit origins allow separated local dev/preview proxies.
    """
    raw = (os.environ.get("ALLOWED_ORIGINS") or "").strip()
    origins: List[str] = []
    if raw:
        for item in raw.split(","):
            cleaned = item.strip().rstrip("/")
            if cleaned and cleaned != "*":
                origins.append(cleaned)

    render_url = (os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if render_url and render_url not in origins:
        origins.append(render_url)

    if not origins:
        origins = [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4173",
            "http://localhost:4173",
        ]
    return origins


class SlidingWindowRateLimiter:
    """
    Thread-safe in-memory per-IP sliding window rate limiter.

    Limitation: Rate-limit counters reside in single-process memory (aligned with
    Dockerfile `--workers 1`), so they reset across container restarts and do not
    share state across horizontally scaled multi-worker instances without Redis.
    """

    def __init__(self, max_keys: int = 10000) -> None:
        self._lock = threading.Lock()
        self._max_keys = max_keys
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            if len(self._buckets) >= self._max_keys and key not in self._buckets:
                stale_keys = [
                    k for k, q in self._buckets.items()
                    if not q or q[-1] <= cutoff
                ]
                for stale in stale_keys:
                    self._buckets.pop(stale, None)
                if len(self._buckets) >= self._max_keys:
                    return False, window_seconds

            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(1, int(bucket[0] + window_seconds - now))
                return False, retry_after
            bucket.append(now)
            return True, 0


_rate_limiter = SlidingWindowRateLimiter()


def is_rate_limit_enabled() -> bool:
    flag = (os.environ.get("NETQ_DISABLE_RATE_LIMIT") or "").strip().lower()
    return flag not in {"1", "true", "yes", "on"}


def get_client_ip() -> str:
    # ProxyFix already resolves the single trusted reverse-proxy hop.
    return request.remote_addr or "unknown"


def rate_limit(scope: str, max_requests: int = 60, window_seconds: int = 60) -> Callable:
    """Flask route decorator enforcing per-IP sliding-window rate limits."""

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not is_rate_limit_enabled():
                return fn(*args, **kwargs)

            key = f"{scope}:{get_client_ip()}"
            allowed, retry_after = _rate_limiter.check(key, max_requests=max_requests, window_seconds=window_seconds)
            if not allowed:
                resp = jsonify(
                    {
                        "success": False,
                        "code": "RATE_LIMITED",
                        "error": f"Too many requests for '{scope}'. Please retry after {retry_after}s.",
                    }
                )
                resp.status_code = 429
                resp.headers["Retry-After"] = str(retry_after)
                return resp
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def apply_security_headers(response: Response) -> Response:
    """Attach baseline HTTP hardening headers to all Flask responses."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "object-src 'none'; base-uri 'self'; frame-ancestors 'none';",
    )
    response.headers.setdefault(
        "Permissions-Policy",
        "camera=(self), microphone=(), geolocation=()",
    )
    if request.is_secure:
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    return response
