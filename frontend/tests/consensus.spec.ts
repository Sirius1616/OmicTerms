import { readFileSync } from "node:fs"
import AxeBuilder from "@axe-core/playwright"
import { expect, type Page, test } from "@playwright/test"

import {
  formatConsensusCounts,
  resolveConsensusCounts,
} from "../src/components/Documents/consensusCounts"
import { buildConsensusDiff } from "../src/components/Documents/consensusDiff"
import {
  buildConsensusFasta,
  buildConsensusManifest,
  consensusFastaFilename,
  consensusManifestFilename,
} from "../src/components/Documents/consensusExport"
import {
  consensusMarkerOffsets,
  referenceMarkerOffsets,
} from "../src/components/Documents/consensusOffsets"
import type { ConsensusArtifact } from "../src/services/consensus"

// Story 68-B — Level 1 genomics track on the document page: consensus form,
// run lifecycle (queued → succeeded), base-coloured track with ruler and
// variant markers, 2,000 bp pagination at 60 bp rows, reference/consensus
// toggle, and the honest skipped-records panel. The backend API is mocked
// with page.route (precedent: imports.spec.ts) so no network reference
// fetch happens; the service itself is covered by backend tests offline.

const password = "consensus-password-123"
const API_BASE = process.env.VITE_API_URL ?? "http://localhost:8000"

async function apiRegister(email: string) {
  const response = await fetch(`${API_BASE}/api/v1/users/signup`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ full_name: "Consensus Tester", email, password }),
  })
  expect(response.ok, "signup").toBeTruthy()
}

const DOCUMENT_ID = "a0000000-0000-4000-8000-000000000001"
const RUN_ID = "a0000000-0000-4000-8000-000000000002"
const ARTIFACT_ID = "a0000000-0000-4000-8000-000000000003"

const REGION_START = 1001
const REGION_END = 3100 // 2100 bp → 2 pages of 2,000 bp at 60 bp rows
const REFERENCE = Array.from(
  { length: REGION_END - REGION_START + 1 },
  (_, i) => "ACGT"[i % 4],
).join("")

const CONSENSUS = (() => {
  const chars = REFERENCE.split("")
  // applied variants (1-based, region-relative); pos 1020 lands inside the
  // first 210 bp so the helix view has a rung to highlight
  const applied = [
    { pos: 1020, ref: "T", alt: "G" },
    { pos: 3050, ref: "G", alt: "T" },
  ]
  for (const [index, variant] of applied.entries()) {
    // First variant is het rendered as IUPAC R in the artifact below.
    chars[variant.pos - REGION_START] = index === 0 ? "R" : variant.alt
  }
  return { sequence: chars.join(""), applied }
})()

function documentJson() {
  return {
    id: DOCUMENT_ID,
    file_url: `/api/v1/uploads/consensus-fixture.vcf`,
    filename: "consensus-fixture.vcf",
    data_type: "variants",
    extraction_status: "success",
    sha256: "f".repeat(64),
    size_bytes: 256,
    sample_id: "b0000000-0000-4000-8000-000000000001",
    uploaded_at: "2026-12-03T00:00:00Z",
    extraction_preview: null,
  }
}

const FAILURE_NOTE =
  "Requested genome hg19 (grch37) conflicts with the document's declared assembly (grch38)"

function runJson(status: string, notes: string | null = null) {
  return {
    id: RUN_ID,
    project_id: "c0000000-0000-4000-8000-000000000001",
    tool_name: "variant-consensus",
    tool_version: "1.0",
    adapter_id: "reference:ucsc:v1",
    parameters: {
      chrom: "chr1",
      start: REGION_START,
      end: REGION_END,
      genome: "hg38",
    },
    input_refs: [],
    output_refs: [],
    status,
    started_at: status === "queued" ? null : "2026-12-03T00:00:01Z",
    finished_at: status === "succeeded" ? "2026-12-03T00:00:02Z" : null,
    actor_user_id: null,
    runtime_info:
      status === "succeeded"
        ? {
            counts: {
              records: 63,
              applied: 2,
              skipped: 61,
              skipped_in_region: 60,
              out_of_region: 1,
            },
            skipped_reasons: {
              multi_allelic: 1,
              symbolic_or_unrepresentable: 1,
              not_in_region: 1,
              invalid_allele: 1,
              invalid_genotype: 1,
              ref_unverifiable: 1,
              filter_not_pass: 1,
              ref_mismatch: 54,
            },
          }
        : null,
    notes: notes ?? (status === "failed" ? FAILURE_NOTE : null),
    created_at: "2026-12-03T00:00:00Z",
  }
}

