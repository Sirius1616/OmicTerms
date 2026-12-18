# Adapters & Registry

How OmicTerms's integration surface grows without breaking its promise of
traceability — three moving pieces, in read order: the **registry** (what is
claimed), the **pipeline** (what actually runs), and the **CI truth check**
(that the two agree).

## 1. Registry (Story 20)

The tool and format registry is the queryable source of truth for supported
and planned integration surface. Endpoints (both require a session, both are
paginated, both expose metadata only):

- `GET /api/v1/registry/tools?status=supported|planned|experimental`
- `GET /api/v1/registry/formats`

Rows are seeded from `backend/app/services/registry_seed.py`:

- the Alembic migration `v4b7d8e0f2h6` bulk-inserts the same rows at upgrade;
- the endpoints self-seed on first read in a fresh deployment (idempotent);
- a fresh SQLite CI run seeds via `seed_registry(session)`.

### Adding a row

1. append the row to `FORMATS` / `TOOLS` in `backend/app/services/registry_seed.py`;
2. ship it inside a new Alembic migration that creates/extends seed data
   (copy the bulk-insert pattern of `v4b7d8e0f2h6`);
3. run the backend suite — the truth-check test enforces that nothing is
   claimed as `supported` unless the pipeline can really exercise it.
   No code change is needed beyond the seed/migration itself.

### Status semantics

| Status | Meaning | Verification |
| --- | --- | --- |
| `supported` | A parser/dispatch path exists and is exercised by tests. | `test_registry_matches_extraction_reality` fails if a `supported` row claims a parser or extension the extraction pipeline does not handle. |
| `planned` / `experimental` | Visible promise only. | Rows must not fake capabilities: the test asserts planned rows carry no invented input formats or mapping ids. |

## 2. Pipeline ground truth (extractors today)

`backend/app/services/extraction.py` exposes the constants the registry is
checked against:

- `SUPPORTED_PARSER_IDS` — `pdf`, `image` (OCR), `docx` (also wrapped in
  ZIP), `email`, `text`, and the omics sniffers `vcf`, `bed`, `matrix`;
- `SUPPORTED_EXTENSIONS` — `.pdf .png .jpg .jpeg .docx .eml .zip .txt .tsv
  .csv .vcf .bed`.

Adding a parser means: implement it in `extract_text`, extend the constants,
extend the seed, and run the suite.

## 3. Adapter interface (Story 21)

`backend/app/integration/adapters/` is the extension point. One adapter,
`OmicsAdapter` (mapping id `extraction-pipeline:v1`), owns the text omics
family behind the adapter protocol (`sniff` → confidence in [0, 1],
`parse` → `MappedDataset`, `describe` → registry mapping id).

`omics_parser.parse_omics` keeps its legacy JSON structure
(`MappedDataset.source` is the same dict, byte-for-byte), which keeps
existing extraction/validation flows stable; new consumers go through the
API and get typed `records` plus metadata in the additive `__meta`
envelope inside `raw_extracted_json`:

```json
"__meta": {
  "adapter_id": "extraction-pipeline:v1",
  "parser_id": "matrix",
  "parser_version": "1.0",
  "dataset_kind": "expression"
}
```

Validators read `__meta` as metadata and keep parsing files as their own
surface (format bytes stay the primary source — the envelope is optional
colour, never required).

### Mapping table — OmicsAdapter (`extraction-pipeline:v1`)

Records are capped (`RECORD_CAP = 100` rows; 1000 variants) — large files
keep their totals in `source`, previews live in `records`. Nothing is
coerced and nothing is dropped silently: every unmapped value remains
verbatim in `raw`.

