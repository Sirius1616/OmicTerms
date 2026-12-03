import { useMutation, useQuery } from "@tanstack/react-query"
import { FileQuestion, FlaskConical, TriangleAlert } from "lucide-react"
import { useState } from "react"
import { EmptyState } from "@/components/Common/EmptyState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import {
  type DossierVariant,
  type RetrievalMeta,
  type VariantEvidenceArtifact,
  variantEvidenceApi,
} from "@/services/variantEvidence"
import type { DocumentPublic } from "@/types/documents"

const STATUS_VARIANTS: Record<
  string,
  "default" | "destructive" | "secondary" | "outline"
> = {
  succeeded: "default",
  failed: "destructive",
  running: "secondary",
  queued: "outline",
  cancelled: "outline",
}

const DROPPED_REASON_EXPLANATIONS: Record<string, string> = {
  symbolic_or_unrepresentable:
    "Symbolic or structural allele (like <DEL> or *) — cannot be annotated as bases.",
  non_acgt_allele:
    "Allele contains bases outside A/C/G/T (for example N) — no honest annotation is possible.",
  alt_equals_ref: "ALT allele is identical to REF — nothing to annotate.",
}

function EvidenceStatusBadge({ status }: { status: string }) {
  const label: Record<string, string> = {
    matched: "matched",
    absent: "no record",
    not_configured: "source not configured",
    assembly_undeclared: "assembly undeclared",
  }
  const variant: Record<string, "default" | "secondary" | "outline"> = {
    matched: "default",
    absent: "outline",
    not_configured: "secondary",
    assembly_undeclared: "outline",
  }
  return (
    <Badge variant={variant[status] ?? "outline"} className="font-mono">
      {label[status] ?? status}
    </Badge>
  )
}

function ProvenanceLink({ meta }: { meta: RetrievalMeta | undefined }) {
  if (!meta) return null
  const parts = [
    meta.source,
    meta.snapshot_file,
    meta.fetched_at ? `fetched ${meta.fetched_at.slice(0, 10)}` : null,
    meta.version_sha256 ? `sha256 ${meta.version_sha256.slice(0, 12)}…` : null,
    meta.note,
  ].filter((part): part is string => Boolean(part))
  return <p className="text-xs text-muted-foreground">{parts.join(" · ")}</p>
}

function clinvarUrl(variant: DossierVariant): string | null {
  const term = variant.rsid ?? `${variant.chrom}:${variant.pos}`
  return `https://www.ncbi.nlm.nih.gov/clinvar/?term=${encodeURIComponent(term)}`
}

