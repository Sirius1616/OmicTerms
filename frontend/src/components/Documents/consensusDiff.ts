/**
 * Aligned reference-vs-consensus diff (issue 119).
 *
 * The alignment is computed deterministically from the artifact's
 * applied-variant list — no generic aligner: the consensus is by
 * construction the reference with each applied record's rendered ALT
 * spliced over its REF span, so walking the reference and splicing
 * the same spans reproduces the exact alignment. Inside one variant
 * span the common prefix/suffix (the VCF anchor base of an indel, for
 * example) aligns as matches, the remaining middle pairs up as
 * substitutions, and any length excess becomes insertion columns
 * (gap in the reference row) or deletion columns (gap in the
 * consensus row). Het rendering is honoured through ``rendered_alt``
 * (an IUPAC code or Ns), so the diff shows what was actually spliced.
 */

export type DiffVariant = {
  pos: number
  ref: string
  alt: string
  rendered_alt?: string
  line?: number
}

export type DiffColumnKind = "match" | "substitution" | "insertion" | "deletion"

export type DiffColumn = {
  /** Reference base, or null for a gap (inserted consensus bases). */
  refBase: string | null
  /** Consensus base, or null for a gap (deleted reference bases). */
  consensusBase: string | null
  kind: DiffColumnKind
  /** True when the two rows differ at this column. */
  changed: boolean
  /** 1-based genomic position of the reference base; for insertion
   * columns, the position of the reference base they follow. */
  refPos: number
  /** Key of the applied variant this column belongs to, else null. */
  variantKey: string | null
}

export type ConsensusDiff = {
  columns: DiffColumn[]
  /** First column index per applied-variant key, for scroll/highlight. */
  variantColumnIndex: Record<string, number>
  /** The consensus row reconstructed from the alignment; equals the
   * artifact consensus sequence for a well-formed artifact. */
  consensusSequence: string
  changedColumns: number
}

/** Stable key for one applied variant, shared by the table and track. */
export function appliedVariantKey(variant: DiffVariant): string {
  return `${variant.line ?? 0}-${variant.pos}`
}

/** DOM anchor id for a variant's first column/base in the track. */
export function appliedVariantAnchorId(variantKey: string): string {
  return `consensus-variant-anchor-${variantKey}`
}

function sameBase(a: string, b: string): boolean {
  return a.toUpperCase() === b.toUpperCase()
}

export function buildConsensusDiff(
  referenceSequence: string,
  applied: DiffVariant[],
  regionStart: number,
): ConsensusDiff {
  const columns: DiffColumn[] = []
  const variantColumnIndex: Record<string, number> = {}
  const sorted = [...applied].sort(
    (a, b) => a.pos - b.pos || (a.line ?? 0) - (b.line ?? 0),
  )

  const pushMatchRun = (fromOffset: number, toOffset: number) => {
    for (let offset = fromOffset; offset < toOffset; offset += 1) {
      const base = referenceSequence[offset]
      columns.push({
        refBase: base,
        consensusBase: base.toUpperCase(),
        kind: "match",
        changed: false,
        refPos: regionStart + offset,
        variantKey: null,
      })
    }
  }

  let cursor = 0 // next unconsumed offset into the reference
  for (const variant of sorted) {
    const offset = variant.pos - regionStart
    if (offset < cursor || offset > referenceSequence.length) {
      // Overlapping or out-of-region applied rows cannot occur in a
      // backend artifact (overlaps are skipped server-side); skip
      // defensively rather than misaligning everything after it.
      continue
    }
    pushMatchRun(cursor, offset)
    const key = appliedVariantKey(variant)
    variantColumnIndex[key] = columns.length

    const refSpan = referenceSequence.slice(offset, offset + variant.ref.length)
    const rendered = variant.rendered_alt ?? variant.alt

    // Trim the common prefix/suffix so an anchored indel reads as
    // anchor-match + inserted/deleted bases, not as substitutions.
    let prefix = 0
    while (
      prefix < refSpan.length &&
      prefix < rendered.length &&
      sameBase(refSpan[prefix], rendered[prefix])
    ) {
      prefix += 1
    }
    let suffix = 0
    while (
      suffix < refSpan.length - prefix &&
      suffix < rendered.length - prefix &&
      sameBase(
        refSpan[refSpan.length - 1 - suffix],
        rendered[rendered.length - 1 - suffix],
      )
    ) {
      suffix += 1
    }

    const pushVariantColumn = (
      refBase: string | null,
      consensusBase: string | null,
      kind: DiffColumnKind,
      refOffset: number,
    ) => {
      columns.push({
        refBase,
        consensusBase,
        kind,
        changed: kind !== "match",
        refPos: regionStart + refOffset,
        variantKey: key,
      })
    }

    for (let i = 0; i < prefix; i += 1) {
      pushVariantColumn(refSpan[i], rendered[i], "match", offset + i)
    }
    const refMiddle = refSpan.slice(prefix, refSpan.length - suffix)
    const renderedMiddle = rendered.slice(prefix, rendered.length - suffix)
    const paired = Math.min(refMiddle.length, renderedMiddle.length)
    for (let i = 0; i < paired; i += 1) {
      pushVariantColumn(
        refMiddle[i],
        renderedMiddle[i],
        sameBase(refMiddle[i], renderedMiddle[i]) ? "match" : "substitution",
        offset + prefix + i,
      )
    }
    for (let i = paired; i < renderedMiddle.length; i += 1) {
      // Inserted bases follow the last consumed reference base.
      pushVariantColumn(
        null,
        renderedMiddle[i],
        "insertion",
        offset + prefix + paired - 1,
      )
    }
    for (let i = paired; i < refMiddle.length; i += 1) {
      pushVariantColumn(refMiddle[i], null, "deletion", offset + prefix + i)
    }
    for (let i = 0; i < suffix; i += 1) {
      const refIndex = refSpan.length - suffix + i
      const renderedIndex = rendered.length - suffix + i
      pushVariantColumn(
        refSpan[refIndex],
        rendered[renderedIndex],
        "match",
        offset + refIndex,
      )
    }

    cursor = offset + variant.ref.length
  }
  pushMatchRun(cursor, referenceSequence.length)

  return {
    columns,
    variantColumnIndex,
    consensusSequence: columns
      .map((column) => column.consensusBase ?? "")
      .join(""),
    changedColumns: columns.filter((column) => column.changed).length,
  }
}
