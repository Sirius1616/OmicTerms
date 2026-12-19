"""Transcriptomics shaping tests (Story 67-D, issue 91): offline
fixtures modelled on live GTEx v8 TP53 response verified 2026-12-18
(54 tissues, top EBV-transformed lymphocytes 72.9493 TPM, min brain
cerebellar hemisphere 2.02662 TPM). No network."""

from app.services import transcriptomics_evidence as te

VARIANT = {"chrom": "chr17", "pos": 7675088, "ref": "C", "alt": "T"}
ANNOTATION = {
    "status": "ok",
    "consequence_terms": ["missense_variant"],
    "gene_symbol": "TP53",
    "gene_id": "ENSG00000141510",
}
REFERENCE = {
    "geneSymbol": "TP53",
    "geneSymbolUpper": "TP53",
    "gencodeId": "ENSG00000141510.16",
    "gencodeVersion": "v26",
    "genomeBuild": "GRCh38/hg38",
}
MEDIANS = [
    {"geneSymbol": "TP53", "median": 72.9493,
     "tissueSiteDetailId": "Cells_EBV-transformed_lymphocytes"},
    {"geneSymbol": "TP53", "median": 36.9609,
     "tissueSiteDetailId": "Skin_Sun_Exposed_Lower_leg"},
    {"geneSymbol": "TP53", "median": 2.02662,
     "tissueSiteDetailId": "Brain_Cerebellar_Hemisphere"},
    {"geneSymbol": "TP53", "median": 10.0,
     "tissueSiteDetailId": "Whole_Blood"},
]
OWN_CSV = (
    "gene,control_1,control_2,treatment_1\n"
    "TP53,100,110,240\nEGFR,50,55,60\n"
)


def test_gtex_shape_top_tissues_and_range() -> None:
    out = te.shape_gtex("TP53", REFERENCE, MEDIANS)
    assert out["status"] == "ok"
    assert out["dataset"] == "gtex_v8"
    assert out["tissue_count"] == 4
    assert out["top_tissues"][0]["median_tpm"] == 72.9493
    assert out["min_median_tpm"] == 2.02662
    assert out["unit"] == "TPM"
    assert out["sha256"]


def test_gtex_no_rows_not_observed_never_zero() -> None:
    out = te.shape_gtex("TP53", REFERENCE, [])
    assert out["status"] == "not_observed"


def test_gtex_wrong_symbol_unavailable() -> None:
    ref = {**REFERENCE, "geneSymbolUpper": "TP63"}
    assert te.shape_gtex("TP53", ref, MEDIANS)["status"] == "unavailable"


def test_own_rnaseq_symbol_match_values_as_uploaded() -> None:
    out = te.own_expression_summary(
        "TP53", "ENSG00000141510",
        [{"filename": "expr.csv", "text": OWN_CSV,
          "declared_assembly": None, "sha256": "a" * 64}],
        "GRCh38",
    )
    assert out["status"] == "ok"
    doc = out["documents"][0]
    assert doc["match"] == "gene_symbol"
    assert doc["samples"][2] == {"sample": "treatment_1", "value": 240.0}
    assert "unit not declared" in doc["unit"]


def test_own_rnaseq_ensembl_id_match_version_stripped() -> None:
    text = "gene,s1,s2\nENSG00000141510.18,5,7\n"
    out = te.own_expression_summary(
        "TP53", "ENSG00000141510",
        [{"filename": "e.tsv", "text": text,
          "declared_assembly": "GRCh38", "sha256": None}],
        "GRCh38",
    )
    assert out["status"] == "ok"
    assert out["documents"][0]["match"] == "ensembl_gene_id"


def test_own_rnaseq_assembly_conflict_refused() -> None:
    out = te.own_expression_summary(
        "TP53", None,
        [{"filename": "expr.csv", "text": OWN_CSV,
          "declared_assembly": "GRCh37", "sha256": None}],
        "GRCh38",
    )
    assert out["status"] == "refused"
    assert "refused" in out["reason"]


def test_own_rnaseq_absent_gene_and_no_documents_are_gaps() -> None:
    assert te.own_expression_summary(
        "TP53", None, [], "GRCh38")["status"] == "not_available"
    out = te.own_expression_summary(
        "BRCA1", None,
        [{"filename": "expr.csv", "text": OWN_CSV,
          "declared_assembly": None, "sha256": None}],
        "GRCh38",
    )
    assert out["status"] == "not_observed"


def test_shape_intron_still_gene_level_and_splicing_refused() -> None:
    ann = {**ANNOTATION, "consequence_terms": ["intron_variant"]}
    out = te.shape_transcriptomics(
        {**VARIANT, "pos": 7677200}, ann,
        te.shape_gtex("TP53", REFERENCE, MEDIANS),
        {"status": "not_available"}, "GRCh38",
    )
    assert out["status"] == "ok"
    assert out["gtex"]["status"] == "ok"
    assert out["splicing_evidence"]["status"] == "refused"
    assert "cannot measure splicing" in out["splicing_evidence"]["reason"]


def test_shape_grch37_gtex_refused_and_no_gene_not_applicable() -> None:
    out = te.shape_transcriptomics(
        VARIANT, ANNOTATION, None, None, "GRCh37")
    assert out["gtex"]["status"] == "refused"
    out = te.shape_transcriptomics(
        VARIANT, {**ANNOTATION, "gene_symbol": None},
        None, None, "GRCh38")
    assert out["status"] == "not_applicable"
