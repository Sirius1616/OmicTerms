import { ChevronLeft, ChevronRight, Dna } from "lucide-react"
import { useMemo, useState } from "react"

import { EmptyState } from "@/components/Common/EmptyState"
import ChemistrySummary from "@/components/Documents/ChemistrySummary"
import { formatConsensusCounts } from "@/components/Documents/consensusCounts"
import {
  consensusMarkerOffsets,
  referenceMarkerOffsets,
} from "@/components/Documents/consensusOffsets"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import type { ConsensusArtifact } from "@/services/consensus"

const BASE_ROW_LENGTH = 60
const BASES_PER_PAGE = 2_000

const BASE_TOKENS: Record<string, string> = {
  A: "text-adenine",
  T: "text-thymine",
  C: "text-cytosine",
  G: "text-guanine",
}

function baseToken(base: string): string {
  return BASE_TOKENS[base.toUpperCase()] ?? "text-muted-foreground"
}

/** 1-based position of the first base of `row` inside the region. */
function rowStart(row: number): number {
  return row * BASE_ROW_LENGTH + 1
}

type View = "consensus" | "reference"

export default function GenomicsTrack({
  artifact,
}: {
  artifact: ConsensusArtifact
}) {
  const [view, setView] = useState<View>("consensus")
  const [pageIndex, setPageIndex] = useState(0)

  const sequence =
    view === "consensus"
      ? artifact.consensus_sequence
      : artifact.reference_sequence
  const regionStart = artifact.params.start // 1-based inclusive

  // Positions (relative to the region start, 0-based) where an applied
  // variant begins — used to draw the variant markers under the bases.
  // Consensus markers account for earlier applied indel length changes;
  // reference markers stay in reference coordinates (issue 112).
  const appliedOffsets = useMemo(
    () =>
      view === "consensus"
        ? consensusMarkerOffsets(artifact.applied, regionStart)
        : referenceMarkerOffsets(artifact.applied, regionStart),
    [artifact.applied, regionStart, view],
  )

  // Provenance hash for the reference sequence; older artifacts only
  // carry the raw-response hash.
  const referenceSha256 =
    artifact.reference_sequence_sha256 ??
    artifact.reference.sequence_sha256 ??
    artifact.reference.response_sha256

  const pageCount = Math.max(1, Math.ceil(sequence.length / BASES_PER_PAGE))
  const safePage = Math.min(pageIndex, pageCount - 1)
  const pageStart = safePage * BASES_PER_PAGE
  const pageSequence = sequence.slice(pageStart, pageStart + BASES_PER_PAGE)

  const rows: string[] = []
  for (
    let offset = 0;
    offset < pageSequence.length;
    offset += BASE_ROW_LENGTH
  ) {
    rows.push(pageSequence.slice(offset, offset + BASE_ROW_LENGTH))
  }

  const markerOffsetsInPage = appliedOffsets
    .filter(
      (offset) => offset >= pageStart && offset < pageStart + BASES_PER_PAGE,
    )
    .map((offset) => offset - pageStart)

  return (
    <Card data-testid="consensus-track-card">
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle className="flex items-center gap-2">
          <Dna className="size-4 text-primary" />
          {artifact.params.chrom}:{artifact.params.start}-{artifact.params.end}
        </CardTitle>
        <fieldset
          className="flex items-center gap-2 border-0 p-0"
          aria-label="Reference or consensus view"
        >
          <Button
            variant={view === "reference" ? "outline" : "default"}
            size="sm"
            onClick={() => setView("consensus")}
            data-testid="consensus-view-button"
          >
            Consensus
          </Button>
          <Button
            variant={view === "consensus" ? "outline" : "default"}
            size="sm"
            onClick={() => setView("reference")}
            data-testid="reference-view-button"
          >
            Reference
          </Button>
        </fieldset>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <Badge variant="secondary" data-testid="consensus-genome">
            {artifact.reference.accession}
          </Badge>
          <Badge variant="outline" data-testid="consensus-counts-badge">
            {formatConsensusCounts(artifact.counts)}
          </Badge>
          <Badge variant="outline">{artifact.params.region_bp} bp region</Badge>
          {artifact.params.het_mode ? (
            <Badge variant="outline" data-testid="consensus-sample-badge">
              {artifact.params.sample === "union"
                ? "union of all samples (synthetic)"
                : artifact.params.sample
                  ? `sample ${artifact.params.sample}`
                  : "sites-only"}{" "}
              · het {artifact.params.het_mode}
            </Badge>
          ) : null}
          {artifact.reference.cache_hit ? (
            <Badge variant="outline">reference from cache</Badge>
          ) : null}
        </div>

        <p
          className="font-mono text-[10px] break-all text-muted-foreground"
          data-testid="consensus-provenance"
        >
          source {artifact.reference.source} · {artifact.reference.accession}
          {" · reference sha256 "}
          <span title={referenceSha256}>{referenceSha256.slice(0, 12)}…</span>
          {artifact.consensus_sequence_sha256 ? (
            <>
              {" · consensus sha256 "}
              <span title={artifact.consensus_sequence_sha256}>
                {artifact.consensus_sequence_sha256.slice(0, 12)}…
              </span>
            </>
          ) : null}
        </p>

        {pageSequence.length === 0 ? (
          <EmptyState
            icon={Dna}
            compact
            title="No sequence in this page"
            body="The region is empty — check the requested coordinates."
          />
        ) : (
          <section
            className="overflow-x-auto rounded-lg border border-border/60 bg-muted/30 p-3 font-mono text-xs"
            data-testid="consensus-track"
            tabIndex={0}
            aria-label={`${view === "consensus" ? "Consensus" : "Reference"} sequence for ${artifact.params.chrom}, region ${artifact.params.start} to ${artifact.params.end}`}
          >
            {rows.map((row, rowIndex) => (
              <div key={rowIndex} className="flex items-baseline gap-2">
                <span
                  className="w-16 shrink-0 select-none text-right text-[10px] text-muted-foreground"
                  data-testid="track-row-start"
                >
                  {regionStart + pageStart + rowStart(rowIndex) - 1}
                </span>
                <span className="tracking-[0.35em]">
                  {row.split("").map((base, index) => (
                    <span
                      key={index}
                      className={
                        markerOffsetsInPage.includes(
                          rowIndex * BASE_ROW_LENGTH + index,
                        )
                          ? `${baseToken(base)} bg-primary/20 rounded-[2px] px-[1px]`
                          : baseToken(base)
                      }
                    >
                      {base}
                    </span>
                  ))}
                </span>
              </div>
            ))}
          </section>
        )}

        <div className="flex items-center justify-between">
          <span className="text-xs text-muted-foreground">
            Page {safePage + 1} of {pageCount} · {BASES_PER_PAGE} bp per page ·{" "}
            {BASE_ROW_LENGTH} bp rows
          </span>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPageIndex(Math.max(0, safePage - 1))}
              disabled={safePage === 0}
              data-testid="track-previous-page"
              aria-label="Previous page"
            >
              <ChevronLeft />
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() =>
                setPageIndex(Math.min(pageCount - 1, safePage + 1))
              }
              disabled={safePage >= pageCount - 1}
              data-testid="track-next-page"
              aria-label="Next page"
            >
              Next
              <ChevronRight />
            </Button>
          </div>
        </div>

        <ChemistrySummary
          chemistry={artifact.chemistry}
          testId="track-chemistry"
        />
      </CardContent>
    </Card>
  )
}
