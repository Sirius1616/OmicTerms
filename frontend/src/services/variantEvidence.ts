import type { AnalysisArtifactsPublic, AnalysisRunPublic } from "@/client"
import { RunsService, VariantEvidenceService } from "@/client"

export type RetrievalMeta = {
  source: string
  version_sha256?: string
  snapshot_file?: string | null
  fetched_at?: string | null
  source_url?: string | null
  records?: number | null
  note?: string | null
}

export type ClinvarEvidence =
  | {
      status: "matched"
      clinical_significance: string | null
      condition: string | null
      review_status: string | null
      retrieval: RetrievalMeta
    }
  | { status: "absent"; retrieval: RetrievalMeta }
  | { status: "not_configured"; retrieval: RetrievalMeta }

export type GnomadEvidence =
  | {
      status: "matched"
      grpmax_af: number | null
      popmax_af: number | null
      popmax_pop: string | null
      hom_count: number | null
      retrieval: RetrievalMeta
    }
  | { status: "absent"; retrieval: RetrievalMeta }
  | { status: "assembly_undeclared"; retrieval: RetrievalMeta }
  | { status: "not_configured"; retrieval: RetrievalMeta }

export type VepEvidence =
  | {
      status: "matched"
      consequence: string | null
      amino_acids: string | null
      gene_id: string | null
      gene_symbol: string | null
      transcript_id: string | null
      retrieval: RetrievalMeta
    }
  | { status: "absent"; retrieval: RetrievalMeta }
  | { status: "not_configured"; retrieval: RetrievalMeta }

export type DroppedRecord = {
  chrom: string
  pos: number
  ref: string
  alt: string
  reason: string
  line: number
}

export type DossierVariant = {
  key: string
  chrom: string
  pos: number
  ref: string
  alt: string
  rsid: string | null
  line: number
  clinvar: ClinvarEvidence
  gnomad: GnomadEvidence
  vep: VepEvidence
  trinucleotide_context: { context: string; retrieval: RetrievalMeta } | null
}

export type VariantEvidenceArtifact = {
  kind: "variant_evidence_dossier"
  tool: string
  tool_version: string
  adapter: string
  params: {
    document_id: string
    assembly: string | null
    assembly_declared: boolean
    max_variants: number
    prioritized_by: string
  }
  disclaimer: string
  sources: {
    clinvar: RetrievalMeta
    gnomad: RetrievalMeta
    vep: RetrievalMeta
    reference: RetrievalMeta
  }
  variants: DossierVariant[]
  dropped: DroppedRecord[]
  truncation: {
    flagged: boolean
    total_records: number
    included: number
    cap: number
    prioritized_by: string
  }
  qc: {
    ti_tv: {
      transitions: number
      transversions: number
      ratio: number | null
      snv_count: number
    }
    per_chrom_density: {
      chrom: string
      variants: number
      contig_length_bp: number | null
      variants_per_mb: number | null
    }[]
    af_spectrum: Record<string, number>
  }
  counts: {
    records: number
    dropped: number
    included: number
    trinucleotide_contexts: number
  }
}

export const variantEvidenceApi = {
  async queueDossier(documentId: string): Promise<AnalysisRunPublic> {
    return VariantEvidenceService.createVariantDossierRun({ documentId })
  },

  async listRuns(documentId: string): Promise<AnalysisRunPublic[]> {
    return VariantEvidenceService.listVariantDossierRuns({ documentId })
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
  ): Promise<VariantEvidenceArtifact> {
    const response = (await RunsService.downloadRunArtifact({
      runId,
      artifactId,
    })) as unknown
    if (
      response &&
      typeof response === "object" &&
      "kind" in (response as object)
    ) {
      return response as VariantEvidenceArtifact
    }
    const text =
      typeof response === "string" ? response : await (response as Blob).text()
    return JSON.parse(text) as VariantEvidenceArtifact
  },
}
