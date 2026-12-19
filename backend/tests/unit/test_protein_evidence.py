"""Protein evidence shaping tests (Story 67-C, issue 90): offline
fixtures modelled on live TP53 P04637 / AlphaFold v6 responses
verified 2026-12-18 (DNA binding 102-292, residue 175 Arg,
pLDDT 96.62). No network."""

from app.services import protein_evidence as pe

VARIANT = {"chrom": "chr17", "pos": 7675088, "ref": "C", "alt": "T"}
ANNOTATION = {
    "status": "ok",
    "consequence_terms": ["missense_variant"],
    "gene_symbol": "TP53",
    "transcript_id": "ENST00000269305",
    "mane_select": "NM_000546.6",
    "protein_start": 175,
    "amino_acids": "R/H",
    "uniprot_isoform": ["P04637-1"],
    "swissprot": ["P04637.312"],
}
# Sequence fixture: 393 aa with R at 175 (real length/position).
_SEQUENCE = "M" * 174 + "R" + "M" * (393 - 175)
UNIPROT = {
    "primaryAccession": "P04637",
    "uniProtkbId": "P53_HUMAN",
    "proteinDescription": {
        "recommendedName": {"fullName": {"value": "Cellular tumor antigen p53"}}
    },
    "sequence": {"value": _SEQUENCE, "length": 393},
    "features": [
        {"type": "Chain", "location": {"start": {"value": 1},
                                        "end": {"value": 393}},
         "description": "Cellular tumor antigen p53"},
        {"type": "DNA binding", "location": {"start": {"value": 102},
                                              "end": {"value": 292}},
         "description": ""},
        {"type": "Binding site", "location": {"start": {"value": 176},
                                               "end": {"value": 176}},
         "description": "", "ligand": {"name": "Zn(2+)"}},
        {"type": "Natural variant",
         "location": {"start": {"value": 175}, "end": {"value": 175}},
         "description": "in LFS"},
        {"type": "Modified residue",
         "location": {"start": {"value": 15}, "end": {"value": 15}},
         "description": "Phosphoserine"},
    ],
    "uniProtKBCrossReferences": [
        {"database": "PDB", "id": "1A1U"},
        {"database": "PDB", "id": "1AIE"},
        {"database": "AlphaFoldDB", "id": "P04637"},
    ],
}
ALPHAFOLD = {
    "entry": {
        "modelEntityId": "AF-P04637-F1",
        "latestVersion": 6,
        "globalMetricValue": 75.06,
        "pdbUrl": "https://alphafold.ebi.ac.uk/files/AF-P04637-F1-model_v6.pdb",
    },
    "confidence": {"confidenceScore": [50.0] * 174 + [96.62] + [50.0] * 218},
}


def test_r175h_domain_and_plddt():
    out = pe.shape_protein(VARIANT, ANNOTATION, UNIPROT, ALPHAFOLD)
    assert out["status"] == "ok"
    assert out["uniprot_accession"] == "P04637"
    assert out["residue"] == 175
    assert out["uniprot"]["residue_match"] is True
    features = out["uniprot"]["features"]
    # DNA-binding domain overlaps; Chain/Natural variant excluded;
    # binding site at 176 and PTM at 15 do not overlap 175.
    assert [(f["type"], f["start"], f["end"]) for f in features] == [
        ("DNA binding", 102, 292)
    ]
    assert out["uniprot"]["pdb_count"] == 2
    assert out["alphafold"]["residue_plddt"] == 96.62
    assert out["alphafold"]["residue_plddt_band"] == "very_high"
    assert out["alphafold"]["url"].endswith("/entry/P04637")
    assert out["uniprot"]["sha256"] and out["alphafold"]["sha256"]


def test_intron_not_applicable_no_claims():
    ann = {**ANNOTATION, "consequence_terms": ["intron_variant"],
           "protein_start": None, "amino_acids": None}
    out = pe.shape_protein(
        {"chrom": "chr17", "pos": 7677200, "ref": "T", "alt": "G"},
        ann, None, None,
    )
    assert out["status"] == "not_applicable"
    assert "uniprot" not in out and "alphafold" not in out


def test_residue_mismatch_withholds_features():
    ann = {**ANNOTATION, "amino_acids": "A/H"}
    out = pe.shape_protein(VARIANT, ann, UNIPROT, ALPHAFOLD)
    assert out["uniprot"]["residue_match"] is False
    assert out["uniprot"]["features"] == []
    assert "withheld" in out["uniprot"]["warning"]


def test_sources_degrade_independently():
    out = pe.shape_protein(VARIANT, ANNOTATION, None, ALPHAFOLD)
    assert out["uniprot"]["status"] == "unavailable"
    assert out["alphafold"]["residue_plddt"] == 96.62
    out = pe.shape_protein(VARIANT, ANNOTATION, UNIPROT, None)
    assert out["alphafold"]["status"] == "unavailable"
    assert out["uniprot"]["features"]


def test_plddt_bands():
    assert pe.plddt_band(96.62) == "very_high"
    assert pe.plddt_band(75.0) == "confident"
    assert pe.plddt_band(60.0) == "low"
    assert pe.plddt_band(40.0) == "very_low"
    assert pe.plddt_band(None) == "unavailable"


def test_empty_variants_no_network():
    out = pe.annotate_protein("GRCh38", [])
    assert out["status"] == "ok" and out["results"] == []
    assert out["stamps"]["uniprot"]["licence"] == "CC BY 4.0"
