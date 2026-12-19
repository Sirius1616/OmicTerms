import { useQuery } from "@tanstack/react-query"
import { AudioWaveform } from "lucide-react"

import { OpenAPI } from "@/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import type { ConsensusArtifact } from "@/services/consensus"

export type TranscriptomicsResult = {
  chrom: string
  pos: number
  ref: string
  alt: string
  status: string
  reason?: string
  gene_symbol?: string | null
  gene_id?: string | null
  gtex?: {
    status: string
    reason?: string
    dataset?: string
    gencode_id?: string
    tissue_count?: number
    median_of_medians_tpm?: number
    min_median_tpm?: number
    max_median_tpm?: number
    top_tissues?: { tissue: string; median_tpm: number }[]
    url?: string
    licence?: string
  }
  own_rnaseq?: {
    status: string
    reason?: string
    refusals?: string[]
    documents?: {
      filename: string
      match: string
      identifier: string
      unit: string
      samples: { sample: string; value: number }[]
    }[]
  }
  splicing_evidence?: { status: string; reason: string }
}

export type TranscriptomicsResponse = {
  status: string
  stamps: {
    gtex: { source: string; licence: string; retrieved_at: string }
  }
  results: TranscriptomicsResult[]
}

const MAX_VARIANTS = 50

export async function fetchTranscriptomicsForVariants(
  documentId: string,
  assembly: "GRCh38" | "GRCh37",
  variants: { chrom: string; pos: number; ref: string; alt: string }[],
): Promise<TranscriptomicsResponse> {
  const token = localStorage.getItem("access_token")
  const response = await fetch(
    `${OpenAPI.BASE}/api/v1/documents/${documentId}/consensus/transcriptomics`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        assembly,
        variants: variants.slice(0, MAX_VARIANTS),
      }),
    },
  )
  if (!response.ok)
    throw new Error(`Transcriptomics evidence failed: ${response.status}`)
  return (await response.json()) as TranscriptomicsResponse
}

export function fetchTranscriptomics(
  documentId: string,
  artifact: ConsensusArtifact,
): Promise<TranscriptomicsResponse> {
  return fetchTranscriptomicsForVariants(
    documentId,
    artifact.params.assembly === "GRCh37" ? "GRCh37" : "GRCh38",
    artifact.applied.map((v) => ({
      chrom: v.chrom,
      pos: v.pos,
      ref: v.ref,
      alt: v.alt,
    })),
  )
}

/** Story 67-D transcriptomics: GTEx median TPM by tissue for the
 * annotated gene + own RNA-seq gene row from same-project expression
 * documents. Expression is context only, never an impact claim;
 * splicing evidence is explicitly refused (gene-level data cannot
 * measure splicing). Research annotation only. */
