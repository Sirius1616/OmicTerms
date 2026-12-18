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
