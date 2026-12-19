"""Protein domain/structure evidence (Story 67-C, issue 90).

Missense variants map through Ensembl VEP (MANE transcript protein
position + UniProt accession) to UniProt features overlapping the
changed residue and AlphaFold DB per-residue pLDDT, with link-out
only — no embedded 3D viewer, no live structure prediction, no
binding-affinity claims. Non-missense variants are explicit
``not_applicable``. Each source degrades independently to
``unavailable``; nothing is invented. Only variant coordinates leave
the server (to VEP); UniProt/AlphaFold lookups send only the public
protein accession. Research annotation only.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from typing import Any

import httpx

from app.services import vep

_HEADERS = {
    "Accept": "application/json",
    # AlphaFold file host rejects default client user-agents (403).
    "User-Agent": "OmicTerms research workspace (omicterms.online)",
}

# Feature types that carry functional meaning for a residue change.
# Deliberately excludes Chain, secondary structure, Natural variant
# (clinical assertions belong to ClinVar), and interaction Regions.
_FEATURE_TYPES = {
    "Domain",
    "DNA binding",
    "Zinc finger",
    "Repeat",
    "Coiled coil",
    "Motif",
    "Active site",
    "Binding site",
    "Site",
    "Modified residue",
    "Glycosylation",
    "Disulfide bond",
    "Cross-link",
    "Lipidation",
    "Transmembrane",
    "Intramembrane",
    "Topological domain",
}

_uniprot_cache: dict[str, dict[str, Any] | None] = {}
_alphafold_cache: dict[str, dict[str, Any] | None] = {}
_lock = threading.Lock()


def _sha(payload: Any) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()


def plddt_band(score: float | None) -> str:
    """AlphaFold DB published confidence bands."""
    if score is None:
        return "unavailable"
    if score >= 90:
        return "very_high"
    if score >= 70:
        return "confident"
    if score >= 50:
        return "low"
    return "very_low"


def overlapping_features(
    entry: dict[str, Any], residue: int
) -> list[dict[str, Any]]:
    out = []
    for feature in entry.get("features") or []:
        if feature.get("type") not in _FEATURE_TYPES:
            continue
        location = feature.get("location") or {}
        start = (location.get("start") or {}).get("value")
        end = (location.get("end") or {}).get("value")
        if start is None or end is None:
            continue
        if start <= residue <= end:
            ligand = (feature.get("ligand") or {}).get("name")
            out.append(
                {
                    "type": feature["type"],
                    "start": start,
                    "end": end,
                    "description": feature.get("description") or "",
                    "ligand": ligand,
                }
            )
    return out


def _fetch_uniprot(accession: str) -> dict[str, Any] | None:
    with _lock:
        if accession in _uniprot_cache:
            return _uniprot_cache[accession]
    result: dict[str, Any] | None = None
    try:
        with httpx.Client() as client:
            resp = client.get(
                f"https://rest.uniprot.org/uniprotkb/{accession}.json",
                headers=_HEADERS,
                timeout=20.0,
            )
            resp.raise_for_status()
            result = resp.json()
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        result = None
    with _lock:
        _uniprot_cache[accession] = result
    return result


def _fetch_alphafold(accession: str) -> dict[str, Any] | None:
    """AlphaFold DB prediction metadata + per-residue pLDDT list."""
    with _lock:
        if accession in _alphafold_cache:
            return _alphafold_cache[accession]
    result: dict[str, Any] | None = None
    try:
        with httpx.Client() as client:
            resp = client.get(
                f"https://alphafold.ebi.ac.uk/api/prediction/{accession}",
                headers=_HEADERS,
                timeout=20.0,
            )
            resp.raise_for_status()
            entries = resp.json()
            entry = entries[0] if entries else None
            if entry:
                confidence = None
                url = entry.get("plddtDocUrl")
                if url:
                    conf = client.get(url, headers=_HEADERS, timeout=20.0)
                    conf.raise_for_status()
                    confidence = conf.json()
                result = {"entry": entry, "confidence": confidence}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, IndexError):
        result = None
    with _lock:
        _alphafold_cache[accession] = result
    return result


def _accession(annotation: dict[str, Any]) -> str | None:
    swissprot = annotation.get("swissprot") or []
    if swissprot:
        # VEP format "P04637.312" — accession before the dot.
        return str(swissprot[0]).split(".")[0]
    isoforms = annotation.get("uniprot_isoform") or []
    if isoforms:
        return str(isoforms[0]).split("-")[0]
    return None


def shape_protein(
    variant: dict[str, Any],
    annotation: dict[str, Any] | None,
    uniprot: dict[str, Any] | None,
    alphafold: dict[str, Any] | None,
) -> dict[str, Any]:
    """Pure shaping for offline tests (fixtures, no network)."""
    base = {
        "chrom": variant["chrom"],
        "pos": variant["pos"],
        "ref": variant["ref"],
        "alt": variant["alt"],
    }
    terms = (annotation or {}).get("consequence_terms") or []
    residue = (annotation or {}).get("protein_start")
    if not annotation or annotation.get("status") != "ok":
        return {**base, "status": "unavailable",
                "reason": "No VEP consequence to map to a protein residue."}
    if "missense_variant" not in terms or not residue:
        return {
            **base,
            "status": "not_applicable",
            "reason": (
                "Not a missense variant on the annotated transcript — "
                "no protein residue change, so no domain/structure "
                "claim is made."
            ),
        }
    accession = _accession(annotation)
    amino = annotation.get("amino_acids") or ""
    ref_aa = amino.split("/")[0] if "/" in amino else None
    alt_aa = amino.split("/")[1] if "/" in amino else None
    result: dict[str, Any] = {
        **base,
        "status": "ok",
        "gene_symbol": annotation.get("gene_symbol"),
        "transcript_id": annotation.get("transcript_id"),
        "mane_select": annotation.get("mane_select"),
        "residue": residue,
        "ref_amino_acid": ref_aa,
        "alt_amino_acid": alt_aa,
        "uniprot_accession": accession,
        "uniprot_isoform": (annotation.get("uniprot_isoform") or [None])[0],
    }
    if not accession:
        result["status"] = "unavailable"
        result["reason"] = "VEP returned no UniProt accession for this transcript."
        return result

    # --- UniProt features ---
    if uniprot is None:
        result["uniprot"] = {"status": "unavailable"}
    else:
        sequence = (uniprot.get("sequence") or {}).get("value") or ""
        residue_aa = (
            sequence[residue - 1] if 1 <= residue <= len(sequence) else None
        )
        pdb_ids = [
            x["id"]
            for x in uniprot.get("uniProtKBCrossReferences") or []
            if x.get("database") == "PDB"
        ]
        result["uniprot"] = {
            "status": "ok",
            "accession": uniprot.get("primaryAccession", accession),
            "entry_name": uniprot.get("uniProtkbId"),
            "protein_name": (
                ((uniprot.get("proteinDescription") or {})
                 .get("recommendedName") or {})
                .get("fullName", {})
                .get("value")
            ),
            "length": len(sequence) or None,
            "residue_amino_acid": residue_aa,
            # Exact residue mapping check: VEP ref AA must match the
            # UniProt sequence, else no feature claim is trusted.
            "residue_match": (
                residue_aa == ref_aa if residue_aa and ref_aa else None
            ),
            "features": overlapping_features(uniprot, residue),
            "pdb_count": len(pdb_ids),
            "pdb_examples": pdb_ids[:5],
            "url": f"https://www.uniprot.org/uniprotkb/{accession}/entry",
            "licence": "CC BY 4.0 (UniProt)",
            "sha256": _sha(uniprot),
        }
        if result["uniprot"]["residue_match"] is False:
            result["uniprot"]["features"] = []
            result["uniprot"]["warning"] = (
                "UniProt sequence residue does not match the VEP "
                "reference amino acid — feature overlap withheld "
                "rather than guessed (isoform numbering may differ)."
            )

    # --- AlphaFold DB ---
    if alphafold is None:
        result["alphafold"] = {"status": "unavailable"}
    else:
        entry = alphafold.get("entry") or {}
        confidence = alphafold.get("confidence") or {}
        scores = confidence.get("confidenceScore") or []
        plddt = scores[residue - 1] if 1 <= residue <= len(scores) else None
        result["alphafold"] = {
            "status": "ok",
            "model_entity_id": entry.get("modelEntityId"),
            "version": entry.get("latestVersion"),
            "global_plddt": entry.get("globalMetricValue"),
            "residue_plddt": plddt,
            "residue_plddt_band": plddt_band(plddt),
            "url": f"https://alphafold.ebi.ac.uk/entry/{accession}",
            "pdb_url": entry.get("pdbUrl"),
            "licence": "CC BY 4.0 (AlphaFold DB, DeepMind/EMBL-EBI)",
            "sha256": _sha(alphafold),
        }
    return result


def annotate_protein(
    assembly: str, variants: list[dict[str, Any]]
) -> dict[str, Any]:
    retrieved_at = datetime.now(UTC).isoformat()
    stamps = {
        "uniprot": {
            "source": "UniProt REST",
            "licence": "CC BY 4.0",
            "retrieved_at": retrieved_at,
        },
        "alphafold": {
            "source": "AlphaFold DB API",
            "licence": "CC BY 4.0",
            "retrieved_at": retrieved_at,
        },
        "mapping": {
            "source": "Ensembl VEP REST (MANE protein position + UniProt accession)",
            "assembly": assembly,
            "retrieved_at": retrieved_at,
        },
    }
    if not variants:
        return {"status": "ok", "stamps": stamps, "results": []}
    annotation = vep.annotate_variants(assembly, variants)
    results = []
    for variant, ann in zip(
        variants, annotation["results"], strict=True
    ):
        terms = ann.get("consequence_terms") or []
        accession = (
            _accession(ann)
            if ann.get("status") == "ok" and "missense_variant" in terms
            else None
        )
        uniprot = _fetch_uniprot(accession) if accession else None
        alphafold = _fetch_alphafold(accession) if accession else None
        results.append(shape_protein(variant, ann, uniprot, alphafold))
    return {"status": "ok", "stamps": stamps, "results": results}
