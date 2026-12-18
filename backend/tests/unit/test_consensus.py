"""Story 68-A — consensus core unit tests (no DB, no network).

Covers the deterministic pieces in isolation: coordinate conversion,
sample selection and het rendering, every machine-readable skip reason,
REF honesty,
overlap resolution, MNV/indel application, genome/assembly resolution, and
region validation.
"""

import pytest

from app.services.consensus import (
    ConsensusInputError,
    VariantRecord,
    classify_and_apply,
    normalize_chrom,
    parse_vcf_positions,
    parse_vcf_records,
    parse_vcf_sample_names,
    resolve_genome,
    resolve_sample_selection,
    suggest_variant_regions,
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
    consensus, applied, skipped, _out_of_region = classify_and_apply(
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
    consensus, applied, skipped, _out_of_region = classify_and_apply(reference, 0, 10, records, "chr7")
    assert skipped == []
    assert applied == [
        {
            "chrom": "7", "pos": 1, "id": None, "ref": "A", "alt": "T",
            "qual": None, "filter": ".", "gt": [], "line": 1,
            "genotype_class": "sites_only", "het_mode": "alt",
            "rendered_alt": "T",
        },
        {
            "chrom": "7", "pos": 3, "id": None, "ref": "GTA", "alt": "GTC",
            "qual": None, "filter": ".", "gt": [], "line": 1,
            "genotype_class": "sites_only", "het_mode": "alt",
            "rendered_alt": "GTC",
        },
        {
            "chrom": "7", "pos": 6, "id": None, "ref": "CGT", "alt": "C",
            "qual": None, "filter": ".", "gt": [], "line": 1,
            "genotype_class": "sites_only", "het_mode": "alt",
            "rendered_alt": "C",
        },
    ]
    assert consensus == "TCGTCCAC"


def test_union_gt_any_alt_in_any_sample_applies():
    reference = "AAAAACCCCC"
    het = _record("7", 1, "A", "G", has_gt=True, carries_alt=True)
    consensus, applied, _, _out_of_region = classify_and_apply(reference, 0, 10, [het], "chr7")
    assert applied and consensus.startswith("G")

    hom_ref = _record("7", 1, "A", "G", has_gt=True, carries_alt=False)
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, [hom_ref], "chr7"
    )
    assert not applied
    assert [entry["reason"] for entry in skipped] == ["no_alt_genotype"]


def test_sites_only_without_genotype_columns_applies_alt():
    reference = "AAAAACCCCC"
    record = _record("7", 1, "A", "G", has_gt=False, carries_alt=True)
    consensus, applied, _, _out_of_region = classify_and_apply(reference, 0, 10, [record], "chr7")
    assert applied and consensus.startswith("G")


def test_multi_allelic_and_symbolic_are_skipped():
    reference = "AAAAACCCCC"
    multi = _record("7", 1, "A", "T", multi_allelic=True)
    symbolic = _record("7", 5, "C", "<DEL>")
    star = _record("7", 8, "C", "*")
    consensus, applied, skipped, _out_of_region = classify_and_apply(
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
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, [record], "chr7"
    )
    assert applied == []
    assert consensus == reference
    assert [entry["reason"] for entry in skipped] == ["ref_mismatch"]


def test_ref_match_is_case_insensitive():
    reference = "aaaaaccccc"
    record = _record("7", 1, "A", "G")
    consensus, _applied, _skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, [record], "chr7"
    )
    assert consensus.startswith("G")


def test_out_of_region_records_are_counted_not_listed():
    # Issue 115: fully out-of-region records are counted, never listed —
    # a real exome VCF must not emit a skip row per record in the file.
    reference = "ACGTACGTAC"  # 1-based positions 5..10 for region [4, 10)
    other_chrom = _record("9", 5, "A", "T")
    before = _record("7", 4, "A", "T")  # ends before the region starts
    after = _record("7", 11, "C", "T")  # starts after the region ends
    consensus, applied, skipped, out_of_region = classify_and_apply(
        reference, 4, 10, [other_chrom, before, after], "chr7"
    )
    assert applied == []
    assert consensus == reference
    assert skipped == []
    assert out_of_region == 3


def test_straddling_boundary_skips_extends_outside_region():
    # An edge-overlapping record is region-relevant, so unlike a fully
    # out-of-region record it stays listed (issue 115 decision).
    reference = "ACGTACGTAC"
    record = _record("7", 5, "GTACGT", "GT")  # span [4, 10) pokes past end0 9
    _consensus, applied, skipped, out_of_region = classify_and_apply(
        reference, 4, 9, [record], "chr7"
    )
    assert applied == []
    assert [entry["reason"] for entry in skipped] == ["extends_outside_region"]
    assert out_of_region == 0


def test_record_overlapping_region_start_is_listed_not_counted():
    reference = "ACGTACGTAC"
    # Span [2, 6) overlaps region [4, 10) but starts before it.
    record = _record("7", 3, "GTAC", "G")
    _consensus, applied, skipped, out_of_region = classify_and_apply(
        reference, 4, 10, [record], "chr7"
    )
    assert applied == []
    assert [entry["reason"] for entry in skipped] == ["extends_outside_region"]
    assert out_of_region == 0


