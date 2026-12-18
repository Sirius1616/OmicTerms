"""Story 68-A — deterministic region consensus reconstruction.

Reconstructs a consensus sequence for one reference region by applying a
variants document's calls onto the fetched reference. Deterministic by
construction: sorted variant application, explicit machine-readable skip
reasons, and a union-genotype rule — **the ALT selected by any sample
applies, provided every carrying sample selects the same ALT** (haplotype
phasing is explicitly out of scope; the output says so).

Policies (deliberate, documented):

- **Coordinates**: the API takes 1-based inclusive ``start``/``end`` (VCF
  convention); internally everything is 0-based half-open
  (``start0 = start - 1``, ``end0 = end``).
- **Union GT**: if the VCF has genotype columns, a record applies when any
  sample carries an ALT and every carrying sample selects the same ALT; an
  all-reference/missing genotype is skipped with ``no_alt_genotype``. A
  sample too truncated to carry the GT field is missing for that record —
  it never hides a carrying later sample. Without genotype columns the file
  is treated as sites-only and a single ALT applies.
- **Genotype validity**: every GT allele must be ``.`` (missing) or an
  integer index within the record's ALT list (0 = REF, 1..n = ALTs). Any
  other token, or an index past the last ALT (e.g. ``0/2`` with one ALT),
  skips the whole record with ``invalid_genotype`` — even if another sample
  looks valid, the record's genotype data is corrupt and the consensus
  never guesses which part to trust.
- **FILTER honesty**: records whose FILTER is neither ``PASS`` nor ``.``
  (the VCF convention for "no filters applied", treated as unfiltered) are
  skipped with ``filter_not_pass`` unless the caller explicitly opts in with
  ``include_filtered=True``; the choice is stamped in the run params.
- **Allele validity**: REF and every ALT must match ``^[ACGTN]+$``
  (case-insensitive). Anything else — ``XYZ``, an IUPAC ambiguity code like
  ``R``, a breakend like ``A[7:100[``, an empty allele — is skipped with
  ``invalid_allele`` and never spliced into the sequence. Symbolic /
  structural alleles (``<DEL>``, ``*``, ``.``) keep the more specific
  ``symbolic_or_unrepresentable`` reason. Every ALT is validated, even one
  no sample selects: a corrupt ALT list makes the record untrustworthy.
- **One ALT at a time**: a multi-allelic record applies only when the union
  genotype unambiguously selects exactly one ALT across all carrying
  samples (e.g. ``1/1`` or ``0/1`` on ``A>G,T`` applies ``G``; ``0/2``
  applies ``T``). Carriers selecting different ALTs (``1/2``, or ``0/1`` in
  one sample and ``0/2`` in another), and sites-only multi-allelic records
  with no genotype to resolve them, are skipped with ``multi_allelic`` —
  the consensus never guesses. The applied entry's ``alt`` is the selected
  ALT; a skipped entry's ``alt`` shows the full comma-joined ALT list.
- **REF honesty**: a record whose REF does not match the fetched reference
  (case-insensitive) is skipped with ``ref_mismatch`` — never force-applied.
  A REF containing ``N`` anywhere (all-N or mixed, e.g. ``AN``) cannot
  verify against the reference — ``N`` in the reference is unknown, not a
  match, and a partially matching REF still leaves the N positions
  unverified — so it is skipped with ``ref_unverifiable``. This is the
  safest reading: no REF base is ever taken on faith. (An ALT may contain
  ``N``; it is spelled as written.)
- **Overlaps**: overlapping spans are resolved deterministically; the second
  overlapping record is skipped with ``overlaps_previous``.
- **Region scope (issue 115)**: a record fully outside the region — another
  contig, or a same-contig span that does not overlap the region at all —
  is *counted* (``counts.out_of_region``), never listed in ``skipped``: a
  real exome VCF would otherwise emit ~100k ``not_in_region`` rows into
  the artifact. Only in-region skips are listed, including a record that
  overlaps a region edge but extends past it (``extends_outside_region``)
  — it is region-relevant, so it stays visible. Region membership is
  decided before allele/FILTER/genotype checks, so an invalid or symbolic
  record far outside the region is counted as out-of-region, not listed.
  ``counts.skipped`` remains the backward-compatible total
  (``skipped_in_region + out_of_region``), and ``skipped_reasons`` keeps a
  ``not_in_region`` *count* (never rows) so the reason counts still sum
  to ``counts.skipped``.
- **Region honesty**: regions beyond the bundled GRCh38 contig lengths (or
  the VCF's own ``##contig`` declarations) are refused, never truncated.
- **Determinism (issue 116)**: the artifact payload is content-addressed by
  its canonical-JSON sha256, so it must not carry run-specific retrieval
  facts — ``fetched_at``/``cache_hit`` live in the run's ``runtime_info``
  only. Identical inputs produce a byte-identical payload (and hash)
  whether the reference came from cache or the network. The payload
  stamps ``consensus_sequence_sha256`` and ``reference_sequence_sha256``
  so either sequence can be verified without trusting the file.
"""

