import type { AppliedVariant, ConsensusArtifact } from "@/services/consensus"

/** Pick-a-basepair explorer logic (issue 128).
 *
 * Maps every consensus offset back to a genomic coordinate and an
 * origin: reference base, or a base spliced in by an applied variant.
 * Inserted bases have no reference coordinate of their own; they are
 * anchored to the variant position and flagged as insertions.
 */
export type OffsetOrigin = {
  genomicPos: number
  inserted: boolean
  variant: AppliedVariant | null
}

export function buildOffsetMap(artifact: ConsensusArtifact): OffsetOrigin[] {
  const { start } = artifact.params
  const applied = [...artifact.applied].sort((a, b) => a.pos - b.pos)
  const map: OffsetOrigin[] = []
  let refPos = start
  for (const variant of applied) {
    while (refPos < variant.pos) {
      map.push({ genomicPos: refPos, inserted: false, variant: null })
      refPos++
    }
    const rendered = variant.rendered_alt ?? variant.alt
    for (let i = 0; i < rendered.length; i++) {
      // First ALT base sits at the variant position; extra bases of an
      // insertion are anchored there. For a substitution longer than
      // the REF, trailing bases are likewise insertion-anchored.
      const inserted = i >= variant.ref.length
      map.push({
        genomicPos: inserted ? variant.pos : variant.pos + i,
        inserted,
        variant,
      })
    }
    refPos = variant.pos + variant.ref.length
  }
  while (map.length < artifact.consensus_sequence.length) {
    map.push({ genomicPos: refPos, inserted: false, variant: null })
    refPos++
  }
  return map.slice(0, artifact.consensus_sequence.length)
}

export const COMPLEMENT: Record<string, string> = {
  A: "T",
  T: "A",
  C: "G",
  G: "C",
}

export const BASE_NAME: Record<string, string> = {
  A: "Adenine",
  T: "Thymine",
  C: "Cytosine",
  G: "Guanine",
}

/** Hydrogen bonds for a Watson-Crick pair; null for ambiguous/masked
 * bases (IUPAC het codes, N), which must not be given a fake pair. */
export function hydrogenBonds(base: string): number | null {
  const b = base.toUpperCase()
  if (b === "A" || b === "T") return 2
  if (b === "G" || b === "C") return 3
  return null
}

export function pairLabel(base: string): string {
  const b = base.toUpperCase()
  const comp = COMPLEMENT[b]
  if (!comp) return `${b} (ambiguous)`
  return `${b}${hydrogenBonds(b) === 3 ? "≡" : "="}${comp}`
}
