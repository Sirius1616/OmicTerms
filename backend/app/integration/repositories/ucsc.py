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
- **Honest failures**: UCSC error responses, truncated sequences, or I/O
  problems raise :class:`UcscError` with the server's own message — nothing
  is invented.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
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


def _cache_dir() -> Path:
    from app.services.extraction_job import APP_ROOT

    root = Path(settings.REFERENCE_CACHE_DIR)
    if not root.is_absolute():
        root = APP_ROOT / root
    return root


class UcscClient:
    """HTTPS client for the UCSC Genome Browser API with a local rate cap."""

    def __init__(self, base_url: str | None = None) -> None:
        self._base = base_url or settings.REFERENCE_BASE_URL
        self._http = httpx.Client(
            base_url=self._base,
            timeout=httpx.Timeout(
                settings.REFERENCE_TIMEOUT_SECONDS,
                read=settings.REFERENCE_TIMEOUT_SECONDS * 2,
            ),
            follow_redirects=True,
        )
        self._last_request = 0.0

    def _respect_rate_cap(self) -> None:
        elapsed = time.monotonic() - self._last_request
        interval = settings.REFERENCE_RATE_INTERVAL_SECONDS
        if elapsed < interval:
            time.sleep(interval - elapsed)
        self._last_request = time.monotonic()

    def get_sequence(
        self, genome: str, chrom: str, start0: int, end0: int
    ) -> tuple[str, str, str]:
        """Return (sequence, source_url, raw-response sha256) for the
        half-open region ``[start0, end0)``."""
        self._respect_rate_cap()
        path = "/getData/sequence"
        response = self._http.get(
            path,
            params={
                "genome": genome,
                "chrom": chrom,
                "start": str(start0),
                "end": str(end0),
            },
        )
        response.raise_for_status()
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
    ``REFERENCE_MAX_REGION_BP``.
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
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise UcscError(f"Reference cache unreadable: {exc}") from exc
        return ReferenceSequence(
            genome=cached["genome"],
            chrom=cached["chrom"],
            start0=cached["start0"],
            end0=cached["end0"],
            sequence=cached["sequence"],
            retrieval={
                "source": "ucsc-getData-sequence",
                "source_url": cached["source_url"],
                "fetched_at": cached["fetched_at"],
                "response_sha256": cached["response_sha256"],
                "cache_key_sha256": key,
                "cache_hit": True,
            },
        )

    fetcher = client or UcscClient()
    sequence, source_url, response_digest = fetcher.get_sequence(
        genome, chrom, start0, end0
    )
    fetched_at = datetime.now(UTC).isoformat()
    payload = {
        "genome": genome,
        "chrom": chrom,
        "start0": start0,
        "end0": end0,
        "sequence": sequence,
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
            "cache_key_sha256": key,
            "cache_hit": False,
        },
    )
