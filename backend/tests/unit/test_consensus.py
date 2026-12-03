"""Story 68-A — consensus core unit tests (no DB, no network).

Covers the deterministic pieces in isolation: coordinate conversion,
union-genotype semantics, every machine-readable skip reason, REF honesty,
overlap resolution, MNV/indel application, genome/assembly resolution, and
region validation.
"""

import pytest

from app.services.consensus import (
    ConsensusInputError,
    VariantRecord,
    classify_and_apply,
    normalize_chrom,
    parse_vcf_records,
    resolve_genome,
    validate_region,
)

pytestmark = pytest.mark.unit


def _vcf(text: str) -> str:
    header = (
        "##fileformat=VCFv4.2\n"
        "##contig=<ID=chr7,length=10000>\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
    )
    return header + text


def _record(chrom: str, pos: int, ref: str, alt: str, **kwargs) -> VariantRecord:
    defaults: dict = {
        "multi_allelic": False,
        "has_gt": False,
        "carries_alt": True,
        "line_number": 1,
    }
    return VariantRecord(
        chrom=chrom, pos=pos, ref=ref, alt=alt, **{**defaults, **kwargs}
    )


def test_normalize_chrom_strips_prefix_case_insensitively():
    assert normalize_chrom("chr7") == "7"
    assert normalize_chrom("7") == "7"
    assert normalize_chrom("CHR7") == "7"


def test_one_based_inclusive_input_maps_to_zero_based_half_open():
    # region chr7:1001-1010 (1-based inclusive) -> [1000, 1010); the fetched
    # reference covers exactly that span, so its first base is position 1001.
    reference = "ACGTACGTAC"  # 10 bp
    records = [_record("7", 1001, "A", "G")]
    consensus, applied, skipped = classify_and_apply(
        reference, 1000, 1010, records, "chr7"
    )
    assert not skipped
    assert len(applied) == 1
    assert applied[0]["pos"] == 1001
    assert consensus == "GCGTACGTAC"


def test_snv_mnv_and_anchored_indel_apply():
    reference = "ACGTACGTAC"
    records = [
        _record("7", 1, "A", "T"),  # SNV
        _record("7", 3, "GTA", "GTC"),  # MNV
        _record("7", 6, "CGT", "C"),  # anchored deletion of GT
    ]
    consensus, applied, skipped = classify_and_apply(reference, 0, 10, records, "chr7")
    assert skipped == []
    assert applied == [
        {"chrom": "7", "pos": 1, "ref": "A", "alt": "T", "line": 1},
        {"chrom": "7", "pos": 3, "ref": "GTA", "alt": "GTC", "line": 1},
        {"chrom": "7", "pos": 6, "ref": "CGT", "alt": "C", "line": 1},
    ]
    assert consensus == "TCGTCCAC"


def test_union_gt_any_alt_in_any_sample_applies():
    reference = "AAAAACCCCC"
    het = _record("7", 1, "A", "G", has_gt=True, carries_alt=True)
    consensus, applied, _ = classify_and_apply(reference, 0, 10, [het], "chr7")
    assert applied and consensus.startswith("G")

    hom_ref = _record("7", 1, "A", "G", has_gt=True, carries_alt=False)
    consensus, applied, skipped = classify_and_apply(
        reference, 0, 10, [hom_ref], "chr7"
    )
    assert not applied
    assert [entry["reason"] for entry in skipped] == ["no_alt_genotype"]


def test_sites_only_without_genotype_columns_applies_alt():
    reference = "AAAAACCCCC"
    record = _record("7", 1, "A", "G", has_gt=False, carries_alt=True)
    consensus, applied, _ = classify_and_apply(reference, 0, 10, [record], "chr7")
    assert applied and consensus.startswith("G")


def test_multi_allelic_and_symbolic_are_skipped():
    reference = "AAAAACCCCC"
    multi = _record("7", 1, "A", "T", multi_allelic=True)
    symbolic = _record("7", 5, "C", "<DEL>")
    star = _record("7", 8, "C", "*")
    consensus, applied, skipped = classify_and_apply(
        reference, 0, 10, [multi, symbolic, star], "chr7"
    )
    assert applied == []
    assert consensus == reference
    assert [entry["reason"] for entry in skipped] == [
        "multi_allelic",
        "symbolic_or_unrepresentable",
        "symbolic_or_unrepresentable",
    ]


def test_ref_mismatch_is_skipped_never_force_applied():
    reference = "AAAAACCCCC"
    record = _record("7", 1, "T", "G")  # reference has A at pos 1
    consensus, applied, skipped = classify_and_apply(
        reference, 0, 10, [record], "chr7"
    )
    assert applied == []
    assert consensus == reference
    assert [entry["reason"] for entry in skipped] == ["ref_mismatch"]


def test_ref_match_is_case_insensitive():
    reference = "aaaaaccccc"
    record = _record("7", 1, "A", "G")
    consensus, _applied, _skipped = classify_and_apply(
        reference, 0, 10, [record], "chr7"
    )
    assert consensus.startswith("G")


