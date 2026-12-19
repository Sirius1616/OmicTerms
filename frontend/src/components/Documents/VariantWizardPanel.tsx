import { useQuery } from "@tanstack/react-query"
import { Scale, ShieldQuestion, Sparkles, Wand2 } from "lucide-react"

import { fetchAnnotations } from "@/components/Documents/ConsequencePanel"
import {
  type EvidenceResponse,
  fetchEvidenceForVariants,
} from "@/components/Documents/EvidencePanel"
import { fetchLiterature } from "@/components/Documents/LiteraturePanel"
import { fetchProtein } from "@/components/Documents/ProteinPanel"
import { fetchTranscriptomics } from "@/components/Documents/TranscriptomicsPanel"
import {
  buildWizardArgument,
  type WizardBullet,
} from "@/components/Documents/variantWizard"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import type { ConsensusArtifact } from "@/services/consensus"

async function fetchEvidence(
  documentId: string,
  artifact: ConsensusArtifact,
): Promise<EvidenceResponse> {
  return fetchEvidenceForVariants(
    documentId,
    artifact.params.assembly === "GRCh37" ? "GRCh37" : "GRCh38",
    artifact.applied.map((v) => ({
      chrom: v.chrom,
      pos: v.pos,
      ref: v.ref,
      alt: v.alt,
    })),
  )
}

function BulletList({
  bullets,
  testId,
  emptyText,
}: {
  bullets: WizardBullet[]
  testId: string
  emptyText: string
}) {
  if (bullets.length === 0) {
    return (
      <p
        className="text-sm text-muted-foreground"
        data-testid={`${testId}-empty`}
      >
        {emptyText}
      </p>
    )
  }
  return (
    <ul className="flex flex-col gap-2" data-testid={testId}>
      {bullets.map((b, i) => (
        <li key={i} className="text-sm leading-relaxed">
          {b.text}{" "}
          <Badge variant="outline" className="ml-1 align-middle text-[11px]">
            {b.source}
          </Badge>
        </li>
      ))}
    </ul>
  )
}

/** The Variant Wizard v1 (issue 137): Sage vs Skeptic adversarial
 * argument synthesis over the evidence already fetched by Phase B/C.
 * Deterministic rule-based synthesis — no LLM. Every claim cited,
 * gaps named, no verdict invented. Research annotation only. */
