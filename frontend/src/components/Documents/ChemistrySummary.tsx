import { Thermometer } from "lucide-react"

import type { ConsensusChemistry } from "@/services/consensus"

function formatNumber(value: number | null | undefined, digits = 1): string {
  return typeof value === "number" ? value.toFixed(digits) : "—"
}

function formatFlag(value: boolean | null | undefined): string {
  if (value === true) return "yes"
  if (value === false) return "no"
  return "not judgeable"
}

/** Story 68-D — physical chemistry summary with method + citation notes.
 * Rendered once, on the Level 1 track view (the helix view used to repeat
 * it verbatim). */
export default function ChemistrySummary({
  chemistry,
  testId,
}: {
  chemistry: ConsensusChemistry
  testId: string
}) {
  // Nearest-neighbour Tm is an oligonucleotide model: past the length gate
  // the payload carries null, and older artifacts that still carry a
  // kb-scale value get the explanation instead of the number.
  const tmMaxLengthBp = chemistry.tm_max_length_bp ?? 100
  const sequenceLengthBp = chemistry.cpg.n
  const tmTooLong = sequenceLengthBp > tmMaxLengthBp
  const bestWindow = chemistry.cpg_island_best_window
  return (
    <div className="flex flex-col gap-2" data-testid={testId}>
      <dl className="grid grid-cols-2 gap-2 text-xs md:grid-cols-4">
        <div className="rounded-lg border border-border/60 px-3 py-2">
          <dt className="text-muted-foreground">Tm (SantaLucia 1998)</dt>
          <dd
            className="flex items-center gap-1 font-mono text-sm"
            data-testid={`${testId}-tm`}
          >
            <Thermometer className="size-3.5 text-primary" />
            {tmTooLong ? "—" : `${formatNumber(chemistry.tm_celsius)} °C`}
          </dd>
          <dd className="text-[10px] text-muted-foreground">
            {tmTooLong
              ? `Tm shown for sequences up to ${tmMaxLengthBp} bp`
              : `Na⁺ ${chemistry.tm_inputs.na_concentration_m} M · Ct ${chemistry.tm_inputs.strand_concentration_m * 1e6} µM`}
          </dd>
        </div>
        <div className="rounded-lg border border-border/60 px-3 py-2">
          <dt className="text-muted-foreground">GC content</dt>
          <dd className="font-mono text-sm" data-testid={`${testId}-gc`}>
            {formatNumber(chemistry.gc_percent)} %
          </dd>
          <dd className="text-[10px] text-muted-foreground">over ACGT bases</dd>
        </div>
        <div className="rounded-lg border border-border/60 px-3 py-2">
          <dt className="text-muted-foreground">CpG O/E (G&F 1987)</dt>
          <dd className="font-mono text-sm" data-testid={`${testId}-oe`}>
            {formatNumber(chemistry.cpg.observed_expected, 2)}
          </dd>
          <dd className="text-[10px] text-muted-foreground">
            {chemistry.cpg.n_cpg} CpG · {chemistry.cpg.n} bp
          </dd>
        </div>
        <div className="rounded-lg border border-border/60 px-3 py-2">
          <dt className="text-muted-foreground">CpG island</dt>
          <dd className="font-mono text-sm" data-testid={`${testId}-island`}>
            {formatFlag(chemistry.cpg_island)}
          </dd>
          <dd className="text-[10px] text-muted-foreground">
            {chemistry.cpg_island_rule ??
              `${chemistry.cpg_island_window_bp} bp window · GC > 50% and O/E > 0.6`}
          </dd>
          {bestWindow ? (
            <dd className="text-[10px] text-muted-foreground">
              best window +{bestWindow.start_offset_bp}–
              {bestWindow.end_offset_bp} bp · GC{" "}
              {formatNumber(bestWindow.gc_percent)}% · O/E{" "}
              {formatNumber(bestWindow.observed_expected, 2)}
            </dd>
          ) : null}
        </div>
      </dl>
      {chemistry.tm_note && !tmTooLong ? (
        <p className="text-[10px] text-warning">{chemistry.tm_note}</p>
      ) : null}
      <p className="text-[10px] text-muted-foreground">
        Methods: Tm via the SantaLucia 1998 unified nearest-neighbour model with
        salt correction; CpG O/E per Gardiner-Garden &amp; Frommer 1987.
        Research annotation only — not a thermodynamic prediction of your lab
        conditions. ({chemistry.citations.join(" · ")})
      </p>
    </div>
  )
}