function artifactPayload() {
  return {
    kind: "consensus_sequence",
    tool: "variant-consensus",
    tool_version: "1.0",
    adapter: "reference:ucsc:v1",
    params: {
      chrom: "chr1",
      start: REGION_START,
      end: REGION_END,
      region_bp: REGION_END - REGION_START + 1,
      genome: "hg38",
      assembly: "grch38",
      assembly_declared: false,
      document_id: DOCUMENT_ID,
      document_sha256: "f".repeat(64),
      sample: "S1",
      het_mode: "iupac",
      phasing:
        "none (single sample S1; het sites shown as ALT; no haplotype phasing)",
      include_filtered: false,
    },
    reference: {
      genome: "hg38",
      accession: "UCSC hg38",
      source: "ucsc-getData-sequence",
      source_url: "https://api.genome.ucsc.edu/getData/sequence?...",
      fetched_at: "2026-12-03T00:00:01Z",
      response_sha256: "a".repeat(64),
      sequence_sha256: "e".repeat(64),
      cache_key_sha256: "b".repeat(64),
      cache_hit: false,
    },
    consensus_sequence: CONSENSUS.sequence,
    consensus_sequence_sha256: "d".repeat(64),
    reference_sequence: REFERENCE,
    reference_sequence_sha256: "e".repeat(64),
    chemistry: {
      gc_percent: 50.0,
      n_non_acgt_bases: 0,
      tm_celsius: 61.4,
      tm_inputs: {
        na_concentration_m: 0.05,
        strand_concentration_m: 5e-7,
      },
      cpg: {
        n: CONSENSUS.sequence.length,
        n_c: 525,
        n_g: 525,
        n_cpg: 100,
        observed_expected: 0.38,
      },
      cpg_island: false,
      cpg_island_window_bp: 200,
      cpg_island_rule: "GC ≥ 50% and O/E ≥ 0.6 over a 200 bp window",
      tm_note: null,
      citations: [
        "SantaLucia 1998, PNAS 95:1460-1465 (unified NN parameters)",
        "Gardiner-Garden & Frommer 1987, J Mol Biol 196:261-282",
      ],
    },
    applied: CONSENSUS.applied.map((variant, index) => ({
      chrom: "1",
      pos: variant.pos,
      id: index === 0 ? "rs123" : null,
      ref: variant.ref,
      alt: variant.alt,
      qual: index === 0 ? 60 : 42,
      filter: "PASS",
      gt: index === 0 ? ["0/1"] : ["1/1"],
      line: index + 1,
      genotype_class: index === 0 ? "het" : "hom_alt",
      het_mode: "iupac",
      // Issue 118: het rendering changed the spliced base, so the
      // applied table must show REF, ALT, and the rendered ALT.
      rendered_alt: index === 0 ? "R" : variant.alt,
      ...(index === 0
        ? { het_note: "het SNV rendered as IUPAC ambiguity code R (T/G)" }
        : {}),
    })),
    skipped: [
      {
        chrom: "1",
        pos: 1200,
        id: null,
        ref: "C",
        alt: "A,T",
        qual: null,
        filter: "PASS",
        gt: ["1/2"],
        reason: "multi_allelic",
        line: 2,
      },
      {
        chrom: "1",
        pos: 1800,
        id: null,
        ref: "T",
        alt: "<DEL>",
        qual: null,
        filter: "PASS",
        gt: ["0/1"],
        reason: "symbolic_or_unrepresentable",
        line: 3,
      },
      {
        chrom: "1",
        pos: 1400,
        id: null,
        ref: "A",
        alt: "XYZ",
        qual: null,
        filter: "PASS",
        gt: ["0/1"],
        reason: "invalid_allele",
        line: 6,
      },
      {
        chrom: "1",
        pos: 1450,
        id: null,
        ref: "A",
        alt: "G",
        qual: null,
        filter: "PASS",
        gt: ["0/2"],
        reason: "invalid_genotype",
        line: 7,
      },
      {
        chrom: "1",
        pos: 1475,
        id: null,
        ref: "N",
        alt: "G",
        qual: null,
        filter: "PASS",
        gt: ["0/1"],
        reason: "ref_unverifiable",
        line: 8,
      },
      {
        chrom: "1",
        pos: 1500,
        id: "rs999",
        ref: "G",
        alt: "A",
        qual: 5,
        filter: "LowQual",
        gt: ["0/1"],
        reason: "filter_not_pass",
        line: 5,
      },
      // Generated rows so the panel must paginate (60 listed skips,
      // rendered 50 at a time) instead of rendering unbounded.
      ...Array.from({ length: 54 }, (_, i) => ({
        chrom: "1",
        pos: 1600 + i,
        id: null,
        ref: "A",
        alt: "T",
        qual: null,
        filter: "PASS",
        gt: ["0/1"],
        reason: "ref_mismatch",
        line: 100 + i,
      })),
    ],
    counts: {
      records: 63,
      applied: 2,
      skipped: 61,
      skipped_in_region: 60,
      out_of_region: 1,
    },
  }
}

const EMPTY_LIST = { data: [], count: 0 }

function regionsJson() {
  return {
    document_id: DOCUMENT_ID,
    total_variants: 63,
    contigs: [
      { chrom: "chr1", variant_count: 60, first_pos: 1020, last_pos: 3050 },
      {
        chrom: "chr17",
        variant_count: 3,
        first_pos: 7676600,
        last_pos: 7677200,
      },
    ],
    contigs_truncated: false,
    first_variant: { chrom: "chr1", pos: 1020 },
    suggestions: [
      {
        chrom: "chr1",
        start: 520,
        end: 3550,
        kind: "densest_cluster",
        variant_count: 60,
        reason: "Densest variant cluster on chr1, padded.",
      },
      {
        chrom: "chr17",
        start: 7676100,
        end: 7677700,
        kind: "densest_cluster",
        variant_count: 3,
        reason: "Densest variant cluster on chr17, padded.",
      },
    ],
    region_cap_bp: 50000,
    suggestion_padding_bp: 500,
  }
}