export default function VariantWizardPanel({
  documentId,
  artifact,
  selectedVariantIndex,
  onSelectVariant,
}: {
  documentId: string
  artifact: ConsensusArtifact
  selectedVariantIndex: number | null
  onSelectVariant: (index: number) => void
}) {
  const annotation = useQuery({
    queryKey: [
      "consensus-annotate",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchAnnotations(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })
  const evidence = useQuery({
    queryKey: [
      "consensus-evidence",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchEvidence(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  const protein = useQuery({
    queryKey: [
      "consensus-protein",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchProtein(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  const transcriptomics = useQuery({
    queryKey: [
      "consensus-transcriptomics",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchTranscriptomics(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  const literature = useQuery({
    queryKey: [
      "consensus-literature",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchLiterature(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  if (artifact.applied.length === 0) return null
  const index =
    selectedVariantIndex !== null &&
    selectedVariantIndex < artifact.applied.length
      ? selectedVariantIndex
      : 0
  const variant = artifact.applied[index]
  const loading =
    annotation.isPending ||
    evidence.isPending ||
    protein.isPending ||
    transcriptomics.isPending ||
    literature.isPending
  const argument = loading
    ? null
    : buildWizardArgument(
        variant,
        annotation.data?.results[index] ?? null,
        evidence.data?.results[index] ?? null,
        protein.data?.results[index] ?? null,
        transcriptomics.data?.results[index] ?? null,
        literature.data?.results[index] ?? null,
      )

  return (
    <Card data-testid="variant-wizard-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Wand2 className="size-4 text-primary" />
          The Variant Wizard
        </CardTitle>
        <CardDescription>
          Summon the Variant Wizard. Every claim cited. No verdict invented. The
          Sage argues for impact, the Skeptic argues against — both only from
          evidence fetched above. Wizard v1 is deterministic rule-based argument
          synthesis (no LLM). Research annotation only — not a clinical
          classification.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <fieldset className="flex flex-wrap gap-2">
          <legend className="sr-only">Choose variant for the Wizard</legend>
          {artifact.applied.slice(0, 50).map((v, i) => (
            <Button
              key={`${v.pos}-${v.line}`}
              type="button"
              size="sm"
              variant={i === index ? "default" : "outline"}
              aria-pressed={i === index}
              className="font-mono text-xs"
              onClick={() => onSelectVariant(i)}
            >
              {v.chrom}:{v.pos.toLocaleString()} {v.ref}→{v.alt}
            </Button>
          ))}
        </fieldset>

        {loading ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="wizard-loading"
          >
            The Wizard is gathering the evidence…
          </p>
        ) : argument ? (
          <>
            <div className="grid gap-4 md:grid-cols-2">
              <section
                aria-label="The Sage — evidence for impact"
                className="rounded-lg border border-border/60 px-3 py-3"
              >
                <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
                  <Sparkles className="size-4 text-primary" />
                  The Sage — for impact ({argument.sage.length})
                </h3>
                <BulletList
                  bullets={argument.sage}
                  testId="wizard-sage"
                  emptyText="The Sage finds no fetched evidence for impact. That silence is reported, not filled."
                />
              </section>
              <section
                aria-label="The Skeptic — evidence against and weaknesses"
                className="rounded-lg border border-border/60 px-3 py-3"
              >
                <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
                  <ShieldQuestion className="size-4 text-primary" />
                  The Skeptic — against / weaknesses ({argument.skeptic.length})
                </h3>
                <BulletList
                  bullets={argument.skeptic}
                  testId="wizard-skeptic"
                  emptyText="The Skeptic finds no fetched evidence against impact — which is not the same as proof for it."
                />
              </section>
            </div>

            <section
              aria-label="Knowledge gaps"
              className="rounded-lg border border-dashed border-border px-3 py-3"
            >
              <h3 className="mb-2 text-sm font-semibold">
                Knowledge gaps ({argument.gaps.length})
              </h3>
              <BulletList
                bullets={argument.gaps}
                testId="wizard-gaps"
                emptyText="No gaps determinable from the fetched evidence."
              />
            </section>

            {argument.nextSteps.length > 0 ? (
              <section aria-label="Suggested next evidence">
                <h3 className="mb-2 text-sm font-semibold">
                  Suggested next evidence
                </h3>
                <ul
                  className="list-disc flex-col gap-1 pl-5 text-sm leading-relaxed"
                  data-testid="wizard-next-steps"
                >
                  {argument.nextSteps.map((step, i) => (
                    <li key={i}>{step}</li>
                  ))}
                </ul>
              </section>
            ) : null}

            <div
              className="flex items-start gap-2 rounded-lg bg-muted/40 px-3 py-3"
              data-testid="wizard-verdict"
            >
              <Scale className="mt-0.5 size-4 shrink-0 text-primary" />
              <p className="text-sm leading-relaxed">
                <strong>No verdict — human decides.</strong> Balance of fetched
                evidence: {argument.sage.length} point(s) for impact,{" "}
                {argument.skeptic.length} against or weakening,{" "}
                {argument.gaps.length} named gap(s). The Wizard argues; it never
                classifies.
              </p>
            </div>

            <p className="text-xs text-muted-foreground">
              Sources: Ensembl VEP
              {annotation.data
                ? ` release ${annotation.data.stamp.ensembl_release ?? "unknown"}`
                : " (unavailable)"}{" "}
              ·{" "}
              {evidence.data
                ? evidence.data.stamps.gnomad.dataset_label
                : "gnomAD (unavailable)"}{" "}
              · ClinVar via NCBI E-utilities · AlphaMissense via Ensembl VEP ·
              UniProt · AlphaFold DB · GTEx · own RNA-seq. Rule-based synthesis
              over these items only; no new data leaves the server.
            </p>
          </>
        ) : null}
      </CardContent>
    </Card>
  )
}