from __future__ import annotations

import gzip
import hashlib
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

# Symbolic / structural alleles keep their specific skip reason; every
# other non-ACGTN allele is invalid_allele (issue 114).
SYMBOLIC_RE = re.compile(r"^(?:<[^>]+>|\*|\.)$")
ALLELE_RE = re.compile(r"^[ACGTN]+$", re.IGNORECASE)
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
    # Union GT: any sample carries a valid non-zero allele index.
    carries_alt: bool
    line_number: int
    variant_id: str | None = None  # ID column; "." (missing) becomes None
    qual: float | None = None  # QUAL column; "." (missing) becomes None
    filter_status: str = "."  # FILTER column as written ("." = unfiltered)
    gt: tuple[str, ...] = ()  # per-sample GT strings, in sample order
    alts: tuple[str, ...] = ()  # every ALT allele, in VCF order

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


def _gt_allele_indices(genotype: str) -> list[int | None] | None:
    """Allele indices in one GT string; ``None`` per missing (``.``) allele.

    Returns ``None`` for the whole genotype when any token is neither ``.``
    nor a non-negative integer (e.g. ``A``, ``-1``, an empty token from
    ``0//1``) — such a genotype is invalid, not merely missing.
    """
    indices: list[int | None] = []
    for token in re.split(r"[/|]", genotype):
        if token == ".":
            indices.append(None)
        elif token.isascii() and token.isdigit():
            indices.append(int(token))
        else:
            return None
    return indices


