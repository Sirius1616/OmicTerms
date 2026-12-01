"""Story 23 — compatibility rule table and helper semantics.

Parameterized tests over the data-type comparability matrix (AC 3), the
assembly alias normalization, and namespace extraction from stored
previews. Includes a source-level guard that the module performs no
network access (AC 5).
"""

import ast
from pathlib import Path

import pytest

from app.services.compatibility import (
    PairRule,
    _namespace_from_raw,
    data_type_pair_rule,
    normalized_assembly,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("type_a", "type_b", "comparable", "basis_fragment"),
    [
        ("variants", "variants", True, "same omics layer"),
        ("expression", "expression", True, "same omics layer"),
        ("methylation", "methylation", True, "same omics layer"),
        ("peaks", "peaks", True, "same omics layer"),
        ("expression", "methylation", True, "gene-level integration"),
        ("methylation", "expression", True, "gene-level integration"),
        ("variants", "expression", True, "sample overlap"),
        ("expression", "variants", True, "sample overlap"),
        ("variants", "methylation", True, "sample overlap"),
        ("variants", "peaks", True, "sample overlap"),
        ("peaks", "variants", True, "sample overlap"),
        ("expression", "peaks", True, "sample overlap"),
        ("peaks", "expression", True, "sample overlap"),
        ("methylation", "peaks", True, "sample overlap"),
        ("peaks", "methylation", True, "sample overlap"),
    ],
)
def test_rule_table(type_a, type_b, comparable, basis_fragment):
    rule = data_type_pair_rule(type_a, type_b)
    assert isinstance(rule, PairRule)
    assert rule.comparable is comparable
    assert basis_fragment in rule.basis


@pytest.mark.parametrize(
    ("type_a", "type_b"),
    [
        ("document", "expression"),
        ("expression", "document"),
        ("document", "document"),
    ],
)
def test_document_pairs_have_no_rule(type_a, type_b):
    """Unclassified documents are handled before the rule table — the table
    itself must not claim them comparable."""
    rule = data_type_pair_rule(type_a, type_b)
    assert rule.comparable is False
    assert "no defined comparison" in rule.basis


def test_unknown_pair_is_not_comparable():
    rule = data_type_pair_rule("expression", "aurora-data")
    assert rule.comparable is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("GRCh38", "grch38"),
        ("grch38", "grch38"),
        ("hg19", "grch37"),
        ("HG38", "grch38"),
        ("  hg38  ", "grch38"),
        ("T2T-CHM13", "t2t-chm13"),
    ],
)
def test_normalized_assembly(raw, expected):
    assert normalized_assembly(raw) == expected


def test_alias_map_equates_only_naming():
    assert normalized_assembly("hg19") == normalized_assembly("GRCh37")
    assert normalized_assembly("hg19") != normalized_assembly("GRCh38")


def test_namespace_from_vcf_preview():
    raw = {
        "kind": "vcf",
        "header": ["CHROM", "POS", "ID", "REF", "ALT"],
        "preview_rows": [
            ["1", 100, "rs123", "A", "G"],
            ["1", 200, "rs456", "C", "T"],
            ["1", 300, ".", "C", "T"],
        ],
    }
    namespace, evidence = _namespace_from_raw(raw)
    assert namespace == "rsid"
    assert "rsid" in evidence


def test_namespace_from_matrix_preview():
    raw = {
        "kind": "matrix",
        "preview_rows": [["TP53", "1.0"], ["EGFR", "2.0"]],
    }
    namespace, _ = _namespace_from_raw(raw)
    assert namespace == "symbol"


def test_namespace_unavailable_cases():
    assert _namespace_from_raw(None)[0] is None
    assert _namespace_from_raw({"kind": "text"})[0] is None
    assert _namespace_from_raw({"kind": "vcf", "header": ["CHROM"]})[0] is None
    bed = {"kind": "bed", "preview_rows": [["1", 100, 200]]}
    assert _namespace_from_raw(bed)[0] is None


def test_no_network_access_in_module():
    """AC 5 — the compatibility module must be fully offline."""
    source = Path("app/services/compatibility.py").read_text()
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    banned = {"requests", "httpx", "urllib", "urllib3", "aiohttp", "socket"}
    assert imported & banned == set()