export default function VariantEvidencePanel({
  document,
}: {
  document: DocumentPublic
}) {
  const [runId, setRunId] = useState<string | null>(null)
  const [expandedKey, setExpandedKey] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)

  const history = useQuery({
    queryKey: ["variant-evidence-history", document.id],
    queryFn: () => variantEvidenceApi.listRuns(document.id),
  })

  const run = useQuery({
    queryKey: ["variant-evidence-run", runId],
    queryFn: () => variantEvidenceApi.getRun(runId!),
    enabled: Boolean(runId),
    refetchInterval: (query) =>
      query.state.data?.status === "queued" ||
      query.state.data?.status === "running"
        ? 1500
        : false,
  })

  const runArtifacts = useQuery({
    queryKey: ["variant-evidence-artifacts", runId],
    queryFn: async () => {
      const listing = await variantEvidenceApi.listRunArtifacts(runId!)
      const artifact = listing.data[0]
      if (!artifact) return null
      return variantEvidenceApi.fetchArtifactPayload(runId!, artifact.id)
    },
    enabled: run.data?.status === "succeeded",
  })

  const queueDossier = useMutation({
    mutationFn: () => variantEvidenceApi.queueDossier(document.id),
    onSuccess: (queued) => {
      setFormError(null)
      setRunId(queued.id)
    },
    onError: (error) => {
      const detail =
        (error as { body?: { detail?: string } }).body?.detail ??
        (error instanceof Error ? error.message : null)
      setFormError(detail ?? "Dossier request failed")
    },
  })

  const currentRun = run.data
  const artifact = runArtifacts.data ?? null

  return (
    <div className="flex flex-col gap-6" data-testid="variant-evidence-panel">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <FlaskConical className="size-4 text-primary" />
            Variant evidence
          </CardTitle>
          <CardDescription>
            Annotate this document's variants against open research sources
            (ClinVar, gnomAD, VEP consequence subsets) from cached, versioned
            snapshots. Every result is research annotation only.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div
            className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm"
            data-testid="variant-evidence-disclaimer"
            role="note"
          >
            <TriangleAlert
              aria-hidden="true"
              className="mt-0.5 size-4 shrink-0 text-amber-600"
            />
            <p>
              Research annotation for data exploration only — not a diagnosis,
              not medical advice, and not for clinical use.
            </p>
          </div>
          <div className="flex items-center gap-3">
            <Button
              onClick={() => queueDossier.mutate()}
              disabled={queueDossier.isPending}
              data-testid="variant-evidence-run-button"
            >
              {queueDossier.isPending ? "Queueing…" : "Annotate variants"}
            </Button>
            {history.data && history.data.length > 0 ? (
              <span className="text-xs text-muted-foreground">
                {history.data.length} previous dossier run
                {history.data.length === 1 ? "" : "s"} on this document
              </span>
            ) : null}
          </div>
          {formError ? (
            <p
              className="text-sm text-destructive"
              data-testid="variant-evidence-form-error"
            >
              {formError}
            </p>
          ) : null}
        </CardContent>
      </Card>

      {currentRun ? (
        <Card>
          <CardHeader>
            <CardTitle>Run status</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            <div
              className="flex items-center gap-2"
              data-testid="variant-evidence-run-status"
            >
              <Badge variant={STATUS_VARIANTS[currentRun.status] ?? "outline"}>
                {currentRun.status}
              </Badge>
              <span className="font-mono text-xs text-muted-foreground">
                {currentRun.tool_name} · {currentRun.tool_version}
              </span>
            </div>
            {currentRun.status === "failed" && currentRun.notes ? (
              <p
                className="text-sm text-destructive"
                data-testid="variant-evidence-run-error"
              >
                {currentRun.notes}
              </p>
            ) : null}
            {currentRun.status === "succeeded" &&
            currentRun.runtime_info?.counts ? (
              <p className="text-xs text-muted-foreground">
                {
                  (
                    currentRun.runtime_info.counts as {
                      included: number
                      dropped: number
                    }
                  ).included
                }{" "}
                variants annotated ·{" "}
                {
                  (
                    currentRun.runtime_info.counts as {
                      included: number
                      dropped: number
                    }
                  ).dropped
                }{" "}
                dropped of{" "}
                {
                  (currentRun.runtime_info.counts as { records: number })
                    .records
                }{" "}
                records
              </p>
            ) : null}
          </CardContent>
        </Card>
      ) : null}

      {runArtifacts.isPending && runId ? (
        <div className="py-6 text-center text-sm text-muted-foreground">
          Loading dossier…
        </div>
      ) : runArtifacts.isError ? (
        <EmptyState
          icon={FlaskConical}
          title="Could not load the dossier artifact"
          body="The run succeeded but its result could not be read. Try again."
        />
      ) : artifact ? (
        <DossierResult
          artifact={artifact}
          expandedKey={expandedKey}
          onToggle={setExpandedKey}
        />
      ) : (
        <EmptyState
          icon={FileQuestion}
          title="No dossier yet"
          body="Run the annotator to build a provenance-complete research dossier for this document's variants."
        />
      )}
    </div>
  )
}

