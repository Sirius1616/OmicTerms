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
        # AlphaMissense (issue 133): computational prediction for
        # missense variants only, served by Ensembl VEP under
        # CC BY 4.0 (DeepMind). Absent for non-missense — shown as
        # not applicable, never as a zero score.
        "alphamissense": picked.get("alphamissense"),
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