async function mockDocumentAndConsensus(
  page: Page,
  options: {
    runStatuses: string[]
    samples?: string[]
    regions?: ReturnType<typeof regionsJson>
    regionsDelayMs?: number
    historyRuns?: ReturnType<typeof runJson>[]
    findings?: { id: string; title: string; status: string }[]
  },
) {
  const sampleNames = options.samples ?? ["S1", "S2"]
  let runCalls = 0
  let consensusPosts = 0
  let lastConsensusBody: Record<string, unknown> | null = null
  let lastEvidenceBody: Record<string, unknown> | null = null
  let evidenceAttached = false
  await page.route(/\/api\/v1\//, async (route, request) => {
    const url = new URL(request.url())
    const path = url.pathname
    const _method = request.method()

    if (path.endsWith(`/documents/${DOCUMENT_ID}/consensus/runs`)) {
      const runs = options.historyRuns ?? []
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          document_id: DOCUMENT_ID,
          data: runs,
          count: runs.length,
        }),
      })
    }
    if (/\/projects\/[^/]+\/findings$/.test(path)) {
      const findings = (options.findings ?? []).map((finding) => ({
        id: finding.id,
        project_id: "c0000000-0000-4000-8000-000000000001",
        title: finding.title,
        summary: "Claim summary.",
        status: finding.status,
        validation_state: "unvalidated",
        created_by: null,
        supersedes_id: null,
        version: 1,
        created_at: "2026-12-03T00:00:00Z",
        updated_at: "2026-12-03T00:00:00Z",
        evidence: evidenceAttached
          ? [
              {
                id: "e0000000-0000-4000-8000-000000000001",
                finding_id: finding.id,
                target_type: "run",
                target_id: RUN_ID,
                quote_or_field: lastEvidenceBody?.quote_or_field ?? null,
                role: lastEvidenceBody?.role ?? "supporting",
                added_by: null,
                created_at: "2026-12-03T00:00:00Z",
                label: "variant-consensus",
              },
            ]
          : [],
      }))
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ data: findings, count: findings.length }),
      })
    }
    if (/\/findings\/[^/]+\/evidence$/.test(path)) {
      lastEvidenceBody = request.postDataJSON() as Record<string, unknown>
      evidenceAttached = true
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "e0000000-0000-4000-8000-000000000001",
          finding_id: path.split("/")[4],
          target_type: lastEvidenceBody.target_type,
          target_id: lastEvidenceBody.target_id,
          quote_or_field: lastEvidenceBody.quote_or_field ?? null,
          role: lastEvidenceBody.role,
          added_by: null,
          created_at: "2026-12-03T00:00:00Z",
          label: "variant-consensus",
        }),
      })
    }
    if (path.endsWith(`/documents/${DOCUMENT_ID}/consensus/regions`)) {
      if (options.regionsDelayMs) {
        await new Promise((resolve) =>
          setTimeout(resolve, options.regionsDelayMs),
        )
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(options.regions ?? regionsJson()),
      })
    }
    if (path.endsWith(`/documents/${DOCUMENT_ID}/consensus/samples`)) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          document_id: DOCUMENT_ID,
          samples: sampleNames,
          sites_only: sampleNames.length === 0,
          default_sample: sampleNames[0] ?? null,
        }),
      })
    }
    if (path.endsWith(`/documents/${DOCUMENT_ID}/consensus`)) {
      consensusPosts += 1
      lastConsensusBody = request.postDataJSON() as Record<string, unknown>
      return route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify(runJson("queued")),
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
              kind: "consensus_sequence",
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
        options.runStatuses[Math.min(runCalls, options.runStatuses.length - 1)],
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
    if (path === `/api/v1/uploads/consensus-fixture.vcf`) {
      return route.fulfill({
        status: 200,
        contentType: "text/plain",
        body: "fixture",
      })
    }
    if (path.includes(`/documents/${DOCUMENT_ID}/`)) {
      // validations, jobs, cross-validation listing — degrade to empty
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
  return {
    consensusPosts: () => consensusPosts,
    lastConsensusBody: () => lastConsensusBody,
    lastEvidenceBody: () => lastEvidenceBody,
  }
}

test.use({ storageState: { cookies: [], origins: [] } })

test("consensus counts: region breakdown, with old-artifact fallback", () => {
  // New artifact: in-region skips listed, out-of-region counted only.
  const current = {
    records: 63,
    applied: 2,
    skipped: 61,
    skipped_in_region: 60,
    out_of_region: 1,
  }
  expect(resolveConsensusCounts(current)).toEqual({
    records: 63,
    applied: 2,
    skipped: 61,
    skippedInRegion: 60,
    outOfRegion: 1,
    hasRegionBreakdown: true,
  })
  expect(formatConsensusCounts(current)).toBe(
    "2 applied · 60 skipped in region · 1 outside region",
  )
  // Old artifact without the breakdown: plain total, never relabelled
  // as in-region (its skipped list may contain out-of-region rows).
  const legacy = { records: 4, applied: 2, skipped: 3 }
  expect(resolveConsensusCounts(legacy).hasRegionBreakdown).toBe(false)
  expect(formatConsensusCounts(legacy)).toBe("2 applied · 3 skipped")
})

test("consensus track: run lifecycle, pagination, toggle, skip panel", async ({
  page,
}) => {
  page.on("pageerror", (err) =>
    console.log("PAGEERROR:", String(err).slice(0, 900)),
  )
  const email = `consensus-happy-${Date.now()}@example.com`
  await apiRegister(email)
  const mock = await mockDocumentAndConsensus(page, {
    runStatuses: ["queued", "running", "succeeded", "succeeded"],
  })

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.goto(`/documents/${DOCUMENT_ID}`)
  await expect(page.getByTestId("consensus-panel")).toBeVisible()
  await expect(page.getByTestId("consensus-genome")).toContainText(
    "Auto (defaults to hg38)",
  )

  // Issue 118: the region prefills from the document's own variants
  // (densest cluster), not chr1:1-1000, and chips apply suggestions.
  await expect(page.getByTestId("consensus-regions-summary")).toContainText(
    "63 variants in this document (chr1: 60",
  )
  await expect(page.getByTestId("consensus-chrom")).toHaveValue("chr1")
  await expect(page.getByTestId("consensus-start")).toHaveValue("520")
  await expect(page.getByTestId("consensus-end")).toHaveValue("3550")
  const chips = page.getByTestId("consensus-region-suggestion")
  await expect(chips).toHaveCount(2)
  await chips.nth(1).click()
  await expect(page.getByTestId("consensus-chrom")).toHaveValue("chr17")
  await expect(page.getByTestId("consensus-start")).toHaveValue("7676100")
  await expect(page.getByTestId("consensus-end")).toHaveValue("7677700")

  // Issue 113: non-PASS opt-in exists and defaults off
  const includeFiltered = page.getByTestId("consensus-include-filtered")
  await expect(includeFiltered).toBeVisible()
  await expect(includeFiltered).not.toBeChecked()
  await expect(
    page.getByText("Include variants that failed FILTER (not PASS)"),
  ).toBeVisible()

  // Issue 117: sample picker defaults to the first header sample, het
  // mode defaults to showing ALT, and the copy says whose genome this is
  const sampleSelect = page.getByTestId("consensus-sample")
  await expect(sampleSelect).toContainText("S1")
  await expect(page.getByTestId("consensus-het-mode")).toContainText(
    "Het sites: show ALT",
  )
  await expect(page.getByTestId("consensus-sample-summary")).toContainText(
    "Consensus for sample S1; het sites shown as ALT",
  )
  await sampleSelect.click()
  await expect(
    page.getByRole("option", { name: "Union of all samples (synthetic)" }),
  ).toBeVisible()
  await page.getByRole("option", { name: "S2", exact: true }).click()
  await expect(sampleSelect).toContainText("S2")
  await page.getByTestId("consensus-het-mode").click()
  await page.getByRole("option", { name: "Het sites: IUPAC ambiguity" }).click()
  await expect(page.getByTestId("consensus-sample-summary")).toContainText(
    "Consensus for sample S2; het SNVs shown as IUPAC ambiguity codes",
  )

  // queue the run; the panel polls queued → running → succeeded
  await page.getByTestId("consensus-chrom").fill("chr1")
  await page.getByTestId("consensus-start").fill(String(REGION_START))
  await page.getByTestId("consensus-end").fill(String(REGION_END))
  await page.getByTestId("consensus-run-button").click()

  await expect(page.getByTestId("consensus-run-status")).toContainText(
    "succeeded",
    { timeout: 15_000 },
  )
  expect(mock.lastConsensusBody()?.include_filtered).toBe(false)
  expect(mock.lastConsensusBody()?.sample).toBe("S2")
  expect(mock.lastConsensusBody()?.het_mode).toBe("iupac")

  // the track renders page 1: ruler rows, coloured bases, markers
  const track = page.getByTestId("consensus-track")
  await expect(track).toBeVisible()
  await expect(track).toContainText("1001") // first row position label
  await expect(track).toContainText("GT") // region content is visible

  // pagination: 2100 bp → 2 pages of 2,000 bp at 60 bp rows
  await expect(page.getByText(/Page 1 of 2/)).toBeVisible()
  const rowStarts = page.getByTestId("track-row-start")
  await expect(rowStarts.first()).toHaveText(String(REGION_START))
  await page.getByTestId("track-next-page").click()
  await expect(page.getByText(/Page 2 of 2/)).toBeVisible()
  await expect(page.getByTestId("track-next-page")).toBeDisabled()
  await page.getByTestId("track-previous-page").click()
  await expect(page.getByText(/Page 1 of 2/)).toBeVisible()

  // reference/consensus toggle: the active side renders as bg-primary
  await page.getByTestId("reference-view-button").click()
  await expect(page.getByTestId("reference-view-button")).toHaveClass(
    /bg-primary/,
  )
  await expect(page.getByTestId("consensus-view-button")).not.toHaveClass(
    /bg-primary/,
  )
  await expect(track).toBeVisible()
  await page.getByTestId("consensus-view-button").click()
  await expect(page.getByTestId("consensus-view-button")).toHaveClass(
    /bg-primary/,
  )

  // skipped records panel with machine-readable reasons
  const skipPanel = page.getByTestId("skipped-variants-panel")
  await expect(skipPanel).toBeVisible()
  await expect(skipPanel).toContainText("multi_allelic")
  await expect(skipPanel).toContainText("symbolic_or_unrepresentable")
  // Issue 115: out-of-region records are counted, not listed as rows.
  await expect(skipPanel).not.toContainText("not_in_region")
  await expect(skipPanel).toContainText(
    "1 record outside the region is counted in the totals above, not listed here",
  )
  await expect(page.getByTestId("consensus-run-counts")).toContainText(
    "2 applied · 60 skipped in region · 1 outside region of 63 records",
  )
  await expect(page.getByTestId("consensus-counts-badge")).toContainText(
    "2 applied · 60 skipped in region · 1 outside region",
  )
  await expect(page.getByTestId("consensus-sample-badge")).toContainText(
    "sample S1 · het iupac",
  )
  await expect(skipPanel).toContainText("filter_not_pass")
  // Issue 114: allele/genotype validation reasons are explained, with GT
  await expect(skipPanel).toContainText("invalid_allele")
  await expect(skipPanel).toContainText("not spelled with A/C/G/T/N bases")
  await expect(skipPanel).toContainText("invalid_genotype")
  await expect(skipPanel).toContainText("GT 0/2")
  await expect(skipPanel).toContainText("ref_unverifiable")
  await expect(skipPanel).toContainText(
    "REF contains N, so it cannot be verified",
  )
  await expect(skipPanel).toContainText("FILTER LowQual")
  await expect(skipPanel).toContainText("QUAL 5")
  await expect(skipPanel).toContainText("rs999")
  await expect(page.getByTestId("skipped-variant-row").first()).toContainText(
    "Multiple ALT alleles at one site",
  )

  // Issue 115: the skipped list paginates at 50 rows, never unbounded.
  await expect(page.getByTestId("skipped-variant-row")).toHaveCount(50)
  await expect(page.getByTestId("skipped-showing-count")).toContainText(
    "Showing 50 of 60 skipped records",
  )
  await page.getByTestId("skipped-show-more").click()
  await expect(page.getByTestId("skipped-variant-row")).toHaveCount(60)
  await page.getByTestId("skipped-show-fewer").click()
  await expect(page.getByTestId("skipped-variant-row")).toHaveCount(50)

  // Level 2: illustrative helix — real sequence, schematic geometry, caption
  const helix = page.getByTestId("consensus-helix")
  await expect(helix).toBeVisible()
  await expect(page.getByTestId("consensus-helix-caption")).toContainText(
    "Illustrative B-DNA model · sequence real · geometry schematic.",
  )
  await expect(helix).toHaveAttribute("role", "img")
  const helixFigure = page.getByTestId("consensus-helix-card").locator("figure")
  await expect(helixFigure).toHaveAttribute(
    "aria-label",
    /1 applied variant rung/,
  )

  // prefers-reduced-motion must not break the helix
  await page.emulateMedia({ reducedMotion: "reduce" })
  await expect(helix).toBeVisible()
  await page.emulateMedia({ reducedMotion: "no-preference" })

  // Story 68-D chemistry summary with citations; issue 116 collapsed
  // the duplicated helix copy into this single panel.
  await expect(page.getByTestId("helix-chemistry")).toHaveCount(0)
  for (const testId of ["track-chemistry"]) {
    const block = page.getByTestId(testId)
    await expect(block).toBeVisible()
    // 2,100 bp region: Tm is gated off past 100 bp (issue 116), so the
    // fixture's stamped Tm must not render as a meaningful value.
    await expect(block).toContainText("Tm shown for sequences up to 100 bp")
    await expect(block).not.toContainText("61.4 °C")
    await expect(block).toContainText("50.0 %")
    await expect(block).toContainText("0.38")
    await expect(block).toContainText("no")
    await expect(block).toContainText("SantaLucia 1998")
    await expect(block).toContainText("Gardiner-Garden")
  }

  // Issue 118: applied-variants table with rendered ALT shown
  const appliedPanel = page.getByTestId("applied-variants-panel")
  await expect(appliedPanel).toBeVisible()
  await expect(page.getByTestId("applied-variant-row")).toHaveCount(2)
  const firstApplied = page.getByTestId("applied-variant-row").first()
  await expect(firstApplied).toContainText("chr1:1020")
  await expect(firstApplied).toContainText("T→G (rendered R)")
  await expect(firstApplied).toContainText("0/1")
  await expect(firstApplied).toContainText("PASS")
  await expect(firstApplied).toContainText("60")
  await expect(firstApplied).toContainText("rs123")
  await expect(firstApplied).toContainText("het")
  await expect(page.getByTestId("applied-variant-row").nth(1)).toContainText(
    "hom_alt",
  )

  // Issue 118: FASTA download/copy and provenance manifest download
  const exportPanel = page.getByTestId("consensus-export-panel")
  await expect(exportPanel).toBeVisible()
  await expect(page.getByTestId("consensus-fasta-header")).toContainText(
    `>OmicTerms consensus chr1:${REGION_START}-${REGION_END} genome=hg38 assembly=grch38 sample=S1 het_mode=iupac tool=variant-consensus+1.0 sha256:${"d".repeat(64)}`,
  )
  const [fastaDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("consensus-download-fasta").click(),
  ])
  expect(fastaDownload.suggestedFilename()).toBe(
    `omicterms-consensus-chr1-${REGION_START}-${REGION_END}.fa`,
  )
  const fastaText = readFileSync((await fastaDownload.path())!, "utf-8")
  const fastaLines = fastaText.trimEnd().split("\n")
  expect(fastaLines[0]).toContain("sha256:")
  expect(fastaLines.slice(1).join("")).toBe(CONSENSUS.sequence)
  expect(fastaLines[1]).toHaveLength(60)

  await page.context().grantPermissions(["clipboard-read", "clipboard-write"])
  await page.getByTestId("consensus-copy-fasta").click()
  await expect(page.getByTestId("consensus-export-feedback")).toContainText(
    "FASTA copied to clipboard.",
  )
  const clipboardText = await page.evaluate(() =>
    navigator.clipboard.readText(),
  )
  expect(clipboardText).toBe(fastaText)

  const [manifestDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByTestId("consensus-download-manifest").click(),
  ])
  expect(manifestDownload.suggestedFilename()).toBe(
    `omicterms-consensus-chr1-${REGION_START}-${REGION_END}.manifest.json`,
  )
  const manifest = JSON.parse(
    readFileSync((await manifestDownload.path())!, "utf-8"),
  )
  expect(manifest.kind).toBe("omicterms_consensus_provenance")
  expect(manifest.input_document.document_id).toBe(DOCUMENT_ID)
  expect(manifest.input_document.sha256).toBe("f".repeat(64))
  expect(manifest.input_document.sha256_source).toBe("artifact")
  expect(manifest.tool).toEqual({
    name: "variant-consensus",
    version: "1.0",
    adapter: "reference:ucsc:v1",
  })
  expect(manifest.reference.accession).toBe("UCSC hg38")
  expect(manifest.reference.sequence_sha256).toBe("e".repeat(64))
  expect(manifest.consensus.sequence_sha256).toBe("d".repeat(64))
  expect(manifest.counts.applied).toBe(2)
  expect(manifest.counts.applied_listed).toBe(2)
  expect(manifest.applied_variants).toHaveLength(2)

  // a11y scoped to the consensus panel
  const results = await new AxeBuilder({ page })
    .include('[data-testid="consensus-panel"]')
    .analyze()
  expect(results.violations).toEqual([])
})