function DossierResult({
  artifact,
  expandedKey,
  onToggle,
}: {
  artifact: VariantEvidenceArtifact
  expandedKey: string | null
  onToggle: (key: string | null) => void
}) {
  return (
    <>
      {artifact.truncation.flagged ? (
        <Card data-testid="variant-evidence-truncation">
          <CardContent className="pt-4 text-sm">
            The document has {artifact.truncation.total_records} normalized
            variants; this dossier covers the {artifact.truncation.included}{" "}
            most severe-ranked ones (cap {artifact.truncation.cap},{" "}
            {artifact.truncation.prioritized_by}). The rest are omitted —
            nothing was silently merged.
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Variant table</CardTitle>
          <CardDescription>
            {artifact.counts.included} variants annotated ·{" "}
            {artifact.counts.dropped} dropped with explicit reasons ·{" "}
            {artifact.counts.trinucleotide_contexts} trinucleotide contexts.
            Open a row for per-source provenance.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          {artifact.variants.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No annotatable variants in this document.
            </p>
          ) : (
            artifact.variants.map((variant) => (
              <VariantRow
                key={variant.key}
                variant={variant}
                expanded={expandedKey === variant.key}
                onToggle={() =>
                  onToggle(expandedKey === variant.key ? null : variant.key)
                }
              />
            ))
          )}
        </CardContent>
      </Card>

      {artifact.dropped.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>Dropped records</CardTitle>
            <CardDescription>
              Records the dossier does not annotate, with the exact
              machine-readable reason.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-2">
            {artifact.dropped.map((entry) => (
              <div
                key={`${entry.line}-${entry.pos}-${entry.reason}`}
                className="flex flex-wrap items-center gap-2 rounded-lg border border-border/60 px-3 py-2 text-sm"
                data-testid="variant-evidence-dropped-row"
              >
                <Badge variant="outline" className="font-mono">
                  {entry.reason}
                </Badge>
                <span className="font-mono text-xs text-muted-foreground">
                  {entry.chrom}:{entry.pos} {entry.ref}→{entry.alt}
                </span>
                <span className="text-xs text-muted-foreground">
                  {DROPPED_REASON_EXPLANATIONS[entry.reason] ?? entry.reason}
                </span>
              </div>
            ))}
          </CardContent>
        </Card>
      ) : null}

      <SourcesCard artifact={artifact} />
      <QcCard artifact={artifact} />
    </>
  )
}

