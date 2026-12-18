import type {
  AnalysisArtifactsPublic,
  AnalysisRunPublic,
  DatasetMetadataPublic,
} from "@/client"
import { ConsensusService, DocumentsService, RunsService } from "@/client"

export type AppliedVariant = {
  chrom: string
  pos: number
  id: string | null
  ref: string
  alt: string
  qual: number | null
  filter: string
  gt: string[]
  line: number
}

export type ConsensusChemistry = {
  gc_percent: number | null
  n_non_acgt_bases: number
  tm_celsius: number | null
  // Absent on artifacts stored before the Tm length gate; the UI then
  // applies the same 100 bp limit itself.
  tm_max_length_bp?: number
  tm_inputs: {
    na_concentration_m: number
    strand_concentration_m: number
  }
  cpg: {
    n: number
    n_c: number
    n_g: number
    n_cpg: number
    observed_expected: number | null
  }
  cpg_island: boolean | null
  cpg_island_window_bp: number
  cpg_island_rule: string
  // Sliding-window scan detail; absent on older artifacts.
  cpg_island_qualifying_windows?: number
  cpg_island_best_window?: {
    start_offset_bp: number
    end_offset_bp: number
    length_bp: number
    gc_percent: number
    observed_expected: number | null
    n_cpg: number
  } | null
  tm_note: string | null
  citations: string[]
}

export type SkippedVariant = AppliedVariant & {
  reason: string
}

export type ConsensusArtifact = {
  kind: "consensus_sequence"
  tool: string
  tool_version: string
  adapter: string
  params: {
    chrom: string
    start: number
    end: number
    region_bp: number
    genome: string
    assembly: string
    assembly_declared: boolean
    document_id: string
    phasing: string
    include_filtered: boolean
  }
  reference: {
    genome: string
    accession: string
    source: string
    source_url: string
    response_sha256: string
    sequence_sha256?: string
    cache_key_sha256: string
    // Run-specific retrieval facts: only present on artifacts stored
    // before they moved to the run runtime_info for determinism.
    fetched_at?: string
    cache_hit?: boolean
  }
  consensus_sequence: string
  consensus_sequence_sha256?: string
  reference_sequence: string
  reference_sequence_sha256?: string
  chemistry: ConsensusChemistry
  applied: AppliedVariant[]
  skipped: SkippedVariant[]
  counts: {
    records: number
    applied: number
    // Backward-compatible total: skipped_in_region + out_of_region.
    // The breakdown fields are absent on artifacts stored before
    // issue 115, whose skipped list may still contain out-of-region rows.
    skipped: number
    skipped_in_region?: number
    out_of_region?: number
  }
}

export type ConsensusArtifactPayload = ConsensusArtifact

export const consensusApi = {
  async queueConsensus(
    documentId: string,
    body: {
      chrom: string
      start: number
      end: number
      genome?: string
      include_filtered?: boolean
    },
  ): Promise<AnalysisRunPublic> {
    return ConsensusService.createConsensusRun({
      documentId,
      requestBody: {
        chrom: body.chrom,
        start: body.start,
        end: body.end,
        genome: body.genome,
        include_filtered: body.include_filtered ?? false,
      },
    })
  },

  async getRun(runId: string): Promise<AnalysisRunPublic> {
    return RunsService.readRun({ runId })
  },

  async listRunArtifacts(runId: string): Promise<AnalysisArtifactsPublic> {
    return RunsService.listRunArtifacts({ runId })
  },

  /** Download an artifact (FileResponse) and parse its JSON payload. */
  async fetchArtifactPayload(
    runId: string,
    artifactId: string,
  ): Promise<ConsensusArtifactPayload> {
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
      return response as ConsensusArtifactPayload
    }
    const text =
      typeof response === "string" ? response : await (response as Blob).text()
    return JSON.parse(text) as ConsensusArtifactPayload
  },

  async getMetadata(documentId: string): Promise<DatasetMetadataPublic | null> {
    try {
      return (await DocumentsService.getDocumentMetadata({
        id: documentId,
      })) as DatasetMetadataPublic
    } catch {
      // 404 (no metadata declared yet) is a normal state here.
      return null
    }
  },
}