def test_overlapping_spans_resolve_deterministically():
    reference = "ACGTACGTAC"
    first = _record("7", 1, "ACG", "TTT", line_number=1)
    second = _record("7", 2, "CGT", "AAA", line_number=2)
    consensus, applied, skipped, _out_of_region = classify_and_apply(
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


# --- Issue 112: indel offset must not corrupt downstream variants ---
# A length-changing indel shifts consensus coordinates but not reference
# coordinates. Every record after an indel must still be REF-checked
# against, and applied at, its original reference position.


def test_insertion_then_snv_applies_at_reference_position():
    reference = "ACGTACGTAC"
    records = [
        _record("7", 2, "C", "CGGG"),  # +3 insertion
        _record("7", 7, "G", "T"),  # downstream SNV
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, records, "chr7"
    )
    assert skipped == []
    assert [entry["pos"] for entry in applied] == [2, 7]
    assert consensus == "ACGGGGTACTTAC"
    assert len(consensus) == 13


def test_deletion_then_snv_applies_at_reference_position():
    reference = "ACGTACGTAC"
    records = [
        _record("7", 2, "CGT", "C"),  # -2 deletion
        _record("7", 7, "G", "T"),
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, records, "chr7"
    )
    assert skipped == []
    assert [entry["pos"] for entry in applied] == [2, 7]
    assert consensus == "ACACTTAC"
    assert len(consensus) == 8


def test_deletion_then_insertion_applies_at_reference_position():
    reference = "ACGTACGTAC"
    records = [
        _record("7", 2, "CGT", "C"),  # -2 deletion
        _record("7", 7, "G", "GTTT"),  # +3 insertion downstream
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, records, "chr7"
    )
    assert skipped == []
    assert [entry["pos"] for entry in applied] == [2, 7]
    assert consensus == "ACACGTTTTAC"
    assert len(consensus) == 11


def test_snv_insertion_snv_chain():
    reference = "ACGTACGTAC"
    records = [
        _record("7", 1, "A", "T"),
        _record("7", 3, "G", "GGG"),  # +2 insertion
        _record("7", 8, "T", "A"),
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, records, "chr7"
    )
    assert skipped == []
    assert [entry["pos"] for entry in applied] == [1, 3, 8]
    assert consensus == "TCGGGTACGAAC"
    assert len(consensus) == 12


def test_multiple_indels_cumulative_shift():
    reference = "ACGTACGTAC"
    records = [
        _record("7", 2, "C", "CTT"),  # +2
        _record("7", 5, "ACG", "A"),  # -2
        _record("7", 9, "A", "AGGGG"),  # +4
        _record("7", 10, "C", "T"),  # SNV after net +4 shift
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, records, "chr7"
    )
    assert skipped == []
    assert [entry["pos"] for entry in applied] == [2, 5, 9, 10]
    assert consensus == "ACTTGTATAGGGGT"
    assert len(consensus) == 14


def test_coincidental_match_does_not_silently_corrupt_neighbour():
    # Audit probe: after a +1 insertion at pos 2, the base shifted into the
    # pos-7 offset coincides with the SNV's REF (both C). The old in-place
    # code applied the SNV to reference pos 6 and left pos 7 untouched.
    reference = "ACGTTCCGTACGTACGTACG"
    records = [
        _record("7", 2, "C", "CT"),  # +1 insertion
        _record("7", 7, "C", "A"),  # SNV: reference pos 7, not pos 6
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 20, records, "chr7"
    )
    assert skipped == []
    assert [entry["pos"] for entry in applied] == [2, 7]
    assert consensus == "ACTGTTCAGTACGTACGTACG"
    assert consensus[6] == "C"  # reference pos 6 unchanged
    assert consensus[7] == "A"  # reference pos 7 changed, shifted by +1


def test_ref_check_after_indel_uses_original_reference():
    reference = "ACGTACGTAC"
    records = [
        _record("7", 2, "C", "CGGG"),  # +3 insertion
        _record("7", 7, "A", "T"),  # reference pos 7 is G: genuine mismatch
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, records, "chr7"
    )
    assert [entry["pos"] for entry in applied] == [2]
    assert [entry["reason"] for entry in skipped] == ["ref_mismatch"]
    assert consensus == "ACGGGGTACGTAC"


def test_tp53_shaped_case_applies_four_of_five():
    # Synthetic TP53-shaped case from the consensus audit: het SNV, +4
    # insertion, -2 deletion, het SNV, hom-ref over a 1001 bp region.
    # Expected: 4 applied, 1 skipped (no_alt_genotype), 1003 bp consensus.
    region_start = 7_676_500  # 1-based inclusive; region is 1001 bp
    state = 12345
    chars = []
    for _ in range(1001):
        state = (state * 1103515245 + 12345) % 2**31
        chars.append("ACGT"[(state >> 16) % 4])
    reference = "".join(chars)

    def offset(pos: int) -> int:
        return pos - region_start

    def other_base(base: str) -> str:
        return "ACGT"[("ACGT".index(base) + 1) % 4]

    snv1_pos, ins_pos, del_pos, snv2_pos, homref_pos = (
        7_676_600,
        7_676_800,
        7_677_000,
        7_677_200,
        7_677_300,
    )
    records = [
        _record(
            "17",
            snv1_pos,
            reference[offset(snv1_pos)],
            other_base(reference[offset(snv1_pos)]),
            has_gt=True,
            carries_alt=True,
        ),
        _record(
            "17",
            ins_pos,
            reference[offset(ins_pos)],
            reference[offset(ins_pos)] + "TTTT",  # +4 insertion
            has_gt=True,
            carries_alt=True,
        ),
        _record(
            "17",
            del_pos,
            reference[offset(del_pos) : offset(del_pos) + 3],
            reference[offset(del_pos)],  # -2 deletion
            has_gt=True,
            carries_alt=True,
        ),
        _record(
            "17",
            snv2_pos,
            reference[offset(snv2_pos)],
            other_base(reference[offset(snv2_pos)]),
            has_gt=True,
            carries_alt=True,
        ),
        _record(
            "17",
            homref_pos,
            reference[offset(homref_pos)],
            other_base(reference[offset(homref_pos)]),
            has_gt=True,
            carries_alt=False,
        ),
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference,
        region_start - 1,
        region_start - 1 + 1001,
        records,
        "chr17",
    )
    assert [entry["pos"] for entry in applied] == [
        snv1_pos,
        ins_pos,
        del_pos,
        snv2_pos,
    ]
    assert [(entry["pos"], entry["reason"]) for entry in skipped] == [
        (homref_pos, "no_alt_genotype")
    ]
    assert len(consensus) == 1003
    # Each ALT landed at its reference offset plus the net shift of the
    # indels before it (+4 after the insertion, +2 after the deletion).
    assert consensus[offset(snv1_pos)] == other_base(reference[offset(snv1_pos)])
    ins_at = offset(ins_pos)
    assert consensus[ins_at : ins_at + 5] == reference[ins_at] + "TTTT"
    del_at = offset(del_pos) + 4
    assert consensus[del_at] == reference[offset(del_pos)]
    assert consensus[del_at + 1] == reference[offset(del_pos) + 3]
    snv2_at = offset(snv2_pos) + 2
    assert consensus[snv2_at] == other_base(reference[offset(snv2_pos)])
    assert consensus[offset(homref_pos) + 2] == reference[offset(homref_pos)]


# --- Issue 113: FILTER/QUAL/GT/ID parsed; non-PASS skipped by default ---


def test_parse_vcf_records_reads_id_qual_filter_and_per_sample_gt():
    text = (
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\tS2\n"
        "7\t100\trs123\tA\tG\t42.5\tPASS\t.\tGT:DP\t0/1:30\t1|1:12\n"
        "7\t200\t.\tC\tT\t.\tLowQual;strand_bias\t.\tGT\t0/1\t./.\n"
    )
    records, _ = parse_vcf_records(text)
    assert records[0].variant_id == "rs123"
    assert records[0].qual == 42.5
    assert records[0].filter_status == "PASS"
    assert records[0].gt == ("0/1", "1|1")
    # "." ID and QUAL are missing values, not literal strings.
    assert records[1].variant_id is None
    assert records[1].qual is None
    assert records[1].filter_status == "LowQual;strand_bias"
    assert records[1].gt == ("0/1", "./.")


def test_parse_vcf_records_rejects_non_numeric_qual():
    text = _vcf("7\t100\t.\tA\tG\thigh\tPASS\t.\n")
    with pytest.raises(ConsensusInputError, match="QUAL is not a number"):
        parse_vcf_records(text)


def test_pass_and_dot_filter_records_apply():
    # "." means no filters were applied (unfiltered) by VCF convention,
    # so it applies exactly like PASS.
    reference = "ACGTACGTAC"
    records = [
        _record("7", 1, "A", "T", filter_status="PASS"),
        _record("7", 3, "G", "A", filter_status="."),
    ]
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, records, "chr7"
    )
    assert skipped == []
    assert [entry["filter"] for entry in applied] == ["PASS", "."]
    assert consensus == "TCATACGTAC"


