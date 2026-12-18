"""Story 68-D — physical chemistry summary of a consensus sequence.

Cheap, deterministic, citable — never a thermodynamic prediction claim:

- **Tm**: SantaLucia 1998 unified nearest-neighbour model (PNAS 95:1460-1465,
  Table 1 ΔH/ΔS plus initiation terms), with the salt correction from the
  same paper: ``Tm = 1000·ΔH° / (ΔS° + R·ln(Ct/4)) − 273.15 + 16.6·log10[Na⁺]``.
  Defaults are documented and stamped into the payload: [Na⁺] = 0.05 M,
  total strand concentration Ct = 0.5 µM. Non-ACGT bases make Tm undefined —
  the value is ``None`` with a note, never a guess. The NN model describes
  short oligonucleotides, so Tm is only reported for sequences up to
  ``TM_MAX_LENGTH_BP`` (100 bp); longer sequences get ``None`` with a note
  rather than a meaningless kb-scale number (issue 116).
- **GC%**: (G+C) / callable bases, excluding non-ACGT characters.
  IUPAC ambiguity codes from het rendering (issue 117, e.g. ``R`` for
  A/G) are non-ACGT here: excluded from the GC% denominator, counted in
  ``n_non_acgt_bases``, Tm-undefined, and never counted as C or G in the
  CpG statistics (whose denominators keep the full length, so ambiguity
  can only dilute an island signal, never manufacture one).
- **CpG O/E**: Gardiner-Garden & Frommer 1987 (J Mol Biol 196:261-282):
  ``O/E = n_CpG / (n_C · n_G / n)`` over overlapping CG dinucleotides.
- **CpG island flag**: the paper's window rule, applied as a real
  sliding-window scan (issue 116) — every 200 bp window (1 bp step) is
  judged on its own GC % and O/E, and the flag is true when any window has
  GC > 50 % **and** O/E > 0.6. Whole-sequence GC/O/E never substitute for a
  window. A consensus shorter than 200 bp cannot be judged and the flag is
  ``None``; the best window found is reported either way.
"""

from __future__ import annotations

import math

