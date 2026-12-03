"""Story 67-A — variant evidence dossier (tier-1 foundation).

Builds a provenance-complete research dossier for one variants document:

1. **Normalization** — split multi-allelic ALTs, trim shared prefix/suffix,
   drop symbolic/unrepresentable alleles with an explicit machine-readable
   reason, attach the rsID from the VCF ID column, and give every kept
   variant the stable key ``chrom:pos:ref:alt`` (contig compared without the
   ``chr`` prefix).
2. **Open annotations** — ClinVar (clinical significance vocabulary),
   gnomAD (population frequencies), and a VEP-lite consequence subset, all
   from cached, versioned snapshot files. No live annotation queries, no
   invented values: an unconfigured source reports ``not_configured`` and a
   source that has no record for a variant reports ``absent``.
3. **Trinucleotide context** — the COSMIC-style 96-channel context for SNVs,
   read from the UCSC reference (same client/cache as consensus).
4. **Variant QC** — Ti/Tv ratio, per-contig density, and the AF spectrum
   from the VCF's own INFO/AF values.
5. **Dossier artifact** — ``kind="variant_evidence_dossier"`` under an
   ``AnalysisRun`` (tool ``variant-evidence``, adapter ``reference:open:v1``)
   with input sha256 refs, per-source retrieval metadata, and a
   research-only disclaimer. Never a diagnosis; conflicts are shown, not
   merged.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session

from app.core.config import settings
from app.integration.repositories import annotations as annotation_snapshots
from app.integration.repositories import ucsc
from app.integration.repositories.annotations import (
    SnapshotError,
    SnapshotMissing,
)
from app.models import AnalysisArtifact, AnalysisRun, DatasetMetadata, Document
from app.services import artifacts
from app.services.compatibility import normalized_assembly
from app.services.consensus import (
    ConsensusInputError,
    _read_document_text,
    normalize_chrom,
)
from app.validation.vcf import ASSEMBLY_CONTIG_LENGTHS

TOOL_NAME = "variant-evidence"
TOOL_VERSION = "1.0"
ADAPTER_ID = "reference:open:v1"

DISCLAIMER = (
    "Research annotation for data exploration only — not a diagnosis, not "
    "medical advice, and not for clinical use."
)

SYMBOLIC_RE = re.compile(r"[<>*.]")
VALID_ALLELE_RE = re.compile(r"^[ACGT]+$")

# VEP-lite consequence severity ordering (most severe first). Source
# vocabulary from the cached VEP subset — used only to *order* the
# dossier's truncation priority, never to classify a variant ourselves.
_CONSEQUENCE_RANK: dict[str, int] = {
    "transcript_ablation": 0,
    "splice_acceptor_variant": 1,
    "splice_donor_variant": 1,
    "stop_gained": 2,
    "frameshift_variant": 3,
    "start_lost": 4,
    "stop_lost": 4,
    "transcript_amplification": 5,
    "inframe_insertion": 6,
    "inframe_deletion": 6,
    "missense_variant": 7,
    "protein_altering_variant": 8,
    "incomplete_terminal_codon_variant": 9,
    "coding_sequence_variant": 10,
    "synonymous_variant": 11,
    "stop_retained_variant": 12,
    "5_prime_UTR_variant": 13,
    "3_prime_UTR_variant": 14,
    "intron_variant": 15,
}
_CONSEQUENCE_UNKNOWN_RANK = 50


class DossierInputError(Exception):
    """An actionable input problem; the run fails with this message."""


@dataclass(frozen=True)
class NormalizedVariant:
    """One ALT allele, normalized to the dossier's stable key."""

    key: str  # "<chrom>:<pos>:<ref>:<alt>" — contig without chr prefix
    chrom: str  # normalized contig (no chr prefix)
    pos: int  # 1-based, after shared-prefix trimming
    ref: str
    alt: str
    rsid: str | None
    line_number: int
    info_af: float | None  # this allele's AF from INFO, when present


