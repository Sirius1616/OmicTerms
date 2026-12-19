"""Ensembl VEP consequence annotation (issue 129, Phase B).

Only variant coordinates/alleles leave the server — never sample IDs,
project names, or user data. Responses are cached in-process keyed by
(assembly, chrom, pos, ref, alt) and stamped with the Ensembl release
and retrieval time so a displayed consequence is reproducible.
Annotation failure degrades to ``status="unavailable"`` and never
blocks reconstruction.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any

import httpx

# Pinned expectation; the live release is fetched and stamped, and a
# mismatch is reported in the stamp rather than silently assumed.
PINNED_ENSEMBL_RELEASE = 116

_HOSTS = {
    "GRCh38": "https://rest.ensembl.org",
    "GRCh37": "https://grch37.rest.ensembl.org",
}

_cache: dict[tuple[str, str, int, str, str], dict[str, Any]] = {}
_lock = threading.Lock()
_release_cache: dict[str, int | None] = {}


def _host(assembly: str) -> str:
    return _HOSTS.get(assembly, _HOSTS["GRCh38"])


def _fetch_release(client: httpx.Client, assembly: str) -> int | None:
    if assembly in _release_cache:
        return _release_cache[assembly]
    release: int | None = None
    try:
        resp = client.get(
            f"{_host(assembly)}/info/data",
            headers={"Accept": "application/json"},
            timeout=10.0,
        )
        resp.raise_for_status()
        releases = resp.json().get("releases") or []
        release = int(releases[0]) if releases else None
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        release = None
    _release_cache[assembly] = release
    return release


def _pick_transcript(entry: dict[str, Any]) -> dict[str, Any] | None:
    """MANE Select first, then canonical, then first protein-coding,
    then first consequence — never most_severe_consequence blindly."""
    consequences = entry.get("transcript_consequences") or []
    if not consequences:
        return None
    for predicate in (
        lambda t: bool(t.get("mane_select")),
        lambda t: bool(t.get("canonical")),
        lambda t: t.get("biotype") == "protein_coding",
    ):
        for item in consequences:
            if predicate(item):
                return item
    return consequences[0]


def _direction(score: float | None, high: float, low: float) -> str:
    """Direction of computational evidence only — never a combined
    score. Thresholds are documented per predictor in
    docs/variant-evidence.md (Story 67-B)."""
    if score is None:
        return "unavailable"
    if score >= high:
        return "deleterious_direction"
    if score < low:
        return "benign_direction"
    return "indeterminate"


def _predictors(picked: dict[str, Any]) -> dict[str, Any]:
    """Story 67-B predictor panel: individual scores, conflict-first.

    CADD / REVEL / SpliceAI are served by Ensembl VEP for
    non-commercial use only (see docs/variant-evidence.md); scores
    are fetched per variant and never redistributed as a dataset.
    AlphaMissense is CC BY 4.0. ESM has no open per-variant API we
    can call truthfully, so it is explicit ``unavailable`` — never
    zero, never interpolated. No combined/consensus score exists.
    """
    terms = picked.get("consequence_terms") or []
    missense = "missense_variant" in terms
    cadd_phred = picked.get("cadd_phred")
    revel = picked.get("revel")
    am = picked.get("alphamissense") or {}
    am_score = am.get("am_pathogenicity")
    splice = picked.get("spliceai") or {}
    deltas = {
        k: splice.get(k) for k in ("DS_AG", "DS_AL", "DS_DG", "DS_DL")
    }
    delta_values = [v for v in deltas.values() if isinstance(v, (int, float))]
    max_delta = max(delta_values) if delta_values else None

    predictors: dict[str, Any] = {
        "cadd": {
            "status": "ok" if cadd_phred is not None else "unavailable",
            "phred": cadd_phred,
            "raw": picked.get("cadd_raw"),
            # PHRED >=20 = top 1% predicted deleterious; <10 benign-dir.
            "direction": _direction(cadd_phred, 20.0, 10.0),
            "licence": "non-commercial use via Ensembl VEP",
        },
        "revel": {
            "status": (
                "ok" if revel is not None
                else "unavailable" if missense else "not_applicable"
            ),
            "score": revel,
            "direction": _direction(revel, 0.5, 0.5) if missense else "not_applicable",
            "licence": "non-commercial use via Ensembl VEP",
        },
        "alphamissense": {
            "status": (
                "ok" if am_score is not None
                else "unavailable" if missense else "not_applicable"
            ),
            "score": am_score,
            "class": am.get("am_class"),
            "direction": (
                "deleterious_direction"
                if am.get("am_class") == "likely_pathogenic"
                else "benign_direction"
                if am.get("am_class") == "likely_benign"
                else "indeterminate" if am_score is not None
                else "unavailable" if missense else "not_applicable"
            ),
            "licence": "CC BY 4.0 (DeepMind via Ensembl VEP)",
        },
        "esm": {
            "status": "unavailable",
            "score": None,
            "direction": "unavailable",
            "reason": "No open per-variant ESM API available to this workspace; not estimated.",
        },
        "spliceai": {
            "status": "ok" if max_delta is not None else "unavailable",
            "max_delta": max_delta,
            "deltas": deltas,
            "positions": {
                k: splice.get(k) for k in ("DP_AG", "DP_AL", "DP_DG", "DP_DL")
            },
            "symbol": splice.get("SYMBOL"),
            "heuristic": True,
            "direction": (
                "splice_direction" if max_delta is not None and max_delta >= 0.5
                else "no_splice_direction" if max_delta is not None and max_delta < 0.2
                else "indeterminate" if max_delta is not None
                else "unavailable"
            ),
            "licence": "non-commercial use via Ensembl VEP (Illumina)",
        },
    }
    counted = [
        predictors[k]["direction"]
        for k in ("cadd", "revel", "alphamissense")
    ]
    agreement = {
        "deleterious_direction": counted.count("deleterious_direction"),
        "benign_direction": counted.count("benign_direction"),
        "indeterminate": counted.count("indeterminate"),
        "unavailable_or_not_applicable": sum(
            1 for d in counted if d in ("unavailable", "not_applicable")
        ),
    }
    agreement["concordant"] = (
        agreement["deleterious_direction"] == 0
        or agreement["benign_direction"] == 0
    )
    predictors["agreement"] = agreement
    return predictors


def _shape(
    variant: dict[str, Any], entry: dict[str, Any] | None
) -> dict[str, Any]:
    base = {
        "chrom": variant["chrom"],
        "pos": variant["pos"],
        "ref": variant["ref"],
        "alt": variant["alt"],
    }
    if entry is None:
        return {**base, "status": "no_consequence_returned"}
    picked = _pick_transcript(entry)
    if picked is None:
        return {
            **base,
            "status": "no_transcript_consequence",
            "most_severe_consequence": entry.get("most_severe_consequence"),
        }
    return {
        **base,
        "status": "ok",
        "most_severe_consequence": entry.get("most_severe_consequence"),
        "gene_symbol": picked.get("gene_symbol"),
        # Story 67-D: Ensembl gene ID for own-RNA-seq identifier match.
        "gene_id": picked.get("gene_id"),
        "transcript_id": picked.get("transcript_id"),
        "mane_select": picked.get("mane_select"),
        "canonical": bool(picked.get("canonical")),
        "biotype": picked.get("biotype"),
        "strand": picked.get("strand"),
        "impact": picked.get("impact"),
        "consequence_terms": picked.get("consequence_terms") or [],
        "hgvsc": picked.get("hgvsc"),
        "hgvsp": picked.get("hgvsp"),
        "exon": picked.get("exon"),
        "intron": picked.get("intron"),
        "codons": picked.get("codons"),
        "amino_acids": picked.get("amino_acids"),
        "protein_start": picked.get("protein_start"),
        "protein_end": picked.get("protein_end"),
        # Story 67-C: UniProt mapping for protein evidence.
        "uniprot_isoform": picked.get("uniprot_isoform"),
        "swissprot": picked.get("swissprot"),
        # AlphaMissense (issue 133): computational prediction for
        # missense variants only, served by Ensembl VEP under
        # CC BY 4.0 (DeepMind). Absent for non-missense — shown as
        # not applicable, never as a zero score.
        "alphamissense": picked.get("alphamissense"),
        "predictors": _predictors(picked),
    }


def annotate_variants(
    assembly: str, variants: list[dict[str, Any]]
) -> dict[str, Any]:
    """Annotate up to 200 variants; returns stamped results in input order."""
    retrieved_at = datetime.now(UTC).isoformat()
    stamp: dict[str, Any] = {
        "source": "Ensembl VEP REST",
        "assembly": assembly,
        "ensembl_release": None,
        "pinned_release": PINNED_ENSEMBL_RELEASE,
        "retrieved_at": retrieved_at,
    }
    if not variants:
        return {"status": "ok", "stamp": stamp, "results": []}

    keys = [
        (assembly, str(v["chrom"]).removeprefix("chr"), int(v["pos"]),
         str(v["ref"]).upper(), str(v["alt"]).upper())
        for v in variants
    ]
    with _lock:
        cached = {k: _cache[k] for k in keys if k in _cache}
    missing = [v for v, k in zip(variants, keys, strict=True) if k not in cached]

    fresh: dict[tuple[str, str, int, str, str], dict[str, Any]] = {}
    if missing:
        # VEP region format: "CHROM POS . REF ALT . . ." (batch POST).
        variant_lines = [
            f"{str(v['chrom']).removeprefix('chr')} {int(v['pos'])} . "
            f"{str(v['ref']).upper()} {str(v['alt']).upper()} . . ."
            for v in missing
        ]
        payload: dict[str, Any] = {
            "variants": variant_lines,
            "mane": 1,
            "canonical": 1,
            "hgvs": 1,
            "AlphaMissense": 1,
            # Story 67-B predictor panel (non-commercial via VEP for
            # CADD/REVEL/SpliceAI; labelled as such in UI + docs).
            "CADD": 1,
            "REVEL": 1,
            "SpliceAI": 2 if assembly == "GRCh38" else 1,
            "uniprot": 1,
        }
        try:
            with httpx.Client() as client:
                stamp["ensembl_release"] = _fetch_release(client, assembly)
                resp = client.post(
                    f"{_host(assembly)}/vep/human/region",
                    json=payload,
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    timeout=30.0,
                )
                resp.raise_for_status()
                entries = resp.json()
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            return {
                "status": "unavailable",
                "stamp": stamp,
                "results": [
                    {**{k: v[k] for k in ("chrom", "pos", "ref", "alt")},
                     "status": "unavailable"}
                    for v in variants
                ],
            }
        by_input = {e.get("input"): e for e in entries if isinstance(e, dict)}
        for variant, line in zip(missing, variant_lines, strict=True):
            key = (
                assembly,
                str(variant["chrom"]).removeprefix("chr"),
                int(variant["pos"]),
                str(variant["ref"]).upper(),
                str(variant["alt"]).upper(),
            )
            fresh[key] = _shape(variant, by_input.get(line))
        with _lock:
            _cache.update(fresh)
    else:
        try:
            with httpx.Client() as client:
                stamp["ensembl_release"] = _fetch_release(client, assembly)
        except httpx.InvalidURL:
            stamp["ensembl_release"] = None

    merged = {**cached, **fresh}
    return {
        "status": "ok",
        "stamp": stamp,
        "results": [merged[k] for k in keys],
    }
