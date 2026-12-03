# Annotation snapshots (Story 67-A)

The variant-evidence dossier annotates variants from **cached, versioned
snapshot files** — never from live network queries. Each source reads a
single `.tsv` (optionally `.tsv.gz`) from its subdirectory:

- `clinvar/` — clinical significance per (chrom, pos, ref, alt)
- `gnomad/` — population frequencies per variant; the file's `#assembly=`
  header declares which assembly the frequencies belong to (cross-assembly
  comparison is refused outright)
- `vep/` — consequence / amino-acid / transcript-gene subset

Leading `#key=value` lines are metadata (`source_url`, `fetched_at`,
`assembly`, `generator`); the snapshot's **version is the sha256 of its
file bytes**, recorded in every dossier artifact.

## Shipping a source

`clinvar/variant_summary_hbb_demo.tsv` is a small real demo snapshot
(ClinVar GRCh38 release, HBB/chr11 region only) so a fresh deployment has
something honest to show. Regenerate or go production-scale with:

    cd backend
    python scripts/build_clinvar_snapshot.py /path/to/clinvar.vcf.gz \
        --output data/annotations/clinvar/variant_summary.tsv

For gnomAD and VEP the same pattern applies (see
`app/integration/repositories/annotations.py` for the exact columns). A
source with no snapshot reports `not_configured` — an honest gap, never a
guess.
