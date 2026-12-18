import { ChevronLeft, ChevronRight, Dna } from "lucide-react"
import { useEffect, useMemo, useState } from "react"

import {
  BASE_NAME,
  buildOffsetMap,
  COMPLEMENT,
  hydrogenBonds,
  pairLabel,
} from "@/components/Documents/basePairExplorer"
import { consensusMarkerOffsets } from "@/components/Documents/consensusOffsets"
import WhatIfPanel from "@/components/Documents/WhatIfPanel"
import { deriveWhatIf, type WhatIfEdit } from "@/components/Documents/whatIf"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import type { ConsensusArtifact } from "@/services/consensus"

const WINDOW = 85
const BASE_FILL: Record<string, string> = {
  A: "var(--pa-adenine)",
  T: "var(--pa-thymine)",
  C: "var(--pa-cytosine)",
  G: "var(--pa-guanine)",
}

/** Atom / line diagram for one Watson-Crick pair (issue 128).
 * Schematic geometry; atom identities and H-bond counts exact. */
function PairDiagram({ base, mode }: { base: string; mode: "atom" | "line" }) {
  const b = base.toUpperCase()
  const comp = COMPLEMENT[b]
  const hb = hydrogenBonds(b)
  if (!comp || hb === null) {
    return (
      <p className="text-sm text-muted-foreground">
        {b} is an ambiguous/masked base in this rendering, so no single
        Watson–Crick pair or bond count is claimed for it.
      </p>
    )
  }
  const purineLeft = b === "A" || b === "G"
  const left = purineLeft ? b : comp
  const right = purineLeft ? comp : b
  const ys = hb === 3 ? [52, 92, 132] : [68, 116]
  return (
    <svg
      viewBox="0 0 360 190"
      className="mx-auto block w-full max-w-sm"
      role="img"
      aria-label={`${BASE_NAME[left]} ${left} paired with ${BASE_NAME[right]} ${right} by ${hb} hydrogen bonds, ${mode} diagram`}
      data-testid="pair-diagram"
    >
      {mode === "atom" ? (
        <>
          {/* purine: two fused rings of atoms; pyrimidine: one ring */}
          <polygon
            points="70,45 125,32 152,68 138,112 82,120 58,84"
            fill="none"
            stroke="currentColor"
            strokeWidth="3"
          />
          <polygon
            points="82,120 138,112 152,148 112,172 72,152"
            fill="none"
            stroke="currentColor"
            strokeWidth="3"
          />
          <polygon
            points="228,45 283,32 310,68 296,112 240,120 216,84"
            fill="none"
            stroke="currentColor"
            strokeWidth="3"
          />
          {[
            [70, 45],
            [125, 32],
            [152, 68],
            [138, 112],
            [82, 120],
            [58, 84],
            [152, 148],
            [112, 172],
            [72, 152],
            [228, 45],
            [283, 32],
            [310, 68],
            [296, 112],
            [240, 120],
            [216, 84],
          ].map(([cx, cy], i) => (
            <circle
              key={i}
              cx={cx}
              cy={cy}
              r="10"
              fill={
                i % 3 === 0
                  ? "var(--pa-cytosine)"
                  : "var(--color-muted-foreground)"
              }
              stroke="var(--color-background)"
              strokeWidth="2"
            />
          ))}
          <text
            x="105"
            y="88"
            textAnchor="middle"
            fontSize="24"
            fontWeight="700"
            fill="currentColor"
          >
            {left}
          </text>
          <text
            x="263"
            y="88"
            textAnchor="middle"
            fontSize="24"
            fontWeight="700"
            fill="currentColor"
          >
            {right}
          </text>
        </>
      ) : (
        <>
          <polygon
            points="70,45 125,32 152,68 138,112 82,120 58,84"
            fill="none"
            stroke="currentColor"
            strokeWidth="4"
            strokeLinejoin="round"
          />
          <polygon
            points="82,120 138,112 152,148 112,172 72,152"
            fill="none"
            stroke="currentColor"
            strokeWidth="4"
            strokeLinejoin="round"
          />
          <polygon
            points="228,45 283,32 310,68 296,112 240,120 216,84"
            fill="none"
            stroke="currentColor"
            strokeWidth="4"
            strokeLinejoin="round"
          />
          <path
            d="M84 58 L118 48 M128 104 L92 110 M242 58 L276 48"
            stroke="currentColor"
            strokeWidth="2.5"
          />
          <text
            x="105"
            y="88"
            textAnchor="middle"
            fontSize="24"
            fontWeight="700"
            fill="currentColor"
          >
            {left}
          </text>
          <text
            x="263"
            y="88"
            textAnchor="middle"
            fontSize="24"
            fontWeight="700"
            fill="currentColor"
          >
            {right}
          </text>
          <text
            x="180"
            y="182"
            textAnchor="middle"
            fontSize="11"
            fill="currentColor"
            opacity="0.65"
          >
            corners = carbon · inner lines = double bonds
          </text>
        </>
      )}
      {ys.map((y) => (
        <g key={y}>
          <line
            x1="158"
            y1={y}
            x2="212"
            y2={y}
            stroke="var(--color-omics-variants)"
            strokeWidth="4"
            strokeDasharray="2 8"
            strokeLinecap="round"
          />
          <circle
            cx="185"
            cy={y}
            r="10"
            fill="var(--color-background)"
            stroke="var(--color-omics-variants)"
            strokeWidth="2"
          />
          <text
            x="185"
            y={y + 4}
            textAnchor="middle"
            fontSize="11"
            fontWeight="700"
            fill="currentColor"
          >
            H
          </text>
        </g>
      ))}
    </svg>
  )
}

