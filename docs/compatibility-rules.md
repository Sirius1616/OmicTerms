# Compatibility rules (Story 23)

The compatibility checker answers one question deterministically: **can these
two datasets be compared or combined?** It is a pre-flight — it runs before
you link datasets in the evidence graph or feed them into an analysis, and it
is fully offline: the only inputs are database rows (dataset metadata, sample
linkage, stored extraction previews, prior cross-file runs) and the rule
table below. No network calls, ever.

The service lives in `backend/app/services/compatibility.py`; the endpoint is
`GET /api/v1/experiments/{experiment_id}/compatibility?targets=<doc-id>,<doc-id>`.

## Report structure

Each report covers one dataset pair and carries a **verdict** plus a list of
**checks**. Every check has:

| Field | Meaning |
| --- | --- |
| `check` | which check ran (see table below) |
| `code` | the issue code — reused from the [Story 18 catalogue](validation-codes.md) where the semantics match |
| `severity` | `info` · `warning` · `error` · `skipped` |
| `result` | the outcome, e.g. `match`, `mismatch`, `undeclared`, `cannot determine`, `not applicable` |
| `detail` | what was compared and what was found |
| `remediation` | static, actionable next step (present on every failure) |
| `provenance` | which validator or data source produced the finding |

### Verdict logic

- any `error` → **incompatible**
- any `warning`, or any check that *could not run* (`cannot determine`,
  `undeclared`) → **review-required**
- otherwise → **compatible**

A check that *does not apply* (e.g. coordinate systems for expression
matrices) is neutral. A check that *could not run* is never a pass — the
report refuses to answer when declarations are missing, and says so.

## The checks

| Check | Code | Source of truth | Outcomes |
| --- | --- | --- | --- |
| `data_type_pair` | `COMPAT-PAIR-001` | rule table below | comparable · not comparable · cannot determine |
| `assembly` | `CROSS-ASSEMBLY-001` | `DatasetMetadata.genome_assembly` | match · mismatch (error) · undeclared (warning) |
| `coordinate_system` | `COMPAT-COORD-001` | `DatasetMetadata.coordinate_system` | match · mismatch (warning) · undeclared (warning) · not applicable |
| `identifier_namespace` | `CROSS-ID-NS-001` | stored extraction preview (Story 21 adapter namespace detection) | match · mismatch (warning) · cannot determine |
| `sample_overlap` | `COMPAT-SAMPLE-001` | document → sample linkage | shared sample · different samples |
| `prior_cross_file` | `CROSS-*` (as flagged) | prior experiment cross-file validation runs (Story 18) | prior findings (warning) — only present when unresolved CROSS-* issues exist |

## Data-type comparability matrix

The rule table. Keys are symmetric — `A + B` equals `B + A`. Any pair not
listed is **not comparable** by defensive default.

| Pair | Comparable? | Basis |
| --- | --- | --- |
| variants + variants | yes | same omics layer — co-variant comparison (genotypes, intensity) |
| expression + expression | yes | same omics layer — co-expression analysis |
| methylation + methylation | yes | same omics layer — beta-value comparison |
| peaks + peaks | yes | same omics layer — peak overlap |
| expression + methylation | yes | gene-level integration — correlate methylation with expression |
| variants + expression | join only | joinable via sample overlap only |
| variants + methylation | join only | joinable via sample overlap only |
| variants + peaks | join only | joinable via sample overlap only |
| expression + peaks | join only | joinable via sample overlap only |
| methylation + peaks | join only | joinable via sample overlap only |
| document + *(anything)* | — | cannot determine — unclassified files carry no omics layer |

"Joinable via sample overlap only" means there is no built-in feature-space
mapping between the two layers; the only honest join key is the shared
sample.

## Genome assembly handling

Assemblies are compared after lowercase normalization and alias mapping:

| UCSC alias | Treated as |
| --- | --- |
| `hg19` | `grch37` |
| `hg38` | `grch38` |
| `hg18` | `ncbi36` |
| `hg17` | `ncbi35` |

Aliases unify *naming*, never *content*: `hg19` and `GRCh37` are the same
assembly, but `hg19` and `GRCh38` remain a hard error with the remediation
*"Harmonize the genome assemblies (lift both to the same build) or keep the
analyses separate."*

An undeclared assembly produces a **warning**, never a pass: mixing
assemblies silently corrupts joint analyses, so the comparison is reported as
skipped with remediation to declare the assembly in dataset metadata.

## Identifier namespaces

The namespace is detected from the stored extraction preview (Story 21
adapter): the VCF `ID` column for variant calls, the first column for
expression/methylation matrices. BED peaks carry no identifier column and are
reported as not applicable. For matrix pairs sharing a namespace, the report
also includes the preview identifier overlap percentage. Namespace mismatches
produce a warning with remediation to map both datasets to a shared
identifier space before joining.

## Provenance

Every check names its source (AC 4): `dataset metadata (DatasetMetadata)`,
`compatibility rule table v1`, `extracted content preview (Story 21 adapter)`,
`document sample linkage`, or `cross-file validation runs (Story 18)`. A
consumer can always trace *why* the checker said what it said.
