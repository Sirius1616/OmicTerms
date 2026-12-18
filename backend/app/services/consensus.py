"""Story 68-A — deterministic region consensus reconstruction.

Reconstructs a consensus sequence for one reference region by applying a
variants document's calls onto the fetched reference. Deterministic by
construction: sorted variant application, explicit machine-readable skip
reasons, and a union-genotype rule — **any ALT in any sample applies the ALT**
(haplotype phasing is explicitly out of scope; the output says so).

Policies (deliberate, documented):

- **Coordinates**: the API takes 1-based inclusive ``start``/``end`` (VCF
  convention); internally everything is 0-based half-open
  (``start0 = start - 1``, ``end0 = end``).
- **Union GT**: if the VCF has genotype columns, a record applies when any
  sample carries any non-zero allele; an all-reference/missing genotype is
  skipped with ``no_alt_genotype``. Without genotype columns the file is
  treated as sites-only and the ALT applies.
- **FILTER honesty**: records whose FILTER is neither ``PASS`` nor ``.``
  (the VCF convention for "no filters applied", treated as unfiltered) are
  skipped with ``filter_not_pass`` unless the caller explicitly opts in with
  ``include_filtered=True``; the choice is stamped in the run params.
- **One ALT at a time**: multi-allelic records and symbolic/structural
  alleles are skipped with explicit reasons — the consensus never guesses.
- **REF honesty**: a record whose REF does not match the fetched reference
  (case-insensitive) is skipped with ``ref_mismatch`` — never force-applied.
- **Overlaps**: overlapping spans are resolved deterministically; the second
  overlapping record is skipped with ``overlaps_previous``.
- **Region honesty**: regions beyond the bundled GRCh38 contig lengths (or
  the VCF's own ``##contig`` declarations) are refused, never truncated.
"""

from __future__ import annotations

import gzip
import math
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlmodel import Session

from app.core.config import settings
from app.models import (
    AnalysisArtifact,
    AnalysisRun,
    DatasetMetadata,
    Document,
)
from app.services import artifacts
from app.services.compatibility import ASSEMBLY_ALIASES
from app.validation.vcf import ASSEMBLY_CONTIG_LENGTHS

TOOL_NAME = "variant-consensus"
TOOL_VERSION = "1.0"
ADAPTER_ID = "reference:ucsc:v1"

SYMBOLIC_RE = re.compile(r"[<>*.]")
_CONTIG_RE = re.compile(r"^chr(1[0-9]|2[0-2]|[1-9]|X|Y|M)$")


class ConsensusInputError(Exception):
    """An actionable input problem: the run fails with this message, the
    API never leaks a traceback."""


@dataclass(frozen=True)
class VariantRecord:
    """One VCF data line, minimally normalized for consensus application."""

    chrom: str  # contig without the chr prefix, as written
    pos: int  # 1-based, VCF convention
    ref: str
    alt: str  # first ALT allele
    multi_allelic: bool
    has_gt: bool
    carries_alt: bool  # union GT: any sample carries any non-zero allele
    line_number: int
    variant_id: str | None = None  # ID column; "." (missing) becomes None
    qual: float | None = None  # QUAL column; "." (missing) becomes None
    filter_status: str = "."  # FILTER column as written ("." = unfiltered)
    gt: tuple[str, ...] = ()  # per-sample GT strings, in sample order

    @property
    def passes_filter(self) -> bool:
        """PASS, or "." (no filters applied — unfiltered by VCF convention)."""
        return self.filter_status in ("PASS", ".")


def normalize_chrom(chrom: str) -> str:
    """``chr7`` and ``7`` refer to the same contig; compare without prefix."""
    return re.sub(r"^chr", "", chrom.strip(), flags=re.IGNORECASE)


def _canonical_assembly(value: str | None) -> str | None:
    if not value:
        return None
    lowered = value.strip().lower()
    return ASSEMBLY_ALIASES.get(lowered, lowered)


