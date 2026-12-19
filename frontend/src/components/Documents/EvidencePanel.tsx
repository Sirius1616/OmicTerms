import { useQuery } from "@tanstack/react-query"
import { ShieldCheck } from "lucide-react"

import { OpenAPI } from "@/client"
import { fetchAnnotations } from "@/components/Documents/ConsequencePanel"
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

type GnomadSection = {
  af?: number | null
  ac?: number | null
  an?: number | null
  popmax?: {
    population: string
    af: number
    ac: number
    an: number
  } | null
} | null

export type EvidenceResult = {
  chrom: string
  pos: number
  ref: string
  alt: string
  gnomad: {
    status: string
    variant_id?: string
    genome?: GnomadSection
    exome?: GnomadSection
  }
  clinvar: {
    status: string
    accession?: string
    title?: string
    classification?: string | null
    review_status?: string | null
    review_stars?: number | null
    last_evaluated?: string | null
    conditions?: string[]
    conflicting?: boolean
    other_alleles_at_position?: number
  }
}

export type EvidenceResponse = {
  status: string
  stamps: {
    gnomad: { source: string; dataset_label: string; retrieved_at: string }
    clinvar: { source: string; assembly: string; retrieved_at: string }
  }
  results: EvidenceResult[]
}

const MAX_EVIDENCE_VARIANTS = 50

/** Shared evidence fetch (issues 133/135): applied variants and
 * what-if hypothetical alleles use the same endpoint/logic. */
export async function fetchEvidenceForVariants(
  documentId: string,
  assembly: "GRCh38" | "GRCh37",
  variants: { chrom: string; pos: number; ref: string; alt: string }[],
): Promise<EvidenceResponse> {
  const token = localStorage.getItem("access_token")
  const response = await fetch(
    `${OpenAPI.BASE}/api/v1/documents/${documentId}/consensus/evidence`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        assembly,
        variants: variants.slice(0, MAX_EVIDENCE_VARIANTS),
      }),
    },
  )
  if (!response.ok) throw new Error(`Evidence failed: ${response.status}`)
  return (await response.json()) as EvidenceResponse
}