def trim_alleles(pos: int, ref: str, alt: str) -> tuple[int, str, str]:
    """Trim shared prefix/suffix (vt-style, without external reference).

    Shared suffix first (while both alleles are >1 base and end identically),
    then shared prefix (shifting POS). Purely lexical — no left-alignment
    against the reference, which the dossier leaves to future versions
    rather than guessing.
    """
    while len(ref) > 1 and len(alt) > 1 and ref[-1] == alt[-1]:
        ref, alt = ref[:-1], alt[:-1]
    while len(ref) > 1 and len(alt) > 1 and ref[0] == alt[0]:
        ref, alt = ref[1:], alt[1:]
        pos += 1
    return pos, ref, alt


def parse_rsid(id_field: str) -> str | None:
    """First ``rs``-prefixed identifier from the VCF ID column."""
    for token in id_field.replace(";", ",").split(","):
        token = token.strip()
        if token.startswith("rs") and token[2:].isdigit():
            return token
    return None


def parse_info_af(info_field: str, alt_index: int) -> float | None:
    """This ALT allele's frequency from ``INFO``/``AF`` (comma list)."""
    for entry in info_field.split(";"):
        if not entry.startswith("AF="):
            continue
        values = entry[3:].split(",")
        if alt_index >= len(values):
            return None
        try:
            return float(values[alt_index])
        except ValueError:
            return None
    return None


def _drop_record(
    dropped: list[dict[str, Any]],
    chrom: str,
    pos: int,
    ref: str,
    alt: str,
    reason: str,
    line_number: int,
) -> None:
    dropped.append(
        {
            "chrom": chrom,
            "pos": pos,
            "ref": ref,
            "alt": alt,
            "reason": reason,
            "line": line_number,
        }
    )


def normalize_variants(
    text: str,
) -> tuple[list[NormalizedVariant], list[dict[str, Any]], dict[str, int]]:
    """Normalize every data line into per-ALT dossier variants.

    Returns (variants, dropped, contig_lengths_from_header). Multi-allelic
    records are split into one variant per ALT; symbolic/structural alleles
    and alleles outside ACGT are dropped with explicit reasons — never
    silently.
    """
    variants: list[NormalizedVariant] = []
    dropped: list[dict[str, Any]] = []
    header_seen = False
    contig_lengths: dict[str, int] = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.rstrip("\r")
        if not stripped:
            continue
        if stripped.startswith("#"):
            if stripped.startswith("##contig="):
                id_match = re.search(r"ID=([^,>]+)", stripped)
                length_match = re.search(r"length=(\d+)", stripped)
                if id_match and length_match:
                    contig_lengths[normalize_chrom(id_match.group(1))] = int(
                        length_match.group(1)
                    )
            if stripped.startswith("#CHROM"):
                header_seen = True
            continue
        parts = stripped.split("\t")
        if not header_seen:
            raise DossierInputError(
                "VCF data rows appear before a #CHROM header line — run "
                "format validation on the document first."
            )
        if len(parts) < 5:
            raise DossierInputError(
                f"Malformed VCF record at line {line_number}: expected at "
                "least CHROM/POS/ID/REF/ALT columns."
            )
        try:
            pos = int(parts[1])
        except ValueError as exc:
            raise DossierInputError(
                f"Malformed VCF record at line {line_number}: POS is not an integer."
            ) from exc
        chrom = normalize_chrom(parts[0])
        ref_field = parts[3].upper()
        alts = parts[4].upper().split(",")
        rsid = parse_rsid(parts[2])
        info_field = parts[7] if len(parts) > 7 else "."

        if SYMBOLIC_RE.search(ref_field) or any(
            SYMBOLIC_RE.search(alt) for alt in alts
        ):
            _drop_record(
                dropped,
                chrom,
                pos,
                ref_field,
                ",".join(alts),
                "symbolic_or_unrepresentable",
                line_number,
            )
            continue
        for alt_index, alt in enumerate(alts):
            if not VALID_ALLELE_RE.fullmatch(alt) or not VALID_ALLELE_RE.fullmatch(
                ref_field
            ):
                _drop_record(
                    dropped, chrom, pos, ref_field, alt, "non_acgt_allele", line_number
                )
                continue
            trimmed_pos, trimmed_ref, trimmed_alt = trim_alleles(pos, ref_field, alt)
            if trimmed_ref == trimmed_alt:
                _drop_record(
                    dropped, chrom, pos, ref_field, alt, "alt_equals_ref", line_number
                )
                continue
            variants.append(
                NormalizedVariant(
                    key=f"{chrom}:{trimmed_pos}:{trimmed_ref}:{trimmed_alt}",
                    chrom=chrom,
                    pos=trimmed_pos,
                    ref=trimmed_ref,
                    alt=trimmed_alt,
                    rsid=rsid,
                    line_number=line_number,
                    info_af=parse_info_af(info_field, alt_index),
                )
            )
    return variants, dropped, contig_lengths


