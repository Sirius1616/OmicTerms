"""Phase C evidence badges (issue 133): gnomAD + ClinVar.

Population frequency from gnomAD GraphQL and clinical assertions from
ClinVar via NCBI E-utilities. Rules that keep this honest:

- Only variant coordinates/alleles leave the server.
- gnomAD absence is ``not_observed`` — never shown as AF 0. The
  CC BY-NC SpliceAI field served by the same API is never requested.
- ClinVar records are matched by exact allele (canonical SPDI), not
  just position: a neighbouring allele's classification is not this
  variant's. Conflicting classifications are shown as conflicts.
- Each source degrades independently to ``unavailable``; one source
  failing never breaks the other or the reconstruction.
- Results are cached in-process and stamped with source, dataset /
  database, and retrieval time. Research annotation only — source
  assertions are presented as source assertions, never as an
  OmicTerms clinical classification.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

import httpx

GNOMAD_API = "https://gnomad.broadinstitute.org/api"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

_DATASETS = {"GRCh38": "gnomad_r4", "GRCh37": "gnomad_r2_1"}
_DATASET_LABELS = {
    "gnomad_r4": "gnomAD v4 (GRCh38)",
    "gnomad_r2_1": "gnomAD v2.1.1 (GRCh37)",
}

_cache: dict[tuple[str, str, str, int, str, str], dict[str, Any]] = {}
_lock = threading.Lock()
# NCBI E-utilities: 3 req/s without an API key. Serialize + space calls.
_eutils_lock = threading.Lock()
_eutils_last_call = 0.0


def _key(source: str, assembly: str, v: dict[str, Any]) -> tuple:
    return (
        source,
        assembly,
        str(v["chrom"]).removeprefix("chr"),
        int(v["pos"]),
        str(v["ref"]).upper(),
        str(v["alt"]).upper(),
    )


def _popmax(populations: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Highest-AF ancestry group, excluding sex-split subpopulations."""
    best: dict[str, Any] | None = None
    for pop in populations or []:
        pid = str(pop.get("id") or "")
        if pid in ("XX", "XY") or pid.endswith(("_XX", "_XY")):
            continue
        ac, an = pop.get("ac"), pop.get("an")
        if not isinstance(ac, int) or not isinstance(an, int) or an <= 0:
            continue
        af = ac / an
        if best is None or af > best["af"]:
            best = {"population": pid, "af": af, "ac": ac, "an": an}
    return best


def _shape_gnomad(payload: dict[str, Any]) -> dict[str, Any]:
    variant = (payload.get("data") or {}).get("variant")
    if not variant:
        # GraphQL "Variant not found": absent from the dataset. That is
        # not a measured frequency of zero.
        return {"status": "not_observed"}
    shaped: dict[str, Any] = {
        "status": "ok",
        "variant_id": variant.get("variant_id"),
    }
    for section in ("genome", "exome"):
        data = variant.get(section)
        if data:
            shaped[section] = {
                "af": data.get("af"),
                "ac": data.get("ac"),
                "an": data.get("an"),
                "popmax": _popmax(data.get("populations") or []),
            }
        else:
            shaped[section] = None
    return shaped


def _fetch_gnomad(
    client: httpx.Client, assembly: str, v: dict[str, Any]
) -> dict[str, Any]:
    chrom = str(v["chrom"]).removeprefix("chr")
    variant_id = (
        f"{chrom}-{int(v['pos'])}-"
        f"{str(v['ref']).upper()}-{str(v['alt']).upper()}"
    )
    query = (
        "query($id:String!,$ds:DatasetId!){variant(variantId:$id,dataset:$ds)"
        "{variant_id genome{af ac an populations{id ac an}}"
        " exome{af ac an populations{id ac an}}}}"
    )
    resp = client.post(
        GNOMAD_API,
        json={
            "query": query,
            "variables": {
                "id": variant_id,
                "ds": _DATASETS.get(assembly, "gnomad_r4"),
            },
        },
        headers={"Content-Type": "application/json"},
        timeout=20.0,
    )
    resp.raise_for_status()
    return _shape_gnomad(resp.json())


_REVIEW_STARS = (
    ("practice guideline", 4),
    ("reviewed by expert panel", 3),
    ("criteria provided, multiple submitters, no conflicts", 2),
    ("criteria provided, conflicting classifications", 1),
    ("criteria provided, single submitter", 1),
    ("no assertion criteria provided", 0),
    ("no assertion provided", 0),
)


def _review_stars(review_status: str | None) -> int | None:
    if not review_status:
        return None
    lowered = review_status.lower()
    for needle, stars in _REVIEW_STARS:
        if needle in lowered:
            return stars
    return None


