/** Shared double-helix geometry (dashboard HeroHelix + Story 68-C consensus
 * helix). Pure functions so both callers render identical strand paths from
 * the same math — one turn is a fixed number of base pairs / pixels. */

export type HelixGeometry = {
  /** pixels per full helix turn (10.5 bp in B-DNA terms) */
  period: number
  /** x coordinate of the helix axis */
  axis: number
  /** amplitude (radius) of each strand around the axis */
  amp: number
  /** polyline samples per turn — resolution of the path */
  samples: number
  /** total number of base pairs rendered */
  bpCount: number
  /** pixels per base pair */
  pxPerBp: number
}

/** SVG path `d` for one strand, offset by `phase` bp along the helix. */
export function helixStrandPath(
  geometry: HelixGeometry,
  phaseBp: number,
  maxBp?: number,
): string {
  const { period, axis, amp, samples } = geometry
  const count = Math.min(maxBp ?? geometry.bpCount, geometry.bpCount)
  const step = period / samples
  let d = ""
  const total = count * geometry.pxPerBp
  for (let y = 0; y <= total; y += step) {
    const bp = phaseBp + y / geometry.pxPerBp
    const x =
      axis + amp * Math.sin((2 * Math.PI * bp) / (period / geometry.pxPerBp))
    d += `${y === 0 ? "M" : "L"}${x.toFixed(2)} ${y.toFixed(2)} `
  }
  // Ensure the path reaches exactly `total` even when step does not divide it.
  const lastBp = phaseBp + total / geometry.pxPerBp
  const lastX =
    axis + amp * Math.sin((2 * Math.PI * lastBp) / (period / geometry.pxPerBp))
  if (!d.endsWith(`${lastX.toFixed(2)} ${total.toFixed(2)} `)) {
    d += `L${lastX.toFixed(2)} ${total.toFixed(2)} `
  }
  return d.trim()
}

/** x offset of a strand at base pair `bp` (positive = one side of the axis). */
export function helixStrandX(geometry: HelixGeometry, bp: number): number {
  const { axis, amp, period, pxPerBp } = geometry
  return axis + amp * Math.sin((2 * Math.PI * bp) / (period / pxPerBp))
}

/** Watson-Crick complement of one base (unknown bases stay as-is). */
export function complementBase(base: string): string {
  switch (base.toUpperCase()) {
    case "A":
      return "T"
    case "T":
      return "A"
    case "C":
      return "G"
    case "G":
      return "C"
    default:
      return base
  }
}
