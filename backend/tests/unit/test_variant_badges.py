"""Evidence badge shaping tests (issue 133): no network."""

from app.services import variant_badges as badges

R175H = {"chrom": "chr17", "pos": 7675088, "ref": "C", "alt": "T"}


def test_gnomad_absent_is_not_observed_never_zero():
    shaped = badges._shape_gnomad(
        {"errors": [{"message": "Variant not found"}], "data": {"variant": None}}
    )
    assert shaped == {"status": "not_observed"}


def test_gnomad_popmax_excludes_sex_splits():
    shaped = badges._shape_gnomad({
        "data": {"variant": {
            "variant_id": "17-7675088-C-T",
            "genome": {
                "af": 6.57e-06, "ac": 1, "an": 152204,
                "populations": [
                    {"id": "nfe", "ac": 1, "an": 68040},
                    {"id": "nfe_XX", "ac": 1, "an": 39362},
                    {"id": "afr", "ac": 0, "an": 41470},
                ],
            },
            "exome": {"af": 4.1e-06, "ac": 6, "an": 1461858, "populations": []},
        }}
    })
    assert shaped["status"] == "ok"
    assert shaped["genome"]["popmax"]["population"] == "nfe"
    assert shaped["exome"]["ac"] == 6


def _clinvar_record(spdi, description="Pathogenic",
                    review="reviewed by expert panel"):
    return {
        "accession": "VCV000012374",
        "title": "NM_000546.6(TP53):c.524G>A (p.Arg175His)",
        "variation_set": [{
            "canonical_spdi": spdi,
            "variation_loc": [{
                "assembly_name": "GRCh38", "chr": "17", "start": "7675088",
            }],
        }],
        "germline_classification": {
            "description": description,
            "review_status": review,
            "last_evaluated": "2024/09/06 00:00",
            "trait_set": [{"trait_name": "Li-Fraumeni syndrome"}],
        },
    }


def test_clinvar_exact_allele_match_only():
    # R175H record matches; R175L (same position, other allele) must not.
    assert badges._matches_allele(
        _clinvar_record("NC_000017.11:7675087:C:T"), "GRCh38", R175H
    )
    assert not badges._matches_allele(
        _clinvar_record("NC_000017.11:7675087:C:A"), "GRCh38", R175H
    )


def test_clinvar_shape_stars_conditions_conflict():
    shaped = badges._shape_clinvar(
        _clinvar_record("NC_000017.11:7675087:C:T")
    )
    assert shaped["classification"] == "Pathogenic"
    assert shaped["review_stars"] == 3
    assert shaped["conditions"] == ["Li-Fraumeni syndrome"]
    assert shaped["conflicting"] is False

    conflict = badges._shape_clinvar(_clinvar_record(
        "NC_000017.11:7675087:C:T",
        description="Conflicting classifications of pathogenicity",
        review="criteria provided, conflicting classifications",
    ))
    assert conflict["conflicting"] is True
    assert conflict["review_stars"] == 1


def test_empty_variants_stamped_without_network():
    out = badges.annotate_evidence("GRCh38", [])
    assert out["status"] == "ok"
    assert out["results"] == []
    assert out["stamps"]["gnomad"]["dataset"] == "gnomad_r4"