def _declared_assembly(session: Session, document: Document) -> str | None:
    from sqlmodel import select

    metadata = session.exec(
        select(DatasetMetadata).where(DatasetMetadata.document_id == document.id)
    ).first()
    return metadata.genome_assembly if metadata else None


def _consequence_rank(consequence: str | None) -> int:
    if not consequence:
        return _CONSEQUENCE_UNKNOWN_RANK
    ranks = [
        _CONSEQUENCE_RANK.get(term, _CONSEQUENCE_UNKNOWN_RANK)
        for term in consequence.split("&")
    ]
    return min(ranks)


def _reference_genome(assembly: str) -> str:
    return {"grch38": "hg38", "grch37": "hg19"}.get(assembly, "hg38")


def _trinucleotide(reference: str, offset: int, ref: str, alt: str) -> str | None:
    """COSMIC-style context ``L[R>A]R`` in pyrimidine orientation.

    ``reference`` is a fetched sequence span and ``offset`` the 0-based
    index of the variant's REF base within it. When the central base is a
    purine the context is reverse-complemented so the channel matches the
    standard 96-trinucleotide convention.
    """
    window = reference[max(offset - 1, 0) : offset + 2].upper()
    if len(window) != 3 or window[1] != ref.upper():
        return None
    left, center, right = window[0], window[1], window[2]
    if center in ("A", "G"):
        left, right = _complement(right), _complement(left)
        center, alt = _complement(center), _complement(alt)
    return f"{left}[{center}>{alt}]{right}"


def _complement(base: str) -> str:
    return {"A": "T", "T": "A", "C": "G", "G": "C"}.get(base, base)


def _fetch_trinucleotide_contexts(
    variants: list[NormalizedVariant], genome: str
) -> tuple[dict[str, str], dict[str, Any]]:
    """Trinucleotide contexts for every SNV, reference-flank based.

    Fetches reference spans through the cached UCSC client: one spanning
    fetch per contig when the variants fit the region cap, otherwise one
    small fetch per variant. Returns (contexts, retrieval) — variants whose
    reference base does not match the fetched flanks get no context (the
    retrieval metadata carries the reference sources used).
    """
    snvs = [v for v in variants if len(v.ref) == 1 and len(v.alt) == 1]
    contexts: dict[str, str] = {}
    retrieval: dict[str, Any] = {"source": "ucsc-getData-sequence", "fetches": 0}
    by_chrom: dict[str, list[NormalizedVariant]] = {}
    for variant in snvs:
        by_chrom.setdefault(variant.chrom, []).append(variant)

    def fetch(start0: int, end0: int, chrom: str) -> str:
        span = ucsc.fetch_reference_sequence(genome, f"chr{chrom}", start0, end0)
        retrieval["fetches"] = int(retrieval["fetches"]) + 1
        return span.sequence

    for chrom, group in by_chrom.items():
        span_start0 = min(v.pos for v in group) - 2
        span_end0 = max(v.pos for v in group) + 1
        if span_end0 - span_start0 <= settings.REFERENCE_MAX_REGION_BP:
            sequence = fetch(span_start0, span_end0, chrom)
            for variant in group:
                offset = variant.pos - 1 - span_start0
                context = _trinucleotide(sequence, offset, variant.ref, variant.alt)
                if context is not None:
                    contexts[variant.key] = context
        else:
            for variant in group:
                sequence = fetch(variant.pos - 2, variant.pos + 1, chrom)
                context = _trinucleotide(sequence, 1, variant.ref, variant.alt)
                if context is not None:
                    contexts[variant.key] = context
    return contexts, retrieval


