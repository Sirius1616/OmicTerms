"""Transcriptomics evidence (Story 67-D, issue 91).

Gene-level expression context for the annotated gene: GTEx Portal
open-access median TPM by tissue (dataset ``gtex_v8``, GRCh38) plus
the user's own RNA-seq expression documents in the same project,
matched by exact gene symbol or Ensembl gene ID behind a
compatibility gate (declared assembly must not conflict; identifier
namespace recorded; uploaded units are never assumed or compared
against TPM). Expression is context only: it never becomes a
variant-impact or disease claim. Splicing evidence is explicitly
refused — gene-level counts cannot measure splicing, and this slice
holds no exon/junction-level data. Non-coding variants still get
gene-level context when VEP annotates a gene; no gene means explicit
``not_applicable``. Each source degrades independently. Only the
gene symbol leaves the server (to GTEx); own-data values never leave.
Research annotation only.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import statistics
import threading
from datetime import UTC, datetime
from typing import Any

import httpx

from app.services import vep
from app.services.compatibility import normalized_assembly
from app.tabular import sniff_delimiter

_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "OmicTerms research workspace (omicterms.online)",
}
GTEX_DATASET = "gtex_v8"
GTEX_LICENCE = (
    "Open-access summary data (GTEx Portal); cite the GTEx Consortium"
)
SPLICING_REFUSAL = (
    "Splicing evidence refused: gene-level expression cannot measure "
    "splicing, and no exon/junction-level data is available in this "
    "workspace slice. SpliceAI prediction (67-B) is a prediction, "
    "not measured splicing."
)

_gtex_cache: dict[str, dict[str, Any] | None] = {}
_lock = threading.Lock()


def _sha(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()


def shape_gtex(
    gene_symbol: str,
    reference: dict[str, Any] | None,
    medians: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Pure shaping for offline tests (fixtures, no network)."""
    if reference is None or medians is None:
        return {"status": "unavailable"}
    if reference.get("geneSymbolUpper") != gene_symbol.upper():
        return {
            "status": "unavailable",
            "reason": "GTEx gene lookup returned no exact symbol match.",
        }
    if "GRCh38" not in str(reference.get("genomeBuild") or ""):
        return {
            "status": "refused",
            "reason": (
                "GTEx reference build is not GRCh38 — cross-assembly "
                "expression comparison refused."
            ),
        }
    rows = [
        r for r in medians
        if r.get("geneSymbol", "").upper() == gene_symbol.upper()
        and isinstance(r.get("median"), (int, float))
    ]
    if not rows:
        return {
            "status": "not_observed",
            "reason": (
                f"No GTEx {GTEX_DATASET} median expression rows for "
                f"{gene_symbol} — absence reported, not zero-filled."
            ),
        }
    values = [float(r["median"]) for r in rows]
    top = sorted(rows, key=lambda r: -float(r["median"]))[:5]
    return {
        "status": "ok",
        "dataset": GTEX_DATASET,
        "gencode_id": reference.get("gencodeId"),
        "gencode_version": reference.get("gencodeVersion"),
        "genome_build": reference.get("genomeBuild"),
        "unit": "TPM",
        "tissue_count": len(rows),
        "median_of_medians_tpm": statistics.median(values),
        "min_median_tpm": min(values),
        "max_median_tpm": max(values),
        "top_tissues": [
            {
                "tissue": r["tissueSiteDetailId"].replace("_", " "),
                "tissue_id": r["tissueSiteDetailId"],
                "median_tpm": float(r["median"]),
            }
            for r in top
        ],
        "url": (
            "https://gtexportal.org/home/gene/"
            f"{reference.get('gencodeId') or gene_symbol}"
        ),
        "licence": GTEX_LICENCE,
        "sha256": _sha(rows),
    }


def _fetch_gtex(gene_symbol: str) -> dict[str, Any]:
    with _lock:
        if gene_symbol in _gtex_cache:
            cached = _gtex_cache[gene_symbol]
            return cached if cached is not None else {"status": "unavailable"}
    result: dict[str, Any] | None = None
    try:
        with httpx.Client() as client:
            ref_resp = client.get(
                "https://gtexportal.org/api/v2/reference/gene",
                params={"geneId": gene_symbol},
                headers=_HEADERS,
                timeout=20.0,
            )
            ref_resp.raise_for_status()
            refs = ref_resp.json().get("data") or []
            reference = next(
                (r for r in refs
                 if r.get("geneSymbolUpper") == gene_symbol.upper()),
                None,
            )
            if reference is None:
                result = {
                    "status": "not_observed",
                    "reason": (
                        f"GTEx has no exact gene-symbol match for "
                        f"{gene_symbol}."
                    ),
                }
            else:
                med_resp = client.get(
                    "https://gtexportal.org/api/v2/expression/"
                    "medianGeneExpression",
                    params={
                        "gencodeId": reference["gencodeId"],
                        "datasetId": GTEX_DATASET,
                    },
                    headers=_HEADERS,
                    timeout=20.0,
                )
                med_resp.raise_for_status()
                medians = med_resp.json().get("data") or []
                result = shape_gtex(gene_symbol, reference, medians)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError):
        result = None
    with _lock:
        _gtex_cache[gene_symbol] = result
    return result if result is not None else {"status": "unavailable"}