def resolve_genome(
    genome: str | None, declared_assembly: str | None
) -> tuple[str, str, bool]:
    """Resolve the UCSC genome + canonical assembly for the run.

    Returns (genome, canonical_assembly, assembly_declared). When neither a
    genome is requested nor an assembly declared, the current human reference
    ``hg38`` is used by default — but the payload records
    ``assembly_declared=False`` so the assumption is never mistaken for a
    verified choice. A conflict between the requested genome and the
    document's declared assembly refuses the run (the route → 422).
    """
    canonical_declared = _canonical_assembly(declared_assembly)
    if genome is None:
        if canonical_declared is None:
            return "hg38", "grch38", False
        resolved = {"grch38": "hg38", "grch37": "hg19"}.get(canonical_declared)
        if resolved is None:
            raise ConsensusInputError(
                f"Declared assembly {declared_assembly!r} has no supported "
                "reference genome (supported: hg38, hg19)"
            )
        return resolved, canonical_declared, True
    if genome not in ("hg38", "hg19"):
        raise ConsensusInputError(
            f"Unsupported genome {genome!r}; supported: hg38, hg19"
        )
    canonical_requested = {"hg38": "grch38", "hg19": "grch37"}[genome]
    if (
        canonical_declared is not None
        and canonical_declared != canonical_requested
    ):
        raise ConsensusInputError(
            f"Requested genome {genome} ({canonical_requested}) conflicts "
            f"with the document's declared assembly ({canonical_declared})"
        )
    return genome, canonical_requested, canonical_declared is not None


def validate_region(chrom: str, start: int, end: int) -> None:
    """Validate the 1-based inclusive region before any work happens."""
    if not chrom or not _CONTIG_RE.fullmatch(chrom.strip()):
        raise ConsensusInputError(
            f"Invalid contig {chrom!r}; expected chr1..chr22, chrX, chrY or "
            "chrM (chr-prefixed)"
        )
    if start < 1 or end < start:
        raise ConsensusInputError(
            "Invalid region: start must be ≥ 1 and end must be ≥ start "
            "(1-based inclusive)"
        )
    span = end - start + 1
    cap = settings.REFERENCE_MAX_REGION_BP
    if span > cap:
        raise ConsensusInputError(
            f"Region spans {span} bp; the cap is {cap} bp per consensus run"
        )


def _declared_contig_lengths(text: str) -> dict[str, int]:
    """``##contig=<ID=7,length=159...>`` header declarations, if present."""
    lengths: dict[str, int] = {}
    for line in text.splitlines():
        if not line.startswith("##contig="):
            continue
        match = re.search(r'ID=([^,>]+)', line)
        length_match = re.search(r"length=(\d+)", line)
        if match and length_match:
            lengths[normalize_chrom(match.group(1))] = int(length_match.group(1))
    return lengths


def enforce_contig_bounds(
    chrom: str, start: int, end: int, assembly: str, declared: dict[str, int]
) -> None:
    contig = normalize_chrom(chrom)
    limit = declared.get(contig)
    if limit is None and assembly == "grch38":
        limit = ASSEMBLY_CONTIG_LENGTHS.get("grch38", {}).get(contig)
    if limit is not None and end > limit:
        raise ConsensusInputError(
            f"Region end {end} exceeds {chrom} length {limit} "
            f"for assembly {assembly}"
        )


def _read_document_text(document: Document) -> str:
    from app.services.extraction_job import upload_dir

    path = upload_dir() / Path(document.file_url).name
    if not path.exists():
        raise ConsensusInputError(
            "The document's file is missing from storage — re-upload it "
            "before running consensus."
        )
    raw = path.read_bytes()[: 50_000_000]
    if raw.startswith(b"\x1f\x8b"):
        try:
            raw = gzip.decompress(raw)[: 50_000_000]
        except (OSError, EOFError) as exc:
            raise ConsensusInputError(f"Cannot decompress gzipped VCF: {exc}") from exc
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, ValueError):
            continue
    return raw.decode("utf-8", errors="replace")


def _union_gt(format_field: str, sample_values: list[str]) -> tuple[bool, bool]:
    """Return (has_gt, carries_alt) for one record's samples.

    ``carries_alt`` is the union rule: any sample carrying any non-zero,
    non-missing allele makes the record apply.
    """
    keys = format_field.split(":")
    if "GT" not in keys:
        return False, True
    gt_index = keys.index("GT")
    for value in sample_values:
        parts = value.split(":")
        if len(parts) <= gt_index:
            return True, False
        genotype = parts[gt_index]
        alleles = genotype.replace("|", "/").split("/")
        for allele in alleles:
            if allele not in ("", "0", "."):
                return True, True
    return True, False