NA_CONCENTRATION_M = 0.05
STRAND_CONCENTRATION_M = 0.5e-6
R_GAS_CONSTANT = 1.987  # cal / (mol·K)
CPG_ISLAND_WINDOW_BP = 200
# Gardiner-Garden thresholds are strict: GC > 50 % and O/E > 0.6.
CPG_ISLAND_GC_THRESHOLD_PERCENT = 50.0
CPG_ISLAND_OE_THRESHOLD = 0.6
# Nearest-neighbour Tm is an oligonucleotide model; past this length the
# number stops meaning anything, so it is reported as None (issue 116).
TM_MAX_LENGTH_BP = 100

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

    ``None`` when the sequence is longer than ``TM_MAX_LENGTH_BP`` (the NN
    model is not meaningful at kb scale), has no callable dinucleotides, or
    contains non-ACGT bases — the NN table cannot describe them.
    """
    upper = sequence.upper()
    if len(upper) < 2 or len(upper) > TM_MAX_LENGTH_BP:
        return None
    if any(base not in "ACGT" for base in upper):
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


def _prefix_counts(flags: list[int]) -> list[int]:
    """Prefix sums so any window count is one subtraction (O(n) scan)."""
    prefix = [0]
    for flag in flags:
        prefix.append(prefix[-1] + flag)
    return prefix


def cpg_island_scan(sequence: str) -> dict:
    """Sliding 200 bp Gardiner-Garden window scan (issue 116).

    Every window ``[start, start + 200)`` (1 bp step) is judged on its own
    GC % and CpG O/E, both over the full window length (``n`` = 200, per
    the paper's formula): non-ACGT bases count in the denominator, so an
    N-gap can never manufacture an island out of a callable sliver — the
    scan is conservative around unknown bases, never inventive. A window
    qualifies when
    GC > 50 % **and** O/E > 0.6. Returns the island flag (``None`` when the
    sequence is shorter than one window or no window has callable bases),
    how many windows qualified, and the best window — the one closest to
    (or furthest past) qualifying, ranked by the smaller of its two
    threshold margins, earliest on ties — so a ``False`` still shows how
    close the sequence came.
    """
    upper = sequence.upper()
    n = len(upper)
    window = CPG_ISLAND_WINDOW_BP
    if n < window:
        return {
            "cpg_island": None,
            "qualifying_windows": 0,
            "best_window": None,
        }

    gc_prefix = _prefix_counts([1 if b in "GC" else 0 for b in upper])
    c_prefix = _prefix_counts([1 if b == "C" else 0 for b in upper])
    g_prefix = _prefix_counts([1 if b == "G" else 0 for b in upper])
    # CpG dinucleotides counted by their start position; a window contains
    # the dinucleotides starting in [start, start + window - 1).
    cpg_prefix = _prefix_counts(
        [
            1 if upper[i] == "C" and upper[i + 1] == "G" else 0
            for i in range(n - 1)
        ]
        + [0]
    )

    qualifying = 0
    best: dict | None = None
    best_margin = -1.0
    any_callable = any(base in "ACGT" for base in upper)
    for start in range(n - window + 1):
        end = start + window
        gc_value = 100.0 * (gc_prefix[end] - gc_prefix[start]) / window
        n_c = c_prefix[end] - c_prefix[start]
        n_g = g_prefix[end] - g_prefix[start]
        n_cpg = cpg_prefix[end - 1] - cpg_prefix[start]
        oe_value: float | None = None
        if n_c > 0 and n_g > 0:
            oe_value = n_cpg / (n_c * n_g / window)
        if (
            gc_value > CPG_ISLAND_GC_THRESHOLD_PERCENT
            and oe_value is not None
            and oe_value > CPG_ISLAND_OE_THRESHOLD
        ):
            qualifying += 1
        margin = min(
            gc_value / CPG_ISLAND_GC_THRESHOLD_PERCENT,
            (oe_value or 0.0) / CPG_ISLAND_OE_THRESHOLD,
        )
        if margin > best_margin:
            best_margin = margin
            best = {
                "start_offset_bp": start,
                "end_offset_bp": end,
                "length_bp": window,
                "gc_percent": gc_value,
                "observed_expected": oe_value,
                "n_cpg": n_cpg,
            }

    return {
        "cpg_island": (qualifying > 0) if any_callable else None,
        "qualifying_windows": qualifying,
        "best_window": best if any_callable else None,
    }


def cpg_island_flag(sequence: str) -> bool | None:
    """True when any 200 bp window qualifies (GC > 50 %, O/E > 0.6)."""
    return cpg_island_scan(sequence)["cpg_island"]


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
    island_scan = cpg_island_scan(sequence)
    if len(sequence) > TM_MAX_LENGTH_BP:
        tm_note: str | None = (
            f"Tm shown for sequences up to {TM_MAX_LENGTH_BP} bp; this "
            f"sequence is {len(sequence)} bp, so no Tm is reported."
        )
    elif tm is None and n_n_bases > 0:
        tm_note = "Tm undefined: the sequence contains non-ACGT bases."
    else:
        tm_note = None
    return {
        "gc_percent": gc,
        "n_non_acgt_bases": n_n_bases,
        "tm_celsius": tm,
        "tm_max_length_bp": TM_MAX_LENGTH_BP,
        "tm_inputs": {
            "na_concentration_m": na_concentration_m,
            "strand_concentration_m": strand_concentration_m,
        },
        "cpg": cpg,
        "cpg_island": island_scan["cpg_island"],
        "cpg_island_window_bp": CPG_ISLAND_WINDOW_BP,
        "cpg_island_rule": (
            "GC > 50% and O/E > 0.6 in any 200 bp window "
            "(sliding-window scan)"
        ),
        "cpg_island_qualifying_windows": island_scan["qualifying_windows"],
        "cpg_island_best_window": island_scan["best_window"],
        "tm_note": tm_note,
        "citations": [TM_CITATION, CPG_CITATION],
    }
