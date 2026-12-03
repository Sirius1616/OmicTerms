"""Story 68-D — physical chemistry summary of a consensus sequence.

Cheap, deterministic, citable — never a thermodynamic prediction claim:

- **Tm**: SantaLucia 1998 unified nearest-neighbour model (PNAS 95:1460-1465,
  Table 1 ΔH/ΔS plus initiation terms), with the salt correction from the
  same paper: ``Tm = 1000·ΔH° / (ΔS° + R·ln(Ct/4)) − 273.15 + 16.6·log10[Na⁺]``.
  Defaults are documented and stamped into the payload: [Na⁺] = 0.05 M,
  total strand concentration Ct = 0.5 µM. Non-ACGT bases make Tm undefined —
  the value is ``None`` with a note, never a guess.
- **GC%**: (G+C) / callable bases, excluding non-ACGT characters.
- **CpG O/E**: Gardiner-Garden & Frommer 1987 (J Mol Biol 196:261-282):
  ``O/E = n_CpG / (n_C · n_G / n)`` over overlapping CG dinucleotides.
- **CpG island flag**: the paper's window rule — a 200 bp window qualifies
  when GC ≥ 50 % **and** O/E ≥ 0.6. A consensus shorter than 200 bp cannot
  be judged and the flag is ``None`` with the window size reported.
"""

from __future__ import annotations

import math

NA_CONCENTRATION_M = 0.05
STRAND_CONCENTRATION_M = 0.5e-6
R_GAS_CONSTANT = 1.987  # cal / (mol·K)
CPG_ISLAND_WINDOW_BP = 200
CPG_ISLAND_MIN_GC_PERCENT = 50.0
CPG_ISLAND_MIN_OE = 0.6

TM_CITATION = "SantaLucia 1998, PNAS 95:1460-1465 (unified NN parameters)"
CPG_CITATION = "Gardiner-Garden & Frommer 1987, J Mol Biol 196:261-282"

# SantaLucia 1998 Table 1 (DNA/DNA), ΔH in kcal/mol, ΔS in cal/(mol·K).
# Keys are the canonical dinucleotide orderings; the reverse complement of a
# pair maps to the same thermodynamic values.
NN_PARAMS: dict[str, tuple[float, float]] = {
    "AA": (-7.9, -22.2),
    "AT": (-7.2, -20.4),
    "TA": (-7.2, -21.3),
    "CA": (-8.5, -22.7),
    "GT": (-8.4, -22.4),
    "CT": (-7.8, -21.0),
    "GA": (-8.2, -22.2),
    "CG": (-10.6, -27.2),
    "GC": (-9.8, -24.4),
    "GG": (-8.0, -19.9),
}

# Initiation terms (SantaLucia 1998): the duplex needs this to form, charged
# per terminal base pair. Terminal A·T pairs pay an extra penalty.
INIT_DH_KCAL = 0.1
INIT_DS_CAL = -2.8
AT_TERMINAL_DH_KCAL = 2.2
AT_TERMINAL_DS_CAL = 6.9

_COMPLEMENT = {"A": "T", "T": "A", "C": "G", "G": "C"}


def _nn_lookup(pair: str) -> tuple[float, float] | None:
    """ΔH/ΔS for a dinucleotide pair via its canonical ordering."""
    if pair in NN_PARAMS:
        return NN_PARAMS[pair]
    reverse = "".join(_COMPLEMENT.get(base, "") for base in reversed(pair))
    if len(reverse) == 2 and reverse in NN_PARAMS:
        return NN_PARAMS[reverse]
    return None


def gc_percent(sequence: str) -> tuple[float | None, int]:
    """GC percentage over callable (ACGT) bases; returns (value, n_n_bases)."""
    upper = sequence.upper()
    callable_bases = sum(1 for base in upper if base in "ACGT")
    n_bases = len(upper) - callable_bases
    if callable_bases == 0:
        return None, n_bases
    gc = sum(1 for base in upper if base in "GC")
    return 100.0 * gc / callable_bases, n_bases


