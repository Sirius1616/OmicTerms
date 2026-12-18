import { useMutation, useQuery } from "@tanstack/react-query"
import { Dna, MapPin } from "lucide-react"
import { useState } from "react"
import { EmptyState } from "@/components/Common/EmptyState"
import ConsensusHelix from "@/components/Documents/ConsensusHelix"
import {
  formatConsensusCounts,
  resolveConsensusCounts,
} from "@/components/Documents/consensusCounts"
import GenomicsTrack from "@/components/Documents/GenomicsTrack"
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
import { type ConsensusArtifact, consensusApi } from "@/services/consensus"
import type { DocumentPublic } from "@/types/documents"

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
  no_alt_genotype: "No sample carries an ALT allele (all reference/missing).",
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
  const [formError, setFormError] = useState<string | null>(null)
  const [runId, setRunId] = useState<string | null>(null)

  const metadata = useQuery({
    queryKey: ["document-metadata", document.id],
    queryFn: () => consensusApi.getMetadata(document.id),
  })

  const declaredAssembly = metadata.data?.genome_assembly ?? null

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
      })
    },
    onSuccess: (queued) => {
      setFormError(null)
      setRunId(queued.id)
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
          <div className="grid gap-4 md:grid-cols-3">
            <div className="flex flex-col gap-2">
              <Label htmlFor="consensus-chrom">Contig</Label>
              <Input
                id="consensus-chrom"
                placeholder="chr1"
                value={chrom}
                onChange={(event) => setChrom(event.target.value)}
                data-testid="consensus-chrom"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="consensus-start">Start (1-based)</Label>
              <Input
                id="consensus-start"
                inputMode="numeric"
                value={start}
                onChange={(event) => setStart(event.target.value)}
                data-testid="consensus-start"
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="consensus-end">End (1-based)</Label>
              <Input
                id="consensus-end"
                inputMode="numeric"
                value={end}
                onChange={(event) => setEnd(event.target.value)}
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
          <GenomicsTrack artifact={artifact} />
          <ConsensusHelix artifact={artifact} />
          <SkippedVariantsPanel key={runId ?? "none"} artifact={artifact} />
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