test("consensus: failed run surfaces the failure reason", async ({ page }) => {
  const email = `consensus-failed-${Date.now()}@example.com`
  await apiRegister(email)
  const mock = await mockDocumentAndConsensus(page, {
    runStatuses: ["queued", "failed", "failed"],
  })

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.goto(`/documents/${DOCUMENT_ID}`)
  await expect(page.getByTestId("consensus-sample")).toContainText("S1")
  await page.getByTestId("consensus-include-filtered").click()
  await expect(page.getByTestId("consensus-include-filtered")).toBeChecked()
  await page.getByTestId("consensus-run-button").click()
  expect(mock.lastConsensusBody()?.include_filtered).toBe(true)
  // Defaults stamp the first sample and ALT het rendering.
  expect(mock.lastConsensusBody()?.sample).toBe("S1")
  expect(mock.lastConsensusBody()?.het_mode).toBe("alt")
  await expect(page.getByTestId("consensus-run-status")).toContainText(
    "failed",
    { timeout: 15_000 },
  )
  await expect(page.getByTestId("consensus-run-error")).toContainText(
    "conflicts",
  )
})

// Issue 112: marker positions after a length-changing indel. Consensus
// markers shift by the net length change of earlier applied indels; a
// variant's own indel does not shift its own marker, and reference-view
// markers never shift. Pure helper test — no page needed.
test("consensus marker offsets shift after indels, reference offsets do not", () => {
  const regionStart = 1001
  const applied = [
    { pos: 1010, ref: "A", alt: "ATTTT" }, // +4 insertion
    { pos: 1020, ref: "ACG", alt: "A" }, // -2 deletion
    { pos: 1030, ref: "C", alt: "T" }, // SNV after net +2 shift
  ]
  expect(referenceMarkerOffsets(applied, regionStart)).toEqual([9, 19, 29])
  expect(consensusMarkerOffsets(applied, regionStart)).toEqual([9, 23, 31])

  // Deletion first: downstream markers shift back.
  const deletionFirst = [
    { pos: 1005, ref: "ACGT", alt: "A" }, // -3 deletion
    { pos: 1015, ref: "G", alt: "A" },
  ]
  expect(consensusMarkerOffsets(deletionFirst, regionStart)).toEqual([4, 11])
  expect(referenceMarkerOffsets(deletionFirst, regionStart)).toEqual([4, 14])

  // Input order does not matter; offsets come back in position order.
  expect(consensusMarkerOffsets([...applied].reverse(), regionStart)).toEqual([
    9, 23, 31,
  ])
})

