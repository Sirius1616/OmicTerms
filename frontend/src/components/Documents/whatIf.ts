import {
  buildOffsetMap,
  hydrogenBonds,
  type OffsetOrigin,
} from "@/components/Documents/basePairExplorer"
import type { ConsensusArtifact } from "@/services/consensus"

/** What-if mutation mode (issue 135, Phase D).
 *
 * A single-base hypothetical edit on the reconstructed sequence. The
 * edit lives only in UI state: it never modifies the artifact, the
 * run, or any stored data. Annotation/evidence preview is derived as
 * the exact single-nucleotide allele versus the reference base at
 * that coordinate, and is blocked — with the reason shown — wherever
 * that allele is not well defined (inserted bases have no reference
 * coordinate; ambiguous/masked renderings have no single sample base;
 * a base inside a multi-base applied variant cannot be isolated as
 * one SNV allele without misrepresenting the sample context).
 */
export type WhatIfEdit = {
  offset: number
  base: string
}

export type WhatIfVariant = {
  chrom: string
  pos: number
  ref: string
  alt: string
}

export type WhatIfDerived = {
  offset: number
  sampleBase: string
  hypotheticalBase: string
  referenceBase: string | null
  genomicPos: number
  inserted: boolean
  /** Hypothetical allele equals the reference base: there is no
   * variant to annotate (e.g. reverting an applied SNV). */
  isReferenceAllele: boolean
  /** Exact SNV allele to send to VEP/evidence, or null when blocked
   * or when the hypothetical is the reference allele. */
  annotationVariant: WhatIfVariant | null
  annotationBlockedReason: string | null
  hydrogenBondsBefore: number | null
  hydrogenBondsAfter: number | null
  /** Positive = bond gained, negative = bond lost. */
  bondDelta: number | null
  gcPercentBefore: number
  gcPercentAfter: number
  gcDeltaPoints: number
  contextBefore: string
  contextAfter: string
}

const ACGT = new Set(["A", "C", "G", "T"])

function gcPercent(seq: string): number {
  let gc = 0
  let total = 0
  for (const ch of seq.toUpperCase()) {
    if (ACGT.has(ch)) {
      total++
      if (ch === "G" || ch === "C") gc++
    }
  }
  return total === 0 ? 0 : (gc / total) * 100
}

function context(seq: string, offset: number, base: string): string {
  return (
    seq.slice(Math.max(0, offset - 10), offset) +
    `[${base}]` +
    seq.slice(offset + 1, offset + 11)
  )
}

export function deriveWhatIf(
  artifact: ConsensusArtifact,
  edit: WhatIfEdit,
  offsetMap: OffsetOrigin[] = buildOffsetMap(artifact),
): WhatIfDerived {
  const seq = artifact.consensus_sequence
  const offset = Math.min(Math.max(edit.offset, 0), seq.length - 1)
  const sampleBase = seq[offset].toUpperCase()
  const hypotheticalBase = edit.base.toUpperCase()
  const origin = offsetMap[offset]
  const genomicPos = origin?.genomicPos ?? artifact.params.start + offset
  const inserted = origin?.inserted ?? false

  let referenceBase: string | null = null
  if (!inserted) {
    const refIndex = genomicPos - artifact.params.start
    const candidate = artifact.reference_sequence[refIndex]?.toUpperCase()
    referenceBase = candidate && ACGT.has(candidate) ? candidate : null
  }

  const isReferenceAllele =
    referenceBase !== null && hypotheticalBase === referenceBase

  let annotationVariant: WhatIfVariant | null = null
  let annotationBlockedReason: string | null = null
  if (inserted) {
    annotationBlockedReason =
      "This base was inserted by an applied variant and has no reference coordinate of its own (it is anchored to the variant position), so no single-nucleotide allele exists to annotate. Bonding and GC above are still exact for the hypothetical sequence."
  } else if (!ACGT.has(sampleBase)) {
    annotationBlockedReason =
      "The sample base here is ambiguous/masked in this rendering, so a hypothetical allele cannot be stated honestly. Re-run with het mode = alt to explore this position."
  } else if (referenceBase === null) {
    annotationBlockedReason =
      "The reference base at this coordinate is not a plain A/C/G/T, so no hypothetical allele is claimed."
  } else if (
    origin?.variant &&
    (origin.variant.ref.length !== 1 || origin.variant.alt.length !== 1)
  ) {
    annotationBlockedReason =
      "This base sits inside a multi-base applied variant, so isolating it as one SNV allele would misrepresent the sample context. Bonding and GC above are still exact for the hypothetical sequence."
  } else if (isReferenceAllele) {
    annotationBlockedReason =
      "The hypothetical base equals the reference base — this is the reference allele, not a variant, so VEP/ClinVar/gnomAD variant annotation does not apply. That is the expected result of reverting an applied variant."
  } else {
    annotationVariant = {
      chrom: artifact.params.chrom,
      pos: genomicPos,
      ref: referenceBase,
      alt: hypotheticalBase,
    }
  }

  const hypotheticalSeq =
    seq.slice(0, offset) + hypotheticalBase + seq.slice(offset + 1)
  const gcBefore = gcPercent(seq)
  const gcAfter = gcPercent(hypotheticalSeq)
  const hbBefore = hydrogenBonds(sampleBase)
  const hbAfter = hydrogenBonds(hypotheticalBase)

  return {
    offset,
    sampleBase,
    hypotheticalBase,
    referenceBase,
    genomicPos,
    inserted,
    isReferenceAllele,
    annotationVariant,
    annotationBlockedReason,
    hydrogenBondsBefore: hbBefore,
    hydrogenBondsAfter: hbAfter,
    bondDelta:
      hbBefore === null || hbAfter === null ? null : hbAfter - hbBefore,
    gcPercentBefore: gcBefore,
    gcPercentAfter: gcAfter,
    gcDeltaPoints: gcAfter - gcBefore,
    contextBefore: context(seq, offset, sampleBase),
    contextAfter: context(seq, offset, hypotheticalBase),
  }
}
