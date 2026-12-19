import { useQuery } from "@tanstack/react-query"
import { Microscope } from "lucide-react"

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

export type AnnotationResult = {
  chrom: string
  pos: number
  ref: string
  alt: string
  status: string
  most_severe_consequence?: string | null
  gene_symbol?: string | null
  transcript_id?: string | null
  mane_select?: string | null
  canonical?: boolean
  biotype?: string | null
  strand?: number | null
  impact?: string | null
  consequence_terms?: string[]
  hgvsc?: string | null
  hgvsp?: string | null
  exon?: string | null
  intron?: string | null
  codons?: string | null
  amino_acids?: string | null
  alphamissense?: {
    am_pathogenicity?: number
    am_class?: string
  } | null
  predictors?: PredictorPanel | null
}

export type PredictorPanel = {
  cadd: {
    status: string
    phred?: number | null
    raw?: number | null
    direction: string
    licence?: string
  }
  revel: {
    status: string
    score?: number | null
    direction: string
    licence?: string
  }
  alphamissense: {
    status: string
    score?: number | null
    class?: string | null
    direction: string
    licence?: string
  }
  esm: {
    status: string
    score?: number | null
    direction: string
    reason?: string
  }
  spliceai: {
    status: string
    max_delta?: number | null
    deltas?: Record<string, number | null>
    symbol?: string | null
    heuristic?: boolean
    direction: string
    licence?: string
  }
  agreement: {
    deleterious_direction: number
    benign_direction: number
    indeterminate: number
    unavailable_or_not_applicable: number
    concordant: boolean
  }
}

export type AnnotationResponse = {
  status: string
  stamp: {
    source: string
    assembly: string
    ensembl_release: number | null
    pinned_release: number
    retrieved_at: string
  }
  results: AnnotationResult[]
}

export type AnnotateVariantInput = {
  chrom: string
  pos: number
  ref: string
  alt: string
}

/** Shared VEP annotation fetch (issues 129/135): applied variants and
 * what-if hypothetical alleles go through the same endpoint/logic. */
export async function fetchAnnotationsForVariants(
  documentId: string,
  assembly: "GRCh38" | "GRCh37",
  variants: AnnotateVariantInput[],
): Promise<AnnotationResponse> {
  const token = localStorage.getItem("access_token")
  const response = await fetch(
    `${OpenAPI.BASE}/api/v1/documents/${documentId}/consensus/annotate`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ assembly, variants: variants.slice(0, 200) }),
    },
  )
  if (!response.ok) throw new Error(`Annotation failed: ${response.status}`)
  return (await response.json()) as AnnotationResponse
}

