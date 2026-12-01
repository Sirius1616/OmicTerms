import type {
  AnalysisArtifactsPublic,
  AnalysisRunPublic,
  ProjectTreePublic,
} from "@/client"
import { DocumentsService, ProjectsService, RunsService } from "@/client"

export type DeArtifact = {
  kind: "de_results"
  group_a: string
  group_b: string
  tested_features: number
  excluded_features: number
  excluded_reason: string | null
  significant_features_q_lt_0_05: number
  top_feature: string | null
  results: Array<{
    feature: string
    mean_a: number
    mean_b: number
    log2fc: number
    t_stat: number
    p_value: number
    q_value: number
  }>
}

export type PcaArtifact = {
  kind: "pca_results"
  components: number
  sample_count: number
  feature_count: number
  excluded_features: number
  excluded_reason: string | null
  explained_variance_ratio: number[]
  sample_labels: string[]
  coordinates: number[][]
  group_labels: Record<string, string[]>
}

export type AnalysisArtifactPayload = DeArtifact | PcaArtifact

export const analysisApi = {
  async listProjectsTree(): Promise<ProjectTreePublic> {
    return ProjectsService.readProjectsTree()
  },

  async listDocuments() {
    return DocumentsService.readDocuments({ limit: 100 })
  },

  async listProjectRuns(
    projectId: string,
  ): Promise<{ data: AnalysisRunPublic[]; count: number }> {
    return RunsService.listProjectRuns({ projectId, limit: 50 })
  },

  async createAnalysis(
    experimentId: string,
    type: "de" | "pca",
    datasetId: string,
    groups: Record<string, string[]>,
  ): Promise<AnalysisRunPublic> {
    return RunsService.createAnalysis({
      experimentId,
      requestBody: { type, dataset_id: datasetId, groups },
    })
  },

  async listRunArtifacts(runId: string): Promise<AnalysisArtifactsPublic> {
    return RunsService.listRunArtifacts({ runId })
  },

  /** Download an artifact (FileResponse) and parse its JSON payload. */
  async fetchArtifactPayload(
    runId: string,
    artifactId: string,
  ): Promise<AnalysisArtifactPayload> {
    const response = (await RunsService.downloadRunArtifact({
      runId,
      artifactId,
    })) as unknown
    // The generated axios client may hand back a parsed object, a string,
    // or a Blob depending on content-type handling.
    if (
      response &&
      typeof response === "object" &&
      "kind" in (response as object)
    ) {
      return response as AnalysisArtifactPayload
    }
    const text =
      typeof response === "string" ? response : await (response as Blob).text()
    return JSON.parse(text) as AnalysisArtifactPayload
  },
}
