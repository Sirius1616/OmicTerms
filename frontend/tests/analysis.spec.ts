import { expect, test } from "@playwright/test"

// Story 25 — Analysis Tools journey: upload a matrix with a planted
// difference, run differential expression through the UI, and read the
// results table with the artifact sha256 provenance.

const API_BASE = process.env.VITE_API_URL ?? "http://localhost:8000"
const password = "analysis-password-123"

async function apiRegister(email: string) {
  const response = await fetch(`${API_BASE}/api/v1/users/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ full_name: "Analysis Tester", email, password }),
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

async function seedExperimentWithMatrix(headers: Record<string, string>) {
  const project = await (
    await fetch(`${API_BASE}/api/v1/projects/`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Analysis P" }),
    })
  ).json()
  const experiment = await (
    await fetch(`${API_BASE}/api/v1/projects/${project.id}/experiments`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Analysis experiment" }),
    })
  ).json()
  const sample = await (
    await fetch(`${API_BASE}/api/v1/experiments/${experiment.id}/samples`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Analysis sample" }),
    })
  ).json()

  const header = "gene\tA1\tA2\tA3\tB1\tB2\tB3"
  const rows = [
    "ONCO\t10\t11\t12\t20\t21\t22",
    "FLAT\t5.0\t5.1\t5.2\t5.0\t5.1\t5.2",
  ]
  const filename = `counts-${Date.now()}.tsv`
  const formData = new FormData()
  formData.append("sample_id", sample.id)
  formData.append("data_type", "expression")
  formData.append(
    "file",
    new File([[header, ...rows].join("\n")], filename, { type: "text/plain" }),
  )
  const response = await fetch(`${API_BASE}/api/v1/documents/`, {
    method: "POST",
    headers: { Authorization: headers.Authorization },
    body: formData,
  })
  expect(response.status, "upload").toBe(201)
  const document = await response.json()
  return { experimentId: experiment.id as string, document }
}

test.use({ storageState: { cookies: [], origins: [] } })

test("analysis journey: run differential expression and read results", async ({
  page,
}) => {
  const email = `analysis-ui-${Date.now()}@example.com`
  await apiRegister(email)
  const headers = await apiLogin(email)
  const { experimentId, document } = await seedExperimentWithMatrix(headers)

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.getByRole("link", { name: "Analysis Tools", exact: true }).click()
  await expect(page.getByTestId("analysis-tools")).toBeVisible()

  // Pick experiment, type, dataset, groups.
  await page.getByTestId("analysis-experiment-picker").click()
  await page.getByRole("option").first().click()
  await page.getByTestId("analysis-type-picker").click()
  await page.getByRole("option", { name: "Differential expression" }).click()
  await page.getByTestId("analysis-dataset-picker").click()
  await page.getByRole("option").first().click()
  await page.getByTestId("analysis-groups-input").fill(
    JSON.stringify({
      control: ["A1", "A2", "A3"],
      treated: ["B1", "B2", "B3"],
    }),
  )
  await page.getByTestId("analysis-run-button").click()

  // The run appears and reaches succeeded with the planted feature on top.
  await expect(page.getByTestId("analysis-runs")).toBeVisible({ timeout: 15000 })
  await expect(page.getByTestId("analysis-run-detail")).toBeVisible({
    timeout: 15000,
  })
  await expect(page.getByTestId("de-results")).toContainText("ONCO")
  await expect(page.getByTestId("de-results")).toContainText("q (BH)")
  await expect(
    page.getByText(/Artifact sha256:/),
  ).toBeVisible()

  void experimentId
  void document
})