def test_non_pass_record_skipped_filter_not_pass_by_default():
    reference = "ACGTACGTAC"
    record = _record(
        "7", 1, "A", "T",
        variant_id="rs123", qual=5.0, filter_status="LowQual",
        gt=("0/1",), has_gt=True, carries_alt=True,
    )
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, [record], "chr7"
    )
    assert applied == []
    assert consensus == reference
    assert skipped == [
        {
            "chrom": "7", "pos": 1, "id": "rs123", "ref": "A", "alt": "T",
            "qual": 5.0, "filter": "LowQual", "gt": ["0/1"], "line": 1,
            "reason": "filter_not_pass",
        }
    ]


def test_non_pass_record_applies_only_with_include_filtered_opt_in():
    reference = "ACGTACGTAC"
    record = _record(
        "7", 1, "A", "T",
        variant_id="rs123", qual=5.0, filter_status="LowQual;strand_bias",
        gt=("0/1", "0/0"), has_gt=True, carries_alt=True,
    )
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        reference, 0, 10, [record], "chr7", include_filtered=True
    )
    assert skipped == []
    assert consensus == "TCGTACGTAC"
    # The applied entry still discloses that the record failed FILTER.
    assert applied == [
        {
            "chrom": "7", "pos": 1, "id": "rs123", "ref": "A", "alt": "T",
            "qual": 5.0, "filter": "LowQual;strand_bias",
            "gt": ["0/1", "0/0"], "line": 1,
            "genotype_class": "het", "het_mode": "alt", "rendered_alt": "T",
        }
    ]


# --- Issue 114: allele and genotype validation gaps ---
# Invalid alleles must never be spliced verbatim, an N-containing REF can
# never verify, GT indices are validated against the ALT list, a truncated
# sample must not hide a carrying later sample, and a multi-allelic record
# applies only when its carriers unambiguously select one ALT.


