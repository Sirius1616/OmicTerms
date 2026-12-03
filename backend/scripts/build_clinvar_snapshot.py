"""Build a ClinVar annotation snapshot (Story 67-A).

Converts a ClinVar GRCh38 VCF (``variant.vcf.gz`` from
https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/) into the compact TSV
snapshot the dossier loader reads:

    #source_url=...
    #fetched_at=...
    #assembly=grch38
    #generator=build_clinvar_snapshot.py
    chrom\tpos\tref\talt\trsid\tclinical_significance\tcondition\treview_status

Usage:
    python scripts/build_clinvar_snapshot.py clinvar.vcf.gz \
        --output ../data/annotations/clinvar/variant_summary.tsv

The snapshot's version is its sha256 — recorded in every dossier artifact,
so any result can be traced to the exact data it was built from.
"""

from __future__ import annotations

import argparse
import gzip
import sys
from datetime import UTC, datetime
from pathlib import Path

HEADER = "chrom\tpos\tref\talt\trsid\tclinical_significance\tcondition\treview_status"


def _info_value(info: str, key: str) -> str | None:
    for entry in info.split(";"):
        if entry.startswith(f"{key}="):
            value = entry[len(key) + 1 :]
            return value if value else None
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clinvar_vcf", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--source-url",
        default="https://ftp.ncbi.nlm.nih.gov/pub/clinvar/vcf_GRCh38/clinvar.vcf.gz",
    )
    args = parser.parse_args()

    raw = args.clinvar_vcf.read_bytes()
    if raw.startswith(b"\x1f\x8b"):
        raw = gzip.decompress(raw)
    text = raw.decode("utf-8", errors="replace")

    out_rows: list[str] = []
    seen_header = False
    contigs: set[str] = set()
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.startswith("#"):
            if line.startswith("#CHROM"):
                seen_header = True
            continue
        if not seen_header:
            print("VCF data rows appear before the #CHROM header", file=sys.stderr)
            return 1
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        chrom, pos, identifier, ref, alt_field = parts[:5]
        info = parts[7] if len(parts) > 7 else ""
        contigs.add(chrom.removeprefix("chr"))
        clnsig = _info_value(info, "CLNSIG")
        clndn = _info_value(info, "CLNDN")
        revstat = _info_value(info, "CLNREVSTAT")
        rsid = identifier if identifier.startswith("rs") else "."
        # One row per ALT; record-level ClinVar vocabulary applies to each.
        for alt in alt_field.split(","):
            if any(token in alt for token in ("<", "*", ".")) or not alt:
                continue
            out_rows.append(
                "\t".join(
                    (
                        chrom.removeprefix("chr"),
                        pos,
                        ref.upper(),
                        alt.upper(),
                        rsid,
                        clnsig or ".",
                        (clndn or ".").replace("\t", " "),
                        (revstat or ".").replace("\t", " "),
                    )
                )
            )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        handle.write(f"#source_url={args.source_url}\n")
        handle.write(f"#fetched_at={datetime.now(UTC).isoformat()}\n")
        handle.write("#assembly=grch38\n")
        handle.write("#generator=build_clinvar_snapshot.py\n")
        handle.write(f"#contigs={','.join(sorted(contigs))}\n")
        handle.write(HEADER + "\n")
        for row in out_rows:
            handle.write(row + "\n")
    print(f"wrote {len(out_rows)} records to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
