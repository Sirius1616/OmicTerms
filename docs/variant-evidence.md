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

## 67-D transcriptomics (GTEx + own RNA-seq)

Gene-level expression context for the VEP-annotated gene. GTEx Portal
API, dataset `gtex_v8` (GRCh38, GENCODE v26): median TPM by tissue,
top-5 tissues, range and median-of-medians, retrieval stamp and
sha256 of the fetched rows; in-process cache by gene symbol; only
the gene symbol leaves the server. GTEx summary data is open-access;
cite the GTEx Consortium. GRCh37 variants are refused GTEx context
(cross-assembly, never silent). Non-coding variants still receive
gene-level context when a gene is annotated; no gene is explicit
`not_applicable`. Own RNA-seq: expression documents in the same
project, exact gene-symbol or Ensembl gene-ID (version-stripped)
row match behind a compatibility gate — a declared assembly
conflicting with the variant assembly refuses that document;
identifier namespace recorded; values shown as uploaded with unit
undeclared and never compared against GTEx TPM. No expression
document / no gene row is an explicit gap. Splicing evidence is
explicitly refused: gene-level counts cannot measure splicing and
no exon/junction-level data is held. No eQTL or expression→disease
claims. Wizard integration: GTEx presence is a Skeptic context
caveat (expression alone does not establish impact; no
relevant-tissue claim without phenotype), absence is a named gap;
expression never becomes a Sage impact argument. CI offline
against fixtures in
`backend/tests/unit/test_transcriptomics_evidence.py`.

## Scientific review (67-D)

Review notes recorded with the 67-D PR: GTEx medians are
population tissue summaries, not sample measurements; own-data
units are undeclared so no cross-source numeric comparison is
made; splicing refusal is typed and explicit. Owner scientific
sign-off is recorded on issue #91 before the issue is closed.

## 67-E literature retrieval (LitVar 2 + PubMed) — non-LLM slice

Exact-variant literature presence only: LitVar 2 record accepted
only when gene, `p.<short>` name AND genomic position all match the
variant (position mismatch is a typed refusal); PubMed exact count
requires gene + variant term (short/long protein change or cDNA
HGVS) in title/abstract, with top-5 citation metadata (title,
authors, journal, year, PMID link) and the exact query shown.
Gene-level PubMed counts are reported separately, labelled context
only, and never presented as variant evidence. No abstract text is
reproduced; article copyright remains with publishers/authors.
**AI gate:** papers are listed, not read or summarised —
summarisation and claim extraction remain gated by AI-infra stories
#58/#62/#63 and are labelled as such in the UI. Wizard integration:
literature presence is a Skeptic context caveat plus a named
"not read/summarised" gap and a read-the-papers next step; absence
is a named gap; literature never becomes a Sage impact argument.
NCBI calls are rate-limited (0.36 s serialised) and cached
in-process; retrieval stamps + sha256 recorded. CI offline against
fixtures in `backend/tests/unit/test_literature_evidence.py`.
Owner scientific sign-off is recorded on issue #92 before the
issue is closed; the gated AI remainder stays open.

## 67-F evidence synthesis: conflict & knowledge-gap engine

Deterministic rule table **`67f-rules-1`**
(`frontend/src/components/Documents/evidenceSynthesis.ts`), rendered
in the Variant Wizard panel and exportable as a JSON dossier with
source stamps + rule-table version. Report integration
(Stories 35/36/39) consumes the dossier shape later. No confidence
percentage, no combined/weighted score, no verdict, no
classification. Counts are inventory, not a score.

Item classification (`primary | supporting | contradicting |
inconclusive`, FindingEvidence role semantics + inconclusive for
context/uncertainty): coding consequence and ClinVar
pathogenic/benign assertions are primary/contradicting anchors;
rarity (AF < 0.01%), deleterious-direction predictors and UniProt
feature overlap are supporting; common frequency (AF ≥ 1%),
benign-direction predictors, non-coding consequence and no-feature
overlap are contradicting; VUS, intermediate frequency, expression
context and literature presence are inconclusive (context, never
impact).

