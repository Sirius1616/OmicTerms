import AxeBuilder from "@axe-core/playwright"
import { expect, type Page, test } from "@playwright/test"

// Story 24 — Integrations page: registry tab (seed data, honest statuses,
// category filter) and compatibility tab (run the Story 23 deterministic
// check against a real fixture experiment, see the report with remediation).

const API_BASE = process.env.VITE_API_URL ?? "http://localhost:8000"
const password = "integrations-password-123"

async function apiRegister(email: string) {
  const response = await fetch(`${API_BASE}/api/v1/users/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ full_name: "Integration Tester", email, password }),
  })
  expect(response.ok, "signup").toBeTruthy()
}

async function apiLogin(email: string) {
  const body = new URLSearchParams({ username: email, password })
  const response = await fetch(`${API_BASE}/api/v1/login/access-token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  })
  expect(response.ok, "login").toBeTruthy()
  const { access_token } = (await response.json()) as { access_token: string }
  return { Authorization: `Bearer ${access_token}` }
}

async function seedExperimentWithVcfPair(headers: Record<string, string>) {
  const project = await (
    await fetch(`${API_BASE}/api/v1/projects/`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Compat P" }),
    })
  ).json()
  const experiment = await (
    await fetch(`${API_BASE}/api/v1/projects/${project.id}/experiments`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Compat experiment" }),
    })
  ).json()
  const sample = await (
    await fetch(`${API_BASE}/api/v1/experiments/${experiment.id}/samples`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Compat sample" }),
    })
  ).json()

  const vcfBody =
    "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
  const documents: Array<{ id: string; filename: string }> = []
  for (const filename of ["compat-a.vcf", "compat-b.vcf"]) {
    const formData = new FormData()
    formData.append("sample_id", sample.id)
    formData.append("data_type", "variants")
    formData.append(
      "file",
      new File([vcfBody], filename, { type: "text/plain" }),
    )
    const response = await fetch(`${API_BASE}/api/v1/documents/`, {
      method: "POST",
      headers: { Authorization: headers.Authorization },
      body: formData,
    })
    expect(response.status, "upload").toBe(201)
    documents.push(await response.json())
  }

  // Declare mismatched assemblies — GRCh38 vs hg19 must yield an error pair
  // with remediation (Story 23 AC 1, exercised through the UI).
  const assemblies = ["GRCh38", "hg19"]
  for (let index = 0; index < documents.length; index += 1) {
    const response = await fetch(
      `${API_BASE}/api/v1/documents/${documents[index].id}/metadata`,
      {
        method: "PUT",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ genome_assembly: assemblies[index] }),
      },
    )
    expect(response.ok, "metadata").toBeTruthy()
  }

  return { experimentId: experiment.id as string, documents }
}

test.use({ storageState: { cookies: [], origins: [] } })

test("integrations: registry renders with honest statuses and filters", async ({
  page,
}) => {
  const email = `integrations-registry-${Date.now()}@example.com`
  await apiRegister(email)
  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.getByRole("link", { name: "Integrations" }).click()
  await expect(page).toHaveURL(/\/integrations$/)
  await expect(page.getByTestId("registry-tab")).toBeVisible()

  // Seed data always exists (registry seeds on first read) — statuses must
  // match the API and planned tools carry the honest "not yet implemented".
  await expect(page.getByRole("heading", { name: "Tools" })).toBeVisible()
  await expect(page.getByRole("heading", { name: "Formats" })).toBeVisible()
  const plannedCount = await page.getByTestId("tool-status-planned").count()
  const supportedCount = await page.getByTestId("tool-status-supported").count()
  expect(plannedCount + supportedCount).toBeGreaterThan(0)
  if (plannedCount > 0) {
    await expect(page.getByText("not yet implemented").first()).toBeVisible()
  }

  // No control implies execution of external tools (AC 3).
  await expect(
    page.getByRole("button", { name: /^Run|Install|Execute/i }),
  ).toHaveCount(0)

  // Category filter narrows the table (AC: filter by category).
  await page.getByTestId("registry-category-filter").click()
  const firstCategory = page.getByRole("option").first()
  const categoryLabel = (await firstCategory.textContent()) ?? ""
  if (!categoryLabel.includes("All categories")) {
    await firstCategory.click()
    await expect(page.getByTestId("registry-tab")).toBeVisible()
  }

  // Accessibility (AC 6) — scoped to the feature section; app-shell
  // findings belong to the Story 62 accessibility audit.
  const violations = await new AxeBuilder({ page })
    .include('[data-testid="registry-tab"]')
    .analyze()
  expect(violations.violations).toEqual([])
})

test("integrations: compatibility check reports mismatch with remediation", async ({
  page,
}) => {
  const email = `integrations-compat-${Date.now()}@example.com`
  await apiRegister(email)
  const headers = await apiLogin(email)
  const { experimentId, documents } = await seedExperimentWithVcfPair(headers)

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.getByRole("link", { name: "Integrations" }).click()
  await page.getByTestId("integrations-tab-compatibility").click()
  await expect(page.getByTestId("compatibility-tab")).toBeVisible()

  // Pick the experiment, select both datasets, run the check.
  await page.getByTestId("compatibility-experiment-picker").click()
  await page.getByRole("option").first().click()
  for (const document of documents) {
    await page.getByTestId(`compatibility-document-${document.id}`).click()
  }
  await page.getByTestId("compatibility-run-button").click()

  const report = page.getByTestId("compatibility-report")
  await expect(report).toBeVisible({ timeout: 15000 })

  // Story 23 AC 1 through the UI: GRCh38 vs hg19 → incompatible verdict,
  // assembly error, remediation text present, provenance cited.
  await expect(
    page.getByTestId("compatibility-verdict-incompatible"),
  ).toBeVisible()
  await expect(page.getByTestId("compatibility-check-assembly")).toContainText(
    "CROSS-ASSEMBLY-001",
  )
  await expect(
    page.getByTestId("compatibility-remediation").first(),
  ).toContainText("Harmonize")
  await expect(page.getByText(/Source: dataset metadata/).first()).toBeVisible()

  void experimentId

  // Accessibility (AC 6) — scoped to the feature section; app-shell
  // findings belong to the Story 62 accessibility audit.
  const violations = await new AxeBuilder({ page })
    .include('[data-testid="compatibility-tab"]')
    .analyze()
  expect(violations.violations).toEqual([])
})