def _union_gt(
    format_field: str, sample_values: list[str], alt_count: int
) -> tuple[bool, bool]:
    """Return (has_gt, carries_alt) for one record's samples.

    ``carries_alt`` is the union rule: any sample carrying a valid non-zero
    allele index (1..``alt_count``) makes the record a carrier. A sample too
    truncated to carry the GT field is missing for this record and is
    skipped over — it must never hide a carrying later sample (issue 114).
    Invalid indices do not count as carrying; ``classify_and_apply``
    reports them as ``invalid_genotype`` from the per-sample GT strings.
    """
    keys = format_field.split(":")
    if "GT" not in keys:
        return False, True
    gt_index = keys.index("GT")
    for value in sample_values:
        parts = value.split(":")
        if len(parts) <= gt_index:
            continue  # truncated sample: missing, keep scanning
        indices = _gt_allele_indices(parts[gt_index])
        if indices is None:
            continue
        if any(index is not None and 1 <= index <= alt_count for index in indices):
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
        has_gt, carries_alt = _union_gt(format_field, samples, len(alts))
        records.append(
            VariantRecord(
                chrom=normalize_chrom(parts[0]),
                pos=pos,
                ref=ref,
                alt=alts[0],
                multi_allelic=len(alts) > 1,
                alts=tuple(alts),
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


def _record_alts(record: VariantRecord) -> tuple[str, ...]:
    """Every ALT allele; falls back to the first ALT for records built
    without the full list."""
    return record.alts or (record.alt,)


def _resolve_selected_alt(
    record: VariantRecord,
) -> tuple[str | None, str | None]:
    """Resolve which single ALT a record applies, if any (issue 114).

    Returns ``(selected_alt, None)`` to apply, or ``(None, skip_reason)``:

    - ``invalid_genotype`` — any GT token is not ``.``/an integer, or an
      index points past the last ALT (``0/2`` with one ALT must never
      apply ALT 1). One corrupt sample skips the whole record.
    - ``no_alt_genotype`` — no sample carries any ALT.
    - ``multi_allelic`` — carrying samples select different ALTs, or a
      sites-only record lists several ALTs with no genotype to resolve
      which one applies.

    A multi-allelic record whose carriers all select the same single ALT
    (``1/1``, ``0/1``, ``0/2``, phased forms included) resolves to it.
    """
    alts = _record_alts(record)
    is_multi = record.multi_allelic or len(alts) > 1
    if not record.has_gt:
        # Sites-only: nothing to resolve a multi-allelic record with.
        if is_multi:
            return None, "multi_allelic"
        return alts[0], None
    if not record.gt:
        # Genotype presence known only via the union flag (records built
        # without per-sample GT strings): a carrier applies a lone ALT,
        # but cannot resolve which of several ALTs it carries.
        if not record.carries_alt:
            return None, "no_alt_genotype"
        if is_multi:
            return None, "multi_allelic"
        return alts[0], None
    selected: set[int] = set()
    for genotype in record.gt:
        if genotype in ("", "."):
            continue  # missing sample (incl. truncated GT field)
        indices = _gt_allele_indices(genotype)
        if indices is None or any(
            index is not None and index > len(alts) for index in indices
        ):
            return None, "invalid_genotype"
        selected.update(index for index in indices if index)
    if not selected:
        return None, "no_alt_genotype"
    if len(selected) > 1:
        return None, "multi_allelic"
    return alts[selected.pop() - 1], None


def classify_and_apply(
    reference: str,
    region_start0: int,
    region_end0: int,
    records: list[VariantRecord],
    region_chrom: str,
    *,
    include_filtered: bool = False,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], int]:
    """Apply the region's records onto ``reference`` deterministically.

    Returns (consensus_sequence, applied, skipped, out_of_region_count),
    where ``skipped`` lists only in-region skips (including
    ``extends_outside_region`` edge overlaps) and fully out-of-region
    records are counted, not listed (issue 115). Records are processed in
    ascending POS order; each carries one machine-readable skip reason or is
    applied once. Non-PASS records (FILTER neither "PASS" nor ".") are
    skipped with ``filter_not_pass`` unless ``include_filtered`` is set.
    Alleles must be ACGTN (``invalid_allele`` / ``symbolic_or_unrepresentable``),
    a REF containing N is ``ref_unverifiable``, genotype indices are
    validated (``invalid_genotype``), and a multi-allelic record applies
    only when its carriers select one ALT (else ``multi_allelic``).
    Applied and skipped entries both carry id/qual/filter/gt as parsed; an
    applied entry's ``alt`` is the selected ALT, a skipped entry's ``alt``
    is the full comma-joined ALT list.
    """
    region_contig = normalize_chrom(region_chrom)
    in_region: list[tuple[VariantRecord, str]] = []
    skipped: list[dict[str, Any]] = []
    out_of_region = 0

    def entry(
        record: VariantRecord, alt: str | None = None
    ) -> dict[str, Any]:
        return {
            "chrom": record.chrom,
            "pos": record.pos,
            "id": record.variant_id,
            "ref": record.ref,
            "alt": ",".join(_record_alts(record)) if alt is None else alt,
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
            out_of_region += 1  # counted, never listed (issue 115)
            continue
        # Region membership before allele checks, so invalid/symbolic
        # records far outside the region cannot flood the skipped list.
        # The span is at least the single POS base (an empty REF is then
        # still judged in-region as invalid_allele, not counted away).
        record_end0 = record.pos - 1 + max(len(record.ref), 1)
        if record_end0 <= region_start0 or (record.pos - 1) >= region_end0:
            out_of_region += 1
            continue
        alts = _record_alts(record)
        if SYMBOLIC_RE.fullmatch(record.ref) or any(
            SYMBOLIC_RE.fullmatch(alt) for alt in alts
        ):
            skip(record, "symbolic_or_unrepresentable")
            continue
        if not ALLELE_RE.fullmatch(record.ref) or any(
            not ALLELE_RE.fullmatch(alt) for alt in alts
        ):
            # XYZ, IUPAC codes (R, Y, ...), breakends (A[7:100[), empty
            # alleles: never spliced into the consensus verbatim.
            skip(record, "invalid_allele")
            continue
        if (record.pos - 1) < region_start0 or record_end0 > region_end0:
            skip(record, "extends_outside_region")
            continue
        if not include_filtered and not record.passes_filter:
            skip(record, "filter_not_pass")
            continue
        selected_alt, reason = _resolve_selected_alt(record)
        if selected_alt is None:
            skip(record, reason or "no_alt_genotype")
            continue
        if "N" in record.ref.upper():
            # Any N in REF (all-N or mixed) leaves positions unverifiable
            # against the reference — safest is to never apply it.
            skip(record, "ref_unverifiable")
            continue
        in_region.append((record, selected_alt))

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
    for record, selected_alt in in_region:
        record_start0 = record.pos - 1
        offset = record_start0 - region_start0
        record_end0 = record_start0 + len(record.ref)
        if prev_end0 is not None and record_start0 < prev_end0:
            skip(record, "overlaps_previous")
            continue
        observed = reference_upper[offset : offset + len(record.ref)]
        if observed != record.ref.upper():
            skip(record, "ref_mismatch")
            continue
        parts.append(reference_upper[cursor:offset])
        parts.append(selected_alt)
        cursor = offset + len(record.ref)
        prev_end0 = record_end0
        applied.append(entry(record, alt=selected_alt))
    parts.append(reference_upper[cursor:])
    # Listed skips in position order, whichever pass produced them
    # (ref_mismatch/overlaps_previous are found in the second pass).
    skipped.sort(key=lambda entry: (entry["pos"], entry["line"]))
    return "".join(parts), applied, skipped, out_of_region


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
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute the full consensus payload for one region (no run lifecycle).

    Returns ``(payload, reference_runtime)``: the payload is the
    deterministic, content-addressed artifact body; ``reference_runtime``
    carries the run-specific retrieval facts (``fetched_at``,
    ``cache_hit``) that must stay out of the hashed payload (issue 116)
    and belong in the run's ``runtime_info``.
    """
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
    consensus, applied, skipped, out_of_region = classify_and_apply(
        reference.sequence,
        start0,
        end0,
        records,
        chrom,
        include_filtered=include_filtered,
    )

    from app.services import chemistry

    chem = chemistry.summarize(consensus)

    payload = {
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
            "phasing": "none (union GT — one ALT selected across samples applies)",
            "include_filtered": include_filtered,
        },
        # Provenance that is a function of the inputs only — no
        # fetched_at/cache_hit here, or the content hash would change
        # between a cache hit and a network fetch (issue 116).
        "reference": {
            "genome": reference.genome,
            "accession": f"UCSC {reference.genome}",
            "source": reference.retrieval["source"],
            "source_url": reference.retrieval["source_url"],
            "response_sha256": reference.retrieval["response_sha256"],
            "sequence_sha256": reference.retrieval["sequence_sha256"],
            "cache_key_sha256": reference.retrieval["cache_key_sha256"],
        },
        "consensus_sequence": consensus,
        "consensus_sequence_sha256": hashlib.sha256(
            consensus.encode("utf-8")
        ).hexdigest(),
        "reference_sequence": reference.sequence,
        "reference_sequence_sha256": hashlib.sha256(
            reference.sequence.encode("utf-8")
        ).hexdigest(),
        "applied": applied,
        "skipped": skipped,
        "chemistry": chem,
        "counts": {
            "records": len(records),
            "applied": len(applied),
            # Backward-compatible total: every record is applied, listed
            # as an in-region skip, or counted out-of-region (issue 115),
            # so records == applied + skipped always holds.
            "skipped": len(skipped) + out_of_region,
            "skipped_in_region": len(skipped),
            "out_of_region": out_of_region,
        },
    }
    reference_runtime = {
        "fetched_at": reference.retrieval["fetched_at"],
        "cache_hit": reference.retrieval["cache_hit"],
    }
    return payload, reference_runtime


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
        payload, reference_runtime = build_consensus_payload(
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

        # Chemistry values may legitimately be None (Tm past 100 bp, O/E
        # without C or G, island unjudgeable) — read them null-safely so
        # runtime_info records the honest null instead of crashing.
        chem = payload.get("chemistry") or {}
        cpg = chem.get("cpg") or {}
        run.runtime_info = {
            "region": payload["params"],
            "reference": {
                "accession": payload["reference"]["accession"],
                "response_sha256": payload["reference"]["response_sha256"],
                "sequence_sha256": payload["reference"]["sequence_sha256"],
                # Run-specific retrieval facts live here, not in the
                # hashed artifact payload (issue 116).
                "fetched_at": reference_runtime["fetched_at"],
                "cache_hit": reference_runtime["cache_hit"],
            },
            "consensus_sequence_sha256": payload[
                "consensus_sequence_sha256"
            ],
            "counts": payload["counts"],
            "skipped_reasons": _count_reasons(
                payload["skipped"], payload["counts"]["out_of_region"]
            ),
            "chemistry": {
                "gc_percent": chem.get("gc_percent"),
                "tm_celsius": chem.get("tm_celsius"),
                "observed_expected": cpg.get("observed_expected"),
                "cpg_island": chem.get("cpg_island"),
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


def _count_reasons(
    skipped: list[dict[str, Any]], out_of_region: int = 0
) -> dict[str, int]:
    """Reason counts for the listed in-region skips, plus the
    out-of-region records as a bare ``not_in_region`` count (issue 115):
    the numbers stay accurate and sum to ``counts.skipped`` without
    listing every out-of-region record."""
    counts: dict[str, int] = {}
    for entry in skipped:
        reason = entry["reason"]
        counts[reason] = counts.get(reason, 0) + 1
    if out_of_region:
        counts["not_in_region"] = counts.get("not_in_region", 0) + out_of_region
    return counts