// Issue 117: a sites-only VCF has no sample to pick — the panel says so,
// het mode is labelled inapplicable, and the request sends sample null.
test("consensus: sites-only VCF sends no sample", async ({ page }) => {
  const email = `consensus-sites-${Date.now()}@example.com`
  await apiRegister(email)
  const mock = await mockDocumentAndConsensus(page, {
    runStatuses: ["queued", "succeeded", "succeeded"],
    samples: [],
  })

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.goto(`/documents/${DOCUMENT_ID}`)
  await expect(page.getByTestId("consensus-sites-only")).toContainText(
    "Sites-only VCF — no sample columns",
  )
  await expect(page.getByTestId("consensus-sample-summary")).toContainText(
    "Sites-only VCF (no sample columns): the ALT applies at each site; het mode does not apply",
  )
  await page.getByTestId("consensus-run-button").click()
  await expect(page.getByTestId("consensus-run-status")).toContainText(
    "succeeded",
    { timeout: 15_000 },
  )
  expect(mock.lastConsensusBody()?.sample).toBeNull()
  expect(mock.lastConsensusBody()?.het_mode).toBe("alt")
})

// Issue 118: FASTA/manifest pure helpers — header fields, 60 bp wrap,
// provenance fields, and honest not-recorded values for old artifacts.
test("consensus export helpers: FASTA header, wrap, manifest provenance", () => {
  const artifact = artifactPayload() as unknown as ConsensusArtifact
  const fasta = buildConsensusFasta(artifact)
  const lines = fasta.trimEnd().split("\n")
  expect(lines[0]).toBe(
    `>OmicTerms consensus chr1:${REGION_START}-${REGION_END} ` +
      `genome=hg38 assembly=grch38 sample=S1 het_mode=iupac ` +
      `tool=variant-consensus+1.0 sha256:${"d".repeat(64)}`,
  )
  expect(lines.slice(1).every((line) => line.length <= 60)).toBe(true)
  expect(lines.slice(1).join("")).toBe(CONSENSUS.sequence)
  expect(consensusFastaFilename(artifact)).toBe(
    `omicterms-consensus-chr1-${REGION_START}-${REGION_END}.fa`,
  )
  expect(consensusManifestFilename(artifact)).toBe(
    `omicterms-consensus-chr1-${REGION_START}-${REGION_END}.manifest.json`,
  )

  const manifest = buildConsensusManifest(artifact)
  expect(manifest.input_document.sha256).toBe("f".repeat(64))
  expect(manifest.input_document.sha256_source).toBe("artifact")
  expect(manifest.params.sample).toBe("S1")
  expect(manifest.reference.source).toBe("ucsc-getData-sequence")
  expect(manifest.counts.skipped_listed).toBe(artifact.skipped.length)

  // Old artifact without the stamps: fallback sha is labelled, and
  // with no fallback the manifest says unavailable instead of guessing.
  const legacy = structuredClone(artifact)
  delete legacy.params.document_sha256
  delete legacy.consensus_sequence_sha256
  const withFallback = buildConsensusManifest(legacy, {
    documentSha256: "f".repeat(64),
  })
  expect(withFallback.input_document.sha256_source).toBe("document")
  const withoutFallback = buildConsensusManifest(legacy)
  expect(withoutFallback.input_document.sha256).toBeNull()
  expect(withoutFallback.input_document.sha256_source).toBe("unavailable")
  expect(withoutFallback.input_document.note).toContain("not stamped")
  expect(buildConsensusFasta(legacy).split("\n")[0]).toContain(
    "sha256:not-recorded",
  )
})

