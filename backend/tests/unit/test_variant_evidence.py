"""Story 67-A — variant normalization, snapshots, context, and QC (offline).

These exercise the pure pieces of the dossier pipeline: allele trimming,
multi-allelic splitting with explicit drop reasons, rsID/AF parsing, the
snapshot loaders (fixture TSVs in tmp dirs — no network), the COSMIC-style
trinucleotide context, and the QC summaries.
"""

from pathlib import Path

import pytest

from app.integration.repositories import annotations
from app.integration.repositories.annotations import (
    SnapshotError,
    SnapshotMissing,
)
from app.services import variant_evidence as evidence

pytestmark = pytest.mark.unit


# ---- allele trimming -------------------------------------------------------


def test_trim_alleles_shared_suffix_then_prefix():
    # Shared suffix A|A trims first, then shared prefix C|C shifts POS.
    pos, ref, alt = evidence.trim_alleles(10, "CCA", "CGA")
    assert (pos, ref, alt) == (11, "C", "G")


def test_trim_alleles_keeps_one_base_anchor():
    # TCA→T is a deletion anchored at T: no shared prefix/suffix trims.
    assert evidence.trim_alleles(100, "TCA", "T") == (100, "TCA", "T")


def test_trim_alleles_snv_untouched():
    assert evidence.trim_alleles(5, "T", "A") == (5, "T", "A")


# ---- rsID and INFO/AF parsing ----------------------------------------------


def test_parse_rsid_prefers_first_rs_token():
    assert evidence.parse_rsid("rs334;rs2") == "rs334"
    assert evidence.parse_rsid(".") is None
    assert evidence.parse_rsid("some;rs99") == "rs99"


def test_parse_info_af_per_alt_index():
    assert evidence.parse_info_af("AF=0.1,0.2", 1) == pytest.approx(0.2)
    assert evidence.parse_info_af("AF=0.1", 0) == pytest.approx(0.1)
    assert evidence.parse_info_af("DP=30", 0) is None
    assert evidence.parse_info_af("AF=abc", 0) is None


# ---- normalization ----------------------------------------------------------


def _vcf_text(rows: list[str], extra_header: str = "") -> str:
    header = [
        "##fileformat=VCFv4.2",
        *([extra_header] if extra_header else []),
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
    ]
    return "\n".join([*header, *rows]) + "\n"


def test_normalize_splits_multi_allelic_and_keeps_keys():
    variants, dropped, _ = evidence.normalize_variants(
        _vcf_text(["11\t5227002\trs334\tT\tA,G\t.\tPASS\tAF=0.01,0.02"])
    )
    assert [variant.alt for variant in variants] == ["A", "G"]
    assert variants[0].key == "11:5227002:T:A"
    assert variants[1].info_af == pytest.approx(0.02)
    assert variants[0].rsid == "rs334"
    assert dropped == []


def test_normalize_drops_symbolic_and_non_acgt_with_reasons():
    variants, dropped, _ = evidence.normalize_variants(
        _vcf_text(
            [
                "1\t20\t.\tT\t<DEL>\t.\tPASS\t.",
                "1\t30\t.\tC\tN\t.\tPASS\t.",
                "1\t40\t.\tG\tG\t.\tPASS\t.",
            ]
        )
    )
    assert variants == []
    assert [entry["reason"] for entry in dropped] == [
        "symbolic_or_unrepresentable",
        "non_acgt_allele",
        "alt_equals_ref",
    ]


def test_normalize_requires_chrom_header():
    text = "1\t100\t.\tA\tT\t.\tPASS\t.\n"
    with pytest.raises(evidence.DossierInputError, match="#CHROM"):
        evidence.normalize_variants(text)


def test_normalize_collects_header_contig_lengths():
    variants, dropped, lengths = evidence.normalize_variants(
        _vcf_text(["11\t100\t.\tA\tT\t.\tPASS\t."], "##contig=<ID=11,length=1000>")
    )
    assert len(variants) == 1
    assert dropped == []
    assert lengths == {"11": 1000}


# ---- snapshot loaders --------------------------------------------------------


def _write_snapshot(directory: Path, source: str, content: str, gzipped=False):
    target = directory / source
    target.mkdir(parents=True, exist_ok=True)
    name = "variant_summary.tsv"
    if gzipped:
        import gzip

        (target / f"{name}.gz").write_bytes(gzip.compress(content.encode()))
    else:
        (target / name).write_text(content, encoding="utf-8")


CLINVAR_TSV = (
    "#source_url=https://example.org/clinvar\n"
    "#fetched_at=2026-01-01T00:00:00+00:00\n"
    "chrom\tpos\tref\talt\trsid\tclinical_significance\tcondition\treview_status\n"
    "chr11\t5227002\tT\tA\trs334\tPathogenic/Likely_pathogenic\tSickle_cell_anemia\tcriteria_provided,_single_submitter"
)


def test_clinvar_snapshot_lookup_normalizes_contig(tmp_path):
    _write_snapshot(tmp_path, "clinvar", CLINVAR_TSV)
    snapshot = annotations.load_snapshot("clinvar", tmp_path / "clinvar")
    record = snapshot.clinvar.get(("11", 5227002, "T", "A"))
    assert record is not None
    assert record.clinical_significance == "Pathogenic/Likely_pathogenic"
    assert record.condition == "Sickle_cell_anemia"
    assert snapshot.sha256 and len(snapshot.sha256) == 64
    assert snapshot.meta["records"] == 1


