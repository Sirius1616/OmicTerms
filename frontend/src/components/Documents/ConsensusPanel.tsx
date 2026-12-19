import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Copy, Dna, Download, History, Link2, MapPin } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { EmptyState } from "@/components/Common/EmptyState"
import BasePairExplorer from "@/components/Documents/BasePairExplorer"
import ConsequencePanel from "@/components/Documents/ConsequencePanel"
import {
  formatConsensusCounts,
  resolveConsensusCounts,
} from "@/components/Documents/consensusCounts"
import { appliedVariantKey } from "@/components/Documents/consensusDiff"
import {
  buildConsensusFasta,
  buildConsensusManifest,
  consensusFastaFilename,
  consensusManifestFilename,
} from "@/components/Documents/consensusExport"
import { consensusMarkerOffsets } from "@/components/Documents/consensusOffsets"
import EvidencePanel from "@/components/Documents/EvidencePanel"
import GenomicsTrack from "@/components/Documents/GenomicsTrack"
import LiteraturePanel from "@/components/Documents/LiteraturePanel"
import ProteinPanel from "@/components/Documents/ProteinPanel"
import TranscriptomicsPanel from "@/components/Documents/TranscriptomicsPanel"
import VariantWizardPanel from "@/components/Documents/VariantWizardPanel"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import {
  type AppliedVariant,
  type ConsensusArtifact,
  consensusApi,
  type HetMode,
} from "@/services/consensus"
import { findingsApi } from "@/services/findings"
import type { DocumentPublic } from "@/types/documents"
import { apiErrorMessage } from "@/utils/errors"

const REASON_EXPLANATIONS: Record<string, string> = {
  symbolic_or_unrepresentable:
    "Symbolic or structural allele (like <DEL> or *) — cannot be spelled as bases.",
  multi_allelic:
    "Multiple ALT alleles at one site and the genotypes do not select just one — only one can be applied.",
  invalid_allele:
    "REF or ALT is not spelled with A/C/G/T/N bases (for example XYZ, an IUPAC code, or a breakend) — never spliced in.",
  invalid_genotype:
    "A genotype allele does not match the ALT list (for example GT 0/2 with a single ALT).",
  ref_unverifiable:
    "REF contains N, so it cannot be verified against the reference.",
  ref_mismatch: "REF does not match the fetched reference at this position.",
  not_in_region: "Record falls outside the requested region.",
  extends_outside_region:
    "Record overlaps the region edge but extends past it, so it cannot be applied whole.",
  overlaps_previous:
    "Overlaps an already applied variant — kept the first, deterministic.",
  no_alt_genotype:
    "The selected sample carries no ALT allele here (all reference/missing); in union mode, no sample carries one.",
  filter_not_pass:
    "FILTER is not PASS — the variant failed quality filters and was not applied.",
}

type RunCounts = {
  records: number
  applied: number
  skipped: number
  skipped_in_region?: number
  out_of_region?: number
}

function runCountsOf(run: {
  runtime_info?: Record<string, unknown> | null
}): RunCounts | null {
  const counts = run.runtime_info?.counts
  if (
    counts &&
    typeof counts === "object" &&
    "applied" in counts &&
    "skipped" in counts &&
    "records" in counts
  ) {
    return counts as RunCounts
  }
  return null
}

const HET_MODE_LABELS: Record<HetMode, string> = {
  alt: "Het sites: show ALT",
  iupac: "Het sites: IUPAC ambiguity",
  mask_n: "Het sites: mask as N",
}

function hetPhrase(hetMode: HetMode): string {
  if (hetMode === "iupac") {
    return "het SNVs shown as IUPAC ambiguity codes, het indels/MNVs apply the ALT sequence"
  }
  if (hetMode === "mask_n") {
    return "het sites masked as N"
  }
  return "het sites shown as ALT"
}

const STATUS_VARIANTS: Record<
  string,
  "default" | "destructive" | "secondary" | "outline"
> = {
  succeeded: "default",
  failed: "destructive",
  running: "secondary",
  queued: "outline",
  cancelled: "outline",
}

