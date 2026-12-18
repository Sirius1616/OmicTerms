"""UCSC Genome Browser reference sequence client (Story 68-A).

Fetches reference sequence spans from the public ``getData/sequence``
endpoint of the UCSC Genome Browser API. Policies:

- **Fixed host**: only ``settings.REFERENCE_BASE_URL`` is ever contacted;
  chrom/genome are validated before the request, region size is hard-capped,
  and parameters travel as encoded query params — no user input reaches the
  URL host or path.
- **Content-addressed cache**: every response is stored under
  ``REFERENCE_CACHE_DIR/{sha256(key)}.json`` keyed by the exact request
  (genome, chrom, start, end), so repeat runs never re-contact the network
  and the cached payload carries the original retrieval time.
- **Cache integrity** (issue 116): a cache hit is never trusted blindly —
  the stored genome/chrom/coordinates must match the request, the sequence
  length must equal the requested span, and the sequence must hash to the
  stored ``sequence_sha256``. Anything else (corrupt JSON, missing keys,
  a legacy entry written before sequence hashes existed, a tampered base)
  is treated as a miss and refetched; corrupt bytes are never served, and
  if the refetch fails the error is reported honestly.
- **Shared rate cap** (issue 116): one module-level rate limiter is shared
  by every client instance, so constructing a fresh client per fetch (as
  the consensus path does) cannot defeat the interval between requests.
- **One transient retry** (issue 116): a 5xx response or a timeout is
  retried exactly once; 4xx and other failures are reported immediately.
- **Honest failures**: UCSC error responses, truncated sequences, or I/O
  problems raise :class:`UcscError` with the server's own message — nothing
  is invented.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.core.config import settings

SUPPORTED_GENOMES = {"hg38": "grch38", "hg19": "grch37"}
_CHROM_RE_CHUNK = r"([0-9]{1,2}|X|Y|M)"


class UcscError(Exception):
    """Reference retrieval failed for an honest, reportable reason."""


@dataclass(frozen=True)
class ReferenceSequence:
    genome: str
    chrom: str
    start0: int
    end0: int
    sequence: str
    retrieval: dict[str, Any]


def valid_chrom(chrom: str) -> bool:
    import re

    return re.fullmatch(rf"chr{_CHROM_RE_CHUNK}", chrom) is not None


def cache_key(genome: str, chrom: str, start0: int, end0: int) -> str:
    payload = json.dumps(
        {
            "genome": genome,
            "chrom": chrom,
            "start": start0,
            "end": end0,
            "source": "ucsc-getData-sequence",
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def sequence_sha256(sequence: str) -> str:
    """sha256 of the sequence string itself (UTF-8), for cache integrity
    and payload provenance — distinct from the raw-response hash."""
    return hashlib.sha256(sequence.encode("utf-8")).hexdigest()


def _cache_dir() -> Path:
    from app.services.extraction_job import APP_ROOT

    root = Path(settings.REFERENCE_CACHE_DIR)
    if not root.is_absolute():
        root = APP_ROOT / root
    return root


class _RateLimiter:
    """Minimum interval between UCSC requests, shared across clients.

    The clock/sleep pair is injectable so tests can prove the sharing
    without waiting in real time. The lock is held across the sleep:
    concurrent callers queue behind the wait instead of stampeding the
    moment it ends.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_request: float | None = None

    def wait(self, interval: float) -> None:
        with self._lock:
            now = self._clock()
            if self._last_request is not None and interval > 0:
                remaining = interval - (now - self._last_request)
                if remaining > 0:
                    self._sleep(remaining)
                    now = self._clock()
            self._last_request = now


# One limiter for the whole process (issue 116): a fresh UcscClient per
# fetch used to reset the cap every time, so it never actually capped.
_SHARED_RATE_LIMITER = _RateLimiter()


class UcscClient:
    """HTTPS client for the UCSC Genome Browser API with a shared rate cap."""

    def __init__(
        self,
        base_url: str | None = None,
        transport: httpx.BaseTransport | None = None,
        rate_limiter: _RateLimiter | None = None,
    ) -> None:
        self._base = base_url or settings.REFERENCE_BASE_URL
        self._http = httpx.Client(
            base_url=self._base,
            timeout=httpx.Timeout(
                settings.REFERENCE_TIMEOUT_SECONDS,
                read=settings.REFERENCE_TIMEOUT_SECONDS * 2,
            ),
            follow_redirects=True,
            transport=transport,
        )
        self._rate_limiter = (
            rate_limiter if rate_limiter is not None else _SHARED_RATE_LIMITER
        )

    def get_sequence(
        self, genome: str, chrom: str, start0: int, end0: int
    ) -> tuple[str, str, str]:
        """Return (sequence, source_url, raw-response sha256) for the
        half-open region ``[start0, end0)``.

        One retry on a transient failure (5xx or timeout); 4xx responses
        and other transport errors fail immediately as :class:`UcscError`.
        """
        path = "/getData/sequence"
        params = {
            "genome": genome,
            "chrom": chrom,
            "start": str(start0),
            "end": str(end0),
        }
        for attempt in (1, 2):
            self._rate_limiter.wait(settings.REFERENCE_RATE_INTERVAL_SECONDS)
            try:
                response = self._http.get(path, params=params)
            except httpx.TimeoutException as exc:
                if attempt == 1:
                    continue
                raise UcscError(
                    f"UCSC request timed out after one retry: {exc}"
                ) from exc
            except httpx.TransportError as exc:
                raise UcscError(f"UCSC request failed: {exc}") from exc
            if response.status_code >= 500 and attempt == 1:
                response.close()
                continue
            if response.status_code != 200:
                raise UcscError(
                    f"UCSC request failed with HTTP "
                    f"{response.status_code}{_error_detail(response)}"
                )
            return self._parse_sequence(response, start0, end0)
        raise AssertionError("unreachable: retry loop always returns or raises")

    @staticmethod
    def _parse_sequence(
        response: httpx.Response, start0: int, end0: int
    ) -> tuple[str, str, str]:
        digest = hashlib.sha256(response.content).hexdigest()
        try:
            body = response.json()
        except ValueError as exc:
            raise UcscError(f"UCSC returned non-JSON content: {exc}") from exc
        if not isinstance(body, dict):
            raise UcscError("UCSC returned an unexpected response shape")
        if "error" in body:
            raise UcscError(f"UCSC error: {body['error']}")
        # getData/sequence returns the bases under "dna" (older wrappers
        # used "sequence"); accept both so the client matches the live API.
        sequence = body.get("dna") or body.get("sequence")
        if not isinstance(sequence, str):
            raise UcscError("UCSC response is missing the dna field")
        if len(sequence) != end0 - start0:
            raise UcscError(
                f"UCSC returned {len(sequence)} bp for a "
                f"{end0 - start0} bp request — response truncated"
            )
        url = str(response.request.url)
        return sequence.upper(), url, digest


