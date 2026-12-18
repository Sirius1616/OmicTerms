"""Issue 116 — UCSC client honesty tests (offline, mocked transport).

Cache integrity re-verification on hit, the process-shared rate limiter,
and exactly one retry on transient 5xx/timeout (never on 4xx).
"""

import hashlib
import json

import httpx
import pytest

from app.core.config import settings
from app.integration.repositories import ucsc

pytestmark = pytest.mark.unit

SEQUENCE = "ACGTACGTACGTACGTACGTACGTACGTAC"  # 30 bp, chr1:0-30


@pytest.fixture()
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "REFERENCE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "REFERENCE_RATE_INTERVAL_SECONDS", 0.0)
    return tmp_path


def _ok_handler(calls: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        params = dict(request.url.params)
        start0, end0 = int(params["start"]), int(params["end"])
        return httpx.Response(
            200,
            json={
                "genome": params["genome"],
                "chrom": params["chrom"],
                "start": start0,
                "end": end0,
                "dna": (SEQUENCE * 10)[start0:end0],
            },
        )

    return handler


def _client(handler) -> ucsc.UcscClient:
    return ucsc.UcscClient(
        transport=httpx.MockTransport(handler),
        rate_limiter=ucsc._RateLimiter(),
    )


def _fetch(client: ucsc.UcscClient) -> ucsc.ReferenceSequence:
    return ucsc.fetch_reference_sequence("hg38", "chr1", 0, 30, client=client)


def _cache_path(cache_dir):
    return cache_dir / f"{ucsc.cache_key('hg38', 'chr1', 0, 30)}.json"


def test_valid_cache_hit_serves_without_network(cache_dir):
    calls: list[httpx.Request] = []
    client = _client(_ok_handler(calls))
    first = _fetch(client)
    second = _fetch(client)
    assert len(calls) == 1
    assert first.retrieval["cache_hit"] is False
    assert second.retrieval["cache_hit"] is True
    assert second.sequence == SEQUENCE
    expected_sha = hashlib.sha256(SEQUENCE.encode("utf-8")).hexdigest()
    assert second.retrieval["sequence_sha256"] == expected_sha


@pytest.mark.parametrize(
    "mutate",
    [
        # Same length, one base flipped: only the sha256 re-check catches it.
        lambda entry: entry.update(sequence="T" + entry["sequence"][1:]),
        # Truncated sequence: length no longer matches the span.
        lambda entry: entry.update(sequence=entry["sequence"][:-1]),
        # Legacy entry written before sequence hashes existed.
        lambda entry: entry.pop("sequence_sha256"),
        # Missing provenance keys.
        lambda entry: entry.pop("fetched_at"),
        # Coordinates that do not match the request.
        lambda entry: entry.update(end0=31),
        # Wrong-typed sequence.
        lambda entry: entry.update(sequence=None),
    ],
    ids=[
        "tampered-base",
        "truncated",
        "legacy-no-hash",
        "missing-key",
        "wrong-coords",
        "wrong-type",
    ],
)
def test_corrupt_cache_is_refetched_never_served(cache_dir, mutate):
    calls: list[httpx.Request] = []
    client = _client(_ok_handler(calls))
    _fetch(client)
    path = _cache_path(cache_dir)
    entry = json.loads(path.read_text(encoding="utf-8"))
    mutate(entry)
    path.write_text(json.dumps(entry), encoding="utf-8")

    refetched = _fetch(client)
    assert len(calls) == 2  # went back to the network
    assert refetched.retrieval["cache_hit"] is False
    assert refetched.sequence == SEQUENCE  # the true sequence, not the cache

    # The refetch repaired the cache: the next fetch is a verified hit.
    third = _fetch(client)
    assert len(calls) == 2
    assert third.retrieval["cache_hit"] is True


def test_unreadable_cache_json_is_refetched(cache_dir):
    calls: list[httpx.Request] = []
    client = _client(_ok_handler(calls))
    _cache_path(cache_dir).write_text("{not json", encoding="utf-8")
    result = _fetch(client)
    assert len(calls) == 1
    assert result.sequence == SEQUENCE
    assert result.retrieval["cache_hit"] is False


def test_corrupt_cache_with_failing_refetch_errors_honestly(cache_dir):
    calls: list[httpx.Request] = []
    _fetch(_client(_ok_handler(calls)))
    path = _cache_path(cache_dir)
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["sequence"] = "T" * 30  # corrupt, same length
    path.write_text(json.dumps(entry), encoding="utf-8")

    failing_calls: list[httpx.Request] = []

    def always_500(request: httpx.Request) -> httpx.Response:
        failing_calls.append(request)
        return httpx.Response(500, json={"error": "boom"})

    with pytest.raises(ucsc.UcscError, match="HTTP 500"):
        _fetch(_client(always_500))
    # One retry, then the honest error — the corrupt cache was not served.
    assert len(failing_calls) == 2


def test_one_retry_on_5xx_then_success(cache_dir):
    calls: list[httpx.Request] = []
    ok = _ok_handler(calls)

    def flaky(request: httpx.Request) -> httpx.Response:
        if not calls:
            calls.append(request)
            return httpx.Response(503, json={"error": "busy"})
        return ok(request)

    result = _fetch(_client(flaky))
    assert len(calls) == 2
    assert result.sequence == SEQUENCE


def test_retry_exhausted_on_persistent_5xx(cache_dir):
    calls: list[httpx.Request] = []

    def always_500(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(500, json={"error": "boom"})

    with pytest.raises(ucsc.UcscError, match="HTTP 500: boom"):
        _fetch(_client(always_500))
    assert len(calls) == 2  # initial attempt + exactly one retry


def test_one_retry_on_timeout_then_success(cache_dir):
    calls: list[httpx.Request] = []
    ok = _ok_handler(calls)

    def flaky(request: httpx.Request) -> httpx.Response:
        if not calls:
            calls.append(request)
            raise httpx.ReadTimeout("slow", request=request)
        return ok(request)

    result = _fetch(_client(flaky))
    assert len(calls) == 2
    assert result.sequence == SEQUENCE


def test_retry_exhausted_on_persistent_timeout(cache_dir):
    calls: list[httpx.Request] = []

    def always_timeout(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ucsc.UcscError, match="timed out after one retry"):
        _fetch(_client(always_timeout))
    assert len(calls) == 2


def test_no_retry_on_4xx(cache_dir):
    calls: list[httpx.Request] = []

    def not_found(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(404, json={"error": "no such chrom"})

    with pytest.raises(ucsc.UcscError, match="HTTP 404: no such chrom"):
        _fetch(_client(not_found))
    assert len(calls) == 1


def test_rate_limiter_is_shared_across_clients(cache_dir, monkeypatch):
    # Fake clock: time only advances when the limiter sleeps.
    now = [1000.0]
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    shared = ucsc._RateLimiter(clock=lambda: now[0], sleep=fake_sleep)
    monkeypatch.setattr(ucsc, "_SHARED_RATE_LIMITER", shared)
    monkeypatch.setattr(settings, "REFERENCE_RATE_INTERVAL_SECONDS", 0.5)

    calls: list[httpx.Request] = []
    handler = _ok_handler(calls)
    # Two separately constructed clients, as the consensus path creates —
    # the second must still respect the first client's request time.
    first_client = ucsc.UcscClient(transport=httpx.MockTransport(handler))
    second_client = ucsc.UcscClient(transport=httpx.MockTransport(handler))
    assert first_client._rate_limiter is second_client._rate_limiter is shared

    first_client.get_sequence("hg38", "chr1", 0, 30)
    assert sleeps == []  # first request ever: nothing to wait for
    second_client.get_sequence("hg38", "chr1", 0, 30)
    assert sleeps == [pytest.approx(0.5)]
    # A third immediate request waits the full interval again.
    first_client.get_sequence("hg38", "chr1", 0, 30)
    assert sleeps == [pytest.approx(0.5), pytest.approx(0.5)]
