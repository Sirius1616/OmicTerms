"""Story 68-D — chemistry unit tests.

Every expected number is recomputable by hand from the cited sources:
SantaLucia 1998 (PNAS 95:1460-1465) Table 1 nearest-neighbour terms and the
Gardiner-Garden & Frommer 1987 (J Mol Biol 196:261-282) O/E formula. The
tests re-derive the arithmetic independently instead of asserting magic
constants produced by the implementation under test.
"""

import math

import pytest

from app.services import chemistry
from app.services.chemistry import NN_PARAMS, R_GAS_CONSTANT

pytestmark = pytest.mark.unit


def _hand_computed_tm(
    sequence: str,
    na_m: float = chemistry.NA_CONCENTRATION_M,
    ct_m: float = chemistry.STRAND_CONCENTRATION_M,
) -> float:
    """Independent re-derivation of the SantaLucia 1998 formula."""
    dh = 0.1  # initiation ΔH, kcal/mol
    ds = -2.8  # initiation ΔS, cal/(mol·K)
    for base in (sequence[0], sequence[-1]):
        if base in "AT":
            dh += 2.2
            ds += 6.9
    for index in range(len(sequence) - 1):
        pair = sequence[index : index + 2]
        params = NN_PARAMS.get(pair)
        if params is None:
            reverse = "".join(
                {"A": "T", "T": "A", "C": "G", "G": "C"}[b] for b in reversed(pair)
            )
            params = NN_PARAMS[reverse]
        dh += params[0]
        ds += params[1]
    tm_k = (1000 * dh) / (ds + R_GAS_CONSTANT * math.log(ct_m / 4))
    return tm_k - 273.15 + 16.6 * math.log10(na_m)


def test_tm_matches_independent_recomputation():
    # GGCCTTAA: NN pairs GG GC CC CT TT TA AA + terminal A·T penalties
    sequence = "GGCCTTAA"
    expected = _hand_computed_tm(sequence)
    assert chemistry.melting_temperature(sequence) == pytest.approx(expected, abs=1e-9)


def test_tm_reverse_complement_pair_lookup_matches_santalucia_table():
    # Table orderings: a pair missing from the table resolves through its
    # reverse complement — AG's is CT (the CT/GA row), TC's is GA.
    assert NN_PARAMS["CT"] == (-7.8, -21.0)
    assert chemistry._nn_lookup("AG") == (-7.8, -21.0)
    assert NN_PARAMS["GA"] == (-8.2, -22.2)
    assert chemistry._nn_lookup("GA") == (-8.2, -22.2)
    assert chemistry._nn_lookup("TC") == (-8.2, -22.2)


def test_tm_longer_sequence_is_hotter_than_shorter_prefix():
    short = "ACGTACGT"
    long = "ACGTACGTACGTACGTACGT"
    assert (
        chemistry.melting_temperature(long)
        > chemistry.melting_temperature(short)
    )


def test_tm_scales_with_salt_per_santalucia_correction():
    sequence = "GGCCGGCCGGCC"
    low = chemistry.melting_temperature(
        sequence, na_concentration_m=0.01
    )
    high = chemistry.melting_temperature(
        sequence, na_concentration_m=0.1
    )
    assert high - low == pytest.approx(
        16.6 * (math.log10(0.1) - math.log10(0.01)), abs=1e-9
    )


def test_tm_undefined_for_non_acgt_bases():
    assert chemistry.melting_temperature("ACGNACG") is None
    assert chemistry.melting_temperature("A") is None
    assert chemistry.melting_temperature("") is None


def test_gc_percent_counts_only_callable_bases():
    assert chemistry.gc_percent("GGCC") == (100.0, 0)
    assert chemistry.gc_percent("ATAT") == (0.0, 0)
    # NCAN: callable C+A → 1 G/C of 2 callable bases
    assert chemistry.gc_percent("NCAN") == (50.0, 2)
    assert chemistry.gc_percent("NNNN") == (None, 4)


def test_cpg_oe_hand_computable_example():
    # "AAACGTCGAAA": n=11, n_C=2, n_G=2, CpG dinucleotides at 4-5 and 7-8 → 2
    result = chemistry.cpg_observed_expected("AAACGTCGAAA")
    assert result["n"] == 11
    assert result["n_c"] == 2
    assert result["n_g"] == 2
    assert result["n_cpg"] == 2
    # O/E = n_CpG / (n_C·n_G/n) = 2 / (4/11) = 11/2
    assert result["observed_expected"] == pytest.approx(5.5, abs=1e-12)


def test_cpg_oe_overlapping_dinucleotides_both_count():
    # "CGCG": n=4, n_C=2, n_G=2, CpG at 1-2 and 3-4 → 2; O/E = 2/(4/4) = 2
    result = chemistry.cpg_observed_expected("CGCG")
    assert result["n_cpg"] == 2
    assert result["observed_expected"] == pytest.approx(2.0, abs=1e-12)


def test_cpg_oe_undefined_without_c_or_g():
    assert chemistry.cpg_observed_expected("ATATATAT")["observed_expected"] is None


def test_cpg_island_genuine_200bp_island_inside_5kb_is_found():
    # Issue 116: a real 200 bp island (CG repeat: GC 100%, O/E 2.0) buried
    # in 4.8 kb of AT repeat. Whole-sequence GC is 4% — the old
    # whole-sequence flag said False; the sliding-window scan must find it.
    sequence = "ATAT" * 600 + "CG" * 100 + "ATAT" * 600
    assert len(sequence) == 5000
    gc, _ = chemistry.gc_percent(sequence)
    assert gc == pytest.approx(4.0)
    scan = chemistry.cpg_island_scan(sequence)
    assert scan["cpg_island"] is True
    assert chemistry.cpg_island_flag(sequence) is True
    assert scan["qualifying_windows"] > 0
    best = scan["best_window"]
    assert best["start_offset_bp"] == 2400
    assert best["end_offset_bp"] == 2600
    assert best["length_bp"] == 200
    assert best["gc_percent"] == pytest.approx(100.0)
    assert best["observed_expected"] == pytest.approx(2.0)
    assert best["n_cpg"] == 100


