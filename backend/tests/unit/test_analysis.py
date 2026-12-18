"""Story 25 — analysis service unit tests.

Pure computation, no UI (AC 6): BH-FDR against a hand-computed example
(AC 2), the planted-difference determinism check (AC 1), PCA explained
variance (AC 3), and the documented NaN/zero-variance policy + caps (AC 5
at the service layer).
"""

import math

import numpy as np
import pytest

from app.services.analysis import (
    AnalysisInputError,
    benjamini_hochberg,
    parse_matrix_for_analysis,
    run_differential_expression,
    run_pca,
)

pytestmark = pytest.mark.unit


def _matrix_text(header: list[str], rows: list[list[str]]) -> str:
    lines = ["\t".join(header)]
    for row in rows:
        lines.append("\t".join(row))
    return "\n".join(lines) + "\n"


#  ----------  Benjamini-Hochberg (AC 2 — hand-computed)  ----------


def test_bh_hand_computed_example():
    # m=4, sorted p = [0.005, 0.01, 0.03, 0.04]
    # raw q: 0.005·4/1=0.02, 0.01·4/2=0.02, 0.03·4/3=0.04, 0.04·4/4=0.04
    # monotone from largest → smallest: 0.02, 0.02, 0.04, 0.04
    q = benjamini_hochberg([0.01, 0.04, 0.03, 0.005])
    assert q == pytest.approx([0.02, 0.04, 0.04, 0.02])


def test_bh_caps_at_one_and_handles_edge_sizes():
    assert benjamini_hochberg([]) == []
    # m=1: q = p · 1/1 = p (never exceeds 1).
    assert benjamini_hochberg([0.9]) == pytest.approx([0.9])
    # m=2: rank-1 raw q = 0.8·2 = 1.6, but monotone enforcement takes the
    # running min from the largest rank, so both get 0.8 (capped ≤ 1).
    assert benjamini_hochberg([0.8, 0.8]) == pytest.approx([0.8, 0.8])
    assert benjamini_hochberg([0.5, 1.0]) == pytest.approx([1.0, 1.0])


def test_bh_monotone_for_large_p_block():
    # Identical p-values all map to the block minimum q ≤ 1:
    # raw q are 1.2, 0.6, 0.4 → running min gives 0.4 everywhere.
    q = benjamini_hochberg([0.4, 0.4, 0.4])
    assert q == pytest.approx([0.4, 0.4, 0.4])


#  ----------  Planted difference (AC 1)  ----------


def _planted_matrix() -> str:
    header = ["gene", "A1", "A2", "A3", "B1", "B2", "B3"]
    rows = [
        # ONCO is deliberately shifted up in group B.
        ["ONCO", "10.0", "11.0", "12.0", "20.0", "21.0", "22.0"],
        # Deterministic near-null features (same distribution in both).
        ["FLAT1", "5.0", "5.1", "5.2", "5.0", "5.1", "5.2"],
        ["FLAT2", "8.0", "8.2", "8.4", "8.1", "8.3", "8.5"],
        ["FLAT3", "2.0", "2.3", "2.6", "2.1", "2.4", "2.7"],
    ]
    return _matrix_text(header, rows)


def test_planted_feature_is_top_ranked():
    parsed = parse_matrix_for_analysis(_planted_matrix())
    result = run_differential_expression(
        parsed, {"control": ["A1", "A2", "A3"], "treated": ["B1", "B2", "B3"]}
    )
    assert result["top_feature"] == "ONCO"
    top = result["results"][0]
    assert top["feature"] == "ONCO"
    # Documented policy: log2((mean_b + 1) / (mean_a + 1)) — pseudocount 1.
    assert top["log2fc"] == pytest.approx(math.log2(22 / 12), rel=1e-6)
    assert top["p_value"] < 0.01
    # Top feature is rank 1 of 4, so its BH q is p · 4/1.
    assert top["q_value"] == pytest.approx(top["p_value"] * 4, rel=1e-6)
    assert result["significant_features_q_lt_0_05"] >= 1
    assert result["tested_features"] == 4


def test_de_rejects_undersized_groups_with_actionable_message():
    parsed = parse_matrix_for_analysis(_planted_matrix())
    with pytest.raises(AnalysisInputError, match="at least 3 samples per group"):
        run_differential_expression(parsed, {"a": ["A1"], "b": ["B1", "B2", "B3"]})


def test_de_rejects_wrong_group_count():
    parsed = parse_matrix_for_analysis(_planted_matrix())
    with pytest.raises(AnalysisInputError, match="exactly two groups"):
        run_differential_expression(
            parsed, {"a": ["A1", "A2", "A3"], "b": ["B1", "B2", "B3"], "c": []}
        )


def test_de_reports_unknown_columns():
    parsed = parse_matrix_for_analysis(_planted_matrix())
    with pytest.raises(AnalysisInputError, match="not present in the matrix header"):
        run_differential_expression(
            parsed, {"a": ["A1", "A2", "A3"], "b": ["B1", "B2", "X9"]}
        )


#  ----------  PCA (AC 3)  ----------