def own_expression_summary(
    gene_symbol: str,
    gene_id: str | None,
    documents: list[dict[str, Any]],
    assembly: str,
) -> dict[str, Any]:
    """Gene row from the project's own expression documents.

    ``documents`` entries: filename, text, declared_assembly,
    sha256. Compatibility gate: a declared assembly that conflicts
    with the variant assembly refuses that document; exact symbol or
    Ensembl-ID (version-stripped) match only; values reported as
    uploaded with unit undeclared — never compared to GTEx TPM.
    """
    if not documents:
        return {
            "status": "not_available",
            "reason": (
                "No expression document in this project — own RNA-seq "
                "context is a named gap, not assumed."
            ),
        }
    matches: list[dict[str, Any]] = []
    refusals: list[str] = []
    for doc in documents:
        declared = normalized_assembly(doc.get("declared_assembly"))
        wanted = normalized_assembly(assembly)
        if declared and wanted and declared != wanted:
            refusals.append(
                f"{doc['filename']}: declared assembly "
                f"{doc['declared_assembly']} conflicts with {assembly} "
                "— comparison refused."
            )
            continue
        found = _gene_row(doc.get("text") or "", gene_symbol, gene_id)
        if found is None:
            continue
        matches.append({
            "filename": doc["filename"],
            "sha256": doc.get("sha256"),
            "match": found["match"],
            "identifier": found["identifier"],
            "samples": found["samples"],
            "unit": "as uploaded (unit not declared)",
        })
    if matches:
        return {"status": "ok", "documents": matches,
                "refusals": refusals}
    if refusals:
        return {"status": "refused", "refusals": refusals,
                "reason": " ".join(refusals)}
    return {
        "status": "not_observed",
        "reason": (
            f"No exact {gene_symbol}"
            + (f" / {gene_id}" if gene_id else "")
            + " row in this project's expression document(s) — "
            "absence reported, not interpolated."
        ),
    }


def _gene_row(
    text: str, gene_symbol: str, gene_id: str | None
) -> dict[str, Any] | None:
    rows = [r for r in csv.reader(
        io.StringIO(text), delimiter=sniff_delimiter(text)) if r]
    if len(rows) < 2:
        return None
    header = [c.strip() for c in rows[0]]
    if len(header) < 2:
        return None
    wanted_id = (gene_id or "").split(".")[0].upper()
    for row in rows[1:]:
        identifier = row[0].strip()
        match = None
        if identifier.upper() == gene_symbol.upper():
            match = "gene_symbol"
        elif wanted_id and identifier.split(".")[0].upper() == wanted_id:
            match = "ensembl_gene_id"
        if match is None:
            continue
        samples = []
        for index, name in enumerate(header[1:], start=1):
            raw = row[index].strip() if index < len(row) else ""
            try:
                value = float(raw)
            except ValueError:
                continue
            if math.isfinite(value):
                samples.append({"sample": name, "value": value})
        if samples:
            return {"match": match, "identifier": identifier,
                    "samples": samples}
    return None


def shape_transcriptomics(
    variant: dict[str, Any],
    annotation: dict[str, Any] | None,
    gtex: dict[str, Any] | None,
    own: dict[str, Any] | None,
    assembly: str,
) -> dict[str, Any]:
    base = {
        "chrom": variant["chrom"],
        "pos": variant["pos"],
        "ref": variant["ref"],
        "alt": variant["alt"],
        "splicing_evidence": {
            "status": "refused",
            "reason": SPLICING_REFUSAL,
        },
    }
    if not annotation or annotation.get("status") != "ok":
        return {**base, "status": "unavailable",
                "reason": "No VEP consequence to identify the gene."}
    gene = annotation.get("gene_symbol")
    if not gene:
        return {
            **base,
            "status": "not_applicable",
            "reason": (
                "VEP annotates no gene for this variant — gene-level "
                "expression context does not apply."
            ),
        }
    result: dict[str, Any] = {
        **base,
        "status": "ok",
        "gene_symbol": gene,
        "gene_id": annotation.get("gene_id"),
        "consequence_terms": annotation.get("consequence_terms") or [],
    }
    if assembly != "GRCh38":
        result["gtex"] = {
            "status": "refused",
            "reason": (
                f"GTEx {GTEX_DATASET} is GRCh38; variant assembly is "
                f"{assembly} — cross-assembly comparison refused."
            ),
        }
    else:
        result["gtex"] = gtex or {"status": "unavailable"}
    result["own_rnaseq"] = own or {"status": "not_available"}
    return result


def annotate_transcriptomics(
    assembly: str,
    variants: list[dict[str, Any]],
    own_documents: list[dict[str, Any]],
) -> dict[str, Any]:
    retrieved_at = datetime.now(UTC).isoformat()
    stamps = {
        "gtex": {
            "source": f"GTEx Portal API ({GTEX_DATASET})",
            "licence": GTEX_LICENCE,
            "retrieved_at": retrieved_at,
        },
        "mapping": {
            "source": "Ensembl VEP REST (annotated gene)",
            "assembly": assembly,
            "retrieved_at": retrieved_at,
        },
        "own_rnaseq": {
            "source": "Project expression documents (same project)",
            "retrieved_at": retrieved_at,
        },
    }
    if not variants:
        return {"status": "ok", "stamps": stamps, "results": []}
    annotation = vep.annotate_variants(assembly, variants)
    results = []
    for variant, ann in zip(variants, annotation["results"], strict=True):
        gene = ann.get("gene_symbol") if ann.get("status") == "ok" else None
        gtex = (
            _fetch_gtex(gene)
            if gene and assembly == "GRCh38" else None
        )
        own = (
            own_expression_summary(
                gene, ann.get("gene_id"), own_documents, assembly)
            if gene else None
        )
        results.append(
            shape_transcriptomics(variant, ann, gtex, own, assembly))
    return {"status": "ok", "stamps": stamps, "results": results}
