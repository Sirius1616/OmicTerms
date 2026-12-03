"""Story 67-A — open annotation snapshot loaders (ClinVar / gnomAD / VEP).

The variant-evidence dossier annotates variants from **cached, versioned
snapshot files** — never from live network queries and never from a model
guess. Each snapshot lives under ``ANNOTATION_SNAPSHOT_DIR/<source>/`` as a
single ``.tsv`` (optionally gzipped) whose leading ``#`` lines carry
``key=value`` metadata (source, fetched date, generator). The snapshot's
version is the sha256 of its raw bytes, recorded in every artifact so a
result can always be traced to the exact data it was built from.

Policies:

- **Not configured is honest**: an empty/absent snapshot directory is not an
  error — evidence items report ``not_configured`` instead of pretending the
  source was queried.
- **Malformed is fatal**: a snapshot file that exists but cannot be parsed
  fails the run with an actionable message — silently ignoring a configured
  source would make the dossier lie.
- **Assembly honesty (gnomAD)**: a gnomAD snapshot is built for one specific
  assembly; comparing against a variant from a different assembly is refused
  outright (never a cross-assembly comparison).
"""

from __future__ import annotations

import gzip
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.services.consensus import normalize_chrom


class SnapshotError(Exception):
    """A configured snapshot file exists but cannot be parsed."""


class SnapshotMissing(Exception):
    """No snapshot file is configured for the source."""


@dataclass(frozen=True)
class ClinvarRecord:
    clinical_significance: str | None
    condition: str | None
    review_status: str | None


@dataclass(frozen=True)
class GnomadRecord:
    grpmax_af: float | None
    popmax_af: float | None
    popmax_pop: str | None
    hom_count: int | None


@dataclass(frozen=True)
class VepRecord:
    consequence: str | None
    amino_acids: str | None
    gene_id: str | None
    gene_symbol: str | None
    transcript_id: str | None


@dataclass(frozen=True)
class Snapshot:
    source: str
    meta: dict[str, Any]
    sha256: str
    clinvar: dict[tuple[str, int, str, str], ClinvarRecord]
    gnomad: dict[tuple[str, int, str, str], GnomadRecord]
    vep: dict[tuple[str, int, str, str], VepRecord]
    assembly: str | None  # gnomAD snapshots declare their assembly


def source_dir(source: str, override: Path | None = None) -> Path:
    if override is not None:
        return override
    root = Path(settings.ANNOTATION_SNAPSHOT_DIR)
    if not root.is_absolute():
        from app.services.extraction_job import APP_ROOT

        root = APP_ROOT / root
    return root / source


def _snapshot_file(directory: Path) -> Path | None:
    """The single snapshot file in the directory, or None when absent."""
    if not directory.is_dir():
        return None
    candidates = sorted(
        p for p in directory.iterdir() if p.name.endswith((".tsv", ".tsv.gz"))
    )
    if not candidates:
        return None
    if len(candidates) > 1:
        names = ", ".join(p.name for p in candidates)
        raise SnapshotError(
            f"Ambiguous {directory.name} snapshot: multiple files present "
            f"({names}) — keep exactly one snapshot file per source"
        )
    return candidates[0]


def _read_bytes(path: Path) -> bytes:
    raw = path.read_bytes()
    if raw.startswith(b"\x1f\x8b"):
        try:
            return gzip.decompress(raw)
        except (OSError, EOFError) as exc:
            raise SnapshotError(
                f"Cannot decompress gzipped snapshot {path.name}: {exc}"
            ) from exc
    return raw


def _parse_optional_float(value: str) -> float | None:
    token = value.strip()
    if not token or token == ".":
        return None
    try:
        return float(token)
    except ValueError as exc:
        raise SnapshotError(f"Snapshot AF value {token!r} is not a number") from exc


def _parse_optional_int(value: str) -> int | None:
    token = value.strip()
    if not token or token == ".":
        return None
    try:
        return int(token)
    except ValueError as exc:
        raise SnapshotError(f"Snapshot count {token!r} is not an integer") from exc


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    token = value.strip()
    return token if token and token != "." else None


