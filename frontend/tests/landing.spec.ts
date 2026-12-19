import { expect, test } from "@playwright/test"

test.use({ storageState: { cookies: [], origins: [] } })

test.describe("Public landing page", () => {
  test("unauthenticated root renders the landing page, not login", async ({
    page,
  }) => {
    await page.goto("/")

    await expect(page).toHaveURL("/")
    await expect(
      page.getByRole("heading", {
        name: "Findings your data can stand behind.",
      }),
    ).toBeVisible()
    await expect(
      page.getByText("Provenance-first multi-omics workspace"),
    ).toBeVisible()
    await expect(page.getByTestId("email-input")).toHaveCount(0)
  })

  test("landing CTAs point at signup, login, demo, and GitHub", async ({
    page,
  }) => {
    await page.goto("/")

    await expect(
      page.getByRole("link", { name: /Get started/ }).first(),
    ).toHaveAttribute("href", "/signup")
    await expect(
      page.getByRole("link", { name: "Sign in" }).first(),
    ).toHaveAttribute("href", "/login")
    await expect(
      page.getByRole("link", { name: /Watch demo/ }).first(),
    ).toHaveAttribute(
      "href",
      "https://www.loom.com/share/70930f00456d4da0a04183e5faaa8da9",
    )
    await expect(
      page.getByRole("link", { name: /GitHub/ }).first(),
    ).toHaveAttribute("href", "https://github.com/Sirius1616/OmicTerms")
  })

  test("workflow, features, and sample-data preview are shown", async ({
    page,
  }) => {
    await page.goto("/")

    await expect(
      page.getByRole("heading", { name: "From raw files to cited findings" }),
    ).toBeVisible()
    for (const step of ["Import", "Validate", "Analyse", "Cite evidence"]) {
      await expect(
        page.getByRole("heading", { name: step, exact: true }),
      ).toBeVisible()
    }
    await expect(
      page.getByRole("heading", {
        name: "Built for research data integrity",
      }),
    ).toBeVisible()
    for (const feature of [
      "Inspect the molecule",
      "What-if mutation mode",
      "The Variant Wizard",
    ]) {
      await expect(
        page.getByRole("heading", { name: feature, exact: true }),
      ).toBeVisible()
    }
    await expect(
      page.getByText(/deterministic rule-based synthesis \(no LLM yet\)/),
    ).toBeVisible()
    await expect(page.getByText("Sample data", { exact: true })).toBeVisible()
    await expect(
      page.getByRole("heading", { name: "No evidence, no publication." }),
    ).toBeVisible()
  })

  test("protected deep links still redirect to login", async ({ page }) => {
    await page.goto("/documents")
    await page.waitForURL("/login")
    await expect(page.getByTestId("email-input")).toBeVisible()
  })

  test("get started leads to the signup form", async ({ page }) => {
    await page.goto("/")
    await page
      .getByRole("link", { name: /Get started/ })
      .first()
      .click()
    await page.waitForURL("/signup")
    await expect(
      page.getByRole("heading", { name: "Create an account" }),
    ).toBeVisible()
  })
})
