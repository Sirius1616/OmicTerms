"""67-E literature retrieval: exact-match shaping, offline fixtures."""

from app.services.literature_evidence import (
    cdna_term,
    exact_query,
    protein_terms,
    shape_litvar,
    shape_pubmed,
)

CAND = {
    "_id": "litvar@rs28934578##",
    "rsid": "rs28934578",
    "gene": ["TP53"],
    "name": "p.R175H",
    "pmids_count": 3097,
}
DETAIL = {"data_chromosome_base_position": ["17:7675088"]}


def test_protein_terms() -> None:
    assert protein_terms("ENSP00000269305.4:p.Arg175His") == {
        "long": "Arg175His", "short": "R175H"}
    assert protein_terms(None) == {"long": None, "short": None}
    assert protein_terms("ENSP:x") == {"long": None, "short": None}


def test_cdna_and_query() -> None:
    assert cdna_term("ENST00000269305.9:c.524G>A") == "c.524G>A"
    assert cdna_term(None) is None
    q = exact_query("TP53", ["R175H", "Arg175His"])
    assert q == '"TP53"[tiab] AND ("R175H"[tiab] OR "Arg175His"[tiab])'


def test_litvar_exact_ok() -> None:
    r = shape_litvar("TP53", "R175H", "chr17", 7675088, [CAND], DETAIL)
    assert r["status"] == "ok"
    assert r["rsid"] == "rs28934578"
    assert r["pmids_count"] == 3097
    assert r["position_verified"] is True


def test_litvar_position_mismatch_refused() -> None:
    r = shape_litvar("TP53", "R175H", "17", 999, [CAND], DETAIL)
    assert r["status"] == "refused"


def test_litvar_gene_only_not_borrowed() -> None:
    other = {**CAND, "name": "p.R248Q"}
    r = shape_litvar("TP53", "R175H", "17", 7675088, [other], None)
    assert r["status"] == "not_observed"
    r2 = shape_litvar("TP53", None, "17", 7677200, [], None)
    assert r2["status"] == "not_applicable"


def test_pubmed_shaping() -> None:
    esearch = {"esearchresult": {"count": "138",
                                 "idlist": ["111", "222"]}}
    summaries = {
        "111": {"title": "TP53 R175H study",
                "authors": [{"name": "Doe J"}],
                "fulljournalname": "Nature", "pubdate": "2024 Jan"},
        "222": {"title": "Another", "authors": [],
                "source": "Cell", "pubdate": "2020"},
    }
    r = shape_pubmed("q", esearch, summaries)
    assert r["status"] == "ok" and r["count"] == 138
    assert r["papers"][0]["pmid"] == "111"
    assert r["papers"][0]["year"] == "2024"
    assert r["papers"][0]["url"].endswith("/111/")
    empty = shape_pubmed("q", {"esearchresult": {"count": "0",
                                                  "idlist": []}}, None)
    assert empty["status"] == "not_observed" and empty["papers"] == []
    assert shape_pubmed("q", None, None)["status"] == "unavailable"
