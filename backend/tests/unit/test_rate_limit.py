"""Unit tests for the sliding-window auth rate limiter."""

import pytest
from starlette.requests import Request

from app.core.rate_limit import SlidingWindowRateLimiter, client_ip

pytestmark = pytest.mark.unit


class FakeClock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _request(headers: dict[str, str] | None = None, client_host: str = "10.0.0.9"):
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [
            (name.lower().encode(), value.encode())
            for name, value in (headers or {}).items()
        ],
        "client": (client_host, 12345),
    }
    return Request(scope)


class TestSlidingWindowRateLimiter:
    def test_allows_up_to_limit_then_blocks(self):
        limiter = SlidingWindowRateLimiter(limit=3, window_seconds=60, clock=FakeClock())
        assert limiter.check("1.2.3.4") is None
        assert limiter.check("1.2.3.4") is None
        assert limiter.check("1.2.3.4") is None
        retry_after = limiter.check("1.2.3.4")
        assert retry_after is not None
        assert 0 < retry_after <= 60

    def test_keys_are_independent(self):
        limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60, clock=FakeClock())
        assert limiter.check("1.2.3.4") is None
        assert limiter.check("5.6.7.8") is None
        assert limiter.check("1.2.3.4") is not None

    def test_window_slides(self):
        clock = FakeClock()
        limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60, clock=clock)
        assert limiter.check("1.2.3.4") is None
        clock.advance(30)
        assert limiter.check("1.2.3.4") is None
        assert limiter.check("1.2.3.4") is not None
        # Only the first hit has expired; one slot frees up, not both.
        clock.advance(31)
        assert limiter.check("1.2.3.4") is None
        assert limiter.check("1.2.3.4") is not None

    def test_rejected_hits_do_not_extend_window(self):
        clock = FakeClock()
        limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60, clock=clock)
        assert limiter.check("1.2.3.4") is None
        clock.advance(59)
        assert limiter.check("1.2.3.4") is not None
        clock.advance(2)
        assert limiter.check("1.2.3.4") is None

    def test_reset_clears_state(self):
        limiter = SlidingWindowRateLimiter(limit=1, window_seconds=60, clock=FakeClock())
        assert limiter.check("1.2.3.4") is None
        assert limiter.check("1.2.3.4") is not None
        limiter.reset()
        assert limiter.check("1.2.3.4") is None


class TestClientIp:
    def test_falls_back_to_client_host_without_header(self):
        assert client_ip(_request()) == "10.0.0.9"

    def test_uses_rightmost_forwarded_entry(self):
        # The rightmost entry is appended by the trusted proxy; anything
        # left of it may be caller-supplied and must not be trusted.
        request = _request({"x-forwarded-for": "1.1.1.1, 2.2.2.2, 3.3.3.3"})
        assert client_ip(request) == "3.3.3.3"

    def test_ignores_unparseable_forwarded_entry(self):
        request = _request({"x-forwarded-for": "not-an-ip"})
        assert client_ip(request) == "10.0.0.9"
