"""Auth routes are rate limited per client IP (429 past the limit).

Each test lowers the relevant limiter to 2 hits so the boundary is
exercised without hammering the endpoint; the conftest reset fixture
clears limiter state between tests.
"""

import uuid

import pytest

from app.core.rate_limit import (
    login_limiter,
    password_recovery_limiter,
    signup_limiter,
)

pytestmark = pytest.mark.integration

FORM_HEADERS = {"Content-Type": "application/x-www-form-urlencoded"}


def test_login_rate_limited(client, monkeypatch):
    monkeypatch.setattr(login_limiter, "limit", 2)
    credentials = {"username": "nobody@example.com", "password": "wrong-password"}
    for _ in range(2):
        res = client.post(
            "/api/v1/login/access-token", data=credentials, headers=FORM_HEADERS
        )
        assert res.status_code == 401, res.text
    res = client.post(
        "/api/v1/login/access-token", data=credentials, headers=FORM_HEADERS
    )
    assert res.status_code == 429, res.text
    assert res.json()["detail"] == "Too many requests. Please try again later."
    assert int(res.headers["Retry-After"]) >= 1


def test_password_recovery_rate_limited(client, monkeypatch):
    monkeypatch.setattr(password_recovery_limiter, "limit", 2)
    for _ in range(2):
        res = client.post("/api/v1/password-recovery/nobody-here@example.com")
        assert res.status_code == 200, res.text
    res = client.post("/api/v1/password-recovery/nobody-here@example.com")
    assert res.status_code == 429, res.text


def test_signup_rate_limited(client, monkeypatch):
    monkeypatch.setattr(signup_limiter, "limit", 2)
    email = f"signup-{uuid.uuid4().hex[:8]}@example.com"
    payload = {"email": email, "password": "a-strong-password-123"}
    res = client.post("/api/v1/users/signup", json=payload)
    assert res.status_code == 201, res.text
    # Second attempt (duplicate email) is still under the limit.
    res = client.post("/api/v1/users/signup", json=payload)
    assert res.status_code == 302, res.text
    res = client.post("/api/v1/users/signup", json=payload)
    assert res.status_code == 429, res.text


def test_rate_limit_is_per_client_ip(client, monkeypatch):
    monkeypatch.setattr(password_recovery_limiter, "limit", 1)
    url = "/api/v1/password-recovery/nobody-here@example.com"
    assert client.post(url, headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 200
    assert client.post(url, headers={"X-Forwarded-For": "203.0.113.7"}).status_code == 429
    # A different caller IP has its own bucket.
    assert client.post(url, headers={"X-Forwarded-For": "203.0.113.8"}).status_code == 200
    # Spoofing a leftmost entry does not help: the proxy-appended
    # (rightmost) entry is the key.
    spoofed = {"X-Forwarded-For": "198.51.100.99, 203.0.113.7"}
    assert client.post(url, headers=spoofed).status_code == 429
