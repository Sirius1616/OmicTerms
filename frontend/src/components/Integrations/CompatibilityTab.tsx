import { useMutation, useQuery } from "@tanstack/react-query"
import { BookOpen, FlaskConical, RefreshCw, ShieldCheck } from "lucide-react"
import { useMemo, useState } from "react"
import type {
  CompatibilityCheckPublic,
  CompatibilityPairReport,
} from "@/client"
import { EmptyState } from "@/components/Common/EmptyState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { compatibilityApi } from "@/services/integrations"

// Verdict presentation. The checker is deterministic and offline — the UI
// reports what the server decided, it never embellishes a verdict.
const VERDICT_LABELS: Record<string, string> = {
  compatible: "Compatible",
  "review-required": "Review required",
  incompatible: "Incompatible",
}

function VerdictChip({ verdict }: { verdict: string }) {
  const variant =
    verdict === "compatible"
      ? "default"
      : verdict === "incompatible"
        ? "destructive"
        : "secondary"
  return (
    <Badge variant={variant} data-testid={`compatibility-verdict-${verdict}`}>
      {VERDICT_LABELS[verdict] ?? verdict}
    </Badge>
  )
}

const SEVERITY_VARIANTS: Record<
  string,
  "default" | "destructive" | "secondary" | "outline"
> = {
  error: "destructive",
  warning: "secondary",
  info: "outline",
  skipped: "outline",
}

function CheckRow({ check }: { check: CompatibilityCheckPublic }) {
  return (
    <TableRow data-testid={`compatibility-check-${check.check}`}>
      <TableCell className="font-medium">
        {check.check.replace(/_/g, " ")}
        <div className="text-xs text-muted-foreground">{check.code}</div>
      </TableCell>
      <TableCell>
        <Badge variant={SEVERITY_VARIANTS[check.severity] ?? "outline"}>
          {check.severity}
        </Badge>
      </TableCell>
      <TableCell className="text-sm">{check.result}</TableCell>
      <TableCell className="max-w-md text-sm text-muted-foreground">
        {check.detail}
        {check.remediation ? (
          <div
            className="mt-1 text-foreground"
            data-testid="compatibility-remediation"
          >
            Remediation: {check.remediation}
          </div>
        ) : null}
        <div className="mt-1 text-xs text-muted-foreground italic">
          Source: {check.provenance}
        </div>
      </TableCell>
    </TableRow>
  )
}