Completeness matrix per category — consequence, population,
clinical, predictors, protein, expression, literature, functional,
segregation — each `fetched | missing | unavailable |
not_applicable` with detail + source. Functional and segregation
are always `missing` in this workspace (nothing held); protein is
`not_applicable` for non-missense; unavailable is a fetch state,
never presented as absence.

Conflict rules (each fires independently, cited, never resolved by
the engine): ClinVar conflicting interpretations; predictor
discordance (≥1 deleterious- and ≥1 benign-direction); common
frequency (AF ≥ 1%) vs pathogenic assertion; very-rare coding
allele vs benign assertion; UniProt domain overlap vs benign
assertion; pathogenic assertion with no exact-variant literature;
non-coding consequence vs pathogenic assertion; HIGH-impact
consequence vs benign assertion; unanimous predictors vs opposite
ClinVar assertion (both directions); SpliceAI splice-direction
without a VEP splice term; domain claim where AlphaFold pLDDT
< 50. Honest empty state: "No conflicts detected among the fetched
sources" — absence of conflict is not proof of impact.

Next-evidence prioritisation is deterministic rank order, not a
score: resolve conflicts first, retry unavailable categories, fill
missing clinical/literature, read listed literature, then
functional, then segregation. Rule changes are code-reviewed and
tested (`frontend/tests/evidence-synthesis.spec.ts`, incl.
synthetic conflict fixtures, R175H zero-conflict and intron
negative control); bumping rules requires a new rule-table
version. Owner scientific sign-off is recorded on issue #93
before the issue is closed.

## 67-G licensing audit & scientific review (2026-12-18)

Audit of every external source used by Story 67 (plus UCSC reference
sequence used by consensus). "Fetched per variant" = coordinates/
alleles/gene symbol only leave the server; responses are cached
in-process, stamped with source + retrieval time (+ release/sha256
where the source provides it), and never redistributed as a dataset.
CI is offline against recorded fixtures for every source.

| Source | Use in OmicTerms | Licence / terms | Attribution | Redistribution | Commercial use |
|---|---|---|---|---|---|
| Ensembl VEP REST | Consequence, HGVS, MANE, predictor passthrough | Ensembl data open; REST fair-use | Cite Ensembl | Per-variant results with stamp; no bulk mirroring | OK for Ensembl's own data; plugin scores below carry own terms |
| ClinVar (NCBI E-utilities) | Exact-allele assertions, stars | Public domain (US govt); NCBI rate limits honoured (0.36 s serialised) | Cite ClinVar/NCBI | Assertions shown with accession + stamp | OK |
| gnomAD | Genome/exome AF/AC/AN, popmax | CC0 (summary data) | Cite gnomAD Consortium | Per-variant values with stamp | OK |
| AlphaMissense (via VEP) | Missense score/class | CC BY 4.0 | DeepMind/AlphaMissense + Ensembl | Score shown, dataset not bundled/redistributed | OK with attribution |
| CADD (via VEP) | PHRED/raw | **Non-commercial** via Ensembl; commercial needs University of Washington licence | Cite CADD | Per-variant display only | **BLOCKER — licence required before commercial deployment** |
| REVEL (via VEP) | Missense score | **Non-commercial** via Ensembl | Cite REVEL | Per-variant display only | **BLOCKER — licence required before commercial deployment** |
| SpliceAI (via VEP) | Δ scores | **Non-commercial** (Illumina); precomputed scores academic/not-for-profit | Cite SpliceAI/Illumina | Per-variant display only; SpliceAI field never requested from gnomAD | **BLOCKER — licence required before commercial deployment** |
| ESM | Explicit `unavailable` | No open per-variant API available to this workspace | — | Nothing fetched or estimated | N/A until a licensed/open route exists |
| UniProt | Residue features, sequence guard | CC BY 4.0 | Cite UniProt Consortium | Features shown with accession + stamp | OK with attribution |
| AlphaFold DB | Per-residue pLDDT, link-out | CC BY 4.0 | Cite AlphaFold DB/DeepMind/EMBL-EBI | pLDDT shown; no structure files redistributed, no embedded viewer | OK with attribution |
| GTEx Portal API | Median TPM by tissue (gtex_v8) | Open-access summary data; cite GTEx Consortium; individual-level data (dbGaP) never touched | Cite GTEx Consortium | Summary medians with stamp | OK for summary data as used |
| LitVar 2 / PubMed (NCBI) | Exact-variant literature presence, citation metadata | NCBI public; article copyright stays with publishers/authors | Cite LitVar/PubMed; PMID links | Metadata + links only; **no abstract text reproduced** | OK as used; full-text reuse would need publisher rights |
| UCSC Genome Browser | Reference sequence for consensus regions | Free for academic/research; commercial use requires UCSC licence | Cite UCSC Genome Browser | Region sequence in user artifacts with provenance stamp | **BLOCKER to confirm — commercial deployment should obtain UCSC licence or switch reference source** |