def _gt_strings(format_field: str, sample_values: list[str]) -> tuple[str, ...]:
    """Per-sample GT strings for the payload, in sample order.

    A sample too short to carry the GT field reports "." (missing) rather
    than being dropped, so positions stay aligned with the sample columns.
    Union/carries semantics stay in ``_union_gt``.
    """
    keys = format_field.split(":")
    if "GT" not in keys:
        return ()
    gt_index = keys.index("GT")
    genotypes = []
    for value in sample_values:
        parts = value.split(":")
        genotypes.append(parts[gt_index] if len(parts) > gt_index else ".")
    return tuple(genotypes)


def _parse_qual(raw: str, line_number: int) -> float | None:
    """QUAL column: "." (or absent/empty) is missing -> None."""
    if raw in ("", "."):
        return None
    try:
        qual = float(raw)
    except ValueError as exc:
        raise ConsensusInputError(
            f"Malformed VCF record at line {line_number}: QUAL is not a number."
        ) from exc
    if not math.isfinite(qual):
        raise ConsensusInputError(
            f"Malformed VCF record at line {line_number}: QUAL is not finite."
        )
    return qual


def parse_vcf_records(text: str) -> tuple[list[VariantRecord], dict[str, int]]:
    """Parse VCF data lines into consensus-applicable records.

    Malformed data lines fail the run with an actionable message — the VCF
    validator should have caught structural problems upstream, and silently
    dropping records would make the consensus lie.
    """
    records: list[VariantRecord] = []
    header_seen = False
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.rstrip("\r")
        if not stripped:
            continue
        if stripped.startswith("#"):
            if stripped.startswith("#CHROM"):
                header_seen = True
            continue
        parts = stripped.split("\t")
        if not header_seen:
            raise ConsensusInputError(
                "VCF data rows appear before a #CHROM header line — run "
                "format validation on the document first."
            )
        if len(parts) < 5:
            raise ConsensusInputError(
                f"Malformed VCF record at line {line_number}: expected at "
                "least CHROM/POS/ID/REF/ALT columns."
            )
        try:
            pos = int(parts[1])
        except ValueError as exc:
            raise ConsensusInputError(
                f"Malformed VCF record at line {line_number}: POS is not an "
                "integer."
            ) from exc
        variant_id = parts[2] if parts[2] not in ("", ".") else None
        ref = parts[3].upper()
        alt_field = parts[4].upper()
        alts = alt_field.split(",")
        qual = _parse_qual(parts[5] if len(parts) > 5 else ".", line_number)
        filter_status = parts[6] if len(parts) > 6 and parts[6] else "."
        format_field = parts[8] if len(parts) > 8 else ""
        samples = parts[9:] if len(parts) > 9 else []
        has_gt, carries_alt = _union_gt(format_field, samples)
        records.append(
            VariantRecord(
                chrom=normalize_chrom(parts[0]),
                pos=pos,
                ref=ref,
                alt=alts[0],
                multi_allelic=len(alts) > 1,
                has_gt=has_gt,
                carries_alt=carries_alt,
                line_number=line_number,
                variant_id=variant_id,
                qual=qual,
                filter_status=filter_status,
                gt=_gt_strings(format_field, samples),
            )
        )
    contig_lengths = _declared_contig_lengths(text)
    return records, contig_lengths


