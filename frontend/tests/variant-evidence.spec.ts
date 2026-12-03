import AxeBuilder from "@axe-core/playwright"
import { expect, type Page, test } from "@playwright/test"

// Story 67-A — "Variant evidence" tab on the document page: disclaimer
// banner, empty state, run lifecycle (queued → succeeded), variant table
// with per-variant provenance cards, honest dropped records, truncation
// flag, QC summary, and sources card. The backend API is mocked with
// page.route (precedent: consensus.spec.ts) so nothing touches the network;
// the service itself is covered by backend tests offline.

const password = "evidence-password-123"
const API_BASE = process.env.VITE_API_URL ?? "http://localhost:8000"

async function apiRegister(email: string) {
  const response = await fetch(`${API_BASE}/api/v1/users/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ full_name: "Evidence Tester", email, password }),
  })
  expect(response.ok, "signup").toBeTruthy()
}

const DOCUMENT_ID = "e0000000-0000-4000-8000-000000000001"
const RUN_ID = "e0000000-0000-4000-8000-000000000002"
const ARTIFACT_ID = "e0000000-0000-4000-8000-000000000003"

const FAILURE_NOTE =
  "gnomAD snapshot assembly (grch37) conflicts with the document's declared assembly (grch38) — refusing a cross-assembly frequency comparison"

const RETRIEVAL = {
  source: "clinvar",
  version_sha256: "a".repeat(64),
  snapshot_file: "variant_summary.tsv",
  fetched_at: "2026-01-01T00:00:00+00:00",
  records: 1349,
}

function dossierVariant(key: string, overrides: Record<string, unknown> = {}) {
  const [chrom, pos, ref, alt] = key.split(":")
  return {
    key,
    chrom,
    pos: Number(pos),
    ref,
    alt,
    rsid: key.startsWith("11:5227002") ? "rs334" : null,
    line: 1,
    clinvar: {
      status: "matched",
      clinical_significance: "Pathogenic/Likely_pathogenic",
      condition: "Sickle cell anaemia",
      review_status: "criteria provided, single submitter",
      retrieval: RETRIEVAL,
    },
    gnomad: {
      status: "matched",
      grpmax_af: 0.0075,
      popmax_af: 0.0312,
      popmax_pop: "AFR",
      hom_count: 17,
      retrieval: RETRIEVAL,
    },
    vep: {
      status: "matched",
      consequence: "missense_variant",
      amino_acids: "E/V",
      gene_id: "ENSG00000288602",
      gene_symbol: "HBB",
      transcript_id: "ENST00000335295",
      retrieval: RETRIEVAL,
    },
    trinucleotide_context: {
      context: "G[T>A]G",
      retrieval: { source: "ucsc-getData-sequence", fetches: 1 },
    },
    ...overrides,
  }
}

function artifactPayload() {
  return {
    kind: "variant_evidence_dossier",
    tool: "variant-evidence",
    tool_version: "1.0",
    adapter: "reference:open:v1",
    params: {
      document_id: DOCUMENT_ID,
      assembly: "grch38",
      assembly_declared: true,
      max_variants: 500,
      prioritized_by: "consequence severity, then chromosomal order",
    },
    disclaimer:
      "Research annotation for data exploration only — not a diagnosis, not medical advice, and not for clinical use.",
    sources: {
      clinvar: RETRIEVAL,
      gnomad: RETRIEVAL,
      vep: RETRIEVAL,
      reference: { source: "ucsc-getData-sequence", fetches: 2 },
    },
    variants: [
      dossierVariant("11:5227002:T:A"),
      dossierVariant("11:5227002:T:G", {
        rsid: null,
        clinvar: { status: "absent", retrieval: RETRIEVAL },
        gnomad: { status: "absent", retrieval: RETRIEVAL },
        vep: { status: "absent", retrieval: RETRIEVAL },
      }),
    ],
    dropped: [
      {
        chrom: "11",
        pos: 5227005,
        ref: "A",
        alt: "<DEL>",
        reason: "symbolic_or_unrepresentable",
        line: 2,
      },
      {
        chrom: "11",
        pos: 5227010,
        ref: "C",
        alt: "N",
        reason: "non_acgt_allele",
        line: 3,
      },
    ],
    truncation: {
      flagged: true,
      total_records: 1349,
      included: 500,
      cap: 500,
      prioritized_by: "consequence severity, then chromosomal order",
    },
    qc: {
      ti_tv: { transitions: 3, transversions: 2, ratio: 1.5, snv_count: 5 },
      per_chrom_density: [
        {
          chrom: "11",
          variants: 500,
          contig_length_bp: 135086622,
          variants_per_mb: 3.7,
        },
      ],
      af_spectrum: {
        "af_0_to_0.001": 1,
        "af_0.001_to_0.01": 2,
        "af_0.01_to_0.1": 1,
        "af_0.1_to_0.5": 1,
        "af_0.5_to_1": 0,
        af_missing: 0,
      },
    },
    counts: {
      records: 1349,
      dropped: 2,
      included: 500,
      trinucleotide_contexts: 500,
    },
  }
}

function documentJson() {
  return {
    id: DOCUMENT_ID,
    file_url: `/api/v1/uploads/evidence-fixture.vcf`,
    filename: "evidence-fixture.vcf",
    data_type: "variants",
    extraction_status: "success",
    sha256: "f".repeat(64),
    size_bytes: 256,
    sample_id: "b0000000-0000-4000-8000-000000000001",
    uploaded_at: "2026-12-03T00:00:00Z",
    extraction_preview: null,
  }
}

function runJson(status: string, notes: string | null = null) {
  return {
    id: RUN_ID,
    project_id: "c0000000-0000-4000-8000-000000000001",
    tool_name: "variant-evidence",
    tool_version: "1.0",
    adapter_id: "reference:open:v1",
    parameters: { document_id: DOCUMENT_ID },
    input_refs: [],
    output_refs: [],
    status,
    started_at: status === "queued" ? null : "2026-12-03T00:00:01Z",
    finished_at: status === "succeeded" ? "2026-12-03T00:00:02Z" : null,
    actor_user_id: null,
    runtime_info:
      status === "succeeded"
        ? {
            assembly: "grch38",
            assembly_declared: true,
            counts: {
              records: 1349,
              dropped: 2,
              included: 500,
              trinucleotide_contexts: 500,
            },
            truncation: {
              flagged: true,
              total_records: 1349,
              included: 500,
              cap: 500,
            },
            sources: { clinvar: "a".repeat(64) },
            clinvar_matched: 1,
            ti_tv: 1.5,
          }
        : null,
    notes: notes ?? (status === "failed" ? FAILURE_NOTE : null),
    created_at: "2026-12-03T00:00:00Z",
  }
}

const EMPTY_LIST = { data: [], count: 0 }

async function mockEvidence(page: Page, runStatuses: string[]) {
  let runCalls = 0
  await page.route(/\/api\/v1\//, (route, request) => {
    const url = new URL(request.url())
    const path = url.pathname

    if (path.endsWith(`/documents/${DOCUMENT_ID}/variant-dossiers`)) {
      if (request.method() === "POST") {
        return route.fulfill({
          status: 201,
          contentType: "application/json",
          body: JSON.stringify(runJson("queued")),
        })
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      })
    }
    if (path.includes(`/runs/${RUN_ID}/artifacts/${ARTIFACT_ID}`)) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(artifactPayload()),
      })
    }
    if (path.endsWith(`/runs/${RUN_ID}/artifacts`)) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          data: [
            {
              id: ARTIFACT_ID,
              run_id: RUN_ID,
              kind: "variant_evidence_dossier",
              sha256: "c".repeat(64),
              file_url: `/api/v1/runs/${RUN_ID}/artifacts/${ARTIFACT_ID}`,
              size_bytes: 4096,
            },
          ],
          count: 1,
        }),
      })
    }
    if (path.endsWith(`/runs/${RUN_ID}`)) {
      const body = runJson(
        runStatuses[Math.min(runCalls, runStatuses.length - 1)],
      )
      runCalls += 1
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(body),
      })
    }
    if (path === `/api/v1/documents/${DOCUMENT_ID}`) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(documentJson()),
      })
    }
    if (path === `/api/v1/documents/${DOCUMENT_ID}/metadata`) {
      return route.fulfill({
        status: 404,
        contentType: "application/json",
        body: '"404"',
      })
    }
    if (path === `/api/v1/uploads/evidence-fixture.vcf`) {
      return route.fulfill({
        status: 200,
        contentType: "text/plain",
        body: "fixture",
      })
    }
    if (path.includes(`/documents/${DOCUMENT_ID}/`)) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(EMPTY_LIST),
      })
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(EMPTY_LIST),
    })
  })
}

test.use({ storageState: { cookies: [], origins: [] } })

test("variant evidence: lifecycle, disclaimer, table, dropped, QC, provenance", async ({
  page,
}) => {
  page.on("pageerror", (err) =>
    console.log("PAGEERROR:", String(err).slice(0, 900)),
  )
  const email = `evidence-happy-${Date.now()}@example.com`
  await apiRegister(email)
  await mockEvidence(page, ["queued", "running", "succeeded", "succeeded"])

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.goto(`/documents/${DOCUMENT_ID}`)

  const panel = page.getByTestId("variant-evidence-panel")
  await expect(panel).toBeVisible()

  // the disclaimer is on the dossier view before any run happens
  await expect(page.getByTestId("variant-evidence-disclaimer")).toContainText(
    "not a diagnosis",
  )

  // empty state before the first run
  await expect(panel).toContainText("No dossier yet")

  // queue the run; the panel polls queued → running → succeeded
  await page.getByTestId("variant-evidence-run-button").click()
  await expect(page.getByTestId("variant-evidence-run-status")).toContainText(
    "succeeded",
    { timeout: 15_000 },
  )

  // truncation is explicit, never silent
  await expect(page.getByTestId("variant-evidence-truncation")).toContainText(
    "1349",
  )
  await expect(page.getByTestId("variant-evidence-truncation")).toContainText(
    "most severe-ranked",
  )

  // variant table with the sickle-cell variant + the honestly-absent 2nd ALT
  const rows = page.getByTestId("variant-row")
  await expect(rows).toHaveCount(2)
  const sickleRow = rows.filter({ hasText: "11:5227002:T:A" }).first()
  await expect(sickleRow).toContainText("rs334")
  await expect(sickleRow).toContainText("missense_variant")
  await expect(sickleRow).toContainText("matched")
  const absentRow = rows.filter({ hasText: "11:5227002:T:G" }).first()
  await expect(absentRow).toContainText("no record")

  // expand a variant: per-source provenance cards + retrieval sha256
  await sickleRow.getByTestId("variant-row-toggle").click()
  const detail = page.getByTestId("variant-detail").first()
  await expect(detail).toContainText("Pathogenic/Likely_pathogenic")
  await expect(detail).toContainText("0.0075")
  await expect(detail).toContainText("ENST00000335295")
  await expect(detail).toContainText("G[T>A]G")
  await expect(detail).toContainText("sha256 aaaaaaaaaaaa")
  await expect(
    detail.getByRole("link", { name: /Open in ClinVar/ }),
  ).toHaveAttribute("href", /clinvar/)

  // dropped records with machine-readable reasons
  const dropped = page.getByTestId("variant-evidence-dropped-row")
  await expect(dropped).toHaveCount(2)
  await expect(dropped.first()).toContainText("symbolic_or_unrepresentable")
  await expect(dropped.first()).toContainText("Symbolic or structural allele")
  await expect(dropped.nth(1)).toContainText("non_acgt_allele")

  // sources + QC cards
  await expect(page.getByText("Sources & provenance")).toBeVisible()
  await expect(page.getByText("Variant QC")).toBeVisible()
  await expect(page.getByText("Ti/Tv:")).toContainText("1.5")

  // a11y scoped to the panel
  const results = await new AxeBuilder({ page })
    .include('[data-testid="variant-evidence-panel"]')
    .analyze()
  expect(results.violations).toEqual([])
})

test("variant evidence: failed run surfaces the refusal reason", async ({
  page,
}) => {
  const email = `evidence-failed-${Date.now()}@example.com`
  await apiRegister(email)
  await mockEvidence(page, ["queued", "failed", "failed"])

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.goto(`/documents/${DOCUMENT_ID}`)
  await page.getByTestId("variant-evidence-run-button").click()
  await expect(page.getByTestId("variant-evidence-run-status")).toContainText(
    "failed",
    { timeout: 15_000 },
  )
  await expect(page.getByTestId("variant-evidence-run-error")).toContainText(
    "cross-assembly",
  )
})