### Commercial-use blockers (owner decision required)

1. **CADD, REVEL, SpliceAI** — non-commercial terms via Ensembl VEP.
   Before any paid/commercial deployment: obtain licences, or gate
   these three predictors off in commercial builds (AlphaMissense
   CC BY 4.0 remains). Current deployment is research annotation.
2. **UCSC reference sequence** — confirm commercial licence or move
   to an openly licensed reference source before commercial use.
3. Everything else above is usable commercially as currently used,
   with attribution preserved in UI stamps and exports.

### Scientific limitations review

- Predictor thresholds (CADD PHRED 20/10, REVEL 0.5, SpliceAI
  Δ 0.5/0.2, AlphaMissense source classes) are published heuristics,
  labelled computational evidence only — not calibrated probabilities,
  not ACMG criteria, never combined.
- Population rarity (AF < 0.01% supporting, ≥ 1% contradicting) is a
  heuristic band; absence from gnomAD is `not_observed`, never AF 0.
- ClinVar assertions are shown exact-allele only with review stars;
  conflicting interpretations are surfaced, never resolved here.
- pLDDT is predicted-structure confidence, not measured structure;
  domain overlap requires the UniProt sequence-match guard.
- GTEx medians are population tissue summaries; own RNA-seq units
  are undeclared and never numerically compared with GTEx TPM;
  gene-level counts are refused as splicing evidence.
- Literature is presence/metadata only — papers are not read or
  summarised (AI gate #58/#62/#63); presence is never impact evidence.
- Functional and segregation evidence are always `missing` in this
  workspace; the synthesis engine names them as gaps rather than
  implying completeness. No phenotype is held, so no
  phenotype-specificity claim is made anywhere.
- Synthesis counts are inventory, not a score; conflicts are listed
  with citations and never auto-resolved; rule table `67f-rules-1`
  changes require a version bump + tests.

### Research-only boundary

OmicTerms variant evidence is research annotation only: never
diagnosis, never an ACMG final classification, no combined score,
no confidence percentage, no verdict. Verified by grep over
`frontend/src` 2026-12-18: every "combined score" / "confidence %"
mention is an explicit negation in UI copy; "clinical" appears only
as the ClinVar evidence category label and research-only disclaimers.

### Owner sign-off checklist (John — not signed off by agent)

- [ ] #89 67-B predictor thresholds + non-commercial flag accepted
- [ ] #90 67-C protein feature scope + pLDDT bands accepted
- [ ] #91 67-D GTEx/own-RNA-seq semantics + splicing refusal accepted
- [ ] #92 67-E literature presence-only + AI gate accepted
- [ ] #93 67-F rule table `67f-rules-1` + conflict semantics accepted
- [ ] #94 67-G licensing table + commercial blockers above accepted
- [ ] Commercial decision: licence CADD/REVEL/SpliceAI + UCSC, or gate off
- [ ] Epic #87 closure after above (remains open until sign-off)