def test_cpg_island_whole_sequence_thresholds_without_window_is_false():
    # Issue 116, the converse: whole-sequence GC (60% over callable bases)
    # and O/E (~1.56) both pass the Gardiner-Garden thresholds, yet no
    # single 200 bp window does — the GC-rich block has no CpG, the
    # CpG-rich block is GC-poor, and an N-gap keeps them from mixing in
    # any window. The old whole-sequence flag said True; the scan must not.
    sequence = "G" * 500 + "C" * 500 + "N" * 1000 + "CGATAT" * 250
    gc, _ = chemistry.gc_percent(sequence)
    oe = chemistry.cpg_observed_expected(sequence)["observed_expected"]
    assert gc > 50.0
    assert oe > 0.6
    scan = chemistry.cpg_island_scan(sequence)
    assert scan["cpg_island"] is False
    assert scan["qualifying_windows"] == 0
    assert scan["best_window"] is not None


def test_cpg_island_thresholds_are_strict():
    # GC exactly 50% with O/E 4.0: not > 50%, so not an island.
    assert chemistry.cpg_island_flag("CGAT" * 50) is False
    # GC 55% with O/E exactly 0.6 (n_C=50, n_G=60, n_CpG=9 over 200 bp):
    # not > 0.6, so not an island.
    borderline = "CG" * 9 + "G" * 51 + "C" * 41 + "AT" * 40 + "A" * 10
    assert len(borderline) == 200
    assert chemistry.cpg_observed_expected(borderline)[
        "observed_expected"
    ] == pytest.approx(0.6)
    assert chemistry.cpg_island_flag(borderline) is False
    # GC-poor but CpG-rich throughout: O/E high, GC below 50% in every
    # window -> not an island.
    assert chemistry.cpg_island_flag("CGATAT" * 60) is False


def test_cpg_island_unjudgeable_cases_are_none():
    # Shorter than the 200 bp window: unjudgeable, no best window.
    scan = chemistry.cpg_island_scan("CG" * 99)
    assert scan["cpg_island"] is None
    assert scan["best_window"] is None
    # No callable bases at all: unjudgeable rather than a confident False.
    assert chemistry.cpg_island_flag("N" * 300) is None
    # Callable but clearly not an island: a real False.
    assert chemistry.cpg_island_flag("AT" * 200) is False


def test_tm_reported_up_to_100bp_and_null_beyond():
    # Issue 116 boundary: 100 bp gets a Tm, 101 bp gets None.
    at_limit = "ACGT" * 25
    assert len(at_limit) == 100
    assert chemistry.melting_temperature(at_limit) == pytest.approx(
        _hand_computed_tm(at_limit), abs=1e-9
    )
    over_limit = at_limit + "A"
    assert len(over_limit) == 101
    assert chemistry.melting_temperature(over_limit) is None

    summary = chemistry.summarize(over_limit)
    assert summary["tm_celsius"] is None
    assert summary["tm_max_length_bp"] == 100
    assert "Tm shown for sequences up to 100 bp" in summary["tm_note"]
    assert "101 bp" in summary["tm_note"]

    summary_at_limit = chemistry.summarize(at_limit)
    assert summary_at_limit["tm_celsius"] is not None
    assert summary_at_limit["tm_note"] is None


def test_summarize_stamps_methods_and_citations():
    summary = chemistry.summarize("GGCCTTAA")
    assert summary["gc_percent"] == 50.0
    assert summary["tm_celsius"] == pytest.approx(
        _hand_computed_tm("GGCCTTAA"), abs=1e-9
    )
    assert summary["cpg"]["n"] == 8
    assert summary["cpg_island"] is None  # 8 bp < 200 bp window
    assert summary["cpg_island_window_bp"] == 200
    assert summary["cpg_island_qualifying_windows"] == 0
    assert summary["cpg_island_best_window"] is None
    assert "200 bp window" in summary["cpg_island_rule"]
    assert "SantaLucia 1998" in summary["citations"][0]
    assert "Gardiner-Garden" in summary["citations"][1]
    assert summary["tm_inputs"]["na_concentration_m"] == 0.05
    assert summary["tm_inputs"]["strand_concentration_m"] == 0.5e-6


def test_summarize_iupac_ambiguity_codes_are_non_acgt():
    # Issue 117: het IUPAC rendering puts ambiguity codes (R = A/G) in
    # the consensus. Chemistry must treat them as non-callable: GC% over
    # ACGT bases only, Tm undefined with a note, CpG counts never treat
    # R as C or G, and the full length stays in the CpG denominator.
    summary = chemistry.summarize("RCGTACGTAC")
    # Callable bases CGTACGTAC: G/C count 5 of 9.
    assert summary["gc_percent"] == pytest.approx(100.0 * 5 / 9)
    assert summary["n_non_acgt_bases"] == 1
    assert summary["tm_celsius"] is None
    assert "non-ACGT" in summary["tm_note"]
    assert summary["cpg"]["n"] == 10
    assert summary["cpg"]["n_c"] == 3
    assert summary["cpg"]["n_g"] == 2
    assert summary["cpg"]["n_cpg"] == 2
    # All-ambiguity sequence: nothing callable, no invented numbers.
    summary = chemistry.summarize("RYSWKM" * 40)
    assert summary["gc_percent"] is None
    assert summary["tm_celsius"] is None
    assert summary["cpg_island"] is None