function VariantRow({
  variant,
  expanded,
  onToggle,
}: {
  variant: DossierVariant
  expanded: boolean
  onToggle: () => void
}) {
  const link = clinvarUrl(variant)
  return (
    <div
      className="rounded-lg border border-border/60"
      data-testid="variant-row"
    >
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className="flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left text-sm hover:bg-muted/40"
        data-testid="variant-row-toggle"
      >
        <span className="font-mono text-xs">{variant.key}</span>
        {variant.rsid ? (
          <Badge variant="secondary" className="font-mono text-[10px]">
            {variant.rsid}
          </Badge>
        ) : null}
        {variant.vep.status === "matched" && variant.vep.consequence ? (
          <span className="text-xs text-muted-foreground">
            {variant.vep.consequence.split("&")[0]}
          </span>
        ) : null}
        <EvidenceStatusBadge status={variant.clinvar.status} />
        <EvidenceStatusBadge status={variant.gnomad.status} />
        <span className="ml-auto text-xs text-muted-foreground">
          {expanded ? "close" : "details"}
        </span>
      </button>
      {expanded ? (
        <div
          className="flex flex-col gap-3 border-t border-border/50 px-3 py-3"
          data-testid="variant-detail"
        >
          <EvidenceCard title="ClinVar" evidence={variant.clinvar} />
          <EvidenceCard title="gnomAD" evidence={variant.gnomad} />
          <EvidenceCard title="VEP consequence" evidence={variant.vep} />
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Trinucleotide context
            </h4>
            {variant.trinucleotide_context ? (
              <>
                <p className="font-mono text-sm">
                  {variant.trinucleotide_context.context}
                </p>
                <ProvenanceLink
                  meta={variant.trinucleotide_context.retrieval}
                />
              </>
            ) : (
              <p className="text-xs text-muted-foreground">
                Not determined (reference flanks unavailable or not a simple
                substitution).
              </p>
            )}
          </div>
          {link ? (
            <a
              href={link}
              target="_blank"
              rel="noreferrer"
              className="text-xs underline underline-offset-4"
            >
              Open in ClinVar (
              {variant.rsid ?? `${variant.chrom}:${variant.pos}`})
            </a>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}

function EvidenceCard({
  title,
  evidence,
}: {
  title: string
  evidence: {
    status: string
    retrieval: RetrievalMeta
  } & Record<string, unknown>
}) {
  const fields = Object.entries(evidence).filter(
    ([key, value]) =>
      key !== "status" &&
      key !== "retrieval" &&
      value !== null &&
      value !== undefined &&
      value !== "",
  )
  return (
    <div className="rounded-lg border border-border/50 bg-muted/20 px-3 py-2">
      <div className="flex items-center gap-2">
        <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {title}
        </h4>
        <EvidenceStatusBadge status={evidence.status} />
      </div>
      {evidence.status === "matched" && fields.length > 0 ? (
        <dl className="mt-1 grid gap-x-4 gap-y-0.5 text-xs sm:grid-cols-[max-content_1fr]">
          {fields.map(([key, value]) => (
            <div key={key} className="contents">
              <dt className="text-muted-foreground">
                {key.replace(/_/g, " ")}
              </dt>
              <dd className="font-mono">{String(value)}</dd>
            </div>
          ))}
        </dl>
      ) : evidence.status !== "matched" ? (
        <p className="mt-1 text-xs text-muted-foreground">
          {evidence.status === "not_configured"
            ? "No snapshot file is configured for this source in this deployment."
            : evidence.status === "assembly_undeclared"
              ? "Declare the genome assembly in dataset metadata to enable frequency lookups."
              : "No record for this exact (chrom, pos, ref, alt) in the cached snapshot."}
        </p>
      ) : null}
      <ProvenanceLink meta={evidence.retrieval} />
    </div>
  )
}

function SourcesCard({ artifact }: { artifact: VariantEvidenceArtifact }) {
  const sources = [
    { name: "ClinVar", meta: artifact.sources.clinvar },
    { name: "gnomAD", meta: artifact.sources.gnomad },
    { name: "VEP subset", meta: artifact.sources.vep },
    { name: "Reference flanks", meta: artifact.sources.reference },
  ]
  return (
    <Card>
      <CardHeader>
        <CardTitle>Sources &amp; provenance</CardTitle>
        <CardDescription>
          Every value traces to a cached, versioned snapshot — sha256 recorded
          in the artifact.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-2">
        {sources.map(({ name, meta }) => (
          <div
            key={name}
            className="rounded-lg border border-border/50 px-3 py-2"
          >
            <p className="text-sm font-medium">{name}</p>
            <ProvenanceLink meta={meta} />
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

function QcCard({ artifact }: { artifact: VariantEvidenceArtifact }) {
  const { ti_tv, per_chrom_density, af_spectrum } = artifact.qc
  return (
    <Card>
      <CardHeader>
        <CardTitle>Variant QC</CardTitle>
        <CardDescription>
          Summary statistics over the annotated variants (this dossier's scope,
          not the whole file).
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <div className="flex flex-wrap gap-4">
          <p>
            Ti/Tv: <span className="font-mono">{ti_tv.ratio ?? "—"}</span>{" "}
            <span className="text-xs text-muted-foreground">
              ({ti_tv.transitions} transitions / {ti_tv.transversions}{" "}
              transversions)
            </span>
          </p>
          <p>
            Trinucleotide contexts:{" "}
            <span className="font-mono">
              {artifact.counts.trinucleotide_contexts}
            </span>
          </p>
        </div>
        {per_chrom_density.length > 0 ? (
          <div>
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Density per contig
            </h4>
            <ul className="mt-1 flex flex-col gap-0.5 text-xs">
              {per_chrom_density.map((entry) => (
                <li key={entry.chrom} className="font-mono">
                  {entry.chrom}: {entry.variants} variants
                  {entry.variants_per_mb !== null
                    ? ` · ${entry.variants_per_mb}/Mb`
                    : " · contig length unknown"}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            AF spectrum (INFO/AF)
          </h4>
          <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-xs">
            {Object.entries(af_spectrum)
              .filter(([, count]) => count > 0)
              .map(([bin, count]) => (
                <li key={bin} className="font-mono">
                  {bin.replace("af_", "").replace(/_/g, " ")}: {count}
                </li>
              ))}
          </ul>
        </div>
      </CardContent>
    </Card>
  )
}
