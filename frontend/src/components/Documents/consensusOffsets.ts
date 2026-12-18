/**
 * Marker offsets for applied variants (issue 112).
 *
 * Applied variant positions are reference coordinates. In the reference
 * view a marker sits at `pos - regionStart`. In the consensus view every
 * earlier length-changing indel shifts later markers by its net length
 * change (alt length minus ref length); a variant's own indel does not
 * shift its own marker, which marks the first ALT base.
 */
export type MarkerVariant = {
  pos: number
  ref: string
  alt: string
}

function byPosition(variants: MarkerVariant[]): MarkerVariant[] {
  return [...variants].sort((a, b) => a.pos - b.pos)
}

/** 0-based marker offsets in reference coordinates, in position order. */
export function referenceMarkerOffsets(
  variants: MarkerVariant[],
  regionStart: number,
): number[] {
  return byPosition(variants).map((variant) => variant.pos - regionStart)
}

/** 0-based marker offsets in consensus coordinates, in position order. */
export function consensusMarkerOffsets(
  variants: MarkerVariant[],
  regionStart: number,
): number[] {
  let shift = 0
  return byPosition(variants).map((variant) => {
    const offset = variant.pos - regionStart + shift
    shift += variant.alt.length - variant.ref.length
    return offset
  })
}