def _ti_tv(variants: list[NormalizedVariant]) -> dict[str, Any]:
    transitions = 0
    transversions = 0
    pairs = {("A", "G"), ("G", "A"), ("C", "T"), ("T", "C")}
    for variant in variants:
        if len(variant.ref) == 1 and len(variant.alt) == 1:
            if (variant.ref, variant.alt) in pairs:
                transitions += 1
            else:
                transversions += 1
    total = transitions + transversions
    return {
        "transitions": transitions,
        "transversions": transversions,
        "ratio": round(transitions / transversions, 4) if transversions else None,
        "snv_count": total,
    }


def _af_spectrum(variants: list[NormalizedVariant]) -> dict[str, int]:
    bins = {
        "af_0_to_0.001": 0,
        "af_0.001_to_0.01": 0,
        "af_0.01_to_0.1": 0,
        "af_0.1_to_0.5": 0,
        "af_0.5_to_1": 0,
        "af_missing": 0,
    }
    for variant in variants:
        af = variant.info_af
        if af is None:
            bins["af_missing"] += 1
        elif af < 0.001:
            bins["af_0_to_0.001"] += 1
        elif af < 0.01:
            bins["af_0.001_to_0.01"] += 1
        elif af < 0.1:
            bins["af_0.01_to_0.1"] += 1
        elif af < 0.5:
            bins["af_0.1_to_0.5"] += 1
        else:
            bins["af_0.5_to_1"] += 1
    return bins


def _per_chrom_density(
    variants: list[NormalizedVariant],
    declared_lengths: dict[str, int],
    assembly: str,
) -> list[dict[str, Any]]:
    # The VCF's own ##contig declarations are the truth for this file; the
    # bundled GRCh38 lengths are the fallback.
    lengths = dict(ASSEMBLY_CONTIG_LENGTHS.get(assembly, {}))
    lengths.update(declared_lengths)
    counts = Counter(variant.chrom for variant in variants)
    density: list[dict[str, Any]] = []
    for chrom in sorted(counts):
        length = lengths.get(chrom)
        per_mb = round(counts[chrom] / (length / 1_000_000), 4) if length else None
        density.append(
            {
                "chrom": chrom,
                "variants": counts[chrom],
                "contig_length_bp": length,
                "variants_per_mb": per_mb,
            }
        )
    return density


def _source_retrieval(snapshot: annotation_snapshots.Snapshot) -> dict[str, Any]:
    return {
        "source": snapshot.source,
        "version_sha256": snapshot.sha256,
        "snapshot_file": snapshot.meta.get("file"),
        "fetched_at": snapshot.meta.get("fetched_at"),
        "source_url": snapshot.meta.get("source_url"),
        "records": snapshot.meta.get("records"),
    }


def _not_configured(source: str) -> dict[str, Any]:
    return {
        "status": "not_configured",
        "retrieval": {"source": source, "note": "no snapshot file is configured"},
    }


