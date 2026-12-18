import { ChevronLeft, ChevronRight, Dna } from "lucide-react"
import { useEffect, useMemo, useRef, useState } from "react"

import { EmptyState } from "@/components/Common/EmptyState"
import ChemistrySummary from "@/components/Documents/ChemistrySummary"
import { formatConsensusCounts } from "@/components/Documents/consensusCounts"
import {
  appliedVariantAnchorId,
  appliedVariantKey,
  buildConsensusDiff,
  type DiffColumn,
} from "@/components/Documents/consensusDiff"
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

type View = "reference" | "consensus" | "diff"

const VIEW_BUTTONS: { view: View; label: string; testId: string }[] = [
  { view: "reference", label: "Reference", testId: "reference-view-button" },
  { view: "consensus", label: "Consensus", testId: "consensus-view-button" },
  { view: "diff", label: "Diff", testId: "diff-view-button" },
]

export default function GenomicsTrack({
  artifact,
  highlightedVariantKey = null,
  highlightNonce = 0,
}: {
  artifact: ConsensusArtifact
  /** Applied-variant key to highlight (issue 119: table click). */
  highlightedVariantKey?: string | null
  /** Bumped on every table click so re-clicking re-scrolls. */
  highlightNonce?: number
}) {
  const [view, setView] = useState<View>("consensus")
  const [pageIndex, setPageIndex] = useState(0)
  const pendingScroll = useRef(false)

  const regionStart = artifact.params.start // 1-based inclusive
  const sortedApplied = useMemo(
    () =>
      [...artifact.applied].sort((a, b) => a.pos - b.pos || a.line - b.line),
    [artifact.applied],
  )

  // Issue 119: aligned diff computed deterministically from the
  // applied list (see consensusDiff); no generic aligner.
  const diff = useMemo(
    () =>
      buildConsensusDiff(
        artifact.reference_sequence,
        artifact.applied,
        regionStart,
      ),
    [artifact.reference_sequence, artifact.applied, regionStart],
  )
  const diffMatchesArtifact =
    diff.consensusSequence.toUpperCase() ===
    artifact.consensus_sequence.toUpperCase()

  // Per-variant span in each single-sequence view: reference spans
  // stay in reference coordinates; consensus spans shift by earlier
  // applied indel length changes (issue 112). The rendered ALT length
  // equals the ALT length, so het rendering never moves a span.
  const variantSpans = useMemo(() => {
    let shift = 0
    return sortedApplied.map((variant) => {
      const referenceOffset = variant.pos - regionStart
      const consensusOffset = referenceOffset + shift
      shift += variant.alt.length - variant.ref.length
      return {
        key: appliedVariantKey(variant),
        referenceOffset,
        referenceLength: variant.ref.length,
        consensusOffset,
        consensusLength: (variant.rendered_alt ?? variant.alt).length,
      }
    })
  }, [sortedApplied, regionStart])

  const sequence =
    view === "consensus"
      ? artifact.consensus_sequence
      : artifact.reference_sequence
  const viewLength = view === "diff" ? diff.columns.length : sequence.length

  const pageCount = Math.max(1, Math.ceil(viewLength / BASES_PER_PAGE))
  const safePage = Math.min(pageIndex, pageCount - 1)
  const pageStart = safePage * BASES_PER_PAGE

  // Anchor (first base/column) and highlighted offsets for this view.
  const anchorKeyByOffset = useMemo(() => {
    const map = new Map<number, string>()
    for (const span of variantSpans) {
      const offset =
        view === "diff"
          ? diff.variantColumnIndex[span.key]
          : view === "consensus"
            ? span.consensusOffset
            : span.referenceOffset
      if (offset !== undefined && !map.has(offset)) {
        map.set(offset, span.key)
      }
    }
    return map
  }, [variantSpans, view, diff.variantColumnIndex])

  const highlightedOffsets = useMemo(() => {
    const offsets = new Set<number>()
    if (!highlightedVariantKey) return offsets
    if (view === "diff") {
      diff.columns.forEach((column, index) => {
        if (column.variantKey === highlightedVariantKey) offsets.add(index)
      })
      return offsets
    }
    const span = variantSpans.find(
      (entry) => entry.key === highlightedVariantKey,
    )
    if (span) {
      const start =
        view === "consensus" ? span.consensusOffset : span.referenceOffset
      const length =
        view === "consensus" ? span.consensusLength : span.referenceLength
      for (let i = 0; i < length; i += 1) offsets.add(start + i)
    }
    return offsets
  }, [highlightedVariantKey, view, diff.columns, variantSpans])

  // Issue 119: an applied-table click pages to the variant and
  // scrolls its anchor into view (focus follows for keyboard users).
  // biome-ignore lint/correctness/useExhaustiveDependencies: only a fresh click (nonce) triggers paging; manual view/page changes afterwards must not yank the user back
  useEffect(() => {
    if (!highlightNonce || !highlightedVariantKey) return
    const span = variantSpans.find(
      (entry) => entry.key === highlightedVariantKey,
    )
    if (!span) return
    const offset =
      view === "diff"
        ? diff.variantColumnIndex[span.key]
        : view === "consensus"
          ? span.consensusOffset
          : span.referenceOffset
    if (offset === undefined) return
    pendingScroll.current = true
    setPageIndex(Math.floor(offset / BASES_PER_PAGE))
  }, [highlightNonce])

  // biome-ignore lint/correctness/useExhaustiveDependencies: safePage/view/nonce are render triggers — the anchor only exists after the paging render lands
  useEffect(() => {
    if (!pendingScroll.current || !highlightedVariantKey) return
    const anchor = document.getElementById(
      appliedVariantAnchorId(highlightedVariantKey),
    )
    if (!anchor) return // page change not rendered yet; reruns on safePage
    pendingScroll.current = false
    const reducedMotion = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches
    anchor.scrollIntoView({
      block: "center",
      behavior: reducedMotion ? "auto" : "smooth",
    })
    anchor.focus({ preventScroll: true })
  }, [highlightNonce, safePage, view, highlightedVariantKey])

  // Provenance hash for the reference sequence; older artifacts only
  // carry the raw-response hash.
  const referenceSha256 =
    artifact.reference_sequence_sha256 ??
    artifact.reference.sequence_sha256 ??
    artifact.reference.response_sha256

  const pageSequence = sequence.slice(pageStart, pageStart + BASES_PER_PAGE)
  const rows: string[] = []
  for (
    let offset = 0;
    offset < pageSequence.length;
    offset += BASE_ROW_LENGTH
  ) {
    rows.push(pageSequence.slice(offset, offset + BASE_ROW_LENGTH))
  }

  const pageColumns = diff.columns.slice(pageStart, pageStart + BASES_PER_PAGE)
  const diffRows: DiffColumn[][] = []
  for (let offset = 0; offset < pageColumns.length; offset += BASE_ROW_LENGTH) {
    diffRows.push(pageColumns.slice(offset, offset + BASE_ROW_LENGTH))
  }

  const markerOffsets = new Set(anchorKeyByOffset.keys())

  const baseClassName = (base: string, absoluteOffset: number): string => {
    const classes = [baseToken(base)]
    if (markerOffsets.has(absoluteOffset)) {
      classes.push("bg-primary/20 rounded-[2px] px-[1px]")
    }
    if (highlightedOffsets.has(absoluteOffset)) {
      classes.push("bg-primary/40 outline outline-1 outline-primary")
    }
    return classes.join(" ")
  }

  const diffCellClassName = (
    column: DiffColumn,
    absoluteOffset: number,
  ): string => {
    const classes: string[] = []
    if (column.changed) {
      classes.push(
        column.kind === "deletion"
          ? "bg-destructive/20 rounded-[2px]"
          : "bg-primary/25 rounded-[2px]",
      )
    }
    if (highlightedOffsets.has(absoluteOffset)) {
      classes.push("outline outline-1 outline-primary")
    }
    return classes.join(" ")
  }

  return (
    <Card data-testid="consensus-track-card">
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle className="flex items-center gap-2">
          <Dna className="size-4 text-primary" />
          {artifact.params.chrom}:{artifact.params.start}-{artifact.params.end}
        </CardTitle>
        <fieldset
          className="flex items-center gap-2 border-0 p-0"
          aria-label="Reference, consensus, or diff view"
        >
          {VIEW_BUTTONS.map(({ view: buttonView, label, testId }) => (
            <Button
              key={buttonView}
              variant={view === buttonView ? "default" : "outline"}
              size="sm"
              onClick={() => setView(buttonView)}
              aria-pressed={view === buttonView}
              data-testid={testId}
            >
              {label}
            </Button>
          ))}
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

        {view === "diff" ? (
          <p
            className="text-xs text-muted-foreground"
            data-testid="consensus-diff-summary"
          >
            Aligned reference (top) vs consensus (bottom): {diff.changedColumns}{" "}
            changed column
            {diff.changedColumns === 1 ? "" : "s"} from{" "}
            {artifact.applied.length} applied variant
            {artifact.applied.length === 1 ? "" : "s"}. Highlighted bases
            differ; a gap (–) marks inserted bases in the consensus row or
            deleted bases in the reference row.
            {diffMatchesArtifact
              ? ""
              : " Note: the alignment rebuilt from the applied list does not exactly reproduce the stored consensus sequence."}
          </p>
        ) : null}

        {viewLength === 0 ? (
          <EmptyState
            icon={Dna}
            compact
            title="No sequence in this page"
            body="The region is empty — check the requested coordinates."
          />
        ) : view === "diff" ? (
          <section
            className="overflow-x-auto rounded-lg border border-border/60 bg-muted/30 p-3 font-mono text-xs"
            data-testid="consensus-diff"
            tabIndex={0}
            aria-label={`Aligned reference versus consensus diff for ${artifact.params.chrom}, region ${artifact.params.start} to ${artifact.params.end}, ${diff.changedColumns} changed columns`}
          >
            {diffRows.map((row, rowIndex) => {
              const rowOffset = pageStart + rowIndex * BASE_ROW_LENGTH
              return (
                <div key={rowIndex} className="mb-2 flex items-start gap-2">
                  <span
                    className="w-16 shrink-0 select-none text-right text-[10px] text-muted-foreground"
                    data-testid="track-row-start"
                  >
                    {row[0]?.refPos ?? regionStart + rowOffset}
                  </span>
                  <span className="flex flex-col">
                    {(["ref", "marker", "consensus"] as const).map((line) => (
                      <span
                        key={line}
                        className="tracking-[0.35em] whitespace-nowrap"
                        data-testid={
                          line === "marker" ? undefined : `diff-${line}-row`
                        }
                        aria-hidden={line === "marker" ? true : undefined}
                      >
                        {row.map((column, index) => {
                          const absoluteOffset = rowOffset + index
                          const anchorKey =
                            line === "ref"
                              ? anchorKeyByOffset.get(absoluteOffset)
                              : undefined
                          if (line === "marker") {
                            return (
                              <span
                                key={index}
                                className={
                                  column.changed
                                    ? "text-destructive"
                                    : "text-muted-foreground/50"
                                }
                              >
                                {column.changed ? "*" : "|"}
                              </span>
                            )
                          }
                          const base =
                            line === "ref"
                              ? column.refBase
                              : column.consensusBase
                          return (
                            <span
                              key={index}
                              id={
                                anchorKey
                                  ? appliedVariantAnchorId(anchorKey)
                                  : undefined
                              }
                              tabIndex={anchorKey ? -1 : undefined}
                              data-variant-key={column.variantKey ?? undefined}
                              className={`${base ? baseToken(base) : "text-muted-foreground"} ${diffCellClassName(column, absoluteOffset)}`}
                            >
                              {base ?? "–"}
                            </span>
                          )
                        })}
                      </span>
                    ))}
                  </span>
                </div>
              )
            })}
          </section>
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
                  {row.split("").map((base, index) => {
                    const absoluteOffset =
                      pageStart + rowIndex * BASE_ROW_LENGTH + index
                    const anchorKey = anchorKeyByOffset.get(absoluteOffset)
                    return (
                      <span
                        key={index}
                        id={
                          anchorKey
                            ? appliedVariantAnchorId(anchorKey)
                            : undefined
                        }
                        tabIndex={anchorKey ? -1 : undefined}
                        className={baseClassName(base, absoluteOffset)}
                      >
                        {base}
                      </span>
                    )
                  })}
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