def melting_temperature(
    sequence: str,
    *,
    na_concentration_m: float = NA_CONCENTRATION_M,
    strand_concentration_m: float = STRAND_CONCENTRATION_M,
) -> float | None:
    """Tm in °C via the SantaLucia 1998 unified nearest-neighbour model.

    ``None`` when the sequence has no callable dinucleotides or contains
    non-ACGT bases — the NN table cannot describe them.
    """
    upper = sequence.upper()
    if len(upper) < 2 or any(base not in "ACGT" for base in upper):
        return None

    dh_kcal = INIT_DH_KCAL
    ds_cal = INIT_DS_CAL
    for base in (upper[0], upper[-1]):
        if base in "AT":
            dh_kcal += AT_TERMINAL_DH_KCAL
            ds_cal += AT_TERMINAL_DS_CAL
    for index in range(len(upper) - 1):
        params = _nn_lookup(upper[index : index + 2])
        if params is None:
            return None
        dh_kcal += params[0]
        ds_cal += params[1]

    # Tm = 1000·ΔH / (ΔS + R·ln(Ct/4)) − 273.15 + 16.6·log10[Na⁺]
    denominator = ds_cal + R_GAS_CONSTANT * math.log(
        strand_concentration_m / 4.0
    )
    return (
        1000.0 * dh_kcal / denominator
        - 273.15
        + 16.6 * math.log10(na_concentration_m)
    )


def cpg_observed_expected(
    sequence: str,
) -> dict[str, float | int | None]:
    """CpG O/E per Gardiner-Garden & Frommer 1987, plus the raw counts."""
    upper = sequence.upper()
    n = len(upper)
    n_c = upper.count("C")
    n_g = upper.count("G")
    n_cpg = sum(
        1
        for index in range(n - 1)
        if upper[index] == "C" and upper[index + 1] == "G"
    )
    observed_expected: float | None = None
    if n > 0 and n_c > 0 and n_g > 0:
        observed_expected = n_cpg / (n_c * n_g / n)
    return {
        "n": n,
        "n_c": n_c,
        "n_g": n_g,
        "n_cpg": n_cpg,
        "observed_expected": observed_expected,
    }


def cpg_island_flag(
    gc_percent_value: float | None,
    observed_expected: float | None,
    sequence_length: int,
) -> bool | None:
    """200 bp window rule (GC ≥ 50 % and O/E ≥ 0.6); None when unjudgeable."""
    if sequence_length < CPG_ISLAND_WINDOW_BP:
        return None
    if gc_percent_value is None or observed_expected is None:
        return None
    return (
        gc_percent_value >= CPG_ISLAND_MIN_GC_PERCENT
        and observed_expected >= CPG_ISLAND_MIN_OE
    )


def summarize(
    sequence: str,
    *,
    na_concentration_m: float = NA_CONCENTRATION_M,
    strand_concentration_m: float = STRAND_CONCENTRATION_M,
) -> dict:
    """Full chemistry summary block stamped into the consensus artifact."""
    gc, n_n_bases = gc_percent(sequence)
    tm = melting_temperature(
        sequence,
        na_concentration_m=na_concentration_m,
        strand_concentration_m=strand_concentration_m,
    )
    cpg = cpg_observed_expected(sequence)
    island = cpg_island_flag(
        gc, cpg["observed_expected"], len(sequence)  # type: ignore[arg-type]
    )
    return {
        "gc_percent": gc,
        "n_non_acgt_bases": n_n_bases,
        "tm_celsius": tm,
        "tm_inputs": {
            "na_concentration_m": na_concentration_m,
            "strand_concentration_m": strand_concentration_m,
        },
        "cpg": cpg,
        "cpg_island": island,
        "cpg_island_window_bp": CPG_ISLAND_WINDOW_BP,
        "cpg_island_rule": "GC ≥ 50% and O/E ≥ 0.6 over a 200 bp window",
        "tm_note": (
            "Tm undefined: the sequence contains non-ACGT bases."
            if tm is None and n_n_bases > 0
            else None
        ),
        "citations": [TM_CITATION, CPG_CITATION],
    }