def _vcf_samples(text: str, samples: tuple[str, ...] = ("S1",)) -> str:
    header = (
        "##fileformat=VCFv4.2\n"
        "##contig=<ID=chr7,length=10000>\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t"
        + "\t".join(samples)
        + "\n"
    )
    return header + text


def _classify_vcf(text: str, reference: str = "ACGTACGTAC", **kwargs):
    records, _ = parse_vcf_records(text)
    return classify_and_apply(
        reference, 0, len(reference), records, "chr7", **kwargs
    )


@pytest.mark.parametrize(
    "ref,alt",
    [
        ("A", "XYZ"),  # audit probe: nonsense ALT spliced verbatim
        ("A", "R"),  # IUPAC ambiguity code is not a spelled base
        ("A", "A[7:100["),  # breakend notation
        ("A", "A]7:100]"),  # breakend, other orientation
        ("XYZ", "G"),  # invalid REF is rejected the same way
        ("R", "G"),
    ],
)
def test_invalid_alleles_are_skipped_never_spliced(ref, alt):
    reference = "ACGTACGTAC"
    text = _vcf_samples(f"7\t1\t.\t{ref}\t{alt}\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text, reference)
    assert applied == []
    assert consensus == reference
    assert [entry["reason"] for entry in skipped] == ["invalid_allele"]


@pytest.mark.parametrize("alt", ["<DEL>", "*", "."])
def test_symbolic_alleles_keep_their_specific_reason(alt):
    text = _vcf_samples(f"7\t1\t.\tA\t{alt}\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text)
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == [
        "symbolic_or_unrepresentable"
    ]


def test_alt_containing_n_is_spelled_as_written():
    # Only REF N is unverifiable; an ALT may legitimately spell N.
    text = _vcf_samples("7\t1\t.\tA\tN\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text)
    assert skipped == []
    assert len(applied) == 1
    assert consensus == "NCGTACGTAC"


@pytest.mark.parametrize(
    "reference,ref,alt",
    [
        ("NCGTACGTAC", "N", "G"),  # all-N REF vs reference N: not a match
        ("NNGTACGTAC", "NN", "GG"),  # all-N, multi-base
        # Mixed REF: the A matches and N "matches" N, but the N position
        # is still unverified — safest reading skips the whole record.
        ("ANGTACGTAC", "AN", "AG"),
    ],
)
def test_ref_containing_n_is_unverifiable(reference, ref, alt):
    text = _vcf_samples(f"7\t1\t.\t{ref}\t{alt}\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text, reference)
    assert applied == []
    assert consensus == reference
    assert [entry["reason"] for entry in skipped] == ["ref_unverifiable"]


@pytest.mark.parametrize("gt", ["0/2", "2/2", "./2", "0/3"])
def test_gt_index_past_alt_list_is_invalid_genotype(gt):
    # Audit probe: GT 0/2 with one ALT used to apply ALT 1 anyway.
    text = _vcf_samples(f"7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t{gt}\n")
    records, _ = parse_vcf_records(text)
    assert records[0].carries_alt is False
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        "ACGTACGTAC", 0, 10, records, "chr7"
    )
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["invalid_genotype"]
    assert skipped[0]["gt"] == [gt]


@pytest.mark.parametrize("gt", ["A/1", "0/-1", "0//1", "0/²"])
def test_non_integer_gt_token_is_invalid_genotype(gt):
    text = _vcf_samples(f"7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t{gt}\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text)
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["invalid_genotype"]


def test_one_invalid_sample_skips_record_despite_valid_carrier():
    # Union mode scopes every sample: corrupt genotype data skips the
    # whole record; the consensus never guesses which sample to trust.
    # (A single selected sample is judged on its own GT — issue 117
    # tests below.)
    text = _vcf_samples(
        "7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\t0/2\n", samples=("S1", "S2")
    )
    consensus, applied, skipped, _out_of_region = _classify_vcf(text, union=True)
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["invalid_genotype"]


def test_truncated_first_sample_does_not_hide_carrying_second():
    # Audit probe: FORMAT DP:GT with S1 truncated to just DP used to
    # early-return "no carrier" before ever looking at S2.
    text = _vcf_samples(
        "7\t1\t.\tA\tG\t.\tPASS\t.\tDP:GT\t30\t30:0/1\n",
        samples=("S1", "S2"),
    )
    records, _ = parse_vcf_records(text)
    assert records[0].gt == (".", "0/1")  # truncated sample is missing
    assert records[0].has_gt and records[0].carries_alt
    # Union mode: the truncated S1 must not hide the carrying S2.
    consensus, applied, skipped, _out_of_region = classify_and_apply(
        "ACGTACGTAC", 0, 10, records, "chr7", union=True
    )
    assert skipped == []
    assert len(applied) == 1
    assert consensus == "GCGTACGTAC"


def test_truncated_first_sample_and_hom_ref_second_is_no_alt():
    text = _vcf_samples(
        "7\t1\t.\tA\tG\t.\tPASS\t.\tDP:GT\t30\t30:0/0\n",
        samples=("S1", "S2"),
    )
    consensus, applied, skipped, _out_of_region = _classify_vcf(text)
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["no_alt_genotype"]


@pytest.mark.parametrize(
    "gt,expected_alt,expected_consensus",
    [
        ("1/1", "G", "GCGTACGTAC"),  # audit probe: resolvable multi
        ("0/1", "G", "GCGTACGTAC"),
        ("0/2", "T", "TCGTACGTAC"),  # selects ALT 2, not the first ALT
        ("2/2", "T", "TCGTACGTAC"),
        ("0|2", "T", "TCGTACGTAC"),  # phased form resolves the same
        ("1", "G", "GCGTACGTAC"),  # haploid
    ],
)
def test_resolvable_multi_allelic_applies_selected_alt(
    gt, expected_alt, expected_consensus
):
    text = _vcf_samples(f"7\t1\t.\tA\tG,T\t.\tPASS\t.\tGT\t{gt}\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text)
    assert skipped == []
    assert consensus == expected_consensus
    # The applied entry names the selected ALT, not the full ALT list.
    assert applied[0]["alt"] == expected_alt
    assert applied[0]["gt"] == [gt]


def test_multi_allelic_union_across_samples_selecting_same_alt_applies():
    text = _vcf_samples(
        "7\t1\t.\tA\tG,T\t.\tPASS\t.\tGT\t0/1\t1/1\n",
        samples=("S1", "S2"),
    )
    consensus, applied, skipped, _out_of_region = _classify_vcf(text, union=True)
    assert skipped == []
    assert consensus == "GCGTACGTAC"
    assert applied[0]["alt"] == "G"

    text = _vcf_samples(
        "7\t1\t.\tA\tG,T\t.\tPASS\t.\tGT\t0/0\t0/2\n",
        samples=("S1", "S2"),
    )
    consensus, applied, skipped, _out_of_region = _classify_vcf(text, union=True)
    assert skipped == []
    assert consensus == "TCGTACGTAC"
    assert applied[0]["alt"] == "T"


@pytest.mark.parametrize(
    "gt_columns,samples",
    [
        (("1/2",), ("S1",)),  # one sample carries both ALTs
        (("0/1", "0/2"), ("S1", "S2")),  # carriers disagree across samples
    ],
)
def test_conflicting_multi_allelic_carriers_are_skipped(gt_columns, samples):
    text = _vcf_samples(
        "7\t1\t.\tA\tG,T\t.\tPASS\t.\tGT\t" + "\t".join(gt_columns) + "\n",
        samples=samples,
    )
    # Cross-sample disagreement is a union-mode conflict; a lone sample
    # carrying both ALTs conflicts under any selection.
    consensus, applied, skipped, _out_of_region = _classify_vcf(
        text, union=len(samples) > 1
    )
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["multi_allelic"]
    # The skipped entry shows the full ALT list that could not resolve.
    assert skipped[0]["alt"] == "G,T"


def test_sites_only_multi_allelic_is_skipped():
    text = _vcf("7\t1\t.\tA\tG,T\t.\tPASS\t.\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text)
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["multi_allelic"]


def test_multi_allelic_without_carrier_is_no_alt_genotype():
    text = _vcf_samples("7\t1\t.\tA\tG,T\t.\tPASS\t.\tGT\t0/0\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text)
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["no_alt_genotype"]


@pytest.mark.parametrize(
    "alts,reason",
    [
        ("G,XYZ", "invalid_allele"),
        ("G,<DEL>", "symbolic_or_unrepresentable"),
    ],
)
def test_unselected_invalid_alt_still_skips_record(alts, reason):
    # Every ALT is validated, even one no sample selects: a corrupt ALT
    # list makes the whole record untrustworthy.
    text = _vcf_samples(f"7\t1\t.\tA\t{alts}\t.\tPASS\t.\tGT\t1/1\n")
    consensus, applied, skipped, _out_of_region = _classify_vcf(text)
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == [reason]


# --- Issue 115: skip-list volume on large VCFs ---
# Out-of-region records are counted, not listed, so the skipped payload
# stays bounded by the region (<=50 kb) however large the source file is.


def test_large_vcf_out_of_region_records_do_not_flood_skipped_list():
    lines = [
        "##fileformat=VCFv4.2",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1",
        "7\t1\t.\tA\tT\t.\tPASS\t.\tGT\t0/1",  # applied
        "7\t3\t.\tA\tT\t.\tPASS\t.\tGT\t0/1",  # ref_mismatch (ref is G)
        "7\t9\t.\tACGT\tA\t.\tPASS\t.\tGT\t0/1",  # extends_outside_region
    ]
    # 19,997 out-of-region records: other contigs, same contig far away,
    # and invalid/symbolic alleles far outside (region membership is
    # decided first, so these are counted too, never listed).
    for i in range(19_997):
        if i % 4 == 0:
            lines.append(f"9\t{100 + i}\t.\tA\tT\t.\tPASS\t.\tGT\t0/1")
        elif i % 4 == 1:
            lines.append(f"7\t{1000 + i}\t.\tA\tT\t.\tPASS\t.\tGT\t0/1")
        elif i % 4 == 2:
            lines.append(f"7\t{1000 + i}\t.\tA\tXYZ\t.\tPASS\t.\tGT\t0/1")
        else:
            lines.append(f"7\t{1000 + i}\t.\tA\t<DEL>\t.\tPASS\t.\tGT\t0/1")
    records, _ = parse_vcf_records("\n".join(lines) + "\n")
    assert len(records) == 20_000

    consensus, applied, skipped, out_of_region = classify_and_apply(
        "ACGTACGTAC", 0, 10, records, "chr7"
    )
    assert [entry["pos"] for entry in applied] == [1]
    assert consensus == "TCGTACGTAC"
    # Bounded: only the two in-region skips are listed.
    assert [(entry["pos"], entry["reason"]) for entry in skipped] == [
        (3, "ref_mismatch"),
        (9, "extends_outside_region"),
    ]
    assert out_of_region == 19_997
    # Every record is accounted for exactly once.
    assert len(records) == len(applied) + len(skipped) + out_of_region


# --- Issue 117: sample picker and het handling modes ---
# Default is the FIRST sample (not the old union); union is explicit and
# labelled; het sites render as ALT / IUPAC / N per het_mode.


def test_parse_vcf_sample_names_reads_header_columns():
    text = _vcf_samples("", samples=("Alice", "Bob"))
    assert parse_vcf_sample_names(text) == ["Alice", "Bob"]
    # Sites-only headers (8 fixed columns) have no samples.
    assert parse_vcf_sample_names(_vcf("")) == []
    # FORMAT with no sample after it is still sites-only.
    assert (
        parse_vcf_sample_names(
            "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\n"
        )
        == []
    )


def test_resolve_sample_selection_defaults_to_first_sample():
    assert resolve_sample_selection(["S1", "S2"], None) == ("S1", 0, False)
    assert resolve_sample_selection(["S1", "S2"], "S2") == ("S2", 1, False)
    assert resolve_sample_selection(["S1", "S2"], "union") == (
        "union",
        None,
        True,
    )
    # Sites-only: no request is fine and stamps None.
    assert resolve_sample_selection([], None) == (None, None, False)


def test_resolve_sample_selection_unknown_lists_available():
    with pytest.raises(ConsensusInputError, match="Unknown sample 'S3'"):
        resolve_sample_selection(["S1", "S2"], "S3")
    try:
        resolve_sample_selection(["S1", "S2"], "S3")
    except ConsensusInputError as error:
        assert "S1, S2" in str(error)
        assert "union" in str(error)


def test_resolve_sample_selection_sites_only_refuses_any_sample():
    for requested in ("S1", "union"):
        with pytest.raises(ConsensusInputError, match="sites-only"):
            resolve_sample_selection([], requested)


def test_resolve_sample_selection_duplicate_name_is_ambiguous():
    with pytest.raises(ConsensusInputError, match="appears 2 times"):
        resolve_sample_selection(["S1", "S1"], "S1")
    # Default-first and union still work with duplicate columns.
    assert resolve_sample_selection(["S1", "S1"], None) == ("S1", 0, False)
    assert resolve_sample_selection(["S1", "S1"], "union")[2] is True


def _two_sample_vcf() -> str:
    # Variant carried only by S2; S1 is hom-ref.
    return _vcf_samples(
        "7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t0/0\t0/1\n", samples=("S1", "S2")
    )


def test_default_first_sample_does_not_apply_second_samples_variant():
    consensus, applied, skipped, _ = _classify_vcf(_two_sample_vcf())
    assert applied == []
    assert consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["no_alt_genotype"]


def test_selected_second_sample_applies_its_variant():
    consensus, applied, skipped, _ = _classify_vcf(
        _two_sample_vcf(), sample_index=1
    )
    assert skipped == []
    assert consensus == "GCGTACGTAC"
    assert applied[0]["genotype_class"] == "het"
    assert applied[0]["het_mode"] == "alt"
    assert applied[0]["rendered_alt"] == "G"
    assert "het_note" not in applied[0]


def test_union_applies_variant_carried_by_any_sample():
    consensus, applied, skipped, _ = _classify_vcf(_two_sample_vcf(), union=True)
    assert skipped == []
    assert consensus == "GCGTACGTAC"
    assert applied[0]["genotype_class"] == "het"


def test_selected_sample_multi_allelic_resolution_is_per_sample():
    # S1 selects ALT 1, S2 selects ALT 2: each selection resolves its
    # own ALT; only union sees a conflict.
    text = _vcf_samples(
        "7\t1\t.\tA\tG,T\t.\tPASS\t.\tGT\t0/1\t0/2\n", samples=("S1", "S2")
    )
    consensus, applied, _, _ = _classify_vcf(text, sample_index=0)
    assert consensus == "GCGTACGTAC" and applied[0]["alt"] == "G"
    consensus, applied, _, _ = _classify_vcf(text, sample_index=1)
    assert consensus == "TCGTACGTAC" and applied[0]["alt"] == "T"
    consensus, applied, skipped, _ = _classify_vcf(text, union=True)
    assert applied == [] and consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["multi_allelic"]


def test_selected_sample_ignores_other_samples_invalid_gt():
    text = _vcf_samples(
        "7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\t0/2\n", samples=("S1", "S2")
    )
    consensus, applied, skipped, _ = _classify_vcf(text, sample_index=0)
    assert skipped == [] and consensus == "GCGTACGTAC"
    # Selecting the corrupt sample itself still refuses honestly.
    consensus, applied, skipped, _ = _classify_vcf(text, sample_index=1)
    assert applied == [] and consensus == "ACGTACGTAC"
    assert [entry["reason"] for entry in skipped] == ["invalid_genotype"]


def test_sites_only_behaviour_preserved_and_stamped():
    text = _vcf("7\t1\t.\tA\tG\t.\tPASS\t.\n")
    for het_mode in ("alt", "iupac", "mask_n"):
        consensus, applied, skipped, _ = _classify_vcf(text, het_mode=het_mode)
        assert skipped == []
        # Het mode is irrelevant sites-only: ALT applies, mode stamped.
        assert consensus == "GCGTACGTAC"
        assert applied[0]["genotype_class"] == "sites_only"
        assert applied[0]["het_mode"] == het_mode
        assert applied[0]["rendered_alt"] == "G"


@pytest.mark.parametrize(
    "ref,alt,code",
    [
        ("A", "G", "R"),
        ("G", "A", "R"),
        ("C", "T", "Y"),
        ("T", "C", "Y"),
        ("G", "C", "S"),
        ("A", "T", "W"),
        ("G", "T", "K"),
        ("A", "C", "M"),
    ],
)
def test_het_snv_iupac_codes(ref, alt, code):
    reference = ref + "CGTACGTAC"
    text = _vcf_samples(f"7\t1\t.\t{ref}\t{alt}\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, skipped, _ = _classify_vcf(
        text, reference, het_mode="iupac"
    )
    assert skipped == []
    assert consensus == code + reference[1:]
    assert applied[0]["genotype_class"] == "het"
    assert applied[0]["rendered_alt"] == code
    assert code in applied[0]["het_note"]


def test_het_snv_each_mode():
    text = _vcf_samples("7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, _, _ = _classify_vcf(text, het_mode="alt")
    assert consensus == "GCGTACGTAC"
    assert applied[0]["rendered_alt"] == "G"
    consensus, applied, _, _ = _classify_vcf(text, het_mode="iupac")
    assert consensus == "RCGTACGTAC"  # A/G = R
    consensus, applied, _, _ = _classify_vcf(text, het_mode="mask_n")
    assert consensus == "NCGTACGTAC"
    assert applied[0]["rendered_alt"] == "N"
    assert "masked as N" in applied[0]["het_note"]


def test_het_insertion_per_mode():
    # Het +2 insertion after pos1 A -> ATT.
    text = _vcf_samples("7\t1\t.\tA\tATT\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, _, _ = _classify_vcf(text, het_mode="alt")
    assert consensus == "ATTCGTACGTAC"
    # IUPAC cannot spell a length change: ALT applies, flagged.
    consensus, applied, _, _ = _classify_vcf(text, het_mode="iupac")
    assert consensus == "ATTCGTACGTAC"
    assert applied[0]["rendered_alt"] == "ATT"
    assert applied[0]["het_indel_iupac_fallback"] is True
    assert "cannot represent" in applied[0]["het_note"]
    # Masking keeps the ALT length: NNN replaces the ATT span.
    consensus, applied, _, _ = _classify_vcf(text, het_mode="mask_n")
    assert consensus == "NNNCGTACGTAC"
    assert applied[0]["rendered_alt"] == "NNN"
    assert "ALT length" in applied[0]["het_note"]


def test_het_deletion_and_mnv_per_mode():
    # Het deletion CGT -> C at pos2.
    text = _vcf_samples("7\t2\t.\tCGT\tC\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, _, _ = _classify_vcf(text, het_mode="iupac")
    assert consensus == "ACACGTAC"
    assert applied[0]["het_indel_iupac_fallback"] is True
    consensus, applied, _, _ = _classify_vcf(text, het_mode="mask_n")
    assert consensus == "ANACGTAC"  # ALT span (1 bp) masked
    assert applied[0]["rendered_alt"] == "N"
    # Het MNV ACG -> TTT at pos1: same documented behaviour.
    text = _vcf_samples("7\t1\t.\tACG\tTTT\t.\tPASS\t.\tGT\t0/1\n")
    consensus, applied, _, _ = _classify_vcf(text, het_mode="iupac")
    assert consensus == "TTTTACGTAC"
    assert applied[0]["het_indel_iupac_fallback"] is True
    consensus, applied, _, _ = _classify_vcf(text, het_mode="mask_n")
    assert consensus == "NNNTACGTAC"


@pytest.mark.parametrize("gt", ["1/1", "1|1", "1"])
def test_hom_alt_unaffected_by_het_mode(gt):
    text = _vcf_samples(f"7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t{gt}\n")
    for het_mode in ("alt", "iupac", "mask_n"):
        consensus, applied, skipped, _ = _classify_vcf(text, het_mode=het_mode)
        assert skipped == []
        assert consensus == "GCGTACGTAC"
        assert applied[0]["genotype_class"] == "hom_alt"
        assert applied[0]["rendered_alt"] == "G"
        assert "het_note" not in applied[0]


def test_partial_missing_genotype_is_het_not_hom():
    text = _vcf_samples("7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t./1\n")
    consensus, applied, _, _ = _classify_vcf(text, het_mode="iupac")
    assert consensus == "RCGTACGTAC"
    assert applied[0]["genotype_class"] == "het"


def test_union_genotype_class_hom_carrier_wins_over_het():
    # S1 het, S2 hom-alt: the union already contains the ALT in full,
    # so het rendering must not downgrade it to an ambiguity code.
    text = _vcf_samples(
        "7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\t1/1\n", samples=("S1", "S2")
    )
    consensus, applied, _, _ = _classify_vcf(
        text, union=True, het_mode="iupac"
    )
    assert consensus == "GCGTACGTAC"
    assert applied[0]["genotype_class"] == "hom_alt"
    # All carriers het: union renders het.
    text = _vcf_samples(
        "7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\t0/1\n", samples=("S1", "S2")
    )
    consensus, applied, _, _ = _classify_vcf(
        text, union=True, het_mode="iupac"
    )
    assert consensus == "RCGTACGTAC"
    assert applied[0]["genotype_class"] == "het"


def test_invalid_het_mode_refuses():
    text = _vcf_samples("7\t1\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\n")
    with pytest.raises(ConsensusInputError, match="Invalid het_mode"):
        _classify_vcf(text, het_mode="phased")


# --- Issue 118: variant-aware region suggestions ---


def test_parse_vcf_positions_reads_chrom_pos_and_ref_span_only():
    text = _vcf(
        "chr17\t7676600\trs1\tA\tG\t60\tPASS\t.\n"
        "17\t7676800\t.\tACGT\tA\t.\tLowQual\t.\n"
    )
    assert parse_vcf_positions(text) == [
        ("chr17", 7676600, 7676600),
        ("17", 7676800, 7676803),
    ]


def test_parse_vcf_positions_refuses_malformed_rows():
    with pytest.raises(ConsensusInputError, match="POS is not an integer"):
        parse_vcf_positions(_vcf("7\tx\t.\tA\tG\t.\tPASS\t.\n"))
    with pytest.raises(ConsensusInputError, match="POS must be"):
        parse_vcf_positions(_vcf("7\t0\t.\tA\tG\t.\tPASS\t.\n"))
    with pytest.raises(ConsensusInputError, match="before a #CHROM"):
        parse_vcf_positions("7\t1\t.\tA\tG\t.\tPASS\t.\n")


def test_region_suggestions_densest_cluster_is_primary():
    # TP53-shaped cluster on chr17 plus a lone chr1 variant: the panel
    # must prefill the cluster, padded by 500 bp each side.
    positions = [
        ("chr1", 5000, 5000),
        ("chr17", 7676600, 7676600),
        ("17", 7676800, 7676800),
        ("chr17", 7677000, 7677002),
        ("chr17", 7677200, 7677200),
    ]
    result = suggest_variant_regions(positions, cap=50_000)
    assert result["total_variants"] == 5
    assert result["first_variant"] == {"chrom": "chr1", "pos": 5000}
    assert result["contigs"][0] == {
        "chrom": "chr17",
        "variant_count": 4,
        "first_pos": 7676600,
        "last_pos": 7677200,
    }
    primary = result["suggestions"][0]
    assert primary["kind"] == "densest_cluster"
    assert (primary["chrom"], primary["start"], primary["end"]) == (
        "chr17",
        7676100,
        7677700,
    )
    assert primary["variant_count"] == 4
    # The chr17 span equals the cluster here, so it deduplicates; the
    # other contig's cluster is offered as a chip.
    assert [s["chrom"] for s in result["suggestions"]] == ["chr17", "chr1"]
    assert result["suggestions"][1]["start"] == 4500
    assert result["suggestions"][1]["end"] == 5500


def test_region_suggestions_cap_span_and_pick_densest_window():
    # Variants spread over 200 kb with one dense trio: the densest
    # window wins, and the full-span suggestion caps at 50 kb from the
    # first variant (padded).
    positions = [("chr2", 100_000, 100_000), ("chr2", 150_000, 150_000)]
    positions += [("chr2", pos, pos) for pos in (200_000, 200_100, 200_200)]
    positions.append(("chr2", 300_000, 300_000))
    result = suggest_variant_regions(positions, cap=50_000)
    primary, span = result["suggestions"][:2]
    assert primary["kind"] == "densest_cluster"
    assert (primary["start"], primary["end"]) == (199_500, 200_700)
    assert primary["variant_count"] == 3
    assert span["kind"] == "variant_span_capped"
    assert (span["start"], span["end"]) == (99_500, 149_499)
    assert span["end"] - span["start"] + 1 == 50_000


def test_region_suggestions_clamp_to_contig_start_and_length():
    positions = [("chrM", 10, 10), ("chrM", 16_500, 16_500)]
    result = suggest_variant_regions(
        positions, cap=50_000, contig_lengths={"M": 16_569}
    )
    # Both variants fit one window; padding clamps at 1 and at the
    # contig length instead of running past either end. The span
    # suggestion is then identical and deduplicates away.
    assert len(result["suggestions"]) == 1
    primary = result["suggestions"][0]
    assert (primary["start"], primary["end"]) == (1, 16_569)

    single = suggest_variant_regions([("chr1", 10, 10)], cap=50_000)
    assert (single["suggestions"][0]["start"], single["suggestions"][0]["end"]) == (
        1,
        510,
    )


def test_region_suggestions_no_variants_and_unsupported_contigs():
    empty = suggest_variant_regions([], cap=50_000)
    assert empty["total_variants"] == 0
    assert empty["contigs"] == []
    assert empty["first_variant"] is None
    assert empty["suggestions"] == []

    # Unsupported contigs are counted and listed, never suggested.
    result = suggest_variant_regions(
        [("chrUn_gl000220", 100, 100), ("GL000195.1", 200, 200)],
        cap=50_000,
    )
    assert result["total_variants"] == 2
    assert result["suggestions"] == []
    assert {c["chrom"] for c in result["contigs"]} == {
        "chrUn_gl000220",
        "GL000195.1",
    }