def build_variant_evidence_payload(
    session: Session, document: Document
) -> dict[str, Any]:
    """Compute the full dossier payload for one variants document."""
    declared_raw = _declared_assembly(session, document)
    assembly = normalized_assembly(declared_raw)
    assembly_declared = assembly is not None

    try:
        text = _read_document_text(document)
    except ConsensusInputError as exc:
        raise DossierInputError(str(exc)) from exc
    variants, dropped, header_lengths = normalize_variants(text)

    # ---- open annotation snapshots --------------------------------------
    clinvar: annotation_snapshots.Snapshot | None
    gnomad: annotation_snapshots.Snapshot | None
    vep: annotation_snapshots.Snapshot | None
    source_errors: dict[str, str] = {}
    try:
        clinvar = annotation_snapshots.load_snapshot("clinvar")
    except SnapshotMissing:
        clinvar = None
    except SnapshotError as exc:
        clinvar = None
        source_errors["clinvar"] = str(exc)
    try:
        gnomad = annotation_snapshots.load_snapshot("gnomad")
    except SnapshotMissing:
        gnomad = None
    except SnapshotError as exc:
        gnomad = None
        source_errors["gnomad"] = str(exc)
    try:
        vep = annotation_snapshots.load_snapshot("vep")
    except SnapshotMissing:
        vep = None
    except SnapshotError as exc:
        vep = None
        source_errors["vep"] = str(exc)
    if source_errors:
        details = "; ".join(
            f"{source}: {message}" for source, message in sorted(source_errors.items())
        )
        raise DossierInputError(
            f"Configured annotation snapshot could not be read — {details}"
        )

    if (
        gnomad is not None
        and assembly_declared
        and gnomad.assembly
        and gnomad.assembly != assembly
    ):
        raise DossierInputError(
            "gnomAD snapshot assembly "
            f"({gnomad.assembly}) conflicts with the document's declared "
            f"assembly ({assembly}) — refusing a cross-assembly "
            "frequency comparison"
        )

    # ---- per-variant evidence (prioritized ≤ cap) -------------------------
    def consequence_of(variant: NormalizedVariant) -> str | None:
        if vep is None:
            return None
        record = vep.vep.get((variant.chrom, variant.pos, variant.ref, variant.alt))
        return record.consequence if record else None

    ordered = sorted(
        variants,
        key=lambda v: (
            _consequence_rank(consequence_of(v)),
            v.chrom,
            v.pos,
            v.ref,
            v.alt,
        ),
    )
    cap = settings.VARIANT_EVIDENCE_MAX_VARIANTS
    included = ordered[:cap]
    truncated = len(ordered) > cap

    items: list[dict[str, Any]] = []
    for variant in included:
        item: dict[str, Any] = {
            "key": variant.key,
            "chrom": variant.chrom,
            "pos": variant.pos,
            "ref": variant.ref,
            "alt": variant.alt,
            "rsid": variant.rsid,
            "line": variant.line_number,
            "clinvar": _not_configured("clinvar"),
            "gnomad": _not_configured("gnomad"),
            "vep": _not_configured("vep"),
            "trinucleotide_context": None,
        }
        if clinvar is not None:
            clinvar_record = clinvar.clinvar.get(
                (variant.chrom, variant.pos, variant.ref, variant.alt)
            )
            retrieval = _source_retrieval(clinvar)
            if clinvar_record is None:
                item["clinvar"] = {"status": "absent", "retrieval": retrieval}
            else:
                item["clinvar"] = {
                    "status": "matched",
                    "clinical_significance": clinvar_record.clinical_significance,
                    "condition": clinvar_record.condition,
                    "review_status": clinvar_record.review_status,
                    "retrieval": retrieval,
                }
        if gnomad is not None:
            if not assembly_declared:
                item["gnomad"] = {
                    "status": "assembly_undeclared",
                    "retrieval": _source_retrieval(gnomad),
                }
            else:
                gnomad_record = gnomad.gnomad.get(
                    (variant.chrom, variant.pos, variant.ref, variant.alt)
                )
                retrieval = _source_retrieval(gnomad)
                if gnomad_record is None:
                    item["gnomad"] = {"status": "absent", "retrieval": retrieval}
                else:
                    item["gnomad"] = {
                        "status": "matched",
                        "grpmax_af": gnomad_record.grpmax_af,
                        "popmax_af": gnomad_record.popmax_af,
                        "popmax_pop": gnomad_record.popmax_pop,
                        "hom_count": gnomad_record.hom_count,
                        "retrieval": retrieval,
                    }
        if vep is not None:
            vep_record = vep.vep.get(
                (variant.chrom, variant.pos, variant.ref, variant.alt)
            )
            retrieval = _source_retrieval(vep)
            if vep_record is None:
                item["vep"] = {"status": "absent", "retrieval": retrieval}
            else:
                item["vep"] = {
                    "status": "matched",
                    "consequence": vep_record.consequence,
                    "amino_acids": vep_record.amino_acids,
                    "gene_id": vep_record.gene_id,
                    "gene_symbol": vep_record.gene_symbol,
                    "transcript_id": vep_record.transcript_id,
                    "retrieval": retrieval,
                }
        items.append(item)

    # ---- trinucleotide contexts (reference flanks) ------------------------
    contexts: dict[str, str] = {}
    trinuc_retrieval: dict[str, Any] = {}
    try:
        contexts, trinuc_retrieval = _fetch_trinucleotide_contexts(
            included, _reference_genome(assembly or "grch38")
        )
    except ucsc.UcscError as exc:
        trinuc_retrieval = {
            "source": "ucsc-getData-sequence",
            "error": str(exc),
        }
    for item in items:
        context = contexts.get(item["key"])
        if context is not None:
            item["trinucleotide_context"] = {
                "context": context,
                "retrieval": trinuc_retrieval,
            }

    payload: dict[str, Any] = {
        "kind": "variant_evidence_dossier",
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "adapter": ADAPTER_ID,
        "params": {
            "document_id": str(document.id),
            "assembly": assembly,
            "assembly_declared": assembly_declared,
            "max_variants": cap,
            "prioritized_by": (
                "consequence severity (cached VEP subset), then chromosomal order"
            ),
            "disclaimer": DISCLAIMER,
        },
        "disclaimer": DISCLAIMER,
        "sources": {
            "clinvar": _source_retrieval(clinvar)
            if clinvar
            else _not_configured("clinvar")["retrieval"],
            "gnomad": _source_retrieval(gnomad)
            if gnomad
            else _not_configured("gnomad")["retrieval"],
            "vep": _source_retrieval(vep)
            if vep
            else _not_configured("vep")["retrieval"],
            "reference": trinuc_retrieval,
        },
        "variants": items,
        "dropped": dropped,
        "truncation": {
            "flagged": truncated,
            "total_records": len(ordered),
            "included": len(included),
            "cap": cap,
            "prioritized_by": "consequence severity, then chromosomal order",
        },
        "qc": {
            "ti_tv": _ti_tv(included),
            "per_chrom_density": _per_chrom_density(
                included, header_lengths, assembly or "grch38"
            ),
            "af_spectrum": _af_spectrum(included),
        },
        "counts": {
            "records": len(ordered),
            "dropped": len(dropped),
            "included": len(included),
            "trinucleotide_contexts": sum(
                1 for item in items if item["trinucleotide_context"]
            ),
        },
    }
    return payload


def execute_variant_evidence(
    session: Session, run: AnalysisRun, document: Document
) -> AnalysisRun:
    """Run the computation for one queued dossier run."""
    from app.services import runs as runs_service

    if not runs_service.start_run(session, run):
        return run
    try:
        payload = build_variant_evidence_payload(session, document)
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

        matched = sum(
            1
            for item in payload["variants"]
            if item["clinvar"].get("status") == "matched"
        )
        run.runtime_info = {
            "assembly": payload["params"]["assembly"],
            "assembly_declared": payload["params"]["assembly_declared"],
            "counts": payload["counts"],
            "truncation": payload["truncation"],
            "sources": {
                source: (meta or {}).get("version_sha256")
                for source, meta in payload["sources"].items()
                if source != "reference"
            },
            "clinvar_matched": matched,
            "ti_tv": payload["qc"]["ti_tv"]["ratio"],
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
    except DossierInputError as error:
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