def _error_detail(response: httpx.Response) -> str:
    """The server's own error message, when it sent one."""
    try:
        body = response.json()
    except ValueError:
        return ""
    if isinstance(body, dict) and body.get("error"):
        return f": {body['error']}"
    return ""


def _load_cached(
    path: Path, genome: str, chrom: str, start0: int, end0: int, key: str
) -> ReferenceSequence | None:
    """Load a cache entry only if it re-verifies against the request.

    Returns ``None`` — a miss, triggering a refetch — for anything that
    does not check out: unreadable/corrupt JSON, missing keys (including
    legacy entries with no ``sequence_sha256``), coordinates that do not
    match the request, a sequence whose length is not the requested span,
    or a sequence that does not hash to the stored digest (issue 116).
    """
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(cached, dict):
        return None
    sequence = cached.get("sequence")
    digest = cached.get("sequence_sha256")
    if (
        cached.get("genome") != genome
        or cached.get("chrom") != chrom
        or cached.get("start0") != start0
        or cached.get("end0") != end0
        or not isinstance(sequence, str)
        or len(sequence) != end0 - start0
        or not isinstance(digest, str)
        or digest != sequence_sha256(sequence)
        or not isinstance(cached.get("source_url"), str)
        or not isinstance(cached.get("fetched_at"), str)
        or not isinstance(cached.get("response_sha256"), str)
    ):
        return None
    return ReferenceSequence(
        genome=genome,
        chrom=chrom,
        start0=start0,
        end0=end0,
        sequence=sequence,
        retrieval={
            "source": "ucsc-getData-sequence",
            "source_url": cached["source_url"],
            "fetched_at": cached["fetched_at"],
            "response_sha256": cached["response_sha256"],
            "sequence_sha256": digest,
            "cache_key_sha256": key,
            "cache_hit": True,
        },
    )


def fetch_reference_sequence(
    genome: str,
    chrom: str,
    start0: int,
    end0: int,
    client: UcscClient | None = None,
) -> ReferenceSequence:
    """Fetch (or load from the content-addressed cache) one reference span.

    ``genome`` must be one of ``hg38``/``hg19`` and ``chrom`` the
    ``chr``-prefixed contig form the API expects. Region size is capped by
    ``REFERENCE_MAX_REGION_BP``. A cache entry that fails integrity
    re-verification is refetched and overwritten, never served.
    """
    if genome not in SUPPORTED_GENOMES:
        raise UcscError(
            f"Unsupported reference genome {genome!r}; supported: "
            + ", ".join(sorted(SUPPORTED_GENOMES))
        )
    if not valid_chrom(chrom):
        raise UcscError(
            f"Invalid contig {chrom!r}; expected the form chr7/chrX/chrM"
        )
    if start0 < 0 or end0 <= start0:
        raise UcscError("Invalid region: end must be greater than start")
    span = end0 - start0
    cap = settings.REFERENCE_MAX_REGION_BP
    if span > cap:
        raise UcscError(
            f"Region spans {span} bp; the reference fetch cap is {cap} bp"
        )

    key = cache_key(genome, chrom, start0, end0)
    directory = _cache_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{key}.json"
    if path.exists():
        cached = _load_cached(path, genome, chrom, start0, end0, key)
        if cached is not None:
            return cached
        # Corrupt / legacy / mismatched entry: fall through to a refetch
        # that overwrites it. If the refetch fails, UcscError propagates —
        # the corrupt sequence is never served as a fallback.

    fetcher = client or UcscClient()
    sequence, source_url, response_digest = fetcher.get_sequence(
        genome, chrom, start0, end0
    )
    fetched_at = datetime.now(UTC).isoformat()
    digest = sequence_sha256(sequence)
    payload = {
        "genome": genome,
        "chrom": chrom,
        "start0": start0,
        "end0": end0,
        "sequence": sequence,
        "sequence_sha256": digest,
        "source_url": source_url,
        "fetched_at": fetched_at,
        "response_sha256": response_digest,
    }
    tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return ReferenceSequence(
        genome=genome,
        chrom=chrom,
        start0=start0,
        end0=end0,
        sequence=sequence,
        retrieval={
            "source": "ucsc-getData-sequence",
            "source_url": source_url,
            "fetched_at": fetched_at,
            "response_sha256": response_digest,
            "sequence_sha256": digest,
            "cache_key_sha256": key,
            "cache_hit": False,
        },
    )