def load_snapshot(source: str, directory: Path | None = None) -> Snapshot:
    """Load one source's snapshot.

    Raises :class:`SnapshotMissing` when no snapshot file is configured (the
    caller decides how to surface that — the dossier reports
    ``not_configured`` rather than pretending the source was queried) and
    :class:`SnapshotError` when a configured file cannot be parsed.
    """
    path = _snapshot_file(source_dir(source, directory))
    if path is None:
        raise SnapshotMissing(
            f"No {source} snapshot file is configured "
            f"(expected one under ANNOTATION_SNAPSHOT_DIR/{source})"
        )
    raw = _read_bytes(path)
    digest = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8", errors="replace")
    meta: dict[str, Any] = {}
    rows: list[list[str]] = []
    header: list[str] | None = None
    for line in text.splitlines():
        stripped = line.rstrip("\r")
        if not stripped:
            continue
        if stripped.startswith("#"):
            if "=" in stripped:
                meta_key, _, value = stripped[1:].partition("=")
                meta[meta_key.strip().lower()] = value.strip()
            continue
        parts = stripped.split("\t")
        if header is None:
            header = [column.strip().lower() for column in parts]
            continue
        rows.append(parts)
    if header is None:
        raise SnapshotError(f"{source} snapshot {path.name} has no column header line")

    def column(name: str, parts: list[str]) -> str | None:
        try:
            return parts[header.index(name)]
        except ValueError, IndexError:
            return None

    def key_of(parts: list[str]) -> tuple[str, int, str, str] | None:
        chrom = _clean(column("chrom", parts))
        pos = _clean(column("pos", parts))
        ref = _clean(column("ref", parts))
        alt = _clean(column("alt", parts))
        if chrom is None or pos is None or ref is None or alt is None:
            return None
        try:
            position = int(pos)
        except ValueError as exc:
            raise SnapshotError(
                f"{source} snapshot has non-integer POS {pos!r}"
            ) from exc
        if position < 1:
            raise SnapshotError(f"{source} snapshot has non-positive POS {pos!r}")
        return normalize_chrom(chrom), position, ref.upper(), alt.upper()

    clinvar: dict[tuple[str, int, str, str], ClinvarRecord] = {}
    gnomad: dict[tuple[str, int, str, str], GnomadRecord] = {}
    vep: dict[tuple[str, int, str, str], VepRecord] = {}
    assembly = _clean(meta.get("assembly"))
    for parts in rows:
        key = key_of(parts)
        if key is None:
            continue
        if source == "clinvar":
            clinvar[key] = ClinvarRecord(
                clinical_significance=_clean(column("clinical_significance", parts)),
                condition=_clean(column("condition", parts)),
                review_status=_clean(column("review_status", parts)),
            )
        elif source == "gnomad":
            gnomad[key] = GnomadRecord(
                grpmax_af=_parse_optional_float(column("grpmax_af", parts) or "."),
                popmax_af=_parse_optional_float(column("popmax_af", parts) or "."),
                popmax_pop=_clean(column("popmax_pop", parts)),
                hom_count=_parse_optional_int(column("hom_count", parts) or "."),
            )
        elif source == "vep":
            vep[key] = VepRecord(
                consequence=_clean(column("consequence", parts)),
                amino_acids=_clean(column("amino_acids", parts)),
                gene_id=_clean(column("gene_id", parts)),
                gene_symbol=_clean(column("gene_symbol", parts)),
                transcript_id=_clean(column("transcript_id", parts)),
            )
        else:  # pragma: no cover — guarded by callers
            raise SnapshotError(f"Unknown snapshot source {source!r}")

    meta.setdefault("source", source)
    meta["file"] = path.name
    meta["records"] = len(clinvar) + len(gnomad) + len(vep)
    return Snapshot(
        source=source,
        meta=meta,
        sha256=digest,
        clinvar=clinvar,
        gnomad=gnomad,
        vep=vep,
        assembly=assembly,
    )