export default function BasePairExplorer({
  documentId,
  artifact,
  selectedOffset,
  onSelectOffset,
}: {
  documentId: string
  artifact: ConsensusArtifact
  selectedOffset: number
  onSelectOffset: (offset: number) => void
}) {
  const [diagramMode, setDiagramMode] = useState<"atom" | "line">("atom")
  // Issue 135: single-base hypothetical edit, UI state only. Reset
  // whenever a different run/artifact is loaded so a simulated edit
  // can never leak across reconstructions.
  const [whatIfEdit, setWhatIfEdit] = useState<WhatIfEdit | null>(null)
  const artifactKey =
    artifact.consensus_sequence_sha256 ??
    `${artifact.params.chrom}:${artifact.params.start}-${artifact.params.end}`
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset on artifact change only
  useEffect(() => {
    setWhatIfEdit(null)
  }, [artifactKey])
  const seq = artifact.consensus_sequence
  const offsetMap = useMemo(() => buildOffsetMap(artifact), [artifact])
  const variantOffsets = useMemo(
    () =>
      consensusMarkerOffsets(artifact.applied, artifact.params.start).filter(
        (o) => o >= 0 && o < seq.length,
      ),
    [artifact, seq.length],
  )
  if (seq.length === 0) return null
  const sel = Math.min(Math.max(selectedOffset, 0), seq.length - 1)
  const base = seq[sel].toUpperCase()
  const comp = COMPLEMENT[base]
  const hb = hydrogenBonds(base)
  const origin = offsetMap[sel]
  const lo = Math.max(
    0,
    Math.min(sel - Math.floor(WINDOW / 2), seq.length - WINDOW),
  )
  const hi = Math.min(seq.length, lo + WINDOW)
  const context =
    seq.slice(Math.max(0, sel - 10), sel) +
    `[${base}]` +
    seq.slice(sel + 1, sel + 11)
  const whatIfDerived = whatIfEdit
    ? deriveWhatIf(artifact, whatIfEdit, offsetMap)
    : null

  return (
    <Card data-testid="basepair-explorer">
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
        <CardTitle className="flex items-center gap-2">
          <Dna className="size-4 text-primary" />
          Pick a base pair — bonding explorer
        </CardTitle>
        <Badge variant="secondary">sequence real · geometry schematic</Badge>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={sel <= 0}
            onClick={() => onSelectOffset(sel - 1)}
            data-testid="bp-prev"
          >
            <ChevronLeft className="size-4" /> Prev base
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={sel >= seq.length - 1}
            onClick={() => onSelectOffset(sel + 1)}
            data-testid="bp-next"
          >
            Next base <ChevronRight className="size-4" />
          </Button>
          {artifact.applied.map((v, i) => (
            <Button
              key={`${v.pos}-${v.line}`}
              type="button"
              size="sm"
              variant={origin?.variant === v ? "default" : "outline"}
              onClick={() =>
                variantOffsets[i] !== undefined &&
                onSelectOffset(variantOffsets[i])
              }
              data-testid="bp-variant-jump"
            >
              {artifact.params.chrom}:{v.pos.toLocaleString()} {v.ref}→{v.alt}
            </Button>
          ))}
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          <div>
            {/* Helix window centred on the selection; click a rung. */}
            <svg
              viewBox="0 0 640 250"
              className="block w-full rounded-lg border border-border/60 bg-muted/30"
              role="img"
              aria-label={`Helix window bases ${lo + 1} to ${hi}, selected base ${sel + 1}`}
              data-testid="bp-helix"
            >
              {[1, -1].map((sgn) => (
                <path
                  key={sgn}
                  fill="none"
                  stroke="var(--color-primary)"
                  strokeWidth="4"
                  strokeLinecap="round"
                  opacity={sgn > 0 ? 0.8 : 0.4}
                  d={Array.from({ length: 241 }, (_, k) => {
                    const i = lo + ((hi - lo - 1) * k) / 240
                    const x = 30 + (580 * (i - lo)) / Math.max(1, hi - lo - 1)
                    const y =
                      125 +
                      sgn * Math.sin(i * ((Math.PI * 2) / 10.5) + 0.8) * 88
                    return `${k === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`
                  }).join(" ")}
                />
              ))}
              {Array.from({ length: hi - lo }, (_, k) => {
                const i = lo + k
                const x = 30 + (580 * k) / Math.max(1, hi - lo - 1)
                const ph = i * ((Math.PI * 2) / 10.5) + 0.8
                const y1 = 125 + Math.sin(ph) * 88
                const y2 = 125 - Math.sin(ph) * 88
                const b = seq[i].toUpperCase()
                const isSel = i === sel
                const isVar = offsetMap[i]?.variant != null
                const isWhatIf = whatIfEdit?.offset === i
                return (
                  // biome-ignore lint/a11y/useSemanticElements: SVG rung cannot be a <button>; keyboard selection is via the base strip below
                  <g
                    key={i}
                    onClick={() => onSelectOffset(i)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") onSelectOffset(i)
                    }}
                    role="button"
                    tabIndex={-1}
                    aria-label={`Select base ${i + 1}`}
                    className="cursor-pointer"
                    data-testid={isSel ? "bp-rung-selected" : undefined}
                  >
                    <line
                      x1={x}
                      y1={y1}
                      x2={x}
                      y2={y2}
                      stroke={
                        isWhatIf
                          ? "var(--color-primary)"
                          : isSel
                            ? "var(--color-foreground)"
                            : isVar
                              ? "var(--color-omics-variants)"
                              : (BASE_FILL[b] ?? "var(--color-border)")
                      }
                      strokeDasharray={isWhatIf ? "5 4" : undefined}
                      strokeWidth={isSel || isWhatIf ? 5 : 2.6}
                      opacity={isSel ? 1 : 0.75}
                    />
                    <circle
                      cx={x}
                      cy={y1}
                      r={isSel ? 8 : 4.6}
                      fill={
                        isVar
                          ? "var(--color-omics-variants)"
                          : (BASE_FILL[b] ?? "var(--color-muted-foreground)")
                      }
                    />
                    <circle
                      cx={x}
                      cy={y2}
                      r={isSel ? 8 : 4.6}
                      fill={
                        isVar
                          ? "var(--color-omics-variants)"
                          : (BASE_FILL[COMPLEMENT[b] ?? ""] ??
                            "var(--color-muted-foreground)")
                      }
                    />
                  </g>
                )
              })}
            </svg>
            {/* Sequence strip: keyboard-accessible selection. */}
            <div
              className="mt-3 flex flex-wrap gap-1"
              role="toolbar"
              aria-label="Consensus bases around the selection"
            >
              {Array.from({ length: Math.min(43, seq.length) }, (_, k) => {
                const i = Math.max(0, Math.min(sel - 21, seq.length - 43)) + k
                if (i >= seq.length) return null
                const b = seq[i].toUpperCase()
                const isWhatIf = whatIfEdit?.offset === i
                const shown = isWhatIf ? whatIfEdit.base : b
                return (
                  <button
                    key={i}
                    type="button"
                    onClick={() => onSelectOffset(i)}
                    aria-pressed={i === sel}
                    aria-label={`Base ${i + 1}, ${BASE_NAME[b] ?? b}, ${artifact.params.chrom}:${offsetMap[i]?.genomicPos}${isWhatIf ? `, hypothetical simulated ${whatIfEdit.base} — not observed in sample` : ""}`}
                    title={
                      isWhatIf
                        ? `Hypothetical ${b}→${whatIfEdit.base} (simulated — not observed in sample)`
                        : undefined
                    }
                    data-testid={
                      isWhatIf
                        ? "bp-base-whatif"
                        : i === sel
                          ? "bp-base-selected"
                          : "bp-base"
                    }
                    className={`flex w-7 flex-col items-center rounded-md border px-0 py-1 font-mono text-[13px] font-bold leading-tight ${
                      isWhatIf
                        ? "border-dashed border-primary bg-primary/15 text-primary"
                        : i === sel
                          ? "border-primary bg-primary text-primary-foreground"
                          : offsetMap[i]?.variant
                            ? "border-[var(--color-omics-variants)] text-[var(--color-omics-variants)]"
                            : "border-border/60"
                    }`}
                  >
                    {shown}
                    <span className="text-[9px] font-normal opacity-70">
                      {COMPLEMENT[shown] ?? "·"}
                    </span>
                  </button>
                )
              })}
            </div>
          </div>

          <div data-testid="bp-detail" aria-live="polite">
            <p className="text-xl font-bold">
              {BASE_NAME[base] ?? base} {pairLabel(base)}
              {comp ? ` ${BASE_NAME[comp]}` : ""}
            </p>
            <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
              <dt className="text-muted-foreground">Hydrogen bonds</dt>
              <dd>
                {hb === null ? (
                  "not claimed (ambiguous base)"
                ) : (
                  <>
                    <strong>{hb}</strong> —{" "}
                    {hb === 3 ? "stronger GC pair" : "weaker AT pair"}
                  </>
                )}
              </dd>
              <dt className="text-muted-foreground">Coordinate</dt>
              <dd className="font-mono text-[13px]">
                {artifact.params.chrom}:{origin?.genomicPos.toLocaleString()}
                {origin?.inserted ? " (inserted base, anchored here)" : ""} ·{" "}
                {artifact.params.assembly}
              </dd>
              <dt className="text-muted-foreground">Consensus position</dt>
              <dd>
                base {sel + 1} of {seq.length.toLocaleString()}
              </dd>
              <dt className="text-muted-foreground">Origin</dt>
              <dd data-testid="bp-origin">
                {origin?.variant
                  ? `Applied variant ${origin.variant.chrom}:${origin.variant.pos.toLocaleString()} ${origin.variant.ref}→${origin.variant.alt}${origin.variant.genotype_class ? ` (${origin.variant.genotype_class})` : ""}`
                  : "Reference base — unchanged from the reference sequence"}
              </dd>
              <dt className="text-muted-foreground">Context</dt>
              <dd className="break-all font-mono text-[13px]">{context}</dd>
            </dl>
            <div className="mt-4 flex gap-2">
              <Button
                type="button"
                size="sm"
                variant={diagramMode === "atom" ? "default" : "outline"}
                onClick={() => setDiagramMode("atom")}
                data-testid="bp-diagram-atom"
              >
                Atom view
              </Button>
              <Button
                type="button"
                size="sm"
                variant={diagramMode === "line" ? "default" : "outline"}
                onClick={() => setDiagramMode("line")}
                data-testid="bp-diagram-line"
              >
                Line diagram
              </Button>
            </div>
            <PairDiagram base={base} mode={diagramMode} />
          </div>
        </div>
        <WhatIfPanel
          documentId={documentId}
          artifact={artifact}
          selectedOffset={sel}
          selectedBase={base}
          edit={whatIfEdit}
          derived={whatIfDerived}
          onEdit={setWhatIfEdit}
          onClear={() => setWhatIfEdit(null)}
          onJumpToEdit={() => whatIfEdit && onSelectOffset(whatIfEdit.offset)}
        />
      </CardContent>
    </Card>
  )
}