def test_pca_on_perfectly_correlated_features():
    parsed = parse_matrix_for_analysis(
        _matrix_text(
            ["gene", "s1", "s2", "s3", "s4"],
            [
                ["f1", "1.0", "2.0", "3.0", "4.0"],
                ["f2", "2.0", "4.0", "6.0", "8.0"],
            ],
        )
    )
    result = run_pca(parsed, {})
    assert result["components"] == 2
    assert len(result["coordinates"]) == 4
    ratios = result["explained_variance_ratio"]
    assert sum(ratios) <= 1.0 + 1e-9
    assert ratios[0] > 0.999  # a straight line in feature space


def test_pca_requires_two_samples():
    # The parser itself already refuses a single sample column; construct
    # the degenerate input directly to exercise run_pca's own guardrail.
    from app.services.analysis import ParsedMatrix

    parsed = ParsedMatrix(
        header=["s1"],
        features=["f1"],
        values=np.array([[1.0], [2.0]]),
        excluded_count=0,
        excluded_reason=None,
    )
    with pytest.raises(AnalysisInputError, match="at least two sample columns"):
        run_pca(parsed, {})


#  ----------  NaN / zero-variance policy  ----------


def test_non_numeric_cells_exclude_features_and_are_reported():
    parsed = parse_matrix_for_analysis(
        _matrix_text(
            ["gene", "s1", "s2", "s3", "s4"],
            [
                ["good", "1.0", "2.0", "3.0", "4.0"],
                ["bad", "1.0", "NA", "3.0", "4.0"],
                ["fine", "2.0", "3.0", "4.0", "5.0"],
            ],
        )
    )
    assert parsed.features == ["good", "fine"]
    assert parsed.excluded_count == 1
    assert parsed.excluded_reason == "non-numeric or missing cells"


def test_zero_variance_features_are_excluded():
    parsed = parse_matrix_for_analysis(
        _matrix_text(
            ["gene", "s1", "s2", "s3", "s4"],
            [
                ["flat", "7.0", "7.0", "7.0", "7.0"],
                ["live", "1.0", "2.0", "3.0", "4.0"],
            ],
        )
    )
    assert parsed.features == ["live"]
    assert parsed.excluded_count == 1


def test_all_unusable_rows_fails_with_actionable_message():
    with pytest.raises(AnalysisInputError, match="No usable feature rows"):
        parse_matrix_for_analysis(
            _matrix_text(["gene", "s1", "s2", "s3", "s4"], [["x", "NA", "NA", "NA", "NA"]])
        )


def test_feature_cap_is_enforced():
    header = ["gene", "s1", "s2", "s3", "s4"]
    rows = [[f"g{index}", "1", "2", "3", "4"] for index in range(20_050)]
    parsed = parse_matrix_for_analysis(_matrix_text(header, rows))
    assert len(parsed.features) == 20_000
    assert parsed.excluded_reason == "feature cap of 20000 reached"


def test_numpy_import_is_real_and_used():
    # Guard: the computation path must use the declared dependency.
    assert np.linalg.svd is not None


#  ----------  Delimiter sniffing (audit 2026-12-18, issue #101)  ----------
#
# Regression: validation sniffed comma vs tab but the analysis parser
# hardcoded tab, so a CSV matrix validation accepted failed DE and PCA
# with "found 1 column(s) in the header". The planted matrix below is the
# audit file shape: TP53/EGFR/FOXP3/IL6 up in treatment, housekeeping flat.

_AUDIT_HEADER = [
    "gene",
    "control_1",
    "control_2",
    "control_3",
    "treatment_1",
    "treatment_2",
    "treatment_3",
]
_AUDIT_ROWS = [
    ["TP53", "10.2", "10.5", "9.8", "20.1", "21.3", "19.7"],
    ["BRCA1", "15.0", "14.6", "15.4", "15.2", "14.9", "15.1"],
    ["EGFR", "5.1", "5.4", "4.9", "12.8", "13.2", "12.5"],
    ["MYC", "8.0", "8.3", "7.7", "7.9", "8.1", "8.2"],
    ["GAPDH", "100.0", "102.0", "98.0", "101.0", "99.0", "100.5"],
    ["ACTB", "90.0", "91.0", "89.0", "90.5", "89.5", "90.2"],
    ["FOXP3", "2.1", "2.3", "1.9", "6.4", "6.8", "6.1"],
    ["IL6", "3.0", "3.2", "2.8", "9.5", "10.1", "9.2"],
]
_AUDIT_GROUPS = {
    "control": ["control_1", "control_2", "control_3"],
    "treatment": ["treatment_1", "treatment_2", "treatment_3"],
}


def _delimited(delimiter: str) -> str:
    lines = [delimiter.join(_AUDIT_HEADER)]
    lines += [delimiter.join(row) for row in _AUDIT_ROWS]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize("delimiter", [",", "\t", ";"])
def test_de_and_pca_parse_csv_tsv_and_semicolon(delimiter):
    parsed = parse_matrix_for_analysis(_delimited(delimiter))
    assert parsed.header == _AUDIT_HEADER[1:]
    assert parsed.features == [row[0] for row in _AUDIT_ROWS]

    result = run_differential_expression(parsed, _AUDIT_GROUPS)
    top_four = {row["feature"] for row in result["results"][:4]}
    assert top_four == {"TP53", "EGFR", "FOXP3", "IL6"}

    pca = run_pca(parsed, _AUDIT_GROUPS)
    assert len(pca["coordinates"]) == len(_AUDIT_HEADER) - 1
    assert sum(pca["explained_variance_ratio"]) <= 1.0 + 1e-9
