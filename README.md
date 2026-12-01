# OmicTerms

[![CI](https://github.com/Sirius1616/OmicTerms/actions/workflows/ci.yml/badge.svg)](https://github.com/Sirius1616/OmicTerms/actions/workflows/ci.yml)

**Your genome, explained in plain English.**

OmicTerms is a multi-omics research workspace that takes the files real science produces — variant calls, expression matrices, methylation tables, peak calls — and makes them readable, checkable, and connected. Every dataset keeps its provenance, every claim must cite its evidence, and nothing is presented as validated unless a deterministic check says so.

Built to support research into **epigenomic drift** — how the genome's regulatory state shifts over time in cancer and neurodegeneration.

---

## Why this matters

Whole-genome sequencing now costs less than a nice dinner, and epigenomics can spot regulatory drift years before symptoms appear. But the people who need that information most — patients, clinicians, researchers from other fields — cannot read the raw output. The goal: **nobody should need a PhD to understand their own genome.**

---

## What OmicTerms does today

The workspace is real end to end: raw upload → extraction → validation → findings → evidence graph.

### Data & workspace

- **Full authentication** — registration, JWT login, profile management, password reset via email, admin user management; every resource is ownership-checked (cross-user access returns 404, never leaks existence)
- **Research hierarchy** — Project → Experiment → Sample → Document with cascade deletes and a full project-tree endpoint
- **Document upload with real integrity checks** — magic-byte sniffing (PDF/PNG/JPEG/ZIP), a 10 MiB size cap, and SHA-256 checksums computed at upload, so a renamed `bomb.exe` cannot masquerade as a PDF and every dataset stays verifiable later
- **Extraction pipeline** — PDF (`pypdf`), OCR (`pytesseract`), DOCX, EML, and structured omics text, running as durable background jobs with retries and admin job statistics

### Trust & validation

- **Validation engine** — per-format validators for VCF, BED, and expression/methylation matrices, plus cross-file checks at experiment scope (assembly mismatch, sample-name conflicts). Results are versioned history: revalidating appends runs, never rewrites them ([issue code catalogue](docs/validation-codes.md))
- **Dataset metadata** — genome assembly, coordinate system, source tool; declared metadata unlocks assembly-dependent checks
- **Format validators scoped by type** — a VCF is never judged by the BED validator; files with a known type never trip another format's heuristics
- **Tool & format registry** — a queryable source of truth for what is `supported` (CI-checked against the actual extraction pipeline) versus `planned` — visible promises that never fake capabilities

### Claims & evidence

- **Findings** — research claims that must cite their material. Publishing requires at least one **primary** evidence reference (server-enforced); validation states are set only by deterministic checks — no caller, human or AI, can declare a claim validated by hand; contradicting evidence blocks auto-validation; published claims are versioned history, **retracted rather than erased**
- **Evidence graph** — typed nodes (omics layers, samples, runs, findings) auto-materialised from real foreign keys, rendered as an interactive five-stage map with filters, an inspector with checksum provenance, and an accessible table-view alternative
- **Append-only provenance log** — every meaningful mutation is journaled with request-id correlation and surfaced as activity timelines on the dashboard and project pages
- **Analysis run records** — the provenance backbone for compute: tool identity and SHA-256 input/output references, with a compare-and-set status lifecycle

### Import & search

- **Public repository import** — a live-verified **GEO adapter** that fetches a series, rate-caps requests, checksums what arrives, and lands it directly in your hierarchy (ENA/SRA/PRIDE are registered as planned, not faked)
- **Global search** — debounced server-side document search plus client-side project filtering from any authenticated page
- **Notifications & contextual help** — session-scoped upload notifications and per-route help topics; no fake system notifications, ever

### In progress

Tracked as [GitHub issues](https://github.com/Sirius1616/OmicTerms/issues):

- Statistical analysis module (differential expression, PCA) and the compatibility checker that pre-flights whether datasets can be combined
- Reports — structured, evidence-cited documents with export
- AI explanation and Q&A layer — the UI surface exists; the backend service is not wired yet
- OmicTerms Academy — a guided learning area
- Public-data adapters beyond GEO (ENA, SRA, PRIDE)

---

## Architecture

```
┌────────────────────────────────────────────────────────────┐
│  Frontend (nginx + React SPA)                              │
│  TanStack Router/Query · Tailwind v4 · @xyflow/react        │
│  semantic design tokens · colour-literal CI rule            │
└──────────────/api (relative, same-origin) ─────────────────┘
                          │
┌────────────────────────────────────────────────────────────┐
│  Backend (FastAPI)                                          │
│  auth · hierarchy · documents · extraction jobs             │
│  validation engine · findings · provenance log              │
│  evidence graph · analysis-run records · registry           │
│  GEO import adapter · deterministic claim checks            │
└────────────────────── SQLModel ────────────────────────────┘
                          │
┌────────────────────────────────────────────────────────────┐
│  PostgreSQL (13 migrations, forward + downgrade tested)     │
└────────────────────────────────────────────────────────────┘
```

**Backend** (`backend/`)

- Python 3.14, FastAPI, SQLModel, Alembic, PostgreSQL (`psycopg`)
- Pydantic Settings (supports a single Railway-style `DATABASE_URL` or discrete fields), PyJWT, Argon2/Bcrypt via `pwdlib`
- Email delivery via the `emails` library with Jinja2 templates; Sentry for error tracking
- `pypdf`, `pytesseract`/Pillow, `python-docx` for extraction; stdlib-only omics sniffers behind an adapter interface ([mapping table](docs/adapters.md))
- pytest (unit + integration suites), ruff, mypy

**Frontend** (`frontend/`)

- Vite 8 + React 19 + TypeScript, TanStack Router (file-based) + TanStack Query
- Tailwind CSS v4 with shadcn/ui and an enforced semantic design-token system — a CI job fails on any raw colour literal
- Evidence graph via `@xyflow/react` + dagre (with a virtualised fallback for large graphs); api client generated from the OpenAPI schema (`openapi-ts`)
- Playwright end-to-end suite; Biome for lint/format

**Infrastructure**

- Docker Compose for local runs; Railway-ready (three services from one repo — [deployment guide](docs/deploy-railway.md))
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
uv run pytest -m unit        # 22 tests, no database needed
bash scripts/test.sh         # full suite + coverage (94%+)

# frontend: end-to-end journeys against dev servers
cd frontend
npx playwright test --workers=1
```

The backend suite covers auth, ownership walks, upload integrity, the validation engine, findings lifecycle rules, provenance, the evidence graph, and the registry truth-check. The frontend suite drives the real UI: auth flows, document journeys, findings publish/retract, the evidence map (including a 500-node render-budget test), search, and notifications.

---

## Project layout

```
backend/
  app/
    api/routes/          # login, users, projects, experiments, samples,
                         # documents, validations, findings, evidence, runs,
                         # registry, imports, jobs, private, utils
    core/                # config (DATABASE_URL aware), database, security
    models.py            # SQLModel tables + request/response schemas
    services/            # extraction, classification, validation,
                         # findings, provenance, evidence graph, registry seed,
                         # import jobs, runs
    integration/         # adapter interface (Story 21) + GEO repository
    validation/          # validator registry: VCF, BED, matrix, cross-file
    crud.py
    initial_data.py
  migration/             # Alembic migrations
  scripts/               # prestart (migrate + seed + serve), tests, lint
frontend/
  src/
    routes/              # file-based router: dashboard, documents, projects,
                         # findings, evidence, academy, admin, settings
    components/          # evidence map, findings UI, provenance timeline,
                         # documents, dashboard panels, scientific glyphs
    services/            # typed API wrappers
    client/              # generated API client
  tests/                 # Playwright journeys (auth, documents, findings,
                         # search, evidence, notifications)
  nginx-railway.conf.template + start-nginx.sh   # Railway entrypoint
docs/
  validation-codes.md    # every validation issue code
  adapters.md            # registry + adapter mapping table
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
| [`docs/adapters.md`](docs/adapters.md) | tool/format registry semantics and the adapter mapping table |
| [`docs/compatibility-rules.md`](docs/compatibility-rules.md) | the deterministic dataset compatibility rule table |
| [`docs/deploy-railway.md`](docs/deploy-railway.md) | full Railway deployment walkthrough |
| [`docs/contributing.md`](docs/contributing.md) | CI quality gates and how to run them locally |
| [`docs/design-tokens.md`](docs/design-tokens.md) | frontend design-token reference |

---

## License

Private.
