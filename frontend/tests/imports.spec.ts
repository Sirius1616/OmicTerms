import AxeBuilder from "@axe-core/playwright"
import { expect, type Page, test } from "@playwright/test"

// Story 66 — Integrations → Import tab: GEO import form with honest repo
// statuses, client-side accession validation, and the history table's
// pending → succeeded / failed states. The imports API is mocked with
// page.route (precedent: visual-evidence.spec.ts); the executor itself is
// covered by backend tests against recorded real-response fixtures.

const password = "imports-password-123"
const API_BASE = process.env.VITE_API_URL ?? "http://localhost:8000"

async function apiRegister(email: string) {
  const response = await fetch(`${API_BASE}/api/v1/users/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ full_name: "Import Tester", email, password }),
  })
  expect(response.ok, "signup").toBeTruthy()
}

const IMPORT_ID = "11111111-1111-4111-8111-111111111111"
const PROJECT_ID = "22222222-2222-4222-8222-222222222222"
const DOCUMENT_ID = "33333333-3333-4333-8333-333333333333"
const METADATA = {
  accession: "GSE100001",
  title: "mRNA expression profiling of rat Huntington model",
  summary: "Pilot series",
  organism: "Rattus",
  platform_id: "GPL23576",
  pubmed_id: "29568121",
  samples: ["GSM2667647", "GSM2667648", "GSM2667649", "GSM2667650"],
  supplementary_files: [],
  matrix_url: "https://ftp.ncbi.nlm.nih.gov/matrix.gz",
  fetched_at: "2026-12-02T00:00:00+00:00",
  source: "geo-series-matrix",
}

function importRow(status: string, extra: Record<string, unknown> = {}) {
  return {
    id: IMPORT_ID,
    owner_id: "44444444-4444-4444-8444-444444444444",
    project_id: status === "succeeded" ? PROJECT_ID : null,
    experiment_id: null,
    document_id: status === "succeeded" ? DOCUMENT_ID : null,
    repo: "geo",
    accession: "GSE100001",
    query: null,
    status,
    metadata_json: JSON.stringify(METADATA),
    provenance_json: null,
    created_at: "2026-12-02T00:00:00Z",
    updated_at: "2026-12-02T00:00:00Z",
    latest_job_status: status,
    downloaded_bytes: status === "succeeded" ? 1691402 : 0,
    last_error: extra.last_error ?? null,
  }
}

async function mockImports(page: Page, listBodies: unknown[]) {
  let listCalls = 0
  let postCount = 0
  await page.exposeFunction("importPostCount", () => postCount)
  await page.route(/\/api\/v1\/imports\/?(\?.*)?$/, (route, request) => {
    if (request.method() === "POST") {
      postCount += 1
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(importRow("pending")),
      })
    }
    const body = listBodies[Math.min(listCalls, listBodies.length - 1)]
    listCalls += 1
    const payload =
      body !== null && typeof body === "object" && "data" in (body as object)
        ? body
        : { data: [body], count: 1 }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    })
  })
  return { postCount: () => postCount }
}

test.use({ storageState: { cookies: [], origins: [] } })

test("imports: GEO form validates and runs pending to succeeded with links", async ({
  page,
}) => {
  page.on("pageerror", (err) =>
    console.log("PAGEERROR:", String(err).slice(0, 900)),
  )
  const email = `imports-happy-${Date.now()}@example.com`
  await apiRegister(email)
  const _mocks = await mockImports(page, [
    { data: [], count: 0 },
    importRow("pending"),
    importRow("pending"),
    importRow("succeeded"),
    importRow("succeeded"),
  ])
  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.getByRole("link", { name: "Integrations" }).click()
  await expect(page).toHaveURL(/\/integrations$/)
  await page.getByTestId("integrations-tab-import").click()

  // honest repo chips: GEO live, others planned
  await expect(page.getByTestId("import-repo-geo")).toContainText("live")
  await expect(page.getByTestId("import-repo-ena")).toContainText("planned")
  await expect(page.getByTestId("import-repo-pride")).toContainText("planned")
  await expect(page.getByTestId("import-tab")).toBeVisible()

  // invalid accession is blocked client-side: inline error, submit
  // disabled, and no POST fired (issue 108)
  await page.getByTestId("import-accession").fill("rna-seq-study")
  await expect(page.getByTestId("import-form-error")).toContainText(
    "GEO accessions look like GSE100001",
  )
  await expect(page.getByTestId("import-submit")).toBeDisabled()
  expect(await page.evaluate(() => window.importPostCount())).toBe(0)

  // valid accession queues the import; the table polls to succeeded
  await page.getByTestId("import-accession").fill("GSE100001")
  await page.getByTestId("import-submit").click()
  await expect(page.getByTestId("import-row")).toBeVisible()
  await expect(page.getByTestId("import-status-pending")).toBeVisible()
  await expect(page.getByTestId("import-status-succeeded")).toBeVisible({
    timeout: 10_000,
  })
  await expect(page.getByTestId("import-row")).toContainText(
    "mRNA expression profiling of rat Huntington model",
  )
  await expect(page.getByTestId("import-row")).toContainText("4")
  await expect(page.getByTestId("import-row")).toContainText("1.6 MB")
  await expect(page.getByTestId("import-link-project")).toBeVisible()
  await expect(page.getByTestId("import-link-document")).toBeVisible()

  // a11y scoped to the import tab (app-wide chrome is covered elsewhere)
  const results = await new AxeBuilder({ page })
    .include('[data-testid="import-tab"]')
    .analyze()
  expect(results.violations).toEqual([])
})

test("imports: failed import surfaces the honest error, no document link", async ({
  page,
}) => {
  const email = `imports-failed-${Date.now()}@example.com`
  await apiRegister(email)
  await mockImports(page, [
    importRow("failed", {
      last_error: "No processed supplementary file listed",
    }),
    importRow("failed", {
      last_error: "No processed supplementary file listed",
    }),
  ])
  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.getByRole("link", { name: "Integrations" }).click()
  await page.getByTestId("integrations-tab-import").click()
  await page.getByTestId("import-accession").fill("GSE100001")
  await page.getByTestId("import-submit").click()
  await expect(page.getByTestId("import-row")).toBeVisible()
  await expect(page.getByTestId("import-status-failed")).toBeVisible()
  await expect(page.getByTestId("import-row-error")).toContainText(
    "No processed supplementary file listed",
  )
  await expect(page.getByTestId("import-link-document")).toHaveCount(0)
})
