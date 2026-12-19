"""Grounded literature retrieval (Story 67-E, issue 92) — non-LLM slice.

Exact-variant literature presence from LitVar 2 and PubMed
(E-utilities): counts, citation metadata (title/authors/year/journal/
PMID link) and retrieval stamps only. NO summarisation, NO claim
extraction, NO functional assertion — that part of 67-E remains gated
by the AI-infra stories (#58/#62/#63) and is labelled as such in UI
and docs. Exact-match caution: a LitVar record counts only when gene,
protein-change name AND genomic position all match this variant;
PubMed exact results require the variant term in title/abstract.
Gene-level PubMed counts are reported separately as context and are
never presented as variant evidence. Only gene symbol + variant
terms leave the server. Research annotation only.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.services import vep

_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "OmicTerms research workspace (omicterms.online)",
}
LITVAR = "https://www.ncbi.nlm.nih.gov/research/litvar2-api"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
LICENCE = (
    "PubMed/LitVar citation metadata (NCBI); article copyright remains "
    "with publishers/authors — titles and links only, no abstract text "
    "reproduced or summarised"
)
AI_GATE = (
    "Papers are listed, not read or summarised: AI summarisation and "
    "claim extraction remain gated by AI-infra stories #58/#62/#63. "
    "Literature presence is context, not proof of impact."
)

_AA3_TO_1 = {
    "Ala": "A", "Arg": "R", "Asn": "N", "Asp": "D", "Cys": "C",
    "Gln": "Q", "Glu": "E", "Gly": "G", "His": "H", "Ile": "I",
    "Leu": "L", "Lys": "K", "Met": "M", "Phe": "F", "Pro": "P",
    "Ser": "S", "Thr": "T", "Trp": "W", "Tyr": "Y", "Val": "V",
    "Ter": "*", "Xaa": "X",
}

_cache: dict[str, dict[str, Any] | None] = {}
_lock = threading.Lock()
_ncbi_lock = threading.Lock()
_ncbi_last = 0.0


def _sha(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()


def protein_terms(hgvsp: str | None) -> dict[str, str | None]:
    """'ENSP..:p.Arg175His' -> long 'Arg175His', short 'R175H'."""
    if not hgvsp:
        return {"long": None, "short": None}
    tail = hgvsp.split(":")[-1]
    m = re.fullmatch(r"p\.([A-Z][a-z]{2})(\d+)([A-Z][a-z]{2}|=|\*)", tail)
    if not m:
        return {"long": None, "short": None}
    ref, pos, alt = m.groups()
    if alt == "=":
        return {"long": f"{ref}{pos}=", "short": None}
    short = None
    if ref in _AA3_TO_1 and alt in _AA3_TO_1:
        short = f"{_AA3_TO_1[ref]}{pos}{_AA3_TO_1[alt]}"
    return {"long": f"{ref}{pos}{alt}", "short": short}


def cdna_term(hgvsc: str | None) -> str | None:
    if not hgvsc:
        return None
    tail = hgvsc.split(":")[-1]
    return tail if tail.startswith("c.") else None


def exact_query(gene: str, terms: list[str]) -> str:
    ors = " OR ".join(f'"{t}"[tiab]' for t in terms)
    return f'"{gene}"[tiab] AND ({ors})'


def shape_litvar(
    gene: str,
    short: str | None,
    chrom: str,
    pos: int,
    candidates: list[dict[str, Any]] | None,
    detail: dict[str, Any] | None,
) -> dict[str, Any]:
    """Exact only: gene + p.<short> name + genomic position match."""
    if candidates is None:
        return {"status": "unavailable"}
    if not short:
        return {
            "status": "not_applicable",
            "reason": (
                "No protein-change term for this variant — LitVar "
                "exact-variant lookup does not apply; gene papers are "
                "not borrowed as variant evidence."
            ),
        }
    exact = [
        c for c in candidates
        if gene in (c.get("gene") or [])
        and c.get("name") == f"p.{short}"
    ]
    if not exact:
        return {
            "status": "not_observed",
            "reason": (
                f"No LitVar record exactly matching {gene} p.{short} "
                "— absence reported, gene-level papers not borrowed."
            ),
            "candidates_seen": len(candidates),
        }
    cand = exact[0]
    positions = (detail or {}).get("data_chromosome_base_position") or []
    wanted = f"{chrom.removeprefix('chr')}:{pos}"
    if detail is not None and wanted not in positions:
        return {
            "status": "refused",
            "reason": (
                f"LitVar {gene} p.{short} maps to {positions}, not "
                f"{wanted} — exact-match refused, not borrowed."
            ),
        }
    return {
        "status": "ok",
        "rsid": cand.get("rsid"),
        "name": cand.get("name"),
        "gene": gene,
        "pmids_count": cand.get("pmids_count"),
        "position_verified": wanted in positions,
        "url": (
            "https://www.ncbi.nlm.nih.gov/research/litvar2/docsum"
            f"?variant={quote(str(cand.get('_id') or ''))}"
        ),
        "sha256": _sha(cand),
    }


def shape_pubmed(
    query: str,
    esearch: dict[str, Any] | None,
    summaries: dict[str, Any] | None,
) -> dict[str, Any]:
    if esearch is None:
        return {"status": "unavailable", "query": query}
    result = esearch.get("esearchresult") or {}
    try:
        count = int(result.get("count") or 0)
    except (TypeError, ValueError):
        count = 0
    papers = []
    for pmid in (result.get("idlist") or [])[:5]:
        item = (summaries or {}).get(str(pmid)) or {}
        authors = [
            a.get("name") for a in (item.get("authors") or [])
            if a.get("name")
        ]
        papers.append({
            "pmid": str(pmid),
            "title": item.get("title"),
            "authors": authors[:6],
            "authors_truncated": len(authors) > 6,
            "journal": item.get("fulljournalname") or item.get("source"),
            "year": (item.get("pubdate") or "")[:4] or None,
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
        })
    return {
        "status": "ok" if count else "not_observed",
        "query": query,
        "count": count,
        "papers": papers,
        "sha256": _sha({"q": query, "ids": result.get("idlist")}),
    }


def _ncbi_get(client: httpx.Client, url: str,
              params: dict[str, Any]) -> Any:
    global _ncbi_last
    with _ncbi_lock:
        wait = 0.36 - (time.monotonic() - _ncbi_last)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = client.get(url, params=params, headers=_HEADERS,
                              timeout=20.0)
            resp.raise_for_status()
            return resp.json()
        finally:
            _ncbi_last = time.monotonic()


def _fetch(variant: dict[str, Any],
           annotation: dict[str, Any]) -> dict[str, Any]:
    gene = annotation.get("gene_symbol")
    terms = protein_terms(annotation.get("hgvsp"))
    cdna = cdna_term(annotation.get("hgvsc"))
    search_terms = [t for t in (terms["short"], terms["long"], cdna) if t]
    base = {
        "chrom": variant["chrom"], "pos": variant["pos"],
        "ref": variant["ref"], "alt": variant["alt"],
        "gene_symbol": gene,
        "protein_long": terms["long"], "protein_short": terms["short"],
        "cdna": cdna,
        "ai_gate": AI_GATE,
    }
    if not gene or not search_terms:
        return {
            **base, "status": "not_applicable",
            "reason": (
                "No gene/variant term to search exactly — literature "
                "lookup does not apply and gene papers are not "
                "borrowed as variant evidence."
            ),
            "litvar": {"status": "not_applicable"},
            "pubmed_exact": {"status": "not_applicable"},
            "pubmed_gene_level": {"status": "not_applicable"},
        }
    key = f"{gene}|{'|'.join(search_terms)}|{variant['chrom']}:{variant['pos']}"
    with _lock:
        if key in _cache:
            cached = _cache[key]
            if cached is not None:
                return {**base, **cached}
    litvar: dict[str, Any]
    pubmed: dict[str, Any]
    gene_level: dict[str, Any]
    try:
        with httpx.Client() as client:
            # LitVar exact-variant record.
            try:
                cands = _ncbi_get(
                    client, f"{LITVAR}/variant/autocomplete/",
                    {"query": f"{gene} {terms['short'] or search_terms[0]}"},
                )
                if not isinstance(cands, list):
                    cands = []
                detail = None
                exact = [
                    c for c in cands
                    if gene in (c.get("gene") or [])
                    and terms["short"]
                    and c.get("name") == f"p.{terms['short']}"
                ]
                if exact and exact[0].get("_id"):
                    detail = _ncbi_get(
                        client,
                        f"{LITVAR}/variant/get/"
                        f"{quote(str(exact[0]['_id']), safe='@')}",
                        {},
                    )
                litvar = shape_litvar(
                    gene, terms["short"], str(variant["chrom"]),
                    int(variant["pos"]), cands,
                    detail if isinstance(detail, dict) else None,
                )
            except (httpx.HTTPError, httpx.InvalidURL, ValueError):
                litvar = {"status": "unavailable"}
            # PubMed exact variant term in title/abstract.
            query = exact_query(gene, search_terms)
            try:
                esearch = _ncbi_get(
                    client, f"{EUTILS}/esearch.fcgi",
                    {"db": "pubmed", "term": query, "retmode": "json",
                     "retmax": 5, "sort": "relevance"},
                )
                ids = ((esearch.get("esearchresult") or {})
                       .get("idlist") or [])
                summaries = None
                if ids:
                    summary = _ncbi_get(
                        client, f"{EUTILS}/esummary.fcgi",
                        {"db": "pubmed", "id": ",".join(ids),
                         "retmode": "json"},
                    )
                    summaries = summary.get("result") or {}
                pubmed = shape_pubmed(query, esearch, summaries)
            except (httpx.HTTPError, httpx.InvalidURL, ValueError):
                pubmed = {"status": "unavailable", "query": query}
            # Gene-level count: context only, never variant evidence.
            gene_query = f'"{gene}"[tiab]'
            try:
                gsearch = _ncbi_get(
                    client, f"{EUTILS}/esearch.fcgi",
                    {"db": "pubmed", "term": gene_query,
                     "retmode": "json", "retmax": 0},
                )
                gene_level = shape_pubmed(gene_query, gsearch, None)
                gene_level["papers"] = []
                gene_level["context_only"] = True
            except (httpx.HTTPError, httpx.InvalidURL, ValueError):
                gene_level = {"status": "unavailable",
                              "query": gene_query, "context_only": True}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        litvar = {"status": "unavailable"}
        pubmed = {"status": "unavailable"}
        gene_level = {"status": "unavailable", "context_only": True}
    payload = {
        "status": "ok",
        "litvar": litvar,
        "pubmed_exact": pubmed,
        "pubmed_gene_level": gene_level,
    }
    with _lock:
        _cache[key] = payload
    return {**base, **payload}


def annotate_literature(
    assembly: str, variants: list[dict[str, Any]]
) -> dict[str, Any]:
    retrieved_at = datetime.now(UTC).isoformat()
    stamps = {
        "litvar": {
            "source": "LitVar 2 (NCBI)",
            "licence": LICENCE,
            "retrieved_at": retrieved_at,
        },
        "pubmed": {
            "source": "PubMed E-utilities (NCBI)",
            "licence": LICENCE,
            "retrieved_at": retrieved_at,
        },
        "mapping": {
            "source": "Ensembl VEP REST (gene/HGVS terms)",
            "assembly": assembly,
            "retrieved_at": retrieved_at,
        },
        "ai_gate": AI_GATE,
    }
    if not variants:
        return {"status": "ok", "stamps": stamps, "results": []}
    annotation = vep.annotate_variants(assembly, variants)
    results = []
    for variant, ann in zip(variants, annotation["results"], strict=True):
        if ann.get("status") != "ok":
            results.append({
                "chrom": variant["chrom"], "pos": variant["pos"],
                "ref": variant["ref"], "alt": variant["alt"],
                "status": "unavailable",
                "reason": "No VEP consequence to derive exact "
                          "literature search terms.",
                "ai_gate": AI_GATE,
                "litvar": {"status": "unavailable"},
                "pubmed_exact": {"status": "unavailable"},
                "pubmed_gene_level": {"status": "unavailable"},
            })
        else:
            results.append(_fetch(variant, ann))
    return {"status": "ok", "stamps": stamps, "results": results}
