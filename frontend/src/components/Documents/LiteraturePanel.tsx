import { useQuery } from "@tanstack/react-query"
import { BookOpen } from "lucide-react"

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

export type LiteraturePaper = {
  pmid: string
  title?: string | null
  authors?: string[]
  authors_truncated?: boolean
  journal?: string | null
  year?: string | null
  url: string
}

export type LiteratureResult = {
  chrom: string
  pos: number
  ref: string
  alt: string
  status: string
  reason?: string
  gene_symbol?: string | null
  protein_long?: string | null
  protein_short?: string | null
  cdna?: string | null
  ai_gate?: string
  litvar?: {
    status: string
    reason?: string
    rsid?: string | null
    name?: string
    pmids_count?: number | null
    position_verified?: boolean
    url?: string
  }
  pubmed_exact?: {
    status: string
    query?: string
    count?: number
    papers?: LiteraturePaper[]
  }
  pubmed_gene_level?: {
    status: string
    query?: string
    count?: number
    context_only?: boolean
  }
}

export type LiteratureResponse = {
  status: string
  stamps: {
    litvar: { source: string; licence: string; retrieved_at: string }
    pubmed: { source: string; licence: string; retrieved_at: string }
    ai_gate: string
  }
  results: LiteratureResult[]
}

const MAX_VARIANTS = 50

export async function fetchLiteratureForVariants(
  documentId: string,
  assembly: "GRCh38" | "GRCh37",
  variants: { chrom: string; pos: number; ref: string; alt: string }[],
): Promise<LiteratureResponse> {
  const token = localStorage.getItem("access_token")
  const response = await fetch(
    `${OpenAPI.BASE}/api/v1/documents/${documentId}/consensus/literature`,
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
    throw new Error(`Literature evidence failed: ${response.status}`)
  return (await response.json()) as LiteratureResponse
}

export function fetchLiterature(
  documentId: string,
  artifact: ConsensusArtifact,
): Promise<LiteratureResponse> {
  return fetchLiteratureForVariants(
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

/** Story 67-E literature retrieval, non-LLM slice: exact-variant
 * LitVar/PubMed counts + citations only. Papers are listed, not read
 * or summarised — AI summarisation/claim extraction remains gated by
 * AI-infra stories #58/#62/#63. Gene-level counts are context only,
 * never variant evidence. Research annotation only. */
export default function LiteraturePanel({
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
      "consensus-literature",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchLiterature(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  if (artifact.applied.length === 0) return null
  const data = query.data

  return (
    <Card data-testid="literature-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <BookOpen className="size-4 text-primary" />
          Literature — exact-variant papers (67-E)
        </CardTitle>
        <CardDescription>
          LitVar 2 and PubMed records for this exact variant: counts and
          citations only. Papers are listed, not read or summarised — AI
          summarisation and claim extraction remain gated by AI-infra stories
          #58/#62/#63. Literature presence is context, not proof of impact.
          Gene-level counts are never presented as variant evidence. Research
          annotation only. Only the gene symbol and variant terms leave the
          server.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {query.isPending ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="literature-loading"
          >
            Fetching exact-variant literature…
          </p>
        ) : query.isError || !data ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="literature-unavailable"
          >
            Literature evidence unavailable right now — the reconstruction above
            is unaffected. Nothing is guessed.
          </p>
        ) : (
          <>
            <div className="flex flex-col gap-2">
              {data.results.map((r, i) => {
                const selected = selectedVariantIndex === i
                const litvar = r.litvar
                const pubmed = r.pubmed_exact
                const geneLevel = r.pubmed_gene_level
                return (
                  <div
                    key={`${r.pos}-${i}`}
                    className={`rounded-lg border px-3 py-2 ${
                      selected
                        ? "border-[var(--color-omics-variants)]"
                        : "border-border/60"
                    }`}
                    data-testid="literature-row"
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
                          data-testid="literature-badge"
                        >
                          Literature: n/a (no exact variant term)
                        </Badge>
                      ) : r.status !== "ok" ? (
                        <Badge
                          variant="secondary"
                          data-testid="literature-badge"
                        >
                          Literature: unavailable
                        </Badge>
                      ) : (
                        <>
                          <Badge
                            variant="outline"
                            data-testid="literature-badge"
                          >
                            LitVar{" "}
                            {litvar?.status === "ok"
                              ? `${r.gene_symbol} ${litvar.name} · ${litvar.rsid ?? ""} · ${litvar.pmids_count?.toLocaleString()} papers`
                              : (litvar?.status ?? "unavailable")}
                          </Badge>
                          <Badge
                            variant="outline"
                            data-testid="literature-badge"
                          >
                            PubMed exact{" "}
                            {pubmed?.status === "ok" ||
                            pubmed?.status === "not_observed"
                              ? `${pubmed.count?.toLocaleString()} papers`
                              : (pubmed?.status ?? "unavailable")}
                          </Badge>
                          {geneLevel?.count !== undefined && (
                            <Badge
                              variant="secondary"
                              data-testid="literature-gene-level"
                            >
                              {r.gene_symbol} gene-level:{" "}
                              {geneLevel.count.toLocaleString()} papers (context
                              only — not variant evidence)
                            </Badge>
                          )}
                        </>
                      )}
                    </div>
                    {r.reason && (
                      <p className="mt-1 text-xs text-muted-foreground">
                        {r.reason}
                      </p>
                    )}
                    {litvar?.reason && (
                      <p className="mt-1 text-xs text-muted-foreground">
                        {litvar.reason}
                      </p>
                    )}
                    {pubmed?.papers && pubmed.papers.length > 0 && (
                      <ul
                        className="mt-2 flex flex-col gap-1"
                        data-testid="literature-papers"
                      >
                        {pubmed.papers.map((p) => (
                          <li key={p.pmid} className="text-xs leading-relaxed">
                            <a
                              href={p.url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="underline"
                            >
                              {p.title ?? `PMID ${p.pmid}`}
                            </a>{" "}
                            <span className="text-muted-foreground">
                              {p.authors?.join(", ")}
                              {p.authors_truncated ? " et al." : ""} ·{" "}
                              {p.journal} · {p.year} · PMID {p.pmid}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                    {pubmed?.query && (
                      <p className="mt-1 font-mono text-[11px] text-muted-foreground">
                        Exact query: {pubmed.query}
                      </p>
                    )}
                  </div>
                )
              })}
            </div>
            <p
              className="text-xs text-muted-foreground"
              data-testid="literature-stamp"
            >
              Sources: {data.stamps.litvar.source} · {data.stamps.pubmed.source}{" "}
              · retrieved{" "}
              {new Date(data.stamps.pubmed.retrieved_at).toLocaleString()} ·{" "}
              {data.stamps.pubmed.licence}. {data.stamps.ai_gate}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  )
}
