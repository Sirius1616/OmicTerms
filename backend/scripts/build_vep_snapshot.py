"""Build a VEP-lite annotation snapshot (Story 67-A).

Reads variants from a ClinVar snapshot TSV (or writes them from a VCF) and
annotates them against the **Ensembl VEP REST API** in batches (build-time
only — the dossier itself never touches the network). Writes the compact
TSV the VEP snapshot loader reads:

    #source_url=https://rest.ensembl.org
    #fetched_at=...
    #assembly=grch38
    #generator=build_vep_snapshot.py
    chrom\tpos\tref\talt\tconsequence\tamino_acids\tgene_id\tgene_symbol\ttranscript_id

One row per variant, taking the canonical/MANE transcript when VEP
reports one, else the first transcript consequence.

Usage:
    python scripts/build_vep_snapshot.py \
        --from-snapshot data/annotations/clinvar/variant_summary_hbb_demo.tsv \
        --output data/annotations/vep/vep_hbb_demo.tsv
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request, urlopen

import json

BATCH = 100
ENDPOINT = "https://rest.ensembl.org/vep/homo_sapiens/region"


def _read_variants(path: Path) -> list[tuple[str, int, str, str]]:
    variants: list[tuple[str, int, str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 4 and parts[1] != "pos":
            variants.append((parts[0], int(parts[1]), parts[2], parts[3]))
    return variants


def _annotate_batch(batch: list[tuple[str, int, str, str]]) -> list[dict]:
    payload = {
        "variants": [f"{c} {p} . {r} {a}" for c, p, r, a in batch],
    }
    request = Request(
        ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=120) as response:  # noqa: S310 - fixed host
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        if len(batch) == 1:
            # one unannotatable variant (VEP rejects it) — skip honestly
            return []
        mid = len(batch) // 2
        time.sleep(1.0)
        return _annotate_batch(batch[:mid]) + _annotate_batch(batch[mid:])


def _pick_consequence(result: dict) -> dict:
    consequences = result.get("transcript_consequences") or []
    for transcript in consequences:
        if transcript.get("mane_select") or transcript.get("canonical"):
            return transcript
    return consequences[0] if consequences else {}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    variants = _read_variants(args.from_snapshot)
    print(f"annotating {len(variants)} variants via {ENDPOINT}")

    key_to_result: dict[tuple[str, int, str, str], dict] = {}
    for start in range(0, len(variants), BATCH):
        batch = variants[start : start + BATCH]
        results = _annotate_batch(batch)
        for entry in results:
            allele = entry.get("allele_string") or ""
            placed = entry.get("seq_region_name"), entry.get("start")
            # allele_string is "REF/ALT"; the input order matches our request
            id_string = entry.get("id") or ""
            parts = allele.split("/")
            if len(parts) != 2:
                continue
            ref, alt = parts[0].upper(), parts[1].upper()
            chrom, pos = str(placed[0]), int(placed[1])
            key = (chrom.removeprefix("chr"), pos, ref, alt)
            key_to_result[key] = entry
        print(f"  batch {start // BATCH + 1}: +{len(results)}")
        time.sleep(1.2)  # honour the Ensembl REST rate guidance

    rows: list[str] = []
    for chrom, pos, ref, alt in variants:
        entry = key_to_result.get((chrom, pos, ref, alt))
        if entry is None:
            continue
        consequence = _pick_consequence(entry)
        if not consequence:
            continue
        rows.append(
            "\t".join(
                (
                    chrom,
                    str(pos),
                    ref,
                    alt,
                    "&".join(consequence.get("consequence_terms") or ["."]),
                    consequence.get("amino_acids") or ".",
                    consequence.get("gene_id") or ".",
                    consequence.get("gene_symbol") or ".",
                    consequence.get("transcript_id") or ".",
                )
            )
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        handle.write("#source_url=https://rest.ensembl.org\n")
        handle.write(f"#fetched_at={datetime.now(UTC).isoformat()}\n")
        handle.write("#assembly=grch38\n")
        handle.write("#generator=build_vep_snapshot.py\n")
        handle.write("#service=ensembl-vep-rest (consequence subset)\n")
        handle.write(
            "chrom\tpos\tref\talt\tconsequence\tamino_acids\tgene_id\tgene_symbol\ttranscript_id\n"
        )
        for row in rows:
            handle.write(row + "\n")
    print(f"wrote {len(rows)} records to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