def test_missing_snapshot_raises_snapshot_missing(tmp_path):
    with pytest.raises(SnapshotMissing):
        annotations.load_snapshot("gnomad", tmp_path / "nothing")


def test_ambiguous_snapshot_files_fail(tmp_path):
    target = tmp_path / "clinvar"
    target.mkdir(parents=True)
    (target / "a.tsv").write_text(CLINVAR_TSV, encoding="utf-8")
    (target / "b.tsv").write_text(CLINVAR_TSV, encoding="utf-8")
    with pytest.raises(SnapshotError, match="Ambiguous"):
        annotations.load_snapshot("clinvar", target)


def test_malformed_snapshot_row_fails(tmp_path):
    _write_snapshot(
        tmp_path,
        "clinvar",
        "chrom\tpos\tref\talt\trsid\tclinical_significance\nchr11\tabc\tT\tA\trs1\tPathogenic\n",
    )
    with pytest.raises(SnapshotError, match="non-integer POS"):
        annotations.load_snapshot("clinvar", tmp_path / "clinvar")


def test_gzipped_snapshot_supported(tmp_path):
    _write_snapshot(tmp_path, "clinvar", CLINVAR_TSV, gzipped=True)
    snapshot = annotations.load_snapshot("clinvar", tmp_path / "clinvar")
    assert snapshot.meta["records"] == 1


def test_gnomad_snapshot_declares_assembly(tmp_path):
    _write_snapshot(
        tmp_path,
        "gnomad",
        "#assembly=grch38\nchrom\tpos\tref\talt\tgrpmax_af\tpopmax_af\tpopmax_pop\thom_count\n11\t5227002\tT\tA\t0.007\t0.03\tAFR\t42\n",
    )
    snapshot = annotations.load_snapshot("gnomad", tmp_path / "gnomad")
    record = snapshot.gnomad.get(("11", 5227002, "T", "A"))
    assert record is not None
    assert record.grpmax_af == pytest.approx(0.007)
    assert record.hom_count == 42
    assert snapshot.assembly == "grch38"


# ---- trinucleotide context ----------------------------------------------------


def test_trinucleotide_pyrimidine_orientation():
    assert evidence._trinucleotide("GCA", 1, "C", "T") == "G[C>T]A"


def test_trinucleotide_purine_center_is_reverse_complemented():
    # CAT with A>G purine centre: revcomp("CAT") = "ATG" → A[T>C]G.
    assert evidence._trinucleotide("CAT", 1, "A", "G") == "A[T>C]G"


def test_trinucleotide_ref_mismatch_returns_none():
    assert evidence._trinucleotide("GTA", 1, "C", "T") is None


# ---- consequence severity ordering -------------------------------------------


def test_consequence_rank_orders_stop_gained_above_synonymous():
    rank_stop = evidence._consequence_rank("stop_gained")
    rank_mis = evidence._consequence_rank("missense_variant")
    rank_syn = evidence._consequence_rank("synonymous_variant")
    assert rank_stop < rank_mis < rank_syn


def test_consequence_rank_combines_terms_most_severe_first():
    assert evidence._consequence_rank(
        "missense_variant&splice_donor_variant"
    ) == evidence._consequence_rank("splice_donor_variant")


def test_consequence_rank_unknown_is_last():
    assert evidence._consequence_rank("custom_term") == 50
    assert evidence._consequence_rank(None) == 50


# ---- QC -----------------------------------------------------------------------


def test_ti_tv_counts_transitions_and_transversions():
    def variant(ref: str, alt: str):
        return evidence.NormalizedVariant(
            key=f"1:1:{ref}:{alt}",
            chrom="1",
            pos=1,
            ref=ref,
            alt=alt,
            rsid=None,
            line_number=1,
            info_af=None,
        )

    summary = evidence._ti_tv([variant("A", "G"), variant("C", "A")])
    assert summary["transitions"] == 1
    assert summary["transversions"] == 1
    assert summary["ratio"] == pytest.approx(1.0)


def test_af_spectrum_bins_are_honest_about_missing():
    def variant(af: float | None):
        return evidence.NormalizedVariant(
            key=f"1:1:A:T{af}",
            chrom="1",
            pos=1,
            ref="A",
            alt="T",
            rsid=None,
            line_number=1,
            info_af=af,
        )

    bins = evidence._af_spectrum([variant(0.0005), variant(0.05), variant(None)])
    assert bins["af_0_to_0.001"] == 1
    assert bins["af_0.01_to_0.1"] == 1
    assert bins["af_missing"] == 1


def test_per_chrom_density_uses_declared_lengths():
    def variant(chrom: str):
        return evidence.NormalizedVariant(
            key=f"{chrom}:1:A:T",
            chrom=chrom,
            pos=1,
            ref="A",
            alt="T",
            rsid=None,
            line_number=1,
            info_af=None,
        )

    density = evidence._per_chrom_density(
        [variant("11"), variant("11"), variant("7")], {"7": 1_000_000}, "grch38"
    )
    by_chrom = {entry["chrom"]: entry for entry in density}
    # contig 11 falls back to the bundled GRCh38 length (135,086,622 bp)
    assert by_chrom["11"]["contig_length_bp"] == 135_086_622
    assert by_chrom["11"]["variants_per_mb"] == pytest.approx(2 / 135.086622, abs=1e-4)
    assert by_chrom["7"]["variants_per_mb"] == pytest.approx(1.0)
