// Consensus counts display (issue 115). New artifacts break the skipped
// total into in-region skips (listed) and out-of-region records (counted
// only); artifacts stored before that breakdown existed carry only the
// total, so they keep the plain "skipped" wording rather than claiming
// every skipped record was in-region.

export type ConsensusCountsInput = {
  records: number
  applied: number
  skipped: number
  skipped_in_region?: number
  out_of_region?: number
}

export type ResolvedConsensusCounts = {
  records: number
  applied: number
  skipped: number
  skippedInRegion: number
  outOfRegion: number
  hasRegionBreakdown: boolean
}

export function resolveConsensusCounts(
  counts: ConsensusCountsInput,
): ResolvedConsensusCounts {
  const hasRegionBreakdown =
    typeof counts.skipped_in_region === "number" &&
    typeof counts.out_of_region === "number"
  return {
    records: counts.records,
    applied: counts.applied,
    skipped: counts.skipped,
    skippedInRegion: hasRegionBreakdown
      ? (counts.skipped_in_region as number)
      : counts.skipped,
    outOfRegion: hasRegionBreakdown ? (counts.out_of_region as number) : 0,
    hasRegionBreakdown,
  }
}

/** "2 applied · 6 skipped in region · 1 outside region" (new artifacts),
 * or "2 applied · 3 skipped" for artifacts without the breakdown. */
export function formatConsensusCounts(counts: ConsensusCountsInput): string {
  const resolved = resolveConsensusCounts(counts)
  if (!resolved.hasRegionBreakdown) {
    return `${resolved.applied} applied · ${resolved.skipped} skipped`
  }
  return (
    `${resolved.applied} applied · ` +
    `${resolved.skippedInRegion} skipped in region · ` +
    `${resolved.outOfRegion} outside region`
  )
}