// Issue 118: a manual edit made before suggestions arrive is never
// overridden by the prefill.
test("consensus: manual region edit is not overridden by suggestions", async ({
  page,
}) => {
  const email = `consensus-manual-${Date.now()}@example.com`
  await apiRegister(email)
  await mockDocumentAndConsensus(page, {
    runStatuses: ["queued"],
    regionsDelayMs: 1500,
  })

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.goto(`/documents/${DOCUMENT_ID}`)
  await expect(page.getByTestId("consensus-panel")).toBeVisible()
  await page.getByTestId("consensus-chrom").fill("chr7")
  await page.getByTestId("consensus-start").fill("100")
  await page.getByTestId("consensus-end").fill("200")
  // Suggestions arrive after the edit; the form keeps the user's region.
  await expect(page.getByTestId("consensus-regions-summary")).toBeVisible()
  await expect(page.getByTestId("consensus-chrom")).toHaveValue("chr7")
  await expect(page.getByTestId("consensus-start")).toHaveValue("100")
  await expect(page.getByTestId("consensus-end")).toHaveValue("200")
})

// Issue 118: honest empty state when the document has no variants.
test("consensus: no variants shows the empty suggestion state", async ({
  page,
}) => {
  const email = `consensus-empty-${Date.now()}@example.com`
  await apiRegister(email)
  await mockDocumentAndConsensus(page, {
    runStatuses: ["queued"],
    regions: {
      document_id: DOCUMENT_ID,
      total_variants: 0,
      contigs: [],
      contigs_truncated: false,
      first_variant: null,
      suggestions: [],
      region_cap_bp: 50000,
      suggestion_padding_bp: 500,
    },
  })

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.goto(`/documents/${DOCUMENT_ID}`)
  await expect(page.getByTestId("consensus-regions-empty")).toContainText(
    "No variant records in this document",
  )
  await expect(page.getByTestId("consensus-region-suggestion")).toHaveCount(0)
})

