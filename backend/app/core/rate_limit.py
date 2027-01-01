"""In-process sliding-window rate limiting for unauthenticated auth routes.

No new infrastructure: each limiter keeps per-key timestamps in memory.
That is deliberately simple for the current single-instance deployment;
if the API is ever scaled to multiple replicas the limits become
per-replica and this should move to a shared store.

Client IP choice: the API runs behind Railway's edge proxy and uvicorn is
started without ``--forwarded-allow-ips`` for that proxy, so
``request.client.host`` is the proxy, not the caller -- keying on it would
put every user in one shared bucket. We therefore read
``X-Forwarded-For`` but take the *rightmost* entry, the one appended by
the nearest (trusted) proxy, rather than the leftmost, which a caller can
spoof by sending their own header. If Railway replaces the header instead
of appending, the single entry is still the caller. This assumes the only
ingress is the Railway edge; if the app is ever exposed directly, the
header becomes caller-controlled and this must be revisited. Entries that
do not parse as an IP address are ignored in favour of
``request.client.host``.
"""

from __future__ import annotations

import ipaddress
import math
import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import HTTPException, Request, status

# Sweep expired keys once the store grows past this many entries so a
# stream of distinct IPs cannot grow memory without bound.
_MAX_TRACKED_KEYS = 10_000


class SlidingWindowRateLimiter:
    """Allow at most ``limit`` hits per key within ``window_seconds``."""

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.limit = limit
        self.window_seconds = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> float | None:
        """Record a hit for ``key``.

        Returns ``None`` if the hit is allowed, otherwise the number of
        seconds until the oldest hit in the window expires (the
        ``Retry-After`` value). Rejected hits are not recorded, so being
        limited does not extend the window.
        """
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.limit:
                return max(1.0, hits[0] + self.window_seconds - now)
            hits.append(now)
            if len(self._hits) > _MAX_TRACKED_KEYS:
                self._sweep(cutoff)
            return None

    def _sweep(self, cutoff: float) -> None:
        stale = [
            key
            for key, hits in self._hits.items()
            if not hits or hits[-1] <= cutoff
        ]
        for key in stale:
            del self._hits[key]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# Per-IP limits for the unauthenticated auth routes. Generous enough for
# normal use (including shared NAT egress) while blunting credential
# stuffing, recovery-email flooding, and signup abuse.
login_limiter = SlidingWindowRateLimiter(limit=10, window_seconds=5 * 60)
password_recovery_limiter = SlidingWindowRateLimiter(
    limit=5, window_seconds=15 * 60
)
signup_limiter = SlidingWindowRateLimiter(limit=5, window_seconds=15 * 60)

_ALL_LIMITERS = (login_limiter, password_recovery_limiter, signup_limiter)


def reset_rate_limiters() -> None:
    """Clear all limiter state. Used by the test suite between tests."""
    for limiter in _ALL_LIMITERS:
        limiter.reset()


def client_ip(request: Request) -> str:
    """Best-effort caller IP; see the module docstring for the rationale."""
    forwarded = request.headers.get("x-forwarded-for", "")
    entries = [entry.strip() for entry in forwarded.split(",") if entry.strip()]
    if entries:
        try:
            return str(ipaddress.ip_address(entries[-1]))
        except ValueError:
            pass
    if request.client is not None:
        return request.client.host
    return "unknown"


def rate_limit(limiter: SlidingWindowRateLimiter) -> Callable[[Request], None]:
    """FastAPI dependency enforcing ``limiter`` per client IP."""

    def dependency(request: Request) -> None:
        retry_after = limiter.check(client_ip(request))
        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(math.ceil(retry_after))},
            )

    return dependency
