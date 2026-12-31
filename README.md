# OmicTerms

[![CI](https://github.com/Sirius1616/OmicTerms/actions/workflows/ci.yml/badge.svg)](https://github.com/Sirius1616/OmicTerms/actions/workflows/ci.yml)

**Findings your data can stand behind.**

OmicTerms is a provenance-first multi-omics research workspace that takes the files real science produces — variant calls, expression matrices, methylation tables, peak calls — and makes them readable, checkable, connected, and computable. Every dataset keeps its provenance, every claim must cite its evidence, every number comes from a deterministic run you can audit, and nothing is presented as validated unless a deterministic check says so.

**Live:** [omicterms.online](https://omicterms.online) · **Demo:** [walkthrough video](https://omicterms.online/demo-walkthrough-2026-12-18.mp4)

Originally built to support research into **epigenomic drift** — how the genome's regulatory state shifts over time in cancer and neurodegeneration.

---

## Why this matters

Sequencing data is cheap to produce and hard to trust: files arrive in incompatible formats and assemblies, validation is skipped, and findings get separated from the evidence behind them. OmicTerms keeps the chain intact — import, validate, analyse, and cite — so a result can always be traced back to the exact data, checks, and sources that produced it.

---

## What OmicTerms does today

The workspace is real end to end: raw upload or public import → extraction → validation → compatibility pre-flight → analysis → findings → evidence graph.

### Data & workspace

- **Full authentication** — registration, JWT login, profile management, password reset via email, admin user management; every resource is ownership-checked (cross-user access returns 404, never leaks existence)
- **Research hierarchy** — Project → Experiment → Sample → Document with cascade deletes and a full project-tree endpoint
- **Document upload with real integrity checks** — magic-byte sniffing (PDF/PNG/JPEG/ZIP), a 10 MiB size cap, and SHA-256 checksums computed at upload, so a renamed `bomb.exe` cannot masquerade as a PDF and every dataset stays verifiable later
- **Extraction pipeline** — PDF (`pypdf`), OCR (`pytesseract`), DOCX, EML, structured omics text, and **gzip-wrapped tabular data** (e.g. GEO supplementary files), running as durable background jobs with retries, stale-job recovery, and admin job statistics; gzip files route by their inner extension so FPKM/count matrices parse as machine-readable structures, not garbage text
- **Public repository import** — a live-verified **GEO adapter** driven from the **Integrations → Import** tab: paste an accession (client-side `GSE\d+` validation), optionally target an existing project/experiment, and the server fetches the series matrix and one processed file over HTTPS with a rate cap, size cap, and checksums; the file runs the *same* extraction pipeline as manual uploads, and the import record deep-links to the resulting document. Failures land in honest terminal states with actionable errors — never an eternal spinner. Non-GEO repos (ENA/SRA/PRIDE) return `422 not yet supported` rather than faking a queue ([import execution flow](docs/adapters.md))

### Trust & validation

- **Validation engine** — per-format validators for VCF, BED, and expression/methylation matrices, plus cross-file checks at experiment scope (assembly mismatch, sample-name conflicts). Results are versioned history: revalidating appends runs, never rewrites them ([issue code catalogue](docs/validation-codes.md))
- **Dataset metadata** — genome assembly, coordinate system, source tool; declared metadata unlocks assembly-dependent checks
- **Format validators scoped by type** — a VCF is never judged by the BED validator; files with a known type never trip another format's heuristics
- **Dataset compatibility pre-flight** — a deterministic pairwise checker (10-row data-type matrix) that says whether two documents can be combined *before* you compute: assembly aliases (hg19 ≙ GRCh37), coordinate checks, identifier-namespace matching from extraction previews, sample overlap, and prior cross-validation findings — each incompatible pair ships with a concrete remediation ([rule table](docs/compatibility-rules.md))
- **Tool & format registry** — a queryable source of truth for what is `supported` (CI-checked against the actual extraction pipeline) versus `planned` — visible promises that never fake capabilities

### Analysis (deterministic compute)

- **Differential expression** — Welch's t-test (unequal variances) + Benjamini-Hochberg FDR, verified against hand-computed examples; `log2fc = log2((mean_b+1)/(mean_a+1))` with the pseudocount policy documented
- **PCA (SVD)** — feature-centred singular value decomposition with explained-variance ratios; no sklearn, no pandas
- **Honest guardrails** — matrix parse caps (100 samples / 20 000 features), NaN and zero-variance exclusion policies reported in the run summary, and under-sized inputs fail with the *reason*, not a crash
- **Artifact provenance** — results are content-addressed and sha256-chained (input document sha256 → artifact sha256), downloadable and verifiable client-side; runs execute in-process through the same compare-and-set lifecycle as extraction
- **Analysis Tools UI** — pick experiment → type → matrix document → groups JSON; live runs table with status polling, top-ranked results table, PCA coordinates, and artifact checksums
- **Region consensus reconstruction** — apply a VCF's calls (per selected sample, het sites as ALT/IUPAC/masked-N) onto the UCSC reference for a region up to 50 kb, with an aligned reference-vs-consensus diff, applied/skipped tables where every skip carries a machine-readable reason, run history per document, FASTA + provenance-manifest export, and attach-as-finding-evidence; deterministic, content-addressed artifacts ([rule book](docs/consensus-rules.md))

### Claims & evidence

- **Findings** — research claims that must cite their material. Publishing requires at least one **primary** evidence reference (server-enforced); validation states are set only by deterministic checks — no caller, human or AI, can declare a claim validated by hand; contradicting evidence blocks auto-validation; published claims are versioned history, **retracted rather than erased**
- **Evidence graph** — typed nodes (omics layers, samples, runs, findings) auto-materialised from real foreign keys, rendered as an interactive five-stage map with filters, an inspector with checksum provenance, and an accessible table-view alternative
- **Append-only provenance log** — every meaningful mutation is journaled with request-id correlation and surfaced as activity timelines on the dashboard and project pages
- **Analysis run records** — the provenance backbone for compute: tool identity and SHA-256 input/output references, with a compare-and-set status lifecycle

### Variant interpretation & evidence

Research annotation only — never diagnosis, never an ACMG final classification. Every score is shown individually with its source and retrieval stamp; disagreement is reported, never averaged into a combined score, and missing data is explicit `unavailable` / `not_applicable`, never zero. Only variant coordinates/alleles leave the server ([rule book](docs/variant-evidence.md)).

- **Base-pair explorer & what-if mode** — inspect any base pair and its hydrogen bonds across the helix, sequence, and applied-variant table; change a base hypothetically and watch bonding, consequence, and evidence update, then revert in one click — nothing is saved until applied
- **Transcript consequence** — Ensembl VEP annotation (release-pinned and cached, MANE transcript preferred) with protein consequence for coding variants and truthful 5′UTR/intron calls for non-coding ones
- **Evidence badges** — ClinVar significance, gnomAD population frequency (absence means not observed, never AF 0), and AlphaMissense pathogenicity, matched to the exact allele and degrading independently when a source is unavailable
- **Predictor panel** — CADD, REVEL, and SpliceAI shown side by side with documented direction thresholds and an agreement summary; no combined score (CADD/REVEL/SpliceAI are non-commercial via VEP — commercial deployment needs the relevant licences first)
- **Protein, expression & literature context** — UniProt domain/feature overlap with an isoform-numbering guard, AlphaFold per-residue pLDDT, GTEx tissue expression, and exact-variant LitVar/PubMed retrieval with gene-level counts labelled context-only
- **The Variant Wizard** — a deterministic Sage-vs-Skeptic evidence debate: every claim cited to stamped evidence, dissent and gaps recorded, no verdict invented (rule-based today; no LLM is wired in yet)

### Search & everyday UX

- **Global search** — debounced server-side document search plus client-side project filtering from any authenticated page
- **Integrations hub** — one page for the registry (supported vs planned), the compatibility pre-flight, and repository imports
- **Notifications & contextual help** — session-scoped upload notifications and per-route help topics; no fake system notifications, ever
- **Link previews** — Open Graph/Twitter card tags and a branded 1200×630 image, so shared links render properly on LinkedIn and WhatsApp

---

## In progress

Tracked as [GitHub issues](https://github.com/Sirius1616/OmicTerms/issues):

- Visualization layer — server-generated plots, interactive charts, and richer 3D structure views over analysis results
- Variant annotation extensions — QC tracks and mutation signatures (consequence, evidence badges, predictor panel, protein/expression/literature context, and the Variant Wizard are already live; see above)
- Reports — structured, evidence-cited documents with deterministic consistency gates and export
- AI explanation and Q&A layer — the UI surface exists; the backend LLM service is not wired yet, and the Variant Wizard remains deterministic until it is
- OmicTerms Academy — a guided learning area
- Public-data adapters beyond GEO (ENA, SRA, PRIDE)

---

## Architecture

```
┌────────────────────────────────────────────────────────────┐
│  Frontend (nginx + React SPA)                              │
│  TanStack Router/Query · Tailwind v4 · @xyflow/react       │
│  semantic design tokens · colour-literal CI rule           │
└──────────────/api (relative, same-origin) ─────────────────┘
                          │
┌────────────────────────────────────────────────────────────┐
│  Backend (FastAPI)                                         │
│  auth · hierarchy · documents · extraction jobs            │
│  validation engine · findings · provenance log             │
│  evidence graph · analysis (Welch/BH/PCA) · artifacts      │
│  compatibility checker · registry · GEO import adapter     │
│  deterministic claim checks                                │
└────────────────────── SQLModel ────────────────────────────┘
                          │
┌────────────────────────────────────────────────────────────┐
│  PostgreSQL (16 migrations, forward + downgrade tested)    │
└────────────────────────────────────────────────────────────┘
```

**Backend** (`backend/`)

- Python 3.14, FastAPI, SQLModel, Alembic, PostgreSQL (`psycopg`)
- Pydantic Settings (supports a single Railway-style `DATABASE_URL` or discrete fields), PyJWT, Argon2/Bcrypt via `pwdlib`
- Email delivery via the `emails` library with Jinja2 templates; Sentry for error tracking
- `pypdf`, `pytesseract`/Pillow, `python-docx` for extraction; stdlib-only omics sniffers behind an adapter interface ([mapping table](docs/adapters.md)); `numpy`/`scipy` for the statistics the app actually runs (exact Welch p-values, SVD) ([import execution flow](docs/adapters.md))
- pytest (unit + integration suites), ruff, mypy

**Frontend** (`frontend/`)

- Vite 8 + React 19 + TypeScript, TanStack Router (file-based) + TanStack Query
- Tailwind CSS v4 with shadcn/ui and an enforced semantic design-token system — a CI job fails on any raw colour literal
- Evidence graph via `@xyflow/react` + dagre (with a virtualised fallback for large graphs); api client generated from the OpenAPI schema (`openapi-ts`)
- Playwright end-to-end suite; Biome for lint/format

**Infrastructure**

- Docker Compose for local runs; Railway-ready (three services from one repo — [deployment guide](docs/deploy-railway.md)); live at [omicterms.online](https://omicterms.online)
- CI on every push/PR: frontend (Biome + tsc + build), a colour-literal rule, backend (ruff + mypy + tests against Postgres + migration up/down/up check)

---

## Getting started

### Prerequisites

- Python 3.14+ and [uv](https://docs.astral.sh/uv/)
- PostgreSQL
- Node.js 22 (frontend is npm-based)

### Option 1 — Docker Compose

```bash
docker compose up --build
```

Starts PostgreSQL, the backend (migrations + superuser seed run automatically), and the frontend behind nginx. The app is on `http://localhost`.

### Option 2 — manual

**Backend**

```bash
cd backend
uv sync
```

Create `backend/.env` (see `app/core/config.py` for every setting). Minimum:

```env
DATABASE_HOST=localhost
DATABASE_PORT=5432
DATABASE_USERNAME=postgres
DATABASE_PASSWORD=postgres
DATABASE_NAME=omicterms
SECRET_KEY=change-me-to-a-long-random-string
FIRST_SUPERUSER=admin@example.com
FIRST_SUPERUSER_PASSWORD=change-me
```

Apply migrations, seed the superuser, start the API:

```bash
uv run alembic upgrade head
uv run python -m app.initial_data
uv run uvicorn app.main:app --reload
```

- API: `http://localhost:8000/api/v1`
- Interactive docs: `http://localhost:8000/docs`

**Frontend**

```bash
cd frontend
npm install
cp .env.example .env    # points the dev server at localhost:8000
npm run dev
```

Open `http://localhost:5173` and sign in with the superuser created above.

Regenerate the typed API client after backend changes:

```bash
npm run generate-client
```

### Deploying

Railway is the current target: three services from this one repo (Postgres plugin, `backend`, `frontend`), with variables, volumes, healthchecks, and custom-domain wiring documented step by step in [`docs/deploy-railway.md`](docs/deploy-railway.md).

---

## Testing

```bash
# backend: unit + integration suites, then coverage report
cd backend
uv run pytest -m unit        # 77 tests, no database needed
bash scripts/test.sh         # full suite + coverage (94%+)

# frontend: end-to-end journeys against dev servers
cd frontend
npx playwright test --workers=1
```

The backend suite covers auth, ownership walks, upload integrity, the validation engine, findings lifecycle rules, provenance, the evidence graph, the registry truth-check, the compatibility checker, the analysis service (including a hand-computed Benjamini-Hochberg example and planted-difference determinism), and the GEO import executor (route-level tests run against recorded real-response fixtures; a gated live test, `OMICTERMS_LIVE_GEO=1`, exercises the real NCBI endpoint). The frontend suite drives the real UI: auth flows, document journeys, findings publish/retract, the evidence map (including a 500-node render-budget test), search, integrations (registry, compatibility, GEO import), analysis runs, and notifications.

---

## Project layout

```
backend/
  app/
    api/routes/          # login, users, projects, experiments, samples,
                         # documents, validations, findings, evidence, runs,
                         # compatibility, registry, imports, jobs, private,
                         # utils
    core/                # config (DATABASE_URL aware), database, security
    models.py            # SQLModel tables + request/response schemas
    services/            # extraction, classification, validation,
                         # compatibility, analysis, findings, provenance,
                         # evidence graph, registry seed, import jobs, runs
    integration/         # adapter interface (Story 21) + GEO repository
    validation/          # validator registry: VCF, BED, matrix, cross-file
    crud.py
    initial_data.py
  migration/             # Alembic migrations
  scripts/               # prestart (migrate + seed + serve), tests, lint
frontend/
  src/
    routes/              # file-based router: dashboard, documents, projects,
                         # findings, evidence, analysis-tools, integrations,
                         # academy, admin, settings
    components/          # evidence map, analysis tools, integrations tabs,
                         # findings UI, provenance timeline, documents,
                         # dashboard panels, scientific glyphs
    services/            # typed API wrappers
    client/              # generated API client
  tests/                 # Playwright journeys (auth, documents, findings,
                         # search, evidence, integrations, analysis)
  nginx-railway.conf.template + start-nginx.sh   # Railway entrypoint
docs/
  validation-codes.md    # every validation issue code
  adapters.md            # registry + adapter mapping table + import execution
  compatibility-rules.md # the deterministic dataset compatibility rule table
  deploy-railway.md      # step-by-step Railway deployment
  contributing.md        # CI quality-gate reference
  design-tokens.md       # frontend token reference
  planning/              # architecture audit and story backlog
```

---

## Documentation

| Document | Contents |
| --- | --- |
| [`docs/validation-codes.md`](docs/validation-codes.md) | every issue code the validation engine can emit |
| [`docs/adapters.md`](docs/adapters.md) | tool/format registry semantics, the adapter mapping table, and the public-import execution flow |
| [`docs/compatibility-rules.md`](docs/compatibility-rules.md) | the deterministic dataset compatibility rule table |
| [`docs/consensus-rules.md`](docs/consensus-rules.md) | region consensus reconstruction rules, skip reasons, cache, and limits |
| [`docs/variant-evidence.md`](docs/variant-evidence.md) | variant annotation sources, thresholds, licence boundaries, and the Variant Wizard rules |
| [`docs/deploy-railway.md`](docs/deploy-railway.md) | full Railway deployment walkthrough |
| [`docs/contributing.md`](docs/contributing.md) | CI quality gates and how to run them locally |
| [`docs/design-tokens.md`](docs/design-tokens.md) | frontend design-token reference |

---

## License

MIT — see the LICENSE file.