def test_out_of_region_records_are_skipped_by_reason():
    reference = "ACGTACGTAC"  # 1-based positions 5..10 for region [4, 10)
    other_chrom = _record("9", 5, "A", "T")
    before = _record("7", 4, "A", "T")  # ends before the region starts
    after = _record("7", 11, "C", "T")  # starts after the region ends
    consensus, applied, skipped = classify_and_apply(
        reference, 4, 10, [other_chrom, before, after], "chr7"
    )
    assert applied == []
    assert consensus == reference
    assert [entry["reason"] for entry in skipped] == [
        "not_in_region",
        "not_in_region",
        "not_in_region",
    ]


def test_straddling_boundary_skips_extends_outside_region():
    reference = "ACGTACGTAC"
    record = _record("7", 5, "GTACGT", "GT")  # span [4, 10) pokes past end0 9
    _consensus, applied, skipped = classify_and_apply(
        reference, 4, 9, [record], "chr7"
    )
    assert applied == []
    assert [entry["reason"] for entry in skipped] == ["extends_outside_region"]


def test_overlapping_spans_resolve_deterministically():
    reference = "ACGTACGTAC"
    first = _record("7", 1, "ACG", "TTT", line_number=1)
    second = _record("7", 2, "CGT", "AAA", line_number=2)
    consensus, applied, skipped = classify_and_apply(
        reference, 0, 10, [second, first], "chr7"  # unsorted input on purpose
    )
    assert [entry["pos"] for entry in applied] == [1]
    assert consensus.startswith("TTT")
    assert [entry["reason"] for entry in skipped] == ["overlaps_previous"]


def test_parse_vcf_records_reads_union_gt_and_flags_multi_allelic():
    text = _vcf(
        "chr7\t100\t.\tA\tG,T\t.\tPASS\t.\n"
        "7\t200\t.\tC\tT\t.\tPASS\t.\n"
    )
    records, lengths = parse_vcf_records(text)
    assert [r.multi_allelic for r in records] == [True, False]
    assert [r.chrom for r in records] == ["7", "7"]
    assert lengths == {"7": 10000}


def test_parse_vcf_records_requires_chrom_header():
    text = "7\t100\t.\tA\tG\t.\tPASS\t.\n"
    with pytest.raises(ConsensusInputError, match="#CHROM"):
        parse_vcf_records(text)


def test_parse_vcf_records_fails_honestly_on_malformed_lines():
    text = _vcf("7\t100\t.\tA\n")
    with pytest.raises(ConsensusInputError, match="Malformed VCF record"):
        parse_vcf_records(text)


def test_genotype_columns_drive_union_gt():
    text = (
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\tS2\n"
        "7\t100\t.\tA\tG\t.\tPASS\t.\tGT\t0/0\t0|1\n"
        "7\t200\t.\tC\tT\t.\tPASS\t.\tGT\t0/0\t./.\n"
    )
    records, _ = parse_vcf_records(text)
    assert records[0].has_gt and records[0].carries_alt
    assert records[1].has_gt and not records[1].carries_alt


def test_resolve_genome_prefers_declared_assembly_when_request_missing():
    assert resolve_genome(None, "GRCh37") == ("hg19", "grch37", True)
    assert resolve_genome(None, "hg38") == ("hg38", "grch38", True)


def test_resolve_genome_defaults_to_hg38_when_nothing_declared():
    # Honest default: the payload marks assembly_declared=False so the
    # assumption is never mistaken for a verified choice.
    assert resolve_genome(None, None) == ("hg38", "grch38", False)


def test_resolve_genome_conflict_refuses():
    with pytest.raises(ConsensusInputError, match="conflicts"):
        resolve_genome("hg38", "grch37")
    with pytest.raises(ConsensusInputError, match="conflicts"):
        resolve_genome("hg19", "hg38")


def test_resolve_genome_rejects_unsupported_genome():
    with pytest.raises(ConsensusInputError, match="Unsupported genome"):
        resolve_genome("mm10", None)
    with pytest.raises(ConsensusInputError, match="no supported reference"):
        resolve_genome(None, "mm10")


def test_validate_region_accepts_canonical_form():
    validate_region("chr7", 1, 1000)
    validate_region("chrM", 1, 2)
    validate_region("chrX", 5, 5)


def test_validate_region_rejects_bad_contig_and_sizes():
    with pytest.raises(ConsensusInputError, match="Invalid contig"):
        validate_region("7", 1, 100)
    with pytest.raises(ConsensusInputError, match="Invalid contig"):
        validate_region("chr23", 1, 100)
    with pytest.raises(ConsensusInputError, match="Invalid region"):
        validate_region("chr7", 0, 100)
    with pytest.raises(ConsensusInputError, match="Invalid region"):
        validate_region("chr7", 100, 99)
    with pytest.raises(ConsensusInputError, match="cap"):
        validate_region("chr7", 1, 50_001)
