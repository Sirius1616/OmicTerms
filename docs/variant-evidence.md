# Variant evidence (Story 67)

Research annotation only. Never diagnosis, never an ACMG final
classification. Every score is shown individually with its source;
disagreement is reported, never averaged into a combined score.
Missing data is explicit `unavailable` / `not_applicable`, never
zero and never interpolated. Only variant coordinates/alleles leave
the server.

## 67-B predictor panel

Fetched per variant via Ensembl VEP REST (release stamped in the
annotation response; retrieval time stamped). In-process cache keyed
by assembly + coordinates + alleles. CI runs offline against
fixtures in `backend/tests/unit/test_vep.py`.

| Predictor | Shown | Direction thresholds (documented, heuristic) | Licence |
|---|---|---|---|
| CADD | PHRED + raw | PHRED ≥ 20 deleterious-direction (top 1%); < 10 benign-direction; else indeterminate | Non-commercial use via Ensembl VEP; commercial use needs a University of Washington licence |
| REVEL | 0–1 score, missense only | ≥ 0.5 deleterious-direction; < 0.5 benign-direction | Non-commercial use via Ensembl VEP |
| AlphaMissense | score + class, missense only | Source class likely_pathogenic / likely_benign / ambiguous | CC BY 4.0 (DeepMind via Ensembl VEP) |
| ESM | explicit unavailable | — | No open per-variant API available to this workspace; not estimated |
| SpliceAI | DS_AG/AL/DG/DL + positions, max Δ | max Δ ≥ 0.5 splice-direction; < 0.2 no-splice-direction; else indeterminate. Labelled heuristic | Non-commercial use via Ensembl VEP (Illumina); precomputed scores academic/not-for-profit |

Agreement summary counts deleterious-direction / benign-direction /
indeterminate / unavailable-or-not-applicable across CADD, REVEL and
AlphaMissense, and flags concordant vs discordant. SpliceAI is
reported separately (splicing is a different claim). There is no
combined, consensus, or weighted score anywhere in artifact or UI.

Licence boundary: CADD/REVEL/SpliceAI scores are fetched per variant
for research annotation and are not redistributed as a dataset.
Commercial deployment must obtain the relevant licences first —
tracked for the 67-G licensing audit.

## Scientific review (67-B)

Review notes recorded with the 67-B PR: thresholds above are the
commonly published heuristic cut-offs (CADD PHRED 20 ≈ top 1%,
REVEL 0.5 midpoint, SpliceAI Δ 0.5/0.2 high/low recall bands,
AlphaMissense source classes); directions are labelled
computational evidence only; ESM absence is a named gap. Owner
scientific sign-off is recorded on issue #89 before the issue is
closed.

## 67-C protein domain and structure

Missense variants map via Ensembl VEP (MANE transcript protein
position + UniProt accession, `uniprot=1`) to UniProt features
overlapping the changed residue (domains, DNA-binding/zinc-finger/
repeat/coiled-coil/motif, active/binding sites, PTMs) and AlphaFold
DB per-residue pLDDT with published bands (≥90 very high, 70–90
confident, 50–70 low, <50 very low). The VEP reference amino acid
must match the UniProt sequence at that residue or feature overlap
is withheld with a warning (isoform numbering guard). PDB
cross-reference count/examples attached. Link-out only: no embedded
3D viewer, no live structure prediction, no binding-affinity claims.
Non-missense variants are explicit `not_applicable`. UniProt and
AlphaFold DB are both CC BY 4.0; responses carry retrieval stamps
and sha256 of the fetched payload; in-process cache by accession;
CI offline against fixtures in
`backend/tests/unit/test_protein_evidence.py`. Wizard integration:
domain overlap is a Sage argument citing UniProt; pLDDT < 70 is a
Skeptic caveat on structural arguments; non-missense adds no bullet.

## Scientific review (67-C)

Review notes recorded with the 67-C PR: residue mapping is exact
(VEP MANE protein position, sequence-match guard), feature types are
restricted to functionally annotated classes (Chain, secondary
structure, natural-variant and interaction-region features excluded
to avoid noise/clinical borrowing), pLDDT is labelled predicted
confidence not measured structure. Owner scientific sign-off is
recorded on issue #90 before the issue is closed.
