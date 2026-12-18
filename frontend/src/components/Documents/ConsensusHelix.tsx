import { Dna } from "lucide-react"
import { useMemo } from "react"

import { EmptyState } from "@/components/Common/EmptyState"
import {
  complementBase,
  type HelixGeometry,
  helixStrandPath,
  helixStrandX,
} from "@/components/Common/HelixPrimitives"
import ChemistrySummary from "@/components/Documents/ChemistrySummary"
import { consensusMarkerOffsets } from "@/components/Documents/consensusOffsets"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import type { ConsensusArtifact } from "@/services/consensus"

const BP_PER_TURN = 10.5 // B-form DNA
const MAX_BP = 210 // 20 full turns
const PX_PER_BP = 3
const AXIS = 70
const AMP = 52
const SAMPLES = 24 // per turn
const WIDTH = AXIS * 2 + 16

const GEOMETRY: HelixGeometry = {
  period: BP_PER_TURN * PX_PER_BP,
  axis: AXIS,
  amp: AMP,
  samples: SAMPLES,
  bpCount: MAX_BP,
  pxPerBp: PX_PER_BP,
}

const BASE_FILL: Record<string, string> = {
  A: "var(--pa-adenine)",
  T: "var(--pa-thymine)",
  C: "var(--pa-cytosine)",
  G: "var(--pa-guanine)",
}

export default function ConsensusHelix({
  artifact,
}: {
  artifact: ConsensusArtifact
}) {
  const helix = useMemo(() => {
    const sequence = artifact.consensus_sequence.slice(0, MAX_BP)
    const regionStart = artifact.params.start
    // Consensus coordinates: earlier applied indels shift later markers
    // (issue 112).
    const appliedOffsets = new Set(
      consensusMarkerOffsets(artifact.applied, regionStart).filter(
        (offset) => offset >= 0 && offset < sequence.length,
      ),
    )
    return { sequence, appliedOffsets }
  }, [artifact])

  if (helix.sequence.length === 0) {
    return (
      <Card data-testid="consensus-helix-card">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Dna className="size-4 text-primary" />
            Consensus helix
          </CardTitle>
        </CardHeader>
        <CardContent>
          <EmptyState
            icon={Dna}
            compact
            title="No sequence to draw"
            body="The consensus is empty — widen the region and run it again."
          />
        </CardContent>
      </Card>
    )
  }

  const height = helix.sequence.length * PX_PER_BP
  const backPath = helixStrandPath(
    GEOMETRY,
    BP_PER_TURN / 2,
    helix.sequence.length,
  )
  const frontPath = helixStrandPath(GEOMETRY, 0, helix.sequence.length)

  const rungs = []
  for (let offset = 0; offset < helix.sequence.length; offset++) {
    const base = helix.sequence[offset]
    const paired = complementBase(base)
    const x1 = helixStrandX(GEOMETRY, offset)
    const x2 = helixStrandX(GEOMETRY, offset + BP_PER_TURN / 2)
    const isVariant = helix.appliedOffsets.has(offset)
    rungs.push({ offset, base, paired, x1, x2, isVariant })
  }

  const description = `Illustrative B-DNA double helix of the consensus sequence for ${artifact.params.chrom}:${artifact.params.start}-${artifact.params.end}, showing the first ${helix.sequence.length} base pairs; ${helix.appliedOffsets.size} applied variant rung${helix.appliedOffsets.size === 1 ? "" : "s"} highlighted.`

  return (
    <Card data-testid="consensus-helix-card">
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle className="flex items-center gap-2">
          <Dna className="size-4 text-primary" />
          Consensus helix — first {MAX_BP} bp
        </CardTitle>
        <Badge variant="secondary">{BP_PER_TURN} bp per turn</Badge>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <figure
          className="max-h-[420px] overflow-auto rounded-lg border border-border/60 bg-muted/30 p-2"
          tabIndex={0}
          aria-label={description}
        >
          <svg
            viewBox={`0 0 ${WIDTH} ${height}`}
            width={WIDTH}
            height={height}
            role="img"
            className="mx-auto block"
            data-testid="consensus-helix"
          >
            <title>{description}</title>
            {/* back strand — the phase-shifted copy, dimmed */}
            <path
              d={backPath}
              fill="none"
              stroke="var(--color-primary)"
              strokeWidth="3"
              strokeLinecap="round"
              opacity="0.35"
            />
            {rungs.map((rung) => (
              <g key={rung.offset}>
                <line
                  x1={rung.x1}
                  y1={rung.offset * PX_PER_BP}
                  x2={rung.x2}
                  y2={rung.offset * PX_PER_BP}
                  stroke={
                    rung.isVariant
                      ? "var(--color-omics-variants)"
                      : "var(--color-border)"
                  }
                  strokeWidth={rung.isVariant ? 2.2 : 1}
                  opacity={rung.isVariant ? 0.95 : 0.6}
                />
                <circle
                  cx={rung.x1}
                  cy={rung.offset * PX_PER_BP}
                  r={rung.isVariant ? 2.6 : 1.8}
                  fill={
                    rung.isVariant
                      ? "var(--color-omics-variants)"
                      : (BASE_FILL[rung.base.toUpperCase()] ??
                        "var(--color-muted-foreground)")
                  }
                  className={rung.isVariant ? "gm-breathe" : undefined}
                />
                <circle
                  cx={rung.x2}
                  cy={rung.offset * PX_PER_BP}
                  r={rung.isVariant ? 2.6 : 1.8}
                  fill={
                    rung.isVariant
                      ? "var(--color-omics-variants)"
                      : (BASE_FILL[rung.paired.toUpperCase()] ??
                        "var(--color-muted-foreground)")
                  }
                />
              </g>
            ))}
            {/* front strand on top */}
            <path
              d={frontPath}
              fill="none"
              stroke="var(--color-primary)"
              strokeWidth="2.6"
              strokeLinecap="round"
              opacity="0.85"
            />
          </svg>
        </figure>
        <p
          className="text-xs text-muted-foreground"
          data-testid="consensus-helix-caption"
        >
          Illustrative B-DNA model · sequence real · geometry schematic.
          {helix.appliedOffsets.size > 0
            ? " Highlighted rungs mark applied variants."
            : ""}
        </p>
        <ChemistrySummary
          chemistry={artifact.chemistry}
          testId="helix-chemistry"
        />
      </CardContent>
    </Card>
  )
}