def classify_and_apply(
    reference: str,
    region_start0: int,
    region_end0: int,
    records: list[VariantRecord],
    region_chrom: str,
    *,
    include_filtered: bool = False,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply the region's records onto ``reference`` deterministically.

    Returns (consensus_sequence, applied, skipped). Records are processed in
    ascending POS order; each carries one machine-readable skip reason or is
    applied once. Non-PASS records (FILTER neither "PASS" nor ".") are
    skipped with ``filter_not_pass`` unless ``include_filtered`` is set.
    Applied and skipped entries both carry id/qual/filter/gt as parsed.
    """
    region_contig = normalize_chrom(region_chrom)
    in_region: list[VariantRecord] = []
    skipped: list[dict[str, Any]] = []

    def entry(record: VariantRecord) -> dict[str, Any]:
        return {
            "chrom": record.chrom,
            "pos": record.pos,
            "id": record.variant_id,
            "ref": record.ref,
            "alt": record.alt,
            "qual": record.qual,
            "filter": record.filter_status,
            "gt": list(record.gt),
            "line": record.line_number,
        }

    def skip(record: VariantRecord, reason: str) -> None:
        skipped.append({**entry(record), "reason": reason})

    for record in sorted(
        records, key=lambda r: (r.pos, r.ref, r.alt, r.line_number)
    ):
        if record.chrom != region_contig:
            skip(record, "not_in_region")
            continue
        if SYMBOLIC_RE.search(record.ref) or SYMBOLIC_RE.search(record.alt):
            skip(record, "symbolic_or_unrepresentable")
            continue
        if record.multi_allelic:
            skip(record, "multi_allelic")
            continue
        if not record.ref or not record.alt:
            skip(record, "symbolic_or_unrepresentable")
            continue
        record_end0 = record.pos - 1 + len(record.ref)  # 0-based exclusive
        if record_end0 <= region_start0 or record.pos > region_end0:
            skip(record, "not_in_region")
            continue
        if (record.pos - 1) < region_start0 or record_end0 > region_end0:
            skip(record, "extends_outside_region")
            continue
        if not include_filtered and not record.passes_filter:
            skip(record, "filter_not_pass")
            continue
        if record.has_gt and not record.carries_alt:
            skip(record, "no_alt_genotype")
            continue
        in_region.append(record)

    # Rebuild the consensus from slices of the *original* reference plus
    # each applied ALT. Offsets are reference coordinates, so a
    # length-changing indel must never shift where later records land, and
    # the REF check always compares against the original reference — never
    # against an already-mutated sequence (issue 112).
    reference_upper = reference.upper()
    parts: list[str] = []
    cursor = 0  # next unconsumed offset into the reference
    applied: list[dict[str, Any]] = []
    prev_end0: int | None = None
    for record in in_region:
        record_start0 = record.pos - 1
        offset = record_start0 - region_start0
        record_end0 = record_start0 + len(record.ref)
        if prev_end0 is not None and record_start0 < prev_end0:
            skip(record, "overlaps_previous")
            continue
        observed = reference_upper[offset : offset + len(record.ref)]
        if observed != record.ref:
            skip(record, "ref_mismatch")
            continue
        parts.append(reference_upper[cursor:offset])
        parts.append(record.alt)
        cursor = offset + len(record.ref)
        prev_end0 = record_end0
        applied.append(entry(record))
    parts.append(reference_upper[cursor:])
    return "".join(parts), applied, skipped


def header_contig_lengths(document: Document) -> dict[str, int]:
    """Contig lengths from the VCF ``##contig`` header declarations.

    Reads only the head of the file (the header is at the top); used for
    request-time region validation so a doomed run is never queued. Returns
    an empty mapping when the file cannot be read — the run's own read then
    fails honestly.
    """
    from app.services.extraction_job import upload_dir

    path = upload_dir() / Path(document.file_url).name
    try:
        raw = path.read_bytes()[: 50_000_000]
    except OSError:
        return {}
    if raw.startswith(b"\x1f\x8b"):
        try:
            raw = gzip.decompress(raw)[: 50_000_000]
        except (OSError, EOFError):
            return {}
    head = raw[: 1_000_000].decode("utf-8", errors="replace")
    return _declared_contig_lengths(head)


def _declared_assembly_for(session: Session, document: Document) -> str | None:
    from sqlmodel import select

    metadata = session.exec(
        select(DatasetMetadata).where(DatasetMetadata.document_id == document.id)
    ).first()
    return metadata.genome_assembly if metadata else None


def build_consensus_payload(
    session: Session,
    document: Document,
    *,
    chrom: str,
    start: int,
    end: int,
    genome: str | None,
    include_filtered: bool = False,
) -> dict[str, Any]:
    """Compute the full consensus payload for one region (no run lifecycle)."""
    validate_region(chrom, start, end)
    declared = _declared_assembly_for(session, document)
    resolved_genome, assembly, assembly_declared = resolve_genome(genome, declared)

    text = _read_document_text(document)
    records, header_lengths = parse_vcf_records(text)
    enforce_contig_bounds(chrom, start, end, assembly, header_lengths)

    from app.integration.repositories import ucsc

    start0, end0 = start - 1, end
    reference = ucsc.fetch_reference_sequence(
        resolved_genome, chrom, start0, end0
    )
    consensus, applied, skipped = classify_and_apply(
        reference.sequence,
        start0,
        end0,
        records,
        chrom,
        include_filtered=include_filtered,
    )

    from app.services import chemistry

    chem = chemistry.summarize(consensus)

    return {
        "kind": "consensus_sequence",
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "adapter": ADAPTER_ID,
        "params": {
            "chrom": chrom,
            "start": start,
            "end": end,
            "region_bp": end - start + 1,
            "genome": resolved_genome,
            "assembly": assembly,
            "assembly_declared": assembly_declared,
            "document_id": str(document.id),
            "phasing": "none (union GT — any ALT applies)",
            "include_filtered": include_filtered,
        },
        "reference": {
            "genome": reference.genome,
            "accession": f"UCSC {reference.genome}",
            "source": reference.retrieval["source"],
            "source_url": reference.retrieval["source_url"],
            "fetched_at": reference.retrieval["fetched_at"],
            "response_sha256": reference.retrieval["response_sha256"],
            "cache_key_sha256": reference.retrieval["cache_key_sha256"],
            "cache_hit": reference.retrieval["cache_hit"],
        },
        "consensus_sequence": consensus,
        "reference_sequence": reference.sequence,
        "applied": applied,
        "skipped": skipped,
        "chemistry": chem,
        "counts": {
            "records": len(records),
            "applied": len(applied),
            "skipped": len(skipped),
        },
    }


def execute_consensus(
    session: Session,
    run: AnalysisRun,
    document: Document,
    *,
    chrom: str,
    start: int,
    end: int,
    genome: str | None,
    include_filtered: bool = False,
) -> AnalysisRun:
    """Run the computation for one queued consensus run: CAS to running,
    compute, store the artifact content-addressed, CAS to succeeded/failed."""
    from app.services import runs as runs_service

    if not runs_service.start_run(session, run):
        return run
    try:
        payload = build_consensus_payload(
            session,
            document,
            chrom=chrom,
            start=start,
            end=end,
            genome=genome,
            include_filtered=include_filtered,
        )
        artifact_id = uuid.uuid4()
        _path, digest, file_url, size = artifacts.store_artifact(
            run.id, artifact_id, payload
        )
        artifact = AnalysisArtifact(
            id=artifact_id,
            run_id=run.id,
            kind=payload["kind"],
            sha256=digest,
            file_url=file_url,
            size_bytes=size,
        )
        session.add(artifact)
        session.commit()
        session.refresh(artifact)

        run.runtime_info = {
            "region": payload["params"],
            "reference": {
                "accession": payload["reference"]["accession"],
                "response_sha256": payload["reference"]["response_sha256"],
                "cache_hit": payload["reference"]["cache_hit"],
            },
            "counts": payload["counts"],
            "skipped_reasons": _count_reasons(payload["skipped"]),
            "chemistry": {
                "gc_percent": payload["chemistry"]["gc_percent"],
                "tm_celsius": payload["chemistry"]["tm_celsius"],
                "observed_expected": payload["chemistry"]["cpg"][
                    "observed_expected"
                ],
                "cpg_island": payload["chemistry"]["cpg_island"],
            },
        }
        session.add(run)
        session.commit()
        session.refresh(run)
        return (
            runs_service.complete_run(
                session,
                run,
                output_refs=[
                    {
                        "artifact_id": str(artifact.id),
                        "kind": artifact.kind,
                        "sha256": digest,
                        "file_url": artifact.file_url,
                    }
                ],
            )
            or run
        )
    except ConsensusInputError as error:
        run.notes = str(error)[:512]
        session.add(run)
        session.commit()
        runs_service.fail_run(session, run)
        return run
    except Exception as error:  # noqa: BLE001 — the run must fail, not crash
        run.notes = f"unexpected failure: {error}"[:512]
        session.add(run)
        session.commit()
        runs_service.fail_run(session, run)
        return run


def _count_reasons(skipped: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in skipped:
        reason = entry["reason"]
        counts[reason] = counts.get(reason, 0) + 1
    return counts