export default function ConsensusPanel({
  document,
}: {
  document: DocumentPublic
}) {
  const [chrom, setChrom] = useState("chr1")
  const [start, setStart] = useState("1")
  const [end, setEnd] = useState("1000")
  const [genome, setGenome] = useState<"auto" | "hg38" | "hg19">("auto")
  const [includeFiltered, setIncludeFiltered] = useState(false)
  // Issue 117: null means "not chosen yet" — the effective selection is
  // the first header sample; "union" is the synthetic union option.
  const [selectedSample, setSelectedSample] = useState<string | null>(null)
  const [hetMode, setHetMode] = useState<HetMode>("alt")
  const [formError, setFormError] = useState<string | null>(null)
  const [runId, setRunId] = useState<string | null>(null)
  // Issue 119: applied-table click highlights/scrolls the track.
  const [highlight, setHighlight] = useState<{
    key: string
    label: string
    nonce: number
  } | null>(null)
  // Issue 128: selected consensus offset for the basepair explorer;
  // null until a run loads, then defaults to the first applied variant.
  const [selectedOffset, setSelectedOffset] = useState<number | null>(null)
  const queryClient = useQueryClient()
  // Issue 118: the region prefills once from the document's own
  // variants; any manual edit (or chip click) marks it touched and
  // the suggestion never overrides the user afterwards.
  const regionTouched = useRef(false)

  const metadata = useQuery({
    queryKey: ["document-metadata", document.id],
    queryFn: () => consensusApi.getMetadata(document.id),
  })

  const declaredAssembly = metadata.data?.genome_assembly ?? null

  const samplesQuery = useQuery({
    queryKey: ["consensus-samples", document.id],
    queryFn: () => consensusApi.getConsensusSamples(document.id),
  })
  const sampleNames = samplesQuery.data?.samples ?? []
  const sitesOnly = samplesQuery.data?.sites_only ?? false
  const effectiveSample =
    selectedSample === "union" ||
    (selectedSample !== null && sampleNames.includes(selectedSample))
      ? selectedSample
      : (sampleNames[0] ?? null)

  const regionsQuery = useQuery({
    queryKey: ["consensus-regions", document.id],
    queryFn: () => consensusApi.getConsensusRegions(document.id),
  })
  const regions = regionsQuery.data ?? null
  const primarySuggestion = regions?.suggestions[0] ?? null

  // Issue 119: past runs for this document, surviving reload. Polls
  // while any listed run is queued/running so statuses stay honest.
  const historyQuery = useQuery({
    queryKey: ["consensus-history", document.id],
    queryFn: () => consensusApi.listConsensusRuns(document.id),
    refetchInterval: (query) =>
      query.state.data?.data.some(
        (entry) => entry.status === "queued" || entry.status === "running",
      )
        ? 1500
        : false,
  })

  useEffect(() => {
    if (primarySuggestion && !regionTouched.current) {
      setChrom(primarySuggestion.chrom)
      setStart(String(primarySuggestion.start))
      setEnd(String(primarySuggestion.end))
    }
  }, [primarySuggestion])

  const applySuggestion = (suggestion: {
    chrom: string
    start: number
    end: number
  }) => {
    regionTouched.current = true
    setChrom(suggestion.chrom)
    setStart(String(suggestion.start))
    setEnd(String(suggestion.end))
  }

  const run = useQuery({
    queryKey: ["consensus-run", runId],
    queryFn: () => consensusApi.getRun(runId!),
    enabled: Boolean(runId),
    refetchInterval: (query) =>
      query.state.data?.status === "queued" ||
      query.state.data?.status === "running"
        ? 1500
        : false,
  })

  const runArtifacts = useQuery({
    queryKey: ["consensus-artifacts", runId],
    queryFn: async () => {
      const listing = await consensusApi.listRunArtifacts(runId!)
      const artifact = listing.data[0]
      if (!artifact) return null
      return consensusApi.fetchArtifactPayload(runId!, artifact.id)
    },
    enabled: run.data?.status === "succeeded",
  })

  const queueConsensus = useMutation({
    mutationFn: () => {
      if (!chrom.trim() || !start.trim() || !end.trim()) {
        throw new Error("Fill in the contig and the 1-based start/end")
      }
      const startPos = Number(start)
      const endPos = Number(end)
      if (!Number.isInteger(startPos) || !Number.isInteger(endPos)) {
        throw new Error("Start and end must be integers")
      }
      return consensusApi.queueConsensus(document.id, {
        chrom: chrom.trim(),
        start: startPos,
        end: endPos,
        genome: genome === "auto" ? undefined : genome,
        include_filtered: includeFiltered,
        // Sites-only files must not send a sample; while the sample
        // list is still loading, null lets the backend default to the
        // first header sample.
        sample: sitesOnly ? null : effectiveSample,
        het_mode: hetMode,
      })
    },
    onSuccess: (queued) => {
      setFormError(null)
      setRunId(queued.id)
      void queryClient.invalidateQueries({
        queryKey: ["consensus-history", document.id],
      })
    },
    onError: (error) => {
      const detail =
        (error as { body?: { detail?: string } }).body?.detail ??
        (error instanceof Error ? error.message : null)
      setFormError(detail ?? "Consensus request failed")
    },
  })

  const currentRun = run.data
  const artifact = runArtifacts.data ?? null

  const sampleSummary = sitesOnly
    ? "Sites-only VCF (no sample columns): the ALT applies at each site; het mode does not apply. Research annotation only — not for clinical use."
    : effectiveSample === "union"
      ? `Consensus for the union of all samples (synthetic — not one genome); ${hetPhrase(hetMode)}. Research annotation only — not for clinical use.`
      : effectiveSample
        ? `Consensus for sample ${effectiveSample}; ${hetPhrase(hetMode)}. Research annotation only — not for clinical use.`
        : `Consensus defaults to the first sample in the VCF; ${hetPhrase(hetMode)}. Research annotation only — not for clinical use.`

  return (
    <div className="flex flex-col gap-6" data-testid="consensus-panel">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Dna className="size-4 text-primary" />
            Region consensus
          </CardTitle>
          <CardDescription>
            Reconstruct a reference region's consensus by applying this
            document's variant calls onto the UCSC reference (research
            annotation only — not for clinical use). Coordinates are 1-based
            inclusive; regions are capped at 50,000 bp.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <RegionSuggestions
            regions={regions}
            isPending={regionsQuery.isPending}
            isError={regionsQuery.isError}
            onApply={applySuggestion}
          />
          <div className="grid gap-4 md:grid-cols-3">
            <div className="flex flex-col gap-2">
              <Label htmlFor="consensus-chrom">Contig</Label>
              <Input
                id="consensus-chrom"
                placeholder="chr1"
                value={chrom}
                onChange={(event) => {
                  regionTouched.current = true
                  setChrom(event.target.value)
                }}
                data-testid="consensus-chrom"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="consensus-start">Start (1-based)</Label>
              <Input
                id="consensus-start"
                inputMode="numeric"
                value={start}
                onChange={(event) => {
                  regionTouched.current = true
                  setStart(event.target.value)
                }}
                data-testid="consensus-start"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="consensus-end">End (1-based)</Label>
              <Input
                id="consensus-end"
                inputMode="numeric"
                value={end}
                onChange={(event) => {
                  regionTouched.current = true
                  setEnd(event.target.value)
                }}
                data-testid="consensus-end"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label>Reference genome</Label>
              <Select
                value={genome}
                onValueChange={(value) =>
                  setGenome(value as "auto" | "hg38" | "hg19")
                }
              >
                <SelectTrigger
                  aria-label="Reference genome"
                  data-testid="consensus-genome"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="auto">
                    {declaredAssembly
                      ? `From metadata (${declaredAssembly})`
                      : "Auto (defaults to hg38)"}
                  </SelectItem>
                  <SelectItem value="hg38">hg38 (GRCh38)</SelectItem>
                  <SelectItem value="hg19">hg19 (GRCh37)</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-col gap-2">
              <Label>Sample</Label>
              {sitesOnly ? (
                <p
                  className="text-sm text-muted-foreground"
                  data-testid="consensus-sites-only"
                >
                  Sites-only VCF — no sample columns
                </p>
              ) : (
                <Select
                  value={effectiveSample ?? undefined}
                  onValueChange={setSelectedSample}
                  disabled={samplesQuery.isPending || samplesQuery.isError}
                >
                  <SelectTrigger
                    aria-label="Sample"
                    data-testid="consensus-sample"
                  >
                    <SelectValue
                      placeholder={
                        samplesQuery.isError
                          ? "Samples unavailable (defaults to first)"
                          : "Loading samples…"
                      }
                    />
                  </SelectTrigger>
                  <SelectContent>
                    {sampleNames
                      .filter((name) => name !== "union")
                      .map((name) => (
                        <SelectItem key={name} value={name}>
                          {name}
                        </SelectItem>
                      ))}
                    <SelectItem value="union">
                      Union of all samples (synthetic)
                    </SelectItem>
                  </SelectContent>
                </Select>
              )}
            </div>
            <div className="flex flex-col gap-2">
              <Label>Heterozygous sites</Label>
              <Select
                value={hetMode}
                onValueChange={(value) => setHetMode(value as HetMode)}
              >
                <SelectTrigger
                  aria-label="Heterozygous sites"
                  data-testid="consensus-het-mode"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {(Object.keys(HET_MODE_LABELS) as HetMode[]).map((mode) => (
                    <SelectItem key={mode} value={mode}>
                      {HET_MODE_LABELS[mode]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex items-center gap-2">
              <Checkbox
                id="consensus-include-filtered"
                checked={includeFiltered}
                onCheckedChange={(checked) =>
                  setIncludeFiltered(checked === true)
                }
                data-testid="consensus-include-filtered"
              />
              <Label
                htmlFor="consensus-include-filtered"
                className="text-sm font-normal"
              >
                Include variants that failed FILTER (not PASS)
              </Label>
            </div>
            <div className="flex items-end">
              <Button
                onClick={() => queueConsensus.mutate()}
                disabled={queueConsensus.isPending}
                data-testid="consensus-run-button"
              >
                <MapPin />
                {queueConsensus.isPending ? "Queueing…" : "Reconstruct"}
              </Button>
            </div>
          </div>
          <p
            className="text-sm text-muted-foreground"
            data-testid="consensus-sample-summary"
          >
            {sampleSummary}
          </p>
          {formError ? (
            <p
              className="text-sm text-destructive"
              data-testid="consensus-form-error"
            >
              {formError}
            </p>
          ) : null}
        </CardContent>
      </Card>

      <RunHistoryPanel
        history={historyQuery.data ?? null}
        isPending={historyQuery.isPending}
        isError={historyQuery.isError}
        currentRunId={runId}
        onLoad={(loadedRunId) => {
          setHighlight(null)
          setRunId(loadedRunId)
        }}
      />

      {currentRun ? (
        <Card>
          <CardHeader>
            <CardTitle>Run status</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            <div
              className="flex items-center gap-2"
              data-testid="consensus-run-status"
            >
              <Badge variant={STATUS_VARIANTS[currentRun.status] ?? "outline"}>
                {currentRun.status}
              </Badge>
              <span className="font-mono text-xs text-muted-foreground">
                {currentRun.tool_name} · {currentRun.tool_version}
              </span>
            </div>
            {currentRun.status === "failed" && currentRun.notes ? (
              <p
                className="text-sm text-destructive"
                data-testid="consensus-run-error"
              >
                {currentRun.notes}
              </p>
            ) : null}
            {currentRun.status === "succeeded" && runCountsOf(currentRun) ? (
              <p
                className="text-xs text-muted-foreground"
                data-testid="consensus-run-counts"
              >
                {formatConsensusCounts(runCountsOf(currentRun)!)} of{" "}
                {runCountsOf(currentRun)!.records} records
              </p>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {runArtifacts.isPending && runId ? (
        <div className="py-6 text-center text-sm text-muted-foreground">
          Loading consensus…
        </div>
      ) : runArtifacts.isError ? (
        <EmptyState
          icon={Dna}
          title="Could not load the consensus artifact"
          body="The run succeeded but its result could not be read. Try again."
        />
      ) : artifact ? (
        <>
          <p
            className="sr-only"
            role="status"
            data-testid="consensus-highlight-status"
          >
            {highlight
              ? `Showing applied variant ${highlight.label} in the sequence track.`
              : ""}
          </p>
          <GenomicsTrack
            artifact={artifact}
            highlightedVariantKey={highlight?.key ?? null}
            highlightNonce={highlight?.nonce ?? 0}
          />
          <BasePairExplorer
            documentId={document.id}
            artifact={artifact}
            selectedOffset={
              selectedOffset ??
              consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              )[0] ??
              0
            }
            onSelectOffset={setSelectedOffset}
          />
          <ConsequencePanel
            documentId={document.id}
            artifact={artifact}
            onSelectVariant={(idx) => {
              const offset = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              )[idx]
              if (offset !== undefined) setSelectedOffset(offset)
            }}
          />
          <EvidencePanel
            documentId={document.id}
            artifact={artifact}
            selectedVariantIndex={(() => {
              if (selectedOffset === null) return null
              const idx = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              ).indexOf(selectedOffset)
              return idx >= 0 ? idx : null
            })()}
            onSelectVariant={(idx) => {
              const offset = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              )[idx]
              if (offset !== undefined) setSelectedOffset(offset)
            }}
          />
          <ProteinPanel
            documentId={document.id}
            artifact={artifact}
            selectedVariantIndex={(() => {
              if (selectedOffset === null) return null
              const idx = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              ).indexOf(selectedOffset)
              return idx >= 0 ? idx : null
            })()}
            onSelectVariant={(idx) => {
              const offset = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              )[idx]
              if (offset !== undefined) setSelectedOffset(offset)
            }}
          />
          <TranscriptomicsPanel
            documentId={document.id}
            artifact={artifact}
            selectedVariantIndex={(() => {
              if (selectedOffset === null) return null
              const idx = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              ).indexOf(selectedOffset)
              return idx >= 0 ? idx : null
            })()}
            onSelectVariant={(idx) => {
              const offset = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              )[idx]
              if (offset !== undefined) setSelectedOffset(offset)
            }}
          />
          <LiteraturePanel
            documentId={document.id}
            artifact={artifact}
            selectedVariantIndex={(() => {
              if (selectedOffset === null) return null
              const idx = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              ).indexOf(selectedOffset)
              return idx >= 0 ? idx : null
            })()}
            onSelectVariant={(idx) => {
              const offset = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              )[idx]
              if (offset !== undefined) setSelectedOffset(offset)
            }}
          />
          <VariantWizardPanel
            documentId={document.id}
            artifact={artifact}
            selectedVariantIndex={(() => {
              if (selectedOffset === null) return null
              const idx = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              ).indexOf(selectedOffset)
              return idx >= 0 ? idx : null
            })()}
            onSelectVariant={(idx) => {
              const offset = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              )[idx]
              if (offset !== undefined) setSelectedOffset(offset)
            }}
          />
          <ConsensusExportPanel
            artifact={artifact}
            documentSha256={
              artifact.params.document_id === document.id
                ? (document.sha256 ?? null)
                : null
            }
          />
          <AppliedVariantsPanel
            key={`applied-${runId ?? "none"}`}
            artifact={artifact}
            highlightedVariantKey={highlight?.key ?? null}
            onSelectVariant={(entry) => {
              setHighlight((previous) => ({
                key: appliedVariantKey(entry),
                label: `${displayChrom(entry.chrom)}:${entry.pos} ${entry.ref} to ${entry.alt}`,
                nonce: (previous?.nonce ?? 0) + 1,
              }))
              // Issue 128: sync the basepair explorer to the variant.
              const idx = artifact.applied.indexOf(entry)
              const offset = consensusMarkerOffsets(
                artifact.applied,
                artifact.params.start,
              )[idx]
              if (offset !== undefined) setSelectedOffset(offset)
            }}
          />
          {currentRun?.status === "succeeded" ? (
            <AttachEvidencePanel
              key={`attach-${currentRun.id}`}
              runId={currentRun.id}
              projectId={currentRun.project_id}
              artifact={artifact}
            />
          ) : null}
          <SkippedVariantsPanel
            key={`skipped-${runId ?? "none"}`}
            artifact={artifact}
          />
        </>
      ) : null}
    </div>
  )
}

