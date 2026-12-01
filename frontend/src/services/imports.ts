import type {
  ImportJobsPublic,
  ProjectTreePublic,
  RepositoryImportPublic,
  RepositoryImportsPublic,
} from "@/client"
import { ImportsService, ProjectsService } from "@/client"

export type GeoSeriesMetadata = {
  accession: string
  title: string
  summary: string
  organism: string
  platform_id: string
  pubmed_id: string | null
  samples: string[]
  supplementary_files: string[]
  matrix_url: string
  fetched_at: string
  source: string
}

export function parseSeriesMetadata(
  importRow: RepositoryImportPublic,
): GeoSeriesMetadata | null {
  if (!importRow.metadata_json) {
    return null
  }
  try {
    return JSON.parse(importRow.metadata_json) as GeoSeriesMetadata
  } catch {
    return null
  }
}

export const importsApi = {
  async create(payload: {
    accession: string
    projectId?: string | null
    experimentId?: string | null
  }): Promise<RepositoryImportPublic> {
    return ImportsService.createImport({
      repo: "geo",
      accession: payload.accession,
      projectId: payload.projectId ?? undefined,
      experimentId: payload.experimentId ?? undefined,
    })
  },

  async list(): Promise<RepositoryImportsPublic> {
    return ImportsService.listImports()
  },

  async get(importId: string): Promise<RepositoryImportPublic> {
    return ImportsService.getImport({ id: importId })
  },

  async listJobs(importId: string): Promise<ImportJobsPublic> {
    return ImportsService.listImportJobs({ id: importId })
  },

  async listProjectsTree(): Promise<ProjectTreePublic> {
    return ProjectsService.readProjectsTree()
  },
}