// Issue 119: aligned diff helper — SNV, anchored insertion/deletion
// gap columns, het IUPAC/mask rendering, and exact consensus
// reconstruction from the applied list. Pure helper test.
test("consensus diff aligns SNVs, indels, and het rendering", () => {
  const regionStart = 101
  const reference = "ACGTACGTACGT"
  const applied = [
    // SNV at 102: C -> T
    { pos: 102, ref: "C", alt: "T", line: 1 },
    // Anchored insertion at 105: A -> AGGG (3 inserted bases)
    { pos: 105, ref: "A", alt: "AGGG", line: 2 },
    // Anchored deletion at 109: ACGT -> A (3 deleted bases)
    { pos: 109, ref: "ACGT", alt: "A", line: 3 },
  ]
  const diff = buildConsensusDiff(reference, applied, regionStart)
  expect(diff.consensusSequence).toBe("ATGTAGGGCGTA")
  expect(diff.changedColumns).toBe(7) // 1 SNV + 3 inserted + 3 deleted
  const insertions = diff.columns.filter((c) => c.kind === "insertion")
  expect(insertions.map((c) => c.consensusBase)).toEqual(["G", "G", "G"])
  expect(insertions.every((c) => c.refBase === null)).toBe(true)
  // Inserted bases follow the anchor at 105.
  expect(insertions.every((c) => c.refPos === 105)).toBe(true)
  const deletions = diff.columns.filter((c) => c.kind === "deletion")
  expect(deletions.map((c) => c.refBase)).toEqual(["C", "G", "T"])
  expect(deletions.every((c) => c.consensusBase === null)).toBe(true)
  expect(deletions.map((c) => c.refPos)).toEqual([110, 111, 112])
  const substitution = diff.columns.find((c) => c.kind === "substitution")
  expect(substitution).toMatchObject({
    refBase: "C",
    consensusBase: "T",
    refPos: 102,
    changed: true,
  })
  // Anchor bases align as matches belonging to their variant.
  expect(diff.variantColumnIndex["2-105"]).toBe(4)
  expect(diff.columns[4]).toMatchObject({
    refBase: "A",
    consensusBase: "A",
    kind: "match",
    variantKey: "2-105",
  })
  expect(diff.variantColumnIndex["3-109"]).toBe(11)

  // Het IUPAC rendering: the diff shows the rendered code, not ALT.
  const iupac = buildConsensusDiff(
    "ACGT",
    [{ pos: 102, ref: "C", alt: "T", rendered_alt: "Y", line: 1 }],
    regionStart,
  )
  expect(iupac.consensusSequence).toBe("AYGT")
  expect(iupac.columns[1]).toMatchObject({
    refBase: "C",
    consensusBase: "Y",
    kind: "substitution",
  })

  // Het mask_n indel: Ns of ALT length, length change preserved.
  const masked = buildConsensusDiff(
    "ACGTACGT",
    [
      {
        pos: 102,
        ref: "CG",
        alt: "CGTT",
        rendered_alt: "NNNN",
        line: 1,
      },
    ],
    regionStart,
  )
  expect(masked.consensusSequence).toBe("ANNNNTACGT")
  expect(masked.columns.filter((c) => c.kind === "insertion")).toHaveLength(2)

  // No applied variants: identity alignment, nothing changed.
  const identity = buildConsensusDiff(reference, [], regionStart)
  expect(identity.consensusSequence).toBe(reference)
  expect(identity.changedColumns).toBe(0)
})

