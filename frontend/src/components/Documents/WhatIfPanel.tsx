import { useQuery } from "@tanstack/react-query"
import { FlaskConical, RotateCcw } from "lucide-react"

import { pairLabel } from "@/components/Documents/basePairExplorer"
import { fetchAnnotationsForVariants } from "@/components/Documents/ConsequencePanel"
import {
  clinvarVariant,
  fetchEvidenceForVariants,
  formatAf,
} from "@/components/Documents/EvidencePanel"
import type { WhatIfDerived, WhatIfEdit } from "@/components/Documents/whatIf"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import type { ConsensusArtifact } from "@/services/consensus"

const BASES = ["A", "C", "G", "T"]

/** What-if mutation mode (issue 135, Phase D).
 *
 * Single-base hypothetical edit on the selected consensus base. The
 * edit is UI state only — it never writes to the run, the artifact,
 * findings, or exports — and is watermarked as simulated everywhere
 * it appears. Consequence/evidence preview reuses the Phase B/C
 * endpoints for the exact hypothetical allele.
 */
export default function WhatIfPanel({
  documentId,
  artifact,
  selectedOffset,
  selectedBase,
  edit,
  derived,
  onEdit,
  onClear,
  onJumpToEdit,
}: {
  documentId: string
  artifact: ConsensusArtifact
  selectedOffset: number
  selectedBase: string
  edit: WhatIfEdit | null
  derived: WhatIfDerived | null
  onEdit: (edit: WhatIfEdit) => void
  onClear: () => void
  onJumpToEdit: () => void
}) {
  const assembly = artifact.params.assembly === "GRCh37" ? "GRCh37" : "GRCh38"
  const variant = derived?.annotationVariant ?? null

  const annotation = useQuery({
    queryKey: [
      "whatif-annotate",
      documentId,
      assembly,
      variant?.chrom,
      variant?.pos,
      variant?.ref,
      variant?.alt,
    ],
    queryFn: () =>
      fetchAnnotationsForVariants(
        documentId,
        assembly,
        variant ? [variant] : [],
      ),
    enabled: variant !== null,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })
  const evidence = useQuery({
    queryKey: [
      "whatif-evidence",
      documentId,
      assembly,
      variant?.chrom,
      variant?.pos,
      variant?.ref,
      variant?.alt,
    ],
    queryFn: () =>
      fetchEvidenceForVariants(documentId, assembly, variant ? [variant] : []),
    enabled: variant !== null,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  const ann = annotation.data?.results[0]
  const ev = evidence.data?.results[0]
  const am = ann?.alphamissense
  const missense = (ann?.consequence_terms ?? []).includes("missense_variant")
  const editElsewhere = edit !== null && edit.offset !== selectedOffset

  return (
    <div
      className="rounded-lg border border-dashed border-[var(--color-omics-variants)]/70 bg-muted/30 px-3 py-3"
      data-testid="whatif-panel"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex items-center gap-2 text-sm font-semibold">
          <FlaskConical className="size-4 text-primary" />
          What-if mutation
          <Badge variant="outline" data-testid="whatif-watermark">
            hypothetical / simulated — not observed in sample
          </Badge>
        </p>
        {edit ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={onClear}
            data-testid="whatif-clear"
          >
            <RotateCcw className="size-4" /> Revert what-if
          </Button>
        ) : null}
      </div>
      <p className="mt-1 text-xs text-muted-foreground">
        Change the selected base (base {selectedOffset + 1}, currently{" "}
        {selectedBase}) to a hypothetical base. Single-base scope: one simulated
        edit at a time. It never modifies this run, the sample sequence,
        findings, or exports.
      </p>
      <fieldset className="mt-2 flex flex-wrap gap-2">
        <legend className="sr-only">Hypothetical base</legend>
        {BASES.map((b) => (
          <Button
            key={b}
            type="button"
            size="sm"
            variant={
              edit?.offset === selectedOffset && edit.base === b
                ? "default"
                : "outline"
            }
            disabled={b === selectedBase}
            aria-pressed={edit?.offset === selectedOffset && edit.base === b}
            onClick={() => onEdit({ offset: selectedOffset, base: b })}
            data-testid={`whatif-base-${b}`}
          >
            {selectedBase}→{b}
          </Button>
        ))}
      </fieldset>

      {editElsewhere && derived ? (
        <p className="mt-3 text-sm" data-testid="whatif-elsewhere">
          A hypothetical edit is active at base {derived.offset + 1} (
          {derived.sampleBase}→{derived.hypotheticalBase}).{" "}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="h-auto px-1"
            onClick={onJumpToEdit}
          >
            Jump to it
          </Button>{" "}
          or pick a base above to replace it.
        </p>
      ) : null}

      {derived ? (
        <div className="mt-3 flex flex-col gap-3" data-testid="whatif-result">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px]">
              <thead>
                <tr className="text-muted-foreground">
                  <th className="py-1 pr-3 font-medium" />
                  <th className="py-1 pr-3 font-medium">Reference</th>
                  <th className="py-1 pr-3 font-medium">Sample (real)</th>
                  <th className="py-1 font-medium">What-if (simulated)</th>
                </tr>
              </thead>
              <tbody className="font-mono">
                <tr>
                  <td className="py-1 pr-3 font-sans text-muted-foreground">
                    Base pair
                  </td>
                  <td className="py-1 pr-3">
                    {derived.referenceBase
                      ? pairLabel(derived.referenceBase)
                      : "— (inserted)"}
                  </td>
                  <td className="py-1 pr-3">{pairLabel(derived.sampleBase)}</td>
                  <td className="py-1" data-testid="whatif-pair">
                    {pairLabel(derived.hypotheticalBase)}
                  </td>
                </tr>
                <tr>
                  <td className="py-1 pr-3 font-sans text-muted-foreground">
                    H-bonds
                  </td>
                  <td className="py-1 pr-3">
                    {derived.referenceBase
                      ? derived.referenceBase === "G" ||
                        derived.referenceBase === "C"
                        ? 3
                        : 2
                      : "—"}
                  </td>
                  <td className="py-1 pr-3">
                    {derived.hydrogenBondsBefore ?? "not claimed"}
                  </td>
                  <td className="py-1" data-testid="whatif-hbonds">
                    {derived.hydrogenBondsAfter ?? "not claimed"}
                    {derived.bondDelta !== null && derived.bondDelta !== 0
                      ? derived.bondDelta > 0
                        ? " (bond gained)"
                        : " (bond lost)"
                      : derived.bondDelta === 0
                        ? " (no bond change)"
                        : ""}
                  </td>
                </tr>
                <tr>
                  <td className="py-1 pr-3 font-sans text-muted-foreground">
                    Context
                  </td>
                  <td className="break-all py-1 pr-3">—</td>
                  <td className="break-all py-1 pr-3">
                    {derived.contextBefore}
                  </td>
                  <td className="break-all py-1">{derived.contextAfter}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="text-[13px]" data-testid="whatif-gc">
            Consensus GC {derived.gcPercentBefore.toFixed(2)}% →{" "}
            {derived.gcPercentAfter.toFixed(2)}% (
            {derived.gcDeltaPoints >= 0 ? "+" : ""}
            {derived.gcDeltaPoints.toFixed(3)} points) under this simulated
            edit.
          </p>

          {derived.annotationBlockedReason ? (
            <p
              className="text-[13px] text-muted-foreground"
              data-testid="whatif-annotation-blocked"
            >
              {derived.annotationBlockedReason}
            </p>
          ) : variant ? (
            <div className="flex flex-col gap-2">
              <p className="text-[13px]">
                Hypothetical allele{" "}
                <span className="font-mono">
                  {variant.chrom}:{variant.pos.toLocaleString()} {variant.ref}→
                  {variant.alt}
                </span>{" "}
                — annotation below describes this simulated allele only, not the
                sample.
              </p>
              {annotation.isPending || evidence.isPending ? (
                <p
                  className="text-sm text-muted-foreground"
                  data-testid="whatif-loading"
                >
                  Fetching consequence and evidence for the hypothetical allele…
                </p>
              ) : (
                <>
                  {annotation.isError ||
                  annotation.data?.status === "unavailable" ? (
                    <p
                      className="text-sm text-muted-foreground"
                      data-testid="whatif-consequence-unavailable"
                    >
                      Consequence unavailable right now — nothing is guessed for
                      the hypothetical allele.
                    </p>
                  ) : ann ? (
                    <div data-testid="whatif-consequence">
                      <div className="flex flex-wrap items-center gap-2">
                        {(ann.consequence_terms ?? []).map((t) => (
                          <Badge key={t} variant="secondary">
                            {t}
                          </Badge>
                        ))}
                        {ann.impact ? (
                          <Badge variant="outline">impact {ann.impact}</Badge>
                        ) : null}
                        {!missense && ann.status === "ok" ? (
                          <span className="text-xs text-muted-foreground">
                            {(ann.consequence_terms ?? []).includes(
                              "synonymous_variant",
                            )
                              ? "synonymous — amino acid unchanged for this hypothetical"
                              : "non-coding — no amino-acid change claimed for this hypothetical"}
                          </span>
                        ) : null}
                      </div>
                      {ann.status === "ok" ? (
                        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
                          <dt className="text-muted-foreground">
                            Gene / transcript
                          </dt>
                          <dd>
                            {ann.gene_symbol ?? "—"} ·{" "}
                            {ann.transcript_id ?? "—"}
                            {ann.mane_select
                              ? ` · MANE Select ${ann.mane_select}`
                              : ""}
                            {ann.strand
                              ? ` · ${ann.strand < 0 ? "minus" : "plus"} strand`
                              : ""}
                          </dd>
                          {ann.hgvsc ? (
                            <>
                              <dt className="text-muted-foreground">HGVS c.</dt>
                              <dd className="break-all font-mono text-xs">
                                {ann.hgvsc}
                              </dd>
                            </>
                          ) : null}
                          {ann.hgvsp ? (
                            <>
                              <dt className="text-muted-foreground">HGVS p.</dt>
                              <dd
                                className="break-all font-mono text-xs"
                                data-testid="whatif-hgvsp"
                              >
                                {ann.hgvsp}
                              </dd>
                            </>
                          ) : null}
                          {ann.codons || ann.amino_acids ? (
                            <>
                              <dt className="text-muted-foreground">Codon</dt>
                              <dd className="font-mono text-xs">
                                {ann.codons ?? ""}{" "}
                                {ann.amino_acids ? `(${ann.amino_acids})` : ""}
                              </dd>
                            </>
                          ) : null}
                        </dl>
                      ) : (
                        <p className="mt-1 text-xs text-muted-foreground">
                          No transcript consequence returned for this
                          hypothetical allele.
                        </p>
                      )}
                      {annotation.data ? (
                        <p className="mt-1 text-xs text-muted-foreground">
                          Source: {annotation.data.stamp.source} ·{" "}
                          {annotation.data.stamp.assembly} · Ensembl release{" "}
                          {annotation.data.stamp.ensembl_release ?? "unknown"} ·
                          retrieved{" "}
                          {new Date(
                            annotation.data.stamp.retrieved_at,
                          ).toLocaleString()}
                        </p>
                      ) : null}
                    </div>
                  ) : null}

                  {evidence.isError || !ev ? (
                    <p
                      className="text-sm text-muted-foreground"
                      data-testid="whatif-evidence-unavailable"
                    >
                      Evidence unavailable right now for the hypothetical allele
                      — nothing is guessed.
                    </p>
                  ) : (
                    <div data-testid="whatif-evidence">
                      <div className="flex flex-wrap items-center gap-2">
                        {ev.clinvar.status === "ok" ? (
                          <Badge
                            variant={clinvarVariant(ev.clinvar.classification)}
                            data-testid="whatif-clinvar-badge"
                          >
                            ClinVar:{" "}
                            {ev.clinvar.classification ?? "no classification"}
                            {ev.clinvar.review_stars !== null &&
                            ev.clinvar.review_stars !== undefined
                              ? ` · ${ev.clinvar.review_stars}★`
                              : ""}
                          </Badge>
                        ) : (
                          <Badge
                            variant="secondary"
                            data-testid="whatif-clinvar-badge"
                          >
                            ClinVar:{" "}
                            {ev.clinvar.status === "not_observed"
                              ? "not observed"
                              : "unavailable"}
                          </Badge>
                        )}
                        {ev.gnomad.status === "ok" ? (
                          <Badge
                            variant="outline"
                            data-testid="whatif-gnomad-badge"
                          >
                            gnomAD AF genome {formatAf(ev.gnomad.genome?.af)} ·
                            exome {formatAf(ev.gnomad.exome?.af)}
                          </Badge>
                        ) : (
                          <Badge
                            variant="secondary"
                            data-testid="whatif-gnomad-badge"
                          >
                            gnomAD:{" "}
                            {ev.gnomad.status === "not_observed"
                              ? "not observed (not AF 0)"
                              : "unavailable"}
                          </Badge>
                        )}
                        {am ? (
                          <Badge
                            variant="outline"
                            data-testid="whatif-alphamissense-badge"
                          >
                            AlphaMissense{" "}
                            {am.am_pathogenicity?.toFixed(3) ?? "—"} ·{" "}
                            {am.am_class ?? ""}
                          </Badge>
                        ) : (
                          <Badge
                            variant="secondary"
                            data-testid="whatif-alphamissense-badge"
                          >
                            AlphaMissense:{" "}
                            {missense
                              ? "no score returned"
                              : "n/a (not missense)"}
                          </Badge>
                        )}
                      </div>
                      {ev.clinvar.status === "ok" ? (
                        <p className="mt-1 text-[13px]">
                          {ev.clinvar.title ?? ev.clinvar.accession ?? ""}
                          {ev.clinvar.conditions?.length
                            ? ` · ${ev.clinvar.conditions.join("; ")}`
                            : ""}
                          {ev.clinvar.conflicting
                            ? " · submitters conflict — see ClinVar"
                            : ""}
                        </p>
                      ) : null}
                      {evidence.data ? (
                        <p className="mt-1 text-xs text-muted-foreground">
                          Sources: {evidence.data.stamps.gnomad.dataset_label} ·{" "}
                          {evidence.data.stamps.clinvar.source} · retrieved{" "}
                          {new Date(
                            evidence.data.stamps.gnomad.retrieved_at,
                          ).toLocaleString()}{" "}
                          · research annotation only, only variant coordinates
                          leave the server
                        </p>
                      ) : null}
                    </div>
                  )}
                </>
              )}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
