"""VEP annotation shaping tests (issue 129): no network."""

from app.services import vep


def _entry(consequences):
    return {
        "input": "17 7675088 . C T . . .",
        "most_severe_consequence": "missense_variant",
        "transcript_consequences": consequences,
    }


def test_mane_select_preferred_over_first():
    entry = _entry([
        {"transcript_id": "ENST-other", "consequence_terms": ["missense_variant"]},
        {
            "transcript_id": "ENST00000269305",
            "mane_select": "NM_000546.6",
            "canonical": 1,
            "gene_symbol": "TP53",
            "consequence_terms": ["missense_variant"],
            "hgvsc": "ENST00000269305.9:c.524G>A",
            "hgvsp": "ENSP00000269305.4:p.Arg175His",
        },
    ])
    shaped = vep._shape(
        {"chrom": "chr17", "pos": 7675088, "ref": "C", "alt": "T"}, entry
    )
    assert shaped["status"] == "ok"
    assert shaped["transcript_id"] == "ENST00000269305"
    assert shaped["hgvsp"].endswith("p.Arg175His")


def test_intron_consequence_shaped_truthfully():
    entry = {
        "most_severe_consequence": "intron_variant",
        "transcript_consequences": [{
            "transcript_id": "ENST00000269305",
            "mane_select": "NM_000546.6",
            "gene_symbol": "TP53",
            "consequence_terms": ["intron_variant"],
            "hgvsc": "ENST00000269305.9:c.-28-179_-28-178insACGT",
        }],
    }
    shaped = vep._shape(
        {"chrom": "chr17", "pos": 7676800, "ref": "C", "alt": "CACGT"}, entry
    )
    assert shaped["consequence_terms"] == ["intron_variant"]
    assert shaped["hgvsp"] is None


def test_missing_entry_not_fabricated():
    shaped = vep._shape(
        {"chrom": "chr1", "pos": 1, "ref": "A", "alt": "T"}, None
    )
    assert shaped["status"] == "no_consequence_returned"


def test_empty_variants_ok_without_network():
    out = vep.annotate_variants("GRCh38", [])
    assert out["status"] == "ok"
    assert out["results"] == []
    assert out["stamp"]["source"] == "Ensembl VEP REST"


def test_predictor_panel_r175h_concordant_no_combined_score():
    entry = _entry([{
        "transcript_id": "ENST00000269305", "mane_select": "NM_000546.6",
        "gene_symbol": "TP53", "consequence_terms": ["missense_variant"],
        "cadd_phred": 25.9, "cadd_raw": 4.598407, "revel": 0.922,
        "alphamissense": {"am_pathogenicity": 0.9857, "am_class": "likely_pathogenic"},
        "spliceai": {"DS_AG": 0, "DS_AL": 0, "DS_DG": 0.01, "DS_DL": 0,
                     "DP_AG": 11, "DP_AL": 28, "DP_DG": 11, "DP_DL": -35,
                     "SYMBOL": "TP53"},
    }])
    p = vep._shape({"chrom": "chr17", "pos": 7675088, "ref": "C", "alt": "T"}, entry)["predictors"]
    assert p["cadd"]["phred"] == 25.9 and p["revel"]["score"] == 0.922
    assert p["spliceai"]["max_delta"] == 0.01
    assert p["spliceai"]["direction"] == "no_splice_direction"
    assert p["esm"]["status"] == "unavailable" and p["esm"]["score"] is None
    assert p["agreement"] == {"deleterious_direction": 3, "benign_direction": 0,
        "indeterminate": 0, "unavailable_or_not_applicable": 0, "concordant": True}
    assert "combined" not in str(p).lower() and "consensus_score" not in str(p)


def test_predictor_panel_intron_unavailable_not_zero():
    entry = {"most_severe_consequence": "intron_variant", "transcript_consequences": [{
        "transcript_id": "ENST00000269305", "mane_select": "NM_000546.6",
        "gene_symbol": "TP53", "consequence_terms": ["intron_variant"],
        "cadd_phred": 2.565,
        "spliceai": {"DS_AG": 0.01, "DS_AL": 0, "DS_DG": 0, "DS_DL": 0, "SYMBOL": "TP53"},
    }]}
    p = vep._shape({"chrom": "chr17", "pos": 7677200, "ref": "T", "alt": "G"}, entry)["predictors"]
    assert p["cadd"]["direction"] == "benign_direction"
    assert p["revel"]["status"] == "not_applicable" and p["revel"]["score"] is None
    assert p["alphamissense"]["status"] == "not_applicable"
    assert p["agreement"]["deleterious_direction"] == 0
    assert p["agreement"]["benign_direction"] == 1


def test_predictor_discordance_counted():
    entry = _entry([{
        "transcript_id": "ENST00000269305", "mane_select": "NM_000546.6",
        "consequence_terms": ["missense_variant"], "cadd_phred": 25.9,
        "revel": 0.1,
        "alphamissense": {"am_pathogenicity": 0.1, "am_class": "likely_benign"},
    }])
    p = vep._shape({"chrom": "chr17", "pos": 1, "ref": "C", "alt": "T"}, entry)["predictors"]
    assert p["agreement"]["concordant"] is False
    assert p["spliceai"]["status"] == "unavailable"