export async function fetchAnnotations(
  documentId: string,
  artifact: ConsensusArtifact,
): Promise<AnnotationResponse> {
  return fetchAnnotationsForVariants(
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

const CODING = new Set([
  "missense_variant",
  "stop_gained",
  "stop_lost",
  "start_lost",
  "frameshift_variant",
  "inframe_insertion",
  "inframe_deletion",
  "synonymous_variant",
  "splice_donor_variant",
  "splice_acceptor_variant",
])

/** Transcript + consequence layer (issue 129). Values come only from
 * the Ensembl VEP response; absence/failure is shown, never filled in. */
export default function ConsequencePanel({
  documentId,
  artifact,
  onSelectVariant,
}: {
  documentId: string
  artifact: ConsensusArtifact
  onSelectVariant: (index: number) => void
}) {
  const query = useQuery({
    queryKey: [
      "consensus-annotate",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchAnnotations(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  if (artifact.applied.length === 0) return null
  const data = query.data
  const { start, end } = artifact.params

  return (
    <Card data-testid="consequence-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Microscope className="size-4 text-primary" />
          Transcript &amp; consequence
        </CardTitle>
        <CardDescription>
          Ensembl VEP annotation of the applied variants (MANE Select transcript
          preferred). Research annotation only — not a clinical classification.
          Only variant coordinates leave the server; no sample or project data
          is sent.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {/* Region track: variant markers only — exon boundaries are not
            drawn unless returned by the annotation source. */}
        <div
          className="relative h-10 rounded-lg border border-border/60 bg-muted/30"
          data-testid="consequence-track"
        >
          <div className="absolute left-2 right-2 top-1/2 h-0.5 -translate-y-1/2 bg-border" />
          {artifact.applied.map((v, i) => (
            <button
              key={`${v.pos}-${v.line}`}
              type="button"
              aria-label={`Select variant ${v.chrom}:${v.pos} ${v.ref} to ${v.alt}`}
              onClick={() => onSelectVariant(i)}
              className="absolute top-1/2 h-6 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded bg-[var(--color-omics-variants)]"
              style={{
                left: `${2 + (96 * (v.pos - start)) / Math.max(1, end - start)}%`,
              }}
            />
          ))}
        </div>
        <div className="flex justify-between text-[11px] text-muted-foreground">
          <span className="font-mono">
            {artifact.params.chrom}:{start.toLocaleString()}
          </span>
          <span className="font-mono">
            {artifact.params.chrom}:{end.toLocaleString()}
          </span>
        </div>

        {query.isPending ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="consequence-loading"
          >
            Annotating applied variants with Ensembl VEP…
          </p>
        ) : query.isError || data?.status === "unavailable" ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="consequence-unavailable"
          >
            Annotation unavailable right now — the reconstruction above is
            unaffected. Try again later; no consequence is guessed.
          </p>
        ) : data ? (
          <>
            <div className="flex flex-col gap-2">
              {data.results.map((r, i) => {
                const terms = r.consequence_terms ?? []
                const coding = terms.some((t) => CODING.has(t))
                return (
                  <div
                    key={`${r.pos}-${i}`}
                    className="rounded-lg border border-border/60 px-3 py-2"
                    data-testid="consequence-row"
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
                      {terms.map((t) => (
                        <Badge
                          key={t}
                          variant={coding ? "default" : "secondary"}
                        >
                          {t}
                        </Badge>
                      ))}
                      {r.impact ? (
                        <Badge variant="outline">impact {r.impact}</Badge>
                      ) : null}
                      {!coding && r.status === "ok" ? (
                        <span className="text-xs text-muted-foreground">
                          non-coding — no protein change claimed
                        </span>
                      ) : null}
                    </div>
                    {r.status === "ok" ? (
                      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
                        <dt className="text-muted-foreground">
                          Gene / transcript
                        </dt>
                        <dd>
                          {r.gene_symbol ?? "—"} · {r.transcript_id ?? "—"}
                          {r.mane_select
                            ? ` · MANE Select ${r.mane_select}`
                            : ""}
                          {r.canonical && !r.mane_select ? " · canonical" : ""}
                          {r.strand
                            ? ` · ${r.strand < 0 ? "minus" : "plus"} strand`
                            : ""}
                        </dd>
                        {r.exon || r.intron ? (
                          <>
                            <dt className="text-muted-foreground">Location</dt>
                            <dd>
                              {r.exon ? `exon ${r.exon}` : `intron ${r.intron}`}
                            </dd>
                          </>
                        ) : null}
                        {r.hgvsc ? (
                          <>
                            <dt className="text-muted-foreground">HGVS c.</dt>
                            <dd className="break-all font-mono text-xs">
                              {r.hgvsc}
                            </dd>
                          </>
                        ) : null}
                        {r.hgvsp ? (
                          <>
                            <dt className="text-muted-foreground">HGVS p.</dt>
                            <dd
                              className="break-all font-mono text-xs"
                              data-testid="consequence-hgvsp"
                            >
                              {r.hgvsp}
                            </dd>
                          </>
                        ) : null}
                        {r.codons || r.amino_acids ? (
                          <>
                            <dt className="text-muted-foreground">Codon</dt>
                            <dd className="font-mono text-xs">
                              {r.codons ?? ""}{" "}
                              {r.amino_acids ? `(${r.amino_acids})` : ""}
                            </dd>
                          </>
                        ) : null}
                      </dl>
                    ) : (
                      <p className="mt-1 text-xs text-muted-foreground">
                        No transcript consequence returned for this variant.
                      </p>
                    )}
                  </div>
                )
              })}
            </div>
            <p
              className="text-xs text-muted-foreground"
              data-testid="consequence-stamp"
            >
              Source: {data.stamp.source} · {data.stamp.assembly} · Ensembl
              release {data.stamp.ensembl_release ?? "unknown"}
              {data.stamp.ensembl_release !== null &&
              data.stamp.ensembl_release !== data.stamp.pinned_release
                ? ` (pinned expectation ${data.stamp.pinned_release})`
                : ""}{" "}
              · retrieved {new Date(data.stamp.retrieved_at).toLocaleString()}
            </p>
          </>
        ) : null}
      </CardContent>
    </Card>
  )
}