async function fetchEvidence(
  documentId: string,
  artifact: ConsensusArtifact,
): Promise<EvidenceResponse> {
  return fetchEvidenceForVariants(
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

export function formatAf(af: number | null | undefined): string {
  if (af === null || af === undefined) return "—"
  if (af === 0) return "0 (observed, AC 0)"
  return af < 0.001 ? af.toExponential(2) : af.toFixed(4)
}

export function clinvarVariant(
  classification: string | null | undefined,
): "default" | "secondary" | "destructive" | "outline" {
  const text = (classification ?? "").toLowerCase()
  if (text.includes("conflicting")) return "outline"
  if (text.includes("pathogenic")) return "destructive"
  if (text.includes("benign")) return "secondary"
  return "outline"
}

/** Phase C evidence badges (issue 133): gnomAD population frequency,
 * ClinVar source assertions, AlphaMissense computational prediction.
 * Absence is shown as absence; conflicts are shown as conflicts.
 * Research annotation only — not a clinical classification. */
export default function EvidencePanel({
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
      "consensus-evidence",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchEvidence(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })
  // AlphaMissense rides the Phase B VEP annotation (shared cache key
  // with ConsequencePanel, so no duplicate upstream request).
  const annotation = useQuery({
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

  return (
    <Card data-testid="evidence-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldCheck className="size-4 text-primary" />
          Evidence badges
        </CardTitle>
        <CardDescription>
          Population frequency (gnomAD), clinical assertions (ClinVar, shown as
          the source states them, conflicts included), and AlphaMissense
          computational prediction for missense variants. Research annotation
          only — not a clinical classification by OmicTerms. Only variant
          coordinates leave the server.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {query.isPending ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="evidence-loading"
          >
            Fetching gnomAD and ClinVar evidence…
          </p>
        ) : query.isError || !data ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="evidence-unavailable"
          >
            Evidence unavailable right now — the reconstruction above is
            unaffected. No evidence is guessed.
          </p>
        ) : (
          <>
            <div className="flex flex-col gap-2">
              {data.results.map((r, i) => {
                const am = annotation.data?.results[i]?.alphamissense
                const terms =
                  annotation.data?.results[i]?.consequence_terms ?? []
                const missense = terms.includes("missense_variant")
                const selected = selectedVariantIndex === i
                return (
                  <div
                    key={`${r.pos}-${i}`}
                    className={`rounded-lg border px-3 py-2 ${
                      selected
                        ? "border-[var(--color-omics-variants)]"
                        : "border-border/60"
                    }`}
                    data-testid="evidence-row"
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
                      {r.clinvar.status === "ok" ? (
                        <Badge
                          variant={clinvarVariant(r.clinvar.classification)}
                          data-testid="clinvar-badge"
                        >
                          ClinVar:{" "}
                          {r.clinvar.classification ?? "no classification"}
                          {r.clinvar.review_stars !== null &&
                          r.clinvar.review_stars !== undefined
                            ? ` · ${r.clinvar.review_stars}★`
                            : ""}
                        </Badge>
                      ) : (
                        <Badge variant="secondary" data-testid="clinvar-badge">
                          ClinVar:{" "}
                          {r.clinvar.status === "not_observed"
                            ? "not observed"
                            : "unavailable"}
                        </Badge>
                      )}
                      {r.gnomad.status === "ok" ? (
                        <Badge variant="outline" data-testid="gnomad-badge">
                          gnomAD AF genome {formatAf(r.gnomad.genome?.af)} ·
                          exome {formatAf(r.gnomad.exome?.af)}
                        </Badge>
                      ) : (
                        <Badge variant="secondary" data-testid="gnomad-badge">
                          gnomAD:{" "}
                          {r.gnomad.status === "not_observed"
                            ? "not observed (not AF 0)"
                            : "unavailable"}
                        </Badge>
                      )}
                      {am ? (
                        <Badge
                          variant="outline"
                          data-testid="alphamissense-badge"
                        >
                          AlphaMissense {am.am_pathogenicity?.toFixed(3) ?? "—"}{" "}
                          · {am.am_class ?? ""}
                        </Badge>
                      ) : (
                        <Badge
                          variant="secondary"
                          data-testid="alphamissense-badge"
                        >
                          AlphaMissense:{" "}
                          {missense
                            ? "no score returned"
                            : "n/a (not missense)"}
                        </Badge>
                      )}
                    </div>
                    <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
                      {r.clinvar.status === "ok" ? (
                        <>
                          <dt className="text-muted-foreground">ClinVar</dt>
                          <dd>
                            {r.clinvar.title ?? r.clinvar.accession ?? ""}
                            {r.clinvar.review_status
                              ? ` · ${r.clinvar.review_status}`
                              : ""}
                            {r.clinvar.last_evaluated
                              ? ` · last evaluated ${r.clinvar.last_evaluated.slice(0, 10)}`
                              : ""}
                            {r.clinvar.conditions?.length
                              ? ` · ${r.clinvar.conditions.join("; ")}`
                              : ""}
                            {r.clinvar.conflicting
                              ? " · submitters conflict — see ClinVar"
                              : ""}
                          </dd>
                        </>
                      ) : r.clinvar.other_alleles_at_position ? (
                        <>
                          <dt className="text-muted-foreground">ClinVar</dt>
                          <dd>
                            No record for this exact allele (
                            {r.clinvar.other_alleles_at_position} other
                            allele(s) at this position are not this variant).
                          </dd>
                        </>
                      ) : null}
                      {r.gnomad.status === "ok" ? (
                        <>
                          <dt className="text-muted-foreground">gnomAD</dt>
                          <dd>
                            genome AC {r.gnomad.genome?.ac ?? "—"} / AN{" "}
                            {r.gnomad.genome?.an?.toLocaleString() ?? "—"} ·
                            exome AC {r.gnomad.exome?.ac ?? "—"} / AN{" "}
                            {r.gnomad.exome?.an?.toLocaleString() ?? "—"}
                            {r.gnomad.exome?.popmax
                              ? ` · popmax exome ${r.gnomad.exome.popmax.population} ${formatAf(r.gnomad.exome.popmax.af)}`
                              : r.gnomad.genome?.popmax
                                ? ` · popmax genome ${r.gnomad.genome.popmax.population} ${formatAf(r.gnomad.genome.popmax.af)}`
                                : ""}
                          </dd>
                        </>
                      ) : null}
                      {am ? (
                        <>
                          <dt className="text-muted-foreground">
                            AlphaMissense
                          </dt>
                          <dd>
                            Computational prediction (DeepMind, via Ensembl VEP,
                            CC BY 4.0) — not clinical evidence.
                          </dd>
                        </>
                      ) : null}
                      {annotation.data?.results[i]?.predictors ? (
                        <>
                          <dt className="text-muted-foreground">
                            Predictors (67-B)
                          </dt>
                          <dd data-testid="predictor-panel">
                            {(() => {
                              const p = annotation.data.results[i].predictors
                              if (!p) return null
                              const fmt = (
                                v: number | null | undefined,
                                digits = 3,
                              ) =>
                                v === null || v === undefined
                                  ? "unavailable"
                                  : v.toFixed(digits)
                              return (
                                <>
                                  CADD PHRED {fmt(p.cadd.phred, 1)} (
                                  {p.cadd.direction.replace(/_/g, " ")}) · REVEL{" "}
                                  {p.revel.status === "not_applicable"
                                    ? "n/a (not missense)"
                                    : fmt(p.revel.score)}{" "}
                                  · AlphaMissense{" "}
                                  {p.alphamissense.status === "not_applicable"
                                    ? "n/a (not missense)"
                                    : fmt(p.alphamissense.score)}{" "}
                                  · ESM unavailable (no open per-variant API;
                                  not estimated) · SpliceAI max Δ{" "}
                                  {fmt(p.spliceai.max_delta, 2)} (
                                  {p.spliceai.direction.replace(/_/g, " ")},
                                  heuristic)
                                  <br />
                                  Agreement: {p.agreement.deleterious_direction}{" "}
                                  deleterious-direction,{" "}
                                  {p.agreement.benign_direction}{" "}
                                  benign-direction, {p.agreement.indeterminate}{" "}
                                  indeterminate,{" "}
                                  {p.agreement.unavailable_or_not_applicable}{" "}
                                  unavailable/n-a —{" "}
                                  {p.agreement.concordant
                                    ? "concordant"
                                    : "discordant (disagreement shown, not averaged)"}
                                  . No combined score. CADD/REVEL/SpliceAI via
                                  Ensembl VEP for non-commercial use;
                                  AlphaMissense CC BY 4.0. Computational
                                  predictions only — research annotation, not
                                  clinical evidence.
                                </>
                              )
                            })()}
                          </dd>
                        </>
                      ) : null}
                    </dl>
                  </div>
                )
              })}
            </div>
            {artifact.applied.length > MAX_EVIDENCE_VARIANTS ? (
              <p className="text-xs text-muted-foreground">
                Evidence shown for the first {MAX_EVIDENCE_VARIANTS} applied
                variants.
              </p>
            ) : null}
            <p
              className="text-xs text-muted-foreground"
              data-testid="evidence-stamp"
            >
              Sources: {data.stamps.gnomad.dataset_label} via{" "}
              {data.stamps.gnomad.source} · {data.stamps.clinvar.source} (
              {data.stamps.clinvar.assembly}) · AlphaMissense via Ensembl VEP ·
              retrieved{" "}
              {new Date(data.stamps.gnomad.retrieved_at).toLocaleString()}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  )
}
