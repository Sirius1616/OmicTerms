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


def test_cpg_island_flag_follows_the_200bp_window_rule():
    # a qualifying window: GC ≥ 50% and O/E ≥ 0.6
    qualifying = "CGCGATCGCGATCGCGAT" * 20  # 340 bp, GC 50%, CpG-rich
    gc, _ = chemistry.gc_percent(qualifying)
    oe = chemistry.cpg_observed_expected(qualifying)["observed_expected"]
    assert chemistry.cpg_island_flag(gc, oe, len(qualifying)) is True

    # GC-poor but CpG-rich: O/E high, GC below 50% → not an island
    gc_poor = "CGATAT" * 60  # 360 bp
    gc2, _ = chemistry.gc_percent(gc_poor)
    oe2 = chemistry.cpg_observed_expected(gc_poor)["observed_expected"]
    assert gc2 < 50.0
    assert chemistry.cpg_island_flag(gc2, oe2, len(gc_poor)) is False

    # shorter than the 200 bp window: unjudgeable
    assert chemistry.cpg_island_flag(60.0, 2.0, 199) is None


def test_summarize_stamps_methods_and_citations():
    summary = chemistry.summarize("GGCCTTAA")
    assert summary["gc_percent"] == 50.0
    assert summary["tm_celsius"] == pytest.approx(
        _hand_computed_tm("GGCCTTAA"), abs=1e-9
    )
    assert summary["cpg"]["n"] == 8
    assert summary["cpg_island"] is None  # 8 bp < 200 bp window
    assert summary["cpg_island_window_bp"] == 200
    assert "SantaLucia 1998" in summary["citations"][0]
    assert "Gardiner-Garden" in summary["citations"][1]
    assert summary["tm_inputs"]["na_concentration_m"] == 0.05
    assert summary["tm_inputs"]["strand_concentration_m"] == 0.5e-6