export default function TranscriptomicsPanel({
  documentId,
  artifact,
  selectedVariantIndex,
  onSelectVariant,
}: {
  documentId: string
  artifact: ConsensusArtifact
  selectedVariantIndex: number | null
  onSelectVariant: (index: number) => void
}) {
  const query = useQuery({
    queryKey: [
      "consensus-transcriptomics",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchTranscriptomics(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  if (artifact.applied.length === 0) return null
  const data = query.data

  return (
    <Card data-testid="transcriptomics-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <AudioWaveform className="size-4 text-primary" />
          Transcriptomics — gene expression context (67-D)
        </CardTitle>
        <CardDescription>
          GTEx median expression by tissue for the annotated gene, plus this
          gene's row in your own project RNA-seq if present. Expression is
          context only — it does not establish variant impact. Research
          annotation only. Only the gene symbol leaves the server.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {query.isPending ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="transcriptomics-loading"
          >
            Fetching GTEx expression context…
          </p>
        ) : query.isError || !data ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="transcriptomics-unavailable"
          >
            Transcriptomics evidence unavailable right now — the reconstruction
            above is unaffected. Nothing is guessed.
          </p>
        ) : (
          <>
            <div className="flex flex-col gap-2">
              {data.results.map((r, i) => {
                const selected = selectedVariantIndex === i
                const gtex = r.gtex
                const own = r.own_rnaseq
                return (
                  <div
                    key={`${r.pos}-${i}`}
                    className={`rounded-lg border px-3 py-2 ${
                      selected
                        ? "border-[var(--color-omics-variants)]"
                        : "border-border/60"
                    }`}
                    data-testid="transcriptomics-row"
                    aria-current={selected || undefined}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        className="h-auto px-1 font-mono text-[13px]"
                        onClick={() => onSelectVariant(i)}
                      >
                        {r.chrom}:{r.pos.toLocaleString()} {r.ref}→{r.alt}
                      </Button>
                      {r.status === "not_applicable" ? (
                        <Badge
                          variant="secondary"
                          data-testid="transcriptomics-badge"
                        >
                          Expression: n/a (no annotated gene)
                        </Badge>
                      ) : r.status !== "ok" ? (
                        <Badge
                          variant="secondary"
                          data-testid="transcriptomics-badge"
                        >
                          Expression: unavailable
                        </Badge>
                      ) : (
                        <>
                          <Badge
                            variant="outline"
                            data-testid="transcriptomics-badge"
                          >
                            {r.gene_symbol} · GTEx{" "}
                            {gtex?.status === "ok"
                              ? `median ${gtex.median_of_medians_tpm?.toFixed(1)} TPM across ${gtex.tissue_count} tissues`
                              : (gtex?.status ?? "unavailable")}
                          </Badge>
                          <Badge
                            variant="outline"
                            data-testid="own-rnaseq-badge"
                          >
                            Own RNA-seq:{" "}
                            {own?.status === "ok"
                              ? "gene row found"
                              : (own?.status ?? "not available").replace(
                                  /_/g,
                                  " ",
                                )}
                          </Badge>
                        </>
                      )}
                    </div>
                    <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
                      {r.status !== "ok" ? (
                        <>
                          <dt className="text-muted-foreground">Expression</dt>
                          <dd>{r.reason ?? "Unavailable."}</dd>
                        </>
                      ) : (
                        <>
                          <dt className="text-muted-foreground">GTEx</dt>
                          <dd>
                            {gtex?.status === "ok" ? (
                              <>
                                {r.gene_symbol} ({gtex.gencode_id}) median TPM
                                by tissue, {gtex.dataset}: range{" "}
                                {gtex.min_median_tpm?.toFixed(2)}–
                                {gtex.max_median_tpm?.toFixed(2)} TPM across{" "}
                                {gtex.tissue_count} tissues; highest in{" "}
                                {(gtex.top_tissues ?? [])
                                  .map(
                                    (t) =>
                                      `${t.tissue} ${t.median_tpm.toFixed(1)}`,
                                  )
                                  .join(", ")}
                                . Gene-level context only.{" "}
                                <a
                                  href={gtex.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="underline"
                                >
                                  GTEx gene page
                                </a>{" "}
                                ({gtex.licence})
                              </>
                            ) : (
                              (gtex?.reason ??
                              "unavailable in this fetch — expression context unassessed, not absent.")
                            )}
                          </dd>
                          <dt className="text-muted-foreground">Own RNA-seq</dt>
                          <dd>
                            {own?.status === "ok"
                              ? (own.documents ?? [])
                                  .map(
                                    (d) =>
                                      `${d.filename} (${d.match.replace(/_/g, " ")} ${d.identifier}): ${d.samples
                                        .map((s) => `${s.sample} ${s.value}`)
                                        .join(
                                          ", ",
                                        )} — ${d.unit}, not compared to GTEx TPM`,
                                  )
                                  .join("; ")
                              : (own?.reason ??
                                "not available — named gap, not assumed.")}
                          </dd>
                          <dt className="text-muted-foreground">Splicing</dt>
                          <dd>{r.splicing_evidence?.reason}</dd>
                        </>
                      )}
                    </dl>
                  </div>
                )
              })}
            </div>
            <p
              className="text-xs text-muted-foreground"
              data-testid="transcriptomics-stamp"
            >
              Source: {data.stamps.gtex.source} ({data.stamps.gtex.licence}) ·
              gene mapping via Ensembl VEP · retrieved{" "}
              {new Date(data.stamps.gtex.retrieved_at).toLocaleString()}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  )
}