// Issue 119: run history survives reload (load a past succeeded run
// without queueing), diff view shows aligned changed bases, applied
// table click pages/highlights/focuses the track, and the run
// attaches as finding evidence through the existing API.
test("consensus: history load, diff view, locate variant, attach evidence", async ({
  page,
}) => {
  const email = `consensus-history-${Date.now()}@example.com`
  await apiRegister(email)
  const failedRun = {
    ...runJson("failed"),
    id: "a0000000-0000-4000-8000-000000000099",
    parameters: {
      chrom: "chr1",
      start: 1,
      end: 10,
      genome: "hg38",
      sample: "S1",
      het_mode: "alt",
      include_filtered: false,
      document_id: DOCUMENT_ID,
    },
  }
  const mock = await mockDocumentAndConsensus(page, {
    runStatuses: ["succeeded"],
    historyRuns: [runJson("succeeded"), failedRun],
    findings: [
      {
        id: "d0000000-0000-4000-8000-000000000001",
        title: "Consensus carries the call",
        status: "draft",
      },
      {
        id: "d0000000-0000-4000-8000-000000000002",
        title: "Published claim",
        status: "published",
      },
    ],
  })

  await page.goto("/login")
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
  await page.getByRole("button", { name: "Log In" }).click()
  await page.waitForURL("/")

  await page.goto(`/documents/${DOCUMENT_ID}`)
  const history = page.getByTestId("consensus-history-panel")
  await expect(history).toBeVisible()
  await expect(page.getByTestId("consensus-history-row")).toHaveCount(2)
  await expect(history).toContainText("succeeded")
  await expect(history).toContainText("failed")
  await expect(history).toContainText("conflicts")
  await expect(history).toContainText(
    "2 applied · 60 skipped in region · 1 outside region",
  )

  // Load the past succeeded run — no new run is queued.
  await page.getByTestId("consensus-history-load").first().click()
  await expect(page.getByTestId("consensus-run-status")).toContainText(
    "succeeded",
    { timeout: 15_000 },
  )
  expect(mock.consensusPosts()).toBe(0)
  await expect(page.getByTestId("consensus-track")).toBeVisible()
  await expect(
    page.getByTestId("consensus-history-load").first(),
  ).toContainText("Loaded")

  // Diff view: aligned rows, het IUPAC base in the consensus row,
  // changed-column summary, no mismatch note for a faithful artifact.
  await page.getByTestId("diff-view-button").click()
  await expect(page.getByTestId("diff-view-button")).toHaveClass(/bg-primary/)
  const diff = page.getByTestId("consensus-diff")
  await expect(diff).toBeVisible()
  await expect(page.getByTestId("consensus-diff-summary")).toContainText(
    "2 changed columns from 2 applied variants",
  )
  await expect(page.getByTestId("consensus-diff-summary")).not.toContainText(
    "does not exactly reproduce",
  )
  await expect(page.getByTestId("diff-consensus-row").first()).toContainText(
    "R",
  )
  await expect(page.getByTestId("diff-ref-row").first()).toContainText("T")

  // Clicking the second applied variant pages the track to it,
  // highlights the row, and focuses its anchor.
  await page.getByTestId("applied-variant-locate").nth(1).click()
  await expect(page.getByText(/Page 2 of 2/)).toBeVisible()
  await expect(page.getByTestId("applied-variant-row").nth(1)).toHaveAttribute(
    "data-highlighted",
    "true",
  )
  await expect(page.getByTestId("consensus-highlight-status")).toContainText(
    "chr1:3050",
  )
  await expect
    .poll(() => page.evaluate(() => document.activeElement?.id ?? ""))
    .toBe("consensus-variant-anchor-2-3050")

  // Attach the loaded run as supporting evidence on the draft finding.
  const attachPanel = page.getByTestId("consensus-attach-panel")
  await expect(attachPanel).toBeVisible()
  await expect(page.getByTestId("consensus-attach-button")).toBeDisabled()
  await page.getByTestId("consensus-attach-finding").click()
  await expect(
    page.getByRole("option", { name: /Published claim.*evidence frozen/ }),
  ).toBeDisabled()
  await page.getByRole("option", { name: /Consensus carries the call/ }).click()
  await page.getByTestId("consensus-attach-button").click()
  await expect(page.getByTestId("consensus-attach-feedback")).toContainText(
    "Attached this consensus run as supporting evidence",
    { timeout: 15_000 },
  )
  expect(mock.lastEvidenceBody()?.target_type).toBe("run")
  expect(mock.lastEvidenceBody()?.target_id).toBe(RUN_ID)
  expect(mock.lastEvidenceBody()?.role).toBe("supporting")
  expect(
    (mock.lastEvidenceBody()?.quote_or_field as { region?: string })?.region,
  ).toBe(`chr1:${REGION_START}-${REGION_END}`)
  // After the refetch the run reads as already attached; no duplicate.
  await expect(page.getByTestId("consensus-attach-button")).toBeDisabled()

  const results = await new AxeBuilder({ page })
    .include('[data-testid="consensus-panel"]')
    .analyze()
  expect(results.violations).toEqual([])
})