function PairReport({ report }: { report: CompatibilityPairReport }) {
  return (
    <section className="flex flex-col gap-3" data-testid="compatibility-report">
      <div className="flex flex-wrap items-center gap-3">
        <VerdictChip verdict={report.verdict} />
        <span className="text-sm">
          <span className="font-medium">{report.dataset_a_name}</span>
          <span className="text-muted-foreground"> vs </span>
          <span className="font-medium">{report.dataset_b_name}</span>
        </span>
        {report.intended_use ? (
          <Badge variant="outline">intended use: {report.intended_use}</Badge>
        ) : null}
      </div>
      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Check</TableHead>
              <TableHead>Severity</TableHead>
              <TableHead>Result</TableHead>
              <TableHead>Detail</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(report.checks ?? []).map((check) => (
              <CheckRow key={`${check.check}-${check.code}`} check={check} />
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  )
}

export default function CompatibilityTab() {
  const tree = useQuery({
    queryKey: ["compatibility-projects"],
    queryFn: compatibilityApi.listProjectsTree,
  })
  const documents = useQuery({
    queryKey: ["compatibility-documents"],
    queryFn: async () => {
      const { DocumentsService } = await import("@/client")
      return DocumentsService.readDocuments({ limit: 100 })
    },
  })
  const [experimentId, setExperimentId] = useState<string | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [reports, setReports] = useState<CompatibilityPairReport[] | null>(null)

  const experiments = useMemo(() => {
    return (tree.data?.data ?? []).flatMap((project) =>
      (project.experiments ?? []).map((experiment) => ({
        id: experiment.id,
        label: `${project.name} › ${experiment.name}`,
      })),
    )
  }, [tree.data])

  // Documents belonging to the selected experiment, via its samples.
  const experimentDocuments = useMemo(() => {
    if (!experimentId || !tree.data) return []
    const sampleIds = new Set(
      (tree.data.data ?? [])
        .flatMap((project) => project.experiments ?? [])
        .filter((experiment) => experiment.id === experimentId)
        .flatMap((experiment) =>
          (experiment.samples ?? []).map((sample) => sample.id),
        ),
    )
    return (documents.data?.data ?? []).filter(
      (document) => document.sample_id && sampleIds.has(document.sample_id),
    )
  }, [experimentId, tree.data, documents.data])

  const runCheck = useMutation({
    mutationFn: () => {
      if (!experimentId) throw new Error("Pick an experiment first")
      return compatibilityApi.runCheck(experimentId, selected)
    },
    onSuccess: (data) => setReports(data.reports ?? []),
  })

  const toggle = (documentId: string) => {
    setSelected((current) =>
      current.includes(documentId)
        ? current.filter((id) => id !== documentId)
        : current.length >= 8
          ? current
          : [...current, documentId],
    )
  }

  if (tree.isPending || documents.isPending) {
    return (
      <div className="flex flex-col gap-6" data-testid="compatibility-tab">
        <div className="py-10 text-center text-sm text-muted-foreground">
          Loading your experiments…
        </div>
      </div>
    )
  }

  if (tree.isError || documents.isError) {
    return (
      <div className="flex flex-col gap-6" data-testid="compatibility-tab">
        <EmptyState
          icon={FlaskConical}
          title="Could not load experiments"
          body="Your project tree is needed to pick datasets for a compatibility check."
          action={
            <Button
              variant="outline"
              onClick={() => {
                tree.refetch()
                documents.refetch()
              }}
            >
              <RefreshCw /> Retry
            </Button>
          }
        />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6" data-testid="compatibility-tab">
      <section className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">Run a compatibility check</h2>
          <a
            href="https://github.com/Sirius1616/OmicTerms/blob/main/docs/compatibility-rules.md"
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
          >
            <BookOpen className="size-4" /> Compatibility rules
          </a>
        </div>
        <p className="max-w-2xl text-sm text-muted-foreground">
          A deterministic, fully offline pre-flight: assembly, coordinates,
          identifier spaces, sample linkage, and data-type comparability for the
          selected datasets. It never calls the network and never guesses —
          missing declarations are reported as such.
        </p>

        {experiments.length === 0 ? (
          <EmptyState
            icon={FlaskConical}
            title="No experiments yet"
            body="Create a project and an experiment first — compatibility is checked between datasets of one experiment."
          />
        ) : (
          <div className="flex flex-col gap-3">
            <Select
              value={experimentId ?? undefined}
              onValueChange={(value) => {
                setExperimentId(value)
                setSelected([])
                setReports(null)
              }}
            >
              <SelectTrigger
                className="max-w-md"
                aria-label="Pick an experiment"
                data-testid="compatibility-experiment-picker"
              >
                <SelectValue placeholder="Pick an experiment" />
              </SelectTrigger>
              <SelectContent>
                {experiments.map((experiment) => (
                  <SelectItem key={experiment.id} value={experiment.id}>
                    {experiment.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            {experimentId ? (
              experimentDocuments.length < 2 ? (
                <EmptyState
                  icon={FlaskConical}
                  compact
                  title="Not enough datasets in this experiment"
                  body="Upload at least two documents to the experiment's samples to run a check."
                />
              ) : (
                <div
                  className="flex flex-col gap-2"
                  data-testid="compatibility-document-list"
                >
                  {experimentDocuments.map((document) => (
                    <div
                      key={document.id}
                      className="flex items-center gap-3 rounded-md border px-3 py-2 text-sm"
                      data-testid={`compatibility-document-row-${document.id}`}
                    >
                      <Checkbox
                        checked={selected.includes(document.id)}
                        onCheckedChange={() => toggle(document.id)}
                        aria-label={`Select ${document.filename}`}
                        data-testid={`compatibility-document-${document.id}`}
                      />
                      <span className="font-medium">{document.filename}</span>
                      <span className="text-muted-foreground">
                        {document.data_type ?? "unclassified"} {"·"}{" "}
                        {document.sample_name}
                      </span>
                    </div>
                  ))}
                  <div className="flex items-center gap-3">
                    <Button
                      onClick={() => runCheck.mutate()}
                      disabled={selected.length < 2 || runCheck.isPending}
                      data-testid="compatibility-run-button"
                    >
                      <ShieldCheck />
                      {runCheck.isPending
                        ? "Checking…"
                        : "Run compatibility check"}
                    </Button>
                    <span className="text-sm text-muted-foreground">
                      {selected.length} of up to 8 datasets selected
                    </span>
                  </div>
                </div>
              )
            ) : null}
          </div>
        )}
      </section>

      {runCheck.isError ? (
        <EmptyState
          icon={FlaskConical}
          title="Check failed"
          body={
            runCheck.error instanceof Error
              ? runCheck.error.message
              : "The compatibility service returned an error."
          }
          action={
            <Button variant="outline" onClick={() => runCheck.reset()}>
              Dismiss
            </Button>
          }
        />
      ) : null}

      {reports ? (
        reports.length > 0 ? (
          <div className="flex flex-col gap-8">
            {reports.map((report) => (
              <PairReport
                key={`${report.dataset_a_id}-${report.dataset_b_id}`}
                report={report}
              />
            ))}
          </div>
        ) : (
          <EmptyState icon={FlaskConical} title="No pairs to compare" />
        )
      ) : null}
    </div>
  )
}