| Family | Source column | Internal field | Mapping note |
| --- | --- | --- | --- |
| VCF | `CHROM` | `VariantRecord.chrom` | 1-based pos documented in `coordinate_meta` |
| VCF | `POS` | `VariantRecord.pos` | `int | None`; invalid stays `None`, raw keeps the text |
| VCF | `ID` | `IdentifierNamespace` | rule-ordered namespace detection |
| VCF | `REF`/`ALT` | `VariantRecord.ref`/`.alt` | string-verbatim |
| VCF | `FORMAT`, sample columns, `INFO`, `QUAL`, `FILTER` | — (raw only) | **unmapped by design**: format-additive consumers (Story 25) will add explicit mappings |
| BED | col 1 | `IntervalRecord.chrom` | 0-based half-open documented |
| BED | col 2/3 | `start`/`end` | ints (parser guarantees) |
| BED | col 4-6 | — (raw only) | name/score/strand unmapped |
| Matrix | col 1 | `identifier` + `IdentifierNamespace` | `cpg_probe` → methylation kind, otherwise `expression` |
| Matrix | col ≥2 | `values[sample_id]` | string-verbatim; numeric coercion is a consumer decision |

`Identifiers` are never fabricated: unmatched tokens report `unknown` with
the rule trace in `evidence`. Registering a new adapter is one
`register_adapter(...)` call — no core code changes (AC4 tests in
`tests/unit/test_adapters.py`).

## 4. Public repository import execution (Story 66)

Public data enters through `POST /api/v1/imports/` — one repository, one
accession, an optional owned project/experiment target. Only **GEO is
executable today**; ena/sra/pride are accepted values in the data model but
the endpoint answers `422 "planned but not yet supported"` — the registry's
honest-status rule applies to imports too.

Flow (mirrors the analysis-run pattern from Story 22/25):

1. the route validates repo/accession/ownership, creates the
   `RepositoryImport` record plus its first pending `ImportJob`, and
   schedules `_execute_queued_import` via BackgroundTasks (in-process,
   own `Session(crud.engine)`);
2. `app/integration/repositories/geo.py::execute_geo_import` claims the job
   (CAS on pending), fetches the series matrix and one processed
   supplementary file over HTTPS from `ftp.ncbi.nlm.nih.gov` with a local
   rate cap (3 req/s), 30 s connect / 120 s read timeouts, and a size cap
   of `min(UPLOAD_MAX_SIZE, 20 MB)`;
3. the series is mapped into Project → Experiment → Samples (GSM accessions
   become sample names; a chosen experiment is reused, otherwise the
   project is auto-created), the file is stored with its sha256, and the
   resolved `project_id` / `experiment_id` / `document_id` are written back
   onto the import record;
4. provenance records `import.origin` plus a `import.succeeded` /
   `import.failed` event; failures set the job's `last_error` and the
   import lands in an honest terminal state (`failed`), never left pending.

Nothing is invented: series metadata is stored verbatim in
`metadata_json`, the fetched file is data with provenance (not a finding),
and unit tests run against recorded real-response fixtures (pilot
GSE100001). The live path is gated behind `OMICTERMS_LIVE_GEO=1`.

## 5. Region consensus reconstruction (Story 68)

Consensus runs execute through the same analysis-run pattern as imports:
tool `variant-consensus`, adapter `reference:ucsc:v1`, artifact kind
`consensus_sequence`, no DB migration. The reference sequence comes from the
UCSC Genome Browser `getData/sequence` API for `hg38`/`hg19` (configured
host only, validated parameters, 50,000 bp region cap) behind a
content-addressed cache whose hits are re-verified (coordinates, length,
sequence sha256) before use, a shared rate limiter, and one transient
retry. The artifact payload is deterministic — retrieval facts
(`fetched_at`, `cache_hit`) live in the run's `runtime_info`, never in the
hashed payload — and every non-applied variant carries a machine-readable
skip reason. The full rule set (coordinates, sample/het modes, FILTER
policy, allele/GT validation, skip-reason table, region suggestions,
chemistry limits, FASTA/manifest export, limitations) is in
[`docs/consensus-rules.md`](consensus-rules.md). Story 68-E (methylation
drift overlay) and gene-name region lookup are explicitly deferred.
