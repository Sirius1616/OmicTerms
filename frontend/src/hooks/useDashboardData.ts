import { useQuery } from "@tanstack/react-query"
import type { DashboardFixtures } from "@/fixtures/dashboard"
import type { FindingsPanelRow } from "@/hooks/useFindings"
import { loadAllFindings } from "@/hooks/useFindings"
import { isFixtureModeEnabled } from "@/lib/fixtures"
import { documentsApi } from "@/services/documents"
import { hierarchyApi } from "@/services/hierarchy"
import type { ProvenanceEventPublic } from "@/services/provenance"
import { parseServerDate } from "@/utils/format"
import { useDevFixtures } from "./useDevFixtures"

const FIXTURE_ACTION_BY_KIND: Record<string, string> = {
  upload: "document.uploaded",
  failed: "extraction.failed",
  validation: "validation.run",
  analysis: "extraction.started",
  finding: "metadata.updated",
}

function fixtureEvents(
  fixtures: DashboardFixtures | null,
): ProvenanceEventPublic[] {
  if (!fixtures) return []
  return fixtures.activity.map((event) => ({
    id: event.id,
    project_id: null,
    actor_type: "system",
    actor_id: null,
    action: FIXTURE_ACTION_BY_KIND[event.kind] ?? "metadata.updated",
    entity_type: "document",
    entity_id: "",
    payload: { fixtureText: event.text },
    occurred_at: event.timestamp,
    request_id: null,
  }))
}

export type IntegrityMetric = {
  /** Numeric value when known, else null (rendered as an honest dash). */
  value: number | null
  /** Optional ratio for "have / total" style metrics. */
  numerator?: number
  denominator?: number
  context: string
}

async function loadDashboardFixtures(): Promise<DashboardFixtures | null> {
  // Guarded by a statically-analysable DEV check so the  fixture module is
  // dropped from production bundles.
  if (!import.meta.env.DEV) return null
  if (!isFixtureModeEnabled()) return null
  const mod = await import("@/fixtures/dashboard")
  return mod.dashboardFixtures
}

export function useDashboardData() {
  const { enabled: fixturesEnabled } = useDevFixtures()

  const documentsQuery = useQuery({
    queryKey: ["documents"],
    queryFn: () => documentsApi.listDocuments({ limit: 100 }),
  })

  const projectsQuery = useQuery({
    queryKey: ["projectsTree"],
    queryFn: () => hierarchyApi.listProjectsTree(),
  })

  const findingsQuery = useQuery({
    queryKey: ["findings", "all"],
    queryFn: loadAllFindings,
  })

  const fixturesQuery = useQuery({
    queryKey: ["fixtures", "dashboard"],
    queryFn: loadDashboardFixtures,
    enabled: fixturesEnabled,
  })

  const documents = documentsQuery.data?.data ?? []
  const projects = projectsQuery.data?.data ?? []

  const documentCount = documentsQuery.data?.count ?? 0
  const extractingCount = documents.filter(
    (document) => document.extraction_status === "pending",
  ).length
  const failedCount = documents.filter(
    (document) => document.extraction_status === "failed",
  ).length

  const projectsCount = projectsQuery.data?.count ?? projects.length
  const experimentsCount = projects.reduce(
    (total, project) => total + (project.experiments?.length ?? 0),
    0,
  )
  const samplesCount = projects.reduce(
    (total, project) =>
      total +
      (project.experiments ?? []).reduce(
        (inner, experiment) => inner + (experiment.samples?.length ?? 0),
        0,
      ),
    0,
  )

  const recentFiles = [...documents]
    .sort(
      (a, b) =>
        parseServerDate(b.uploaded_at).getTime() -
        parseServerDate(a.uploaded_at).getTime(),
    )
    .slice(0, 5)

  const findingsPanel: FindingsPanelRow[] = findingsQuery.data ?? []

  const fixtures = fixturesQuery.data ?? null

  // Real integrity metrics from the fetched records (audit issue 103) — these
  // were hardcoded 0/null with "lands in M2" copy while checksums and
  // validation already existed.
  const checksummed = documents.filter((document) => document.sha256).length
  const validated = documents.filter(
    (document) => document.validation_error_count != null,
  )
  const withErrors = validated.filter(
    (document) => (document.validation_error_count ?? 0) > 0,
  ).length
  const findingsWithEvidence = findingsPanel.filter(
    (row) => (row.finding.evidence?.length ?? 0) > 0,
  ).length

  const integrity: Record<string, IntegrityMetric> = {
    checksums: fixtures
      ? {
          value: fixtures.integrity.datasetsWithChecksums.have,
          numerator: fixtures.integrity.datasetsWithChecksums.have,
          denominator: fixtures.integrity.datasetsWithChecksums.total,
          context: "fixture data",
        }
      : {
          value: checksummed,
          numerator: checksummed,
          denominator: documents.length,
          context: "SHA-256 recorded on upload",
        },
    validationRuns: fixtures
      ? { value: fixtures.integrity.validationRuns, context: "fixture data" }
      : {
          value: validated.length,
          context: `${withErrors} with errors · ${
            documents.length - validated.length
          } not validated`,
        },
    provenanceCoverage: fixtures
      ? {
          value: fixtures.integrity.provenanceCoverage,
          context: "fixture data",
        }
      : findingsPanel.length
        ? {
            value: findingsWithEvidence / findingsPanel.length,
            context: `${findingsWithEvidence} of ${findingsPanel.length} findings cite evidence`,
          }
        : { value: null, context: "no findings yet" },
  }

  return {
    documents,
    documentsQuery,
    projects,
    projectsQuery,
    findingsQuery,
    findingsPanel,
    fixtures,
    fixturesEnabled,
    fixtureActivity: fixtureEvents(fixtures),
    counts: {
      projects: projectsCount,
      experiments: experimentsCount,
      samples: samplesCount,
      documents: documentCount,
      extracting: extractingCount,
      failed: failedCount,
    },
    recentFiles,
    integrity,
  }
}