def _matches_allele(
    record: dict[str, Any], assembly: str, v: dict[str, Any]
) -> bool:
    """Exact-allele match: canonical SPDI is NC_...:<pos-1>:<ref>:<alt>
    on GRCh38; for GRCh37 fall back to the variation_loc entry."""
    chrom = str(v["chrom"]).removeprefix("chr")
    ref, alt = str(v["ref"]).upper(), str(v["alt"]).upper()
    for variation in record.get("variation_set") or []:
        spdi = variation.get("canonical_spdi") or ""
        locs = variation.get("variation_loc") or []
        loc_match = any(
            loc.get("assembly_name") == assembly
            and str(loc.get("chr")) == chrom
            and str(loc.get("start")) == str(int(v["pos"]))
            for loc in locs
        )
        if not loc_match:
            continue
        if assembly == "GRCh38" and spdi.endswith(
            f":{int(v['pos']) - 1}:{ref}:{alt}"
        ):
            return True
        if assembly == "GRCh37" and spdi.endswith(f":{ref}:{alt}"):
            return True
    return False


def _shape_clinvar(record: dict[str, Any] | None) -> dict[str, Any]:
    if record is None:
        return {"status": "not_observed"}
    germline = record.get("germline_classification") or {}
    description = germline.get("description")
    review_status = germline.get("review_status")
    conditions = [
        trait.get("trait_name")
        for trait in germline.get("trait_set") or []
        if trait.get("trait_name")
    ]
    conflict = bool(description and "conflicting" in description.lower()) or bool(
        review_status and "conflicting" in review_status.lower()
    )
    return {
        "status": "ok",
        "accession": record.get("accession"),
        "title": record.get("title"),
        "classification": description,
        "review_status": review_status,
        "review_stars": _review_stars(review_status),
        "last_evaluated": germline.get("last_evaluated"),
        "conditions": conditions,
        "conflicting": conflict,
    }


def _eutils_get(
    client: httpx.Client, path: str, params: dict[str, str]
) -> Any:
    global _eutils_last_call
    with _eutils_lock:
        wait = 0.36 - (time.monotonic() - _eutils_last_call)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = client.get(
                f"{EUTILS}/{path}",
                params={**params, "retmode": "json", "tool": "omicterms"},
                timeout=20.0,
            )
            resp.raise_for_status()
            return resp.json()
        finally:
            _eutils_last_call = time.monotonic()


def _fetch_clinvar(
    client: httpx.Client, assembly: str, v: dict[str, Any]
) -> dict[str, Any]:
    chrom = str(v["chrom"]).removeprefix("chr")
    pos_field = "chrpos38" if assembly == "GRCh38" else "chrpos37"
    search = _eutils_get(
        client,
        "esearch.fcgi",
        {
            "db": "clinvar",
            "term": f"{chrom}[chr] AND {int(v['pos'])}[{pos_field}]",
        },
    )
    ids = ((search.get("esearchresult") or {}).get("idlist")) or []
    if not ids:
        return {"status": "not_observed"}
    summary = _eutils_get(
        client, "esummary.fcgi", {"db": "clinvar", "id": ",".join(ids[:20])}
    )
    result = summary.get("result") or {}
    for uid in result.get("uids") or []:
        record = result.get(uid) or {}
        if _matches_allele(record, assembly, v):
            return _shape_clinvar(record)
    # Records exist at this position but none is this exact allele.
    return {"status": "not_observed", "other_alleles_at_position": len(ids)}


def annotate_evidence(
    assembly: str, variants: list[dict[str, Any]]
) -> dict[str, Any]:
    """gnomAD + ClinVar evidence per variant, stamped, cached,
    per-source degradation. AlphaMissense rides the VEP annotation."""
    retrieved_at = datetime.now(UTC).isoformat()
    dataset = _DATASETS.get(assembly, "gnomad_r4")
    stamps = {
        "gnomad": {
            "source": "gnomAD GraphQL API",
            "dataset": dataset,
            "dataset_label": _DATASET_LABELS[dataset],
            "retrieved_at": retrieved_at,
        },
        "clinvar": {
            "source": "ClinVar via NCBI E-utilities",
            "assembly": assembly,
            "retrieved_at": retrieved_at,
        },
    }
    results: list[dict[str, Any]] = []
    try:
        client: httpx.Client | None = httpx.Client()
    except httpx.InvalidURL:
        client = None
    for v in variants:
        entry: dict[str, Any] = {
            "chrom": v["chrom"],
            "pos": v["pos"],
            "ref": v["ref"],
            "alt": v["alt"],
        }
        for source, fetcher in (
            ("gnomad", _fetch_gnomad),
            ("clinvar", _fetch_clinvar),
        ):
            key = _key(source, assembly, v)
            with _lock:
                hit = _cache.get(key)
            if hit is not None:
                entry[source] = hit
                continue
            if client is None:
                entry[source] = {"status": "unavailable"}
                continue
            try:
                shaped = fetcher(client, assembly, v)
            except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError):
                shaped = {"status": "unavailable"}
            if shaped.get("status") != "unavailable":
                with _lock:
                    _cache[key] = shaped
            entry[source] = shaped
        results.append(entry)
    if client is not None:
        client.close()
    return {"status": "ok", "stamps": stamps, "results": results}