// The skipped list is rendered a page at a time, never unbounded
// (issue 115): in-region skips are bounded by the region, but an old
// artifact may still carry a row per out-of-region record.
const SKIPPED_PAGE_SIZE = 50

function SkippedVariantsPanel({ artifact }: { artifact: ConsensusArtifact }) {
  const [visibleCount, setVisibleCount] = useState(SKIPPED_PAGE_SIZE)
  if (artifact.skipped.length === 0) {
    return null
  }
  const counts = resolveConsensusCounts(artifact.counts)
  const visible = artifact.skipped.slice(0, visibleCount)
  const remaining = artifact.skipped.length - visible.length
  return (
    <Card data-testid="skipped-variants-panel">
      <CardHeader>
        <CardTitle>Skipped records</CardTitle>
        <CardDescription>
          In-region records the consensus did not apply, with the exact
          machine-readable reason — nothing was silently dropped.
          {counts.hasRegionBreakdown && counts.outOfRegion > 0
            ? ` ${counts.outOfRegion} record${counts.outOfRegion === 1 ? "" : "s"} outside the region ${counts.outOfRegion === 1 ? "is" : "are"} counted in the totals above, not listed here.`
            : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {visible.map((entry) => (
          <div
            key={`${entry.line}-${entry.pos}-${entry.reason}`}
            className="flex flex-wrap items-center gap-2 rounded-lg border border-border/60 px-3 py-2 text-sm"
            data-testid="skipped-variant-row"
          >
            <Badge variant="outline" className="font-mono">
              {entry.reason}
            </Badge>
            <span className="font-mono text-xs text-muted-foreground">
              {entry.chrom}:{entry.pos} {entry.ref}→{entry.alt}
              {entry.id ? ` · ${entry.id}` : ""}
              {entry.filter && entry.filter !== "."
                ? ` · FILTER ${entry.filter}`
                : ""}
              {entry.qual != null ? ` · QUAL ${entry.qual}` : ""}
              {entry.gt && entry.gt.length > 0
                ? ` · GT ${entry.gt.join(", ")}`
                : ""}
            </span>
            <span className="text-xs text-muted-foreground">
              {REASON_EXPLANATIONS[entry.reason] ?? entry.reason}
            </span>
          </div>
        ))}
        {artifact.skipped.length > SKIPPED_PAGE_SIZE ? (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <span
              className="text-xs text-muted-foreground"
              data-testid="skipped-showing-count"
            >
              Showing {visible.length} of {artifact.skipped.length} skipped
              records
            </span>
            {remaining > 0 ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() =>
                  setVisibleCount((count) => count + SKIPPED_PAGE_SIZE)
                }
                data-testid="skipped-show-more"
              >
                Show more ({remaining} remaining)
              </Button>
            ) : null}
            {visibleCount > SKIPPED_PAGE_SIZE ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setVisibleCount(SKIPPED_PAGE_SIZE)}
                data-testid="skipped-show-fewer"
              >
                Show fewer
              </Button>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}

// Issue 118: variant-aware entry. The panel prefills from the primary
// suggestion (densest cluster on the main contig); chips apply the
// other suggestions. Honest states when the document has no variants,
// none on a supported contig, or positions cannot be read — manual
// entry always remains available. Gene-name lookup is deferred: no
// bundled annotation source, and guessed coordinates would mislead.
type ConsensusRegions = Awaited<
  ReturnType<typeof consensusApi.getConsensusRegions>
>
type RegionSuggestion = ConsensusRegions["suggestions"][number]

function RegionSuggestions({
  regions,
  isPending,
  isError,
  onApply,
}: {
  regions: ConsensusRegions | null
  isPending: boolean
  isError: boolean
  onApply: (suggestion: RegionSuggestion) => void
}) {
  if (isPending) {
    return (
      <p
        className="text-sm text-muted-foreground"
        data-testid="consensus-regions-loading"
      >
        Reading this document's variant positions…
      </p>
    )
  }
  if (isError || !regions) {
    return (
      <p
        className="text-sm text-muted-foreground"
        data-testid="consensus-regions-error"
      >
        Variant positions unavailable — enter a region manually.
      </p>
    )
  }
  if (regions.total_variants === 0) {
    return (
      <p
        className="text-sm text-muted-foreground"
        data-testid="consensus-regions-empty"
      >
        No variant records in this document — enter a region manually; the
        consensus will be the reference sequence itself.
      </p>
    )
  }
  const contigSummary = regions.contigs
    .slice(0, 4)
    .map((contig) => `${contig.chrom}: ${contig.variant_count}`)
    .join(" · ")
  return (
    <div
      className="flex flex-col gap-2"
      data-testid="consensus-regions-summary"
    >
      <p className="text-sm text-muted-foreground">
        {regions.total_variants} variant
        {regions.total_variants === 1 ? "" : "s"} in this document
        {contigSummary ? ` (${contigSummary})` : ""}
        {regions.contigs_truncated ? " · more contigs not listed" : ""}
        {regions.first_variant
          ? ` · first at ${regions.first_variant.chrom}:${regions.first_variant.pos}`
          : ""}
        .
      </p>
      {regions.suggestions.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm text-muted-foreground">
            Suggested regions:
          </span>
          {regions.suggestions.map((suggestion) => (
            <Button
              key={`${suggestion.chrom}-${suggestion.start}-${suggestion.end}-${suggestion.kind}`}
              variant="outline"
              size="sm"
              title={suggestion.reason}
              onClick={() => onApply(suggestion)}
              data-testid="consensus-region-suggestion"
            >
              {suggestion.chrom}:{suggestion.start}-{suggestion.end} ·{" "}
              {suggestion.variant_count} variant
              {suggestion.variant_count === 1 ? "" : "s"}
            </Button>
          ))}
        </div>
      ) : (
        <p
          className="text-sm text-muted-foreground"
          data-testid="consensus-regions-unsupported"
        >
          No variants on a supported contig (chr1–chr22, chrX, chrY, chrM) —
          enter a region manually.
        </p>
      )}
    </div>
  )
}

function displayChrom(chrom: string): string {
  return /^chr/i.test(chrom) ? chrom : `chr${chrom}`
}

// Issue 118: applied-variants table, paginated like the skipped list
// (50 at a time, never unbounded). Rendered ALT is shown alongside
// REF→ALT whenever het rendering changed what was spliced in.
const APPLIED_PAGE_SIZE = 50

function AppliedVariantsPanel({
  artifact,
  highlightedVariantKey,
  onSelectVariant,
}: {
  artifact: ConsensusArtifact
  highlightedVariantKey: string | null
  onSelectVariant: (entry: AppliedVariant) => void
}) {
  const [visibleCount, setVisibleCount] = useState(APPLIED_PAGE_SIZE)
  const visible = artifact.applied.slice(0, visibleCount)
  const remaining = artifact.applied.length - visible.length
  return (
    <Card data-testid="applied-variants-panel">
      <CardHeader>
        <CardTitle>Applied variants</CardTitle>
        <CardDescription>
          Records the consensus applied onto the reference, in position order.
          Select a position to highlight it in the sequence track (switch the
          track to Diff for the aligned view).
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {artifact.applied.length === 0 ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="applied-variants-empty"
          >
            No variants were applied in this region — the consensus is the
            reference sequence.
          </p>
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Position</TableHead>
                  <TableHead>REF→ALT</TableHead>
                  <TableHead>GT</TableHead>
                  <TableHead>FILTER</TableHead>
                  <TableHead>QUAL</TableHead>
                  <TableHead>ID</TableHead>
                  <TableHead>Genotype</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {visible.map((entry) => (
                  <TableRow
                    key={`${entry.line}-${entry.pos}`}
                    data-testid="applied-variant-row"
                    data-highlighted={
                      highlightedVariantKey === appliedVariantKey(entry)
                        ? "true"
                        : undefined
                    }
                    className={
                      highlightedVariantKey === appliedVariantKey(entry)
                        ? "bg-primary/10"
                        : undefined
                    }
                  >
                    <TableCell className="font-mono text-xs">
                      <Button
                        variant="link"
                        size="sm"
                        className="h-auto p-0 font-mono text-xs"
                        aria-pressed={
                          highlightedVariantKey === appliedVariantKey(entry)
                        }
                        aria-label={`Show ${displayChrom(entry.chrom)}:${entry.pos} ${entry.ref} to ${entry.alt} in the sequence track`}
                        onClick={() => onSelectVariant(entry)}
                        data-testid="applied-variant-locate"
                      >
                        {displayChrom(entry.chrom)}:{entry.pos}
                      </Button>
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {entry.ref}→{entry.alt}
                      {entry.rendered_alt &&
                      entry.rendered_alt !== entry.alt ? (
                        <span className="text-muted-foreground">
                          {" "}
                          (rendered {entry.rendered_alt})
                        </span>
                      ) : null}
                      {entry.het_note ? (
                        <span className="block font-sans text-xs text-muted-foreground">
                          {entry.het_note}
                        </span>
                      ) : null}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {entry.gt && entry.gt.length > 0
                        ? entry.gt.join(", ")
                        : "—"}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {entry.filter || "."}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {entry.qual != null ? entry.qual : "—"}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {entry.id ?? "—"}
                    </TableCell>
                    <TableCell className="font-mono text-xs">
                      {entry.genotype_class ?? "—"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {artifact.applied.length > APPLIED_PAGE_SIZE ? (
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <span
                  className="text-xs text-muted-foreground"
                  data-testid="applied-showing-count"
                >
                  Showing {visible.length} of {artifact.applied.length} applied
                  variants
                </span>
                {remaining > 0 ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      setVisibleCount((count) => count + APPLIED_PAGE_SIZE)
                    }
                    data-testid="applied-show-more"
                  >
                    Show more ({remaining} remaining)
                  </Button>
                ) : null}
                {visibleCount > APPLIED_PAGE_SIZE ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setVisibleCount(APPLIED_PAGE_SIZE)}
                    data-testid="applied-show-fewer"
                  >
                    Show fewer
                  </Button>
                ) : null}
              </div>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  )
}

function downloadTextFile(filename: string, text: string, mimeType: string) {
  const blob = new Blob([text], { type: mimeType })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement("a")
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

// Issue 118: FASTA download/copy plus the provenance manifest JSON,
// built purely from the artifact payload (see consensusExport).
function ConsensusExportPanel({
  artifact,
  documentSha256,
}: {
  artifact: ConsensusArtifact
  documentSha256: string | null
}) {
  const [feedback, setFeedback] = useState<string | null>(null)
  const fasta = buildConsensusFasta(artifact)
  const fastaHeader = fasta.split("\n")[0]

  const copyFasta = async () => {
    try {
      await navigator.clipboard.writeText(fasta)
      setFeedback("FASTA copied to clipboard.")
    } catch {
      setFeedback("Copy failed — download the FASTA instead.")
    }
  }

  return (
    <Card data-testid="consensus-export-panel">
      <CardHeader>
        <CardTitle>Export</CardTitle>
        <CardDescription>
          Download the consensus as FASTA, or the provenance manifest (input
          document, params, reference source and hashes, counts) as JSON.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <p
          className="font-mono text-xs break-all text-muted-foreground"
          data-testid="consensus-fasta-header"
        >
          {fastaHeader}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              downloadTextFile(
                consensusFastaFilename(artifact),
                fasta,
                "text/x-fasta",
              )
            }
            data-testid="consensus-download-fasta"
          >
            <Download />
            Download FASTA
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={copyFasta}
            data-testid="consensus-copy-fasta"
          >
            <Copy />
            Copy FASTA
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              downloadTextFile(
                consensusManifestFilename(artifact),
                `${JSON.stringify(
                  buildConsensusManifest(artifact, { documentSha256 }),
                  null,
                  2,
                )}\n`,
                "application/json",
              )
            }
            data-testid="consensus-download-manifest"
          >
            <Download />
            Download provenance manifest
          </Button>
          {feedback ? (
            <span
              className="text-sm text-muted-foreground"
              role="status"
              data-testid="consensus-export-feedback"
            >
              {feedback}
            </span>
          ) : null}
        </div>
      </CardContent>
    </Card>
  )
}

// Issue 119: past consensus runs for this document. The list comes
// from the server (survives reload), polls while a run is
// queued/running, and loading a succeeded run reuses the same
// run/artifact queries as a freshly queued run.
type ConsensusHistory = Awaited<
  ReturnType<typeof consensusApi.listConsensusRuns>
>
type ConsensusHistoryRun = ConsensusHistory["data"][number]

function historyRunSummary(run: ConsensusHistoryRun): string {
  const params = (run.parameters ?? {}) as Record<string, unknown>
  const parts: string[] = []
  if (typeof params.chrom === "string" && params.start && params.end) {
    parts.push(`${params.chrom}:${params.start}-${params.end}`)
  }
  if (typeof params.genome === "string") parts.push(params.genome)
  if (typeof params.sample === "string") {
    parts.push(
      params.sample === "union"
        ? "union of all samples (synthetic)"
        : `sample ${params.sample}`,
    )
  } else if (params.sample === null) {
    parts.push("sites-only")
  }
  if (typeof params.het_mode === "string") {
    parts.push(`het ${params.het_mode}`)
  }
  if (params.include_filtered === true) parts.push("includes FILTER failures")
  const counts = runCountsOf(run)
  if (counts) parts.push(formatConsensusCounts(counts))
  return parts.join(" · ")
}

function RunHistoryPanel({
  history,
  isPending,
  isError,
  currentRunId,
  onLoad,
}: {
  history: ConsensusHistory | null
  isPending: boolean
  isError: boolean
  currentRunId: string | null
  onLoad: (runId: string) => void
}) {
  return (
    <Card data-testid="consensus-history-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <History className="size-4 text-primary" />
          Past consensus runs
        </CardTitle>
        <CardDescription>
          Every consensus run for this document, newest first. Load a succeeded
          run to view its sequence again.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {isPending ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="consensus-history-loading"
          >
            Loading past runs…
          </p>
        ) : isError || !history ? (
          <p
            className="text-sm text-destructive"
            data-testid="consensus-history-error"
          >
            Past runs could not be loaded.
          </p>
        ) : history.data.length === 0 ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="consensus-history-empty"
          >
            No consensus runs yet for this document — reconstruct a region above
            and it will appear here.
          </p>
        ) : (
          <>
            {history.data.map((entry) => (
              <div
                key={entry.id}
                className="flex flex-wrap items-center gap-2 rounded-lg border border-border/60 px-3 py-2 text-sm"
                data-testid="consensus-history-row"
                aria-current={entry.id === currentRunId ? "true" : undefined}
              >
                <Badge
                  variant={STATUS_VARIANTS[entry.status] ?? "outline"}
                  data-testid="consensus-history-status"
                >
                  {entry.status}
                </Badge>
                <span className="font-mono text-xs">
                  {historyRunSummary(entry) || "consensus run"}
                </span>
                <span className="text-xs text-muted-foreground">
                  {new Date(entry.created_at).toLocaleString()}
                </span>
                {entry.status === "failed" && entry.notes ? (
                  <span className="text-xs text-destructive">
                    {entry.notes}
                  </span>
                ) : null}
                <span className="ml-auto">
                  <Button
                    variant={
                      entry.id === currentRunId ? "secondary" : "outline"
                    }
                    size="sm"
                    disabled={entry.id === currentRunId}
                    onClick={() => onLoad(entry.id)}
                    data-testid="consensus-history-load"
                  >
                    {entry.id === currentRunId
                      ? "Loaded"
                      : entry.status === "succeeded"
                        ? "Load"
                        : "View"}
                  </Button>
                </span>
              </div>
            ))}
            {history.count > history.data.length ? (
              <p className="text-xs text-muted-foreground">
                Showing the {history.data.length} most recent of {history.count}{" "}
                runs.
              </p>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  )
}

// Issue 119: attach the loaded succeeded consensus run as evidence on
// a finding in the same project, through the existing findings API
// (run targets already resolve there; the create-finding form offers
// succeeded runs the same way). Published findings are frozen
// server-side, so they are listed but not selectable.
type EvidenceRole = "primary" | "supporting" | "contradicting"

function AttachEvidencePanel({
  runId,
  projectId,
  artifact,
}: {
  runId: string
  projectId: string
  artifact: ConsensusArtifact
}) {
  const queryClient = useQueryClient()
  const [findingId, setFindingId] = useState<string | null>(null)
  const [role, setRole] = useState<EvidenceRole>("supporting")
  const [feedback, setFeedback] = useState<{
    kind: "success" | "error"
    text: string
  } | null>(null)

  const findingsQuery = useQuery({
    queryKey: ["consensus-attach-findings", projectId],
    queryFn: () => findingsApi.listProjectFindings(projectId),
  })
  const findings = findingsQuery.data?.data ?? []
  const selectedFinding =
    findings.find((finding) => finding.id === findingId) ?? null
  const alreadyAttached = Boolean(
    selectedFinding?.evidence?.some(
      (evidence) =>
        evidence.target_type === "run" && evidence.target_id === runId,
    ),
  )

  const attach = useMutation({
    mutationFn: () => {
      if (!selectedFinding) throw new Error("Choose a finding first")
      return findingsApi.addEvidence(selectedFinding.id, {
        target_type: "run",
        target_id: runId,
        role,
        quote_or_field: {
          field: "consensus_sequence",
          region: `${artifact.params.chrom}:${artifact.params.start}-${artifact.params.end}`,
          genome: artifact.params.genome,
          sample: artifact.params.sample ?? null,
          het_mode: artifact.params.het_mode ?? null,
          consensus_sequence_sha256: artifact.consensus_sequence_sha256 ?? null,
          applied: artifact.counts.applied,
          skipped_in_region:
            artifact.counts.skipped_in_region ?? artifact.counts.skipped,
        },
      })
    },
    onSuccess: () => {
      setFeedback({
        kind: "success",
        text: `Attached this consensus run as ${role} evidence on “${selectedFinding?.title}”.`,
      })
      void queryClient.invalidateQueries({
        queryKey: ["consensus-attach-findings", projectId],
      })
    },
    onError: (error) => {
      setFeedback({ kind: "error", text: apiErrorMessage(error) })
    },
  })

  return (
    <Card data-testid="consensus-attach-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Link2 className="size-4 text-primary" />
          Attach as finding evidence
        </CardTitle>
        <CardDescription>
          Cite this succeeded consensus run ({artifact.params.chrom}:
          {artifact.params.start}-{artifact.params.end}) as evidence on a
          finding in this project.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {findingsQuery.isPending ? (
          <p className="text-sm text-muted-foreground">Loading findings…</p>
        ) : findingsQuery.isError ? (
          <p
            className="text-sm text-destructive"
            data-testid="consensus-attach-error"
          >
            Findings could not be loaded.
          </p>
        ) : findings.length === 0 ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="consensus-attach-empty"
          >
            No findings in this project yet — create one from the Findings page,
            then attach this run as its evidence.
          </p>
        ) : (
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex min-w-64 flex-col gap-2">
              <Label>Finding</Label>
              <Select
                value={findingId ?? undefined}
                onValueChange={(value) => {
                  setFindingId(value)
                  setFeedback(null)
                }}
              >
                <SelectTrigger
                  aria-label="Finding"
                  data-testid="consensus-attach-finding"
                >
                  <SelectValue placeholder="Choose a finding…" />
                </SelectTrigger>
                <SelectContent>
                  {findings.map((finding) => (
                    <SelectItem
                      key={finding.id}
                      value={finding.id}
                      disabled={finding.status === "published"}
                    >
                      {finding.title} ({finding.status}
                      {finding.status === "published"
                        ? " — evidence frozen"
                        : ""}
                      )
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-col gap-2">
              <Label>Role</Label>
              <Select
                value={role}
                onValueChange={(value) => setRole(value as EvidenceRole)}
              >
                <SelectTrigger
                  aria-label="Evidence role"
                  data-testid="consensus-attach-role"
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="primary">primary</SelectItem>
                  <SelectItem value="supporting">supporting</SelectItem>
                  <SelectItem value="contradicting">contradicting</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <Button
              onClick={() => attach.mutate()}
              disabled={!selectedFinding || alreadyAttached || attach.isPending}
              data-testid="consensus-attach-button"
            >
              {attach.isPending ? "Attaching…" : "Attach run as evidence"}
            </Button>
          </div>
        )}
        {alreadyAttached && !feedback ? (
          <p
            className="text-sm text-muted-foreground"
            role="status"
            data-testid="consensus-attach-already"
          >
            This run is already attached as evidence on “
            {selectedFinding?.title}”.
          </p>
        ) : null}
        {feedback ? (
          <p
            className={
              feedback.kind === "error"
                ? "text-sm text-destructive"
                : "text-sm text-muted-foreground"
            }
            role="status"
            data-testid="consensus-attach-feedback"
          >
            {feedback.text}
          </p>
        ) : null}
      </CardContent>
    </Card>
  )
}
