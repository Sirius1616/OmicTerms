import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { FlaskConical, RefreshCw } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import type { AnalysisRunPublic } from "@/client"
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
import { Label } from "@/components/ui/label"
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
import { Textarea } from "@/components/ui/textarea"
import {
  type AnalysisArtifactPayload,
  analysisApi,
  type DeArtifact,
  type PcaArtifact,
} from "@/services/analysis"
import { parseServerDate } from "@/utils/format"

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

const DEFAULT_GROUPS_PLACEHOLDER = `{\n  "control": ["sample_A1", "sample_A2", "sample_A3"],\n  "treated": ["sample_B1", "sample_B2", "sample_B3"]\n}`

export default function AnalysisTools() {
  const tree = useQuery({
    queryKey: ["analysis-projects"],
    queryFn: analysisApi.listProjectsTree,
  })
  const documents = useQuery({
    queryKey: ["analysis-documents"],
    queryFn: analysisApi.listDocuments,
  })
  const [experimentId, setExperimentId] = useState<string | null>(null)
  const [analysisType, setAnalysisType] = useState<"de" | "pca">("de")
  const [datasetId, setDatasetId] = useState<string | null>(null)
  const [groupsText, setGroupsText] = useState("")
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const queryClient = useQueryClient()

  const experiments = useMemo(
    () =>
      (tree.data?.data ?? []).flatMap((project) =>
        (project.experiments ?? []).map((experiment) => ({
          id: experiment.id,
          projectId: project.id,
          label: `${project.name} › ${experiment.name}`,
        })),
      ),
    [tree.data],
  )

  const selectedExperiment =
    experiments.find((item) => item.id === experimentId) ?? null

  const runs = useQuery({
    queryKey: ["analysis-runs", selectedExperiment?.projectId],
    queryFn: () => analysisApi.listProjectRuns(selectedExperiment!.projectId),
    enabled: Boolean(selectedExperiment),
    refetchInterval: (query) =>
      query.state.data?.data.some(
        (run) => run.status === "queued" || run.status === "running",
      )
        ? 2000
        : false,
  })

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
      (document) =>
        document.sample_id &&
        sampleIds.has(document.sample_id) &&
        (document.data_type === "expression" ||
          document.data_type === "methylation"),
    )
  }, [experimentId, tree.data, documents.data])

  const createAnalysis = useMutation({
    mutationFn: () => {
      if (!experimentId || !datasetId)
        throw new Error("Pick an experiment and a dataset")
      let groups: Record<string, string[]> = {}
      const trimmed = groupsText.trim()
      if (trimmed) {
        try {
          groups = JSON.parse(trimmed) as Record<string, string[]>
        } catch {
          throw new Error(
            "Groups must be valid JSON mapping group labels to sample columns",
          )
        }
      }
      return analysisApi
        .createAnalysis(experimentId, analysisType, datasetId, groups)
        .then((run) => run)
    },
    onSuccess: (run) => {
      setFormError(null)
      setSelectedRunId(run.id)
      if (selectedExperiment) {
        queryClient.invalidateQueries({
          queryKey: ["analysis-runs", selectedExperiment.projectId],
        })
      }
    },
    onError: (error) => {
      setFormError(
        error instanceof Error ? error.message : "Analysis request failed",
      )
    },
  })

  return (
    <div className="flex flex-col gap-6" data-testid="analysis-tools">
      <Card>
        <CardHeader>
          <CardTitle>Run an analysis</CardTitle>
          <CardDescription>
            Differential expression (Welch t-test with Benjamini-Hochberg FDR)
            or PCA (SVD) on an expression or methylation matrix document. Every
            run is recorded with full provenance — input document sha256,
            parameters, and a content-addressed artifact.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {experiments.length === 0 ? (
            <EmptyState
              icon={FlaskConical}
              compact
              title="No experiments yet"
              body="Create a project and an experiment, then upload a matrix document to run analyses."
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              <div className="flex flex-col gap-2">
                <Label>Experiment</Label>
                <Select
                  value={experimentId ?? undefined}
                  onValueChange={(value) => {
                    setExperimentId(value)
                    setDatasetId(null)
                  }}
                  aria-label="Pick an experiment"
                >
                  <SelectTrigger data-testid="analysis-experiment-picker">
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
              </div>
              <div className="flex flex-col gap-2">
                <Label>Analysis</Label>
                <Select
                  value={analysisType}
                  onValueChange={(value) =>
                    setAnalysisType(value as "de" | "pca")
                  }
                  aria-label="Pick an analysis type"
                >
                  <SelectTrigger data-testid="analysis-type-picker">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="de">Differential expression</SelectItem>
                    <SelectItem value="pca">PCA (SVD)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="flex flex-col gap-2">
                <Label>Matrix document</Label>
                <Select
                  value={datasetId ?? undefined}
                  onValueChange={setDatasetId}
                  disabled={!experimentId || experimentDocuments.length === 0}
                  aria-label="Pick a matrix document"
                >
                  <SelectTrigger data-testid="analysis-dataset-picker">
                    <SelectValue
                      placeholder={
                        experimentId
                          ? experimentDocuments.length === 0
                            ? "No expression/methylation documents in this experiment"
                            : "Pick a matrix document"
                          : "Pick an experiment first"
                      }
                    />
                  </SelectTrigger>
                  <SelectContent>
                    {experimentDocuments.map((document) => (
                      <SelectItem key={document.id} value={document.id}>
                        {document.filename} ({document.data_type})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div className="flex flex-col gap-2 md:col-span-2">
                <Label>
                  Groups (JSON: group label → matrix sample columns; DE needs
                  exactly two labels with ≥3 columns each)
                </Label>
                <Textarea
                  value={groupsText}
                  onChange={(event: React.ChangeEvent<HTMLTextAreaElement>) =>
                    setGroupsText(event.target.value)
                  }
                  placeholder={DEFAULT_GROUPS_PLACEHOLDER}
                  className="min-h-24 font-mono text-xs"
                  data-testid="analysis-groups-input"
                />
              </div>
              {formError ? (
                <div
                  className="text-sm text-destructive"
                  data-testid="analysis-form-error"
                >
                  {formError}
                </div>
              ) : null}
              <div>
                <Button
                  onClick={() => createAnalysis.mutate()}
                  disabled={
                    createAnalysis.isPending || !experimentId || !datasetId
                  }
                  data-testid="analysis-run-button"
                >
                  <FlaskConical />
                  {createAnalysis.isPending ? "Queuing…" : "Run analysis"}
                </Button>
              </div>
            </div>
          )}
        </CardContent>
      </Card>

      {selectedExperiment ? (
        <RunsPanel
          runs={runs.data?.data ?? []}
          isLoading={runs.isPending}
          selectedRunId={selectedRunId}
          onSelect={(runId) => setSelectedRunId(runId)}
          onRetry={() => runs.refetch()}
          isError={runs.isError}
        />
      ) : null}
    </div>
  )
}

function RunsPanel({
  runs,
  isLoading,
  selectedRunId,
  onSelect,
  onRetry,
  isError,
}: {
  runs: AnalysisRunPublic[]
  isLoading: boolean
  selectedRunId: string | null
  onSelect: (runId: string) => void
  onRetry: () => void
  isError: boolean
}) {
  if (isLoading) {
    return (
      <div className="py-6 text-center text-sm text-muted-foreground">
        Loading runs…
      </div>
    )
  }
  if (isError) {
    return (
      <EmptyState
        icon={RefreshCw}
        title="Could not load runs"
        action={
          <Button variant="outline" onClick={onRetry}>
            <RefreshCw /> Retry
          </Button>
        }
      />
    )
  }
  if (runs.length === 0) {
    return (
      <EmptyState
        icon={FlaskConical}
        compact
        title="No analysis runs yet"
        body="Run your first analysis above — results appear here with their provenance."
      />
    )
  }
  const selected = runs.find((run) => run.id === selectedRunId) ?? null
  return (
    <div className="flex flex-col gap-4" data-testid="analysis-runs">
      <h2 className="text-lg font-semibold">Runs</h2>
      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Tool</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Started</TableHead>
              <TableHead>Summary</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {runs.map((run) => (
              <TableRow
                key={run.id}
                className="cursor-pointer"
                onClick={() => onSelect(run.id)}
                data-testid={`analysis-run-${run.id}`}
              >
                <TableCell className="font-medium">{run.tool_name}</TableCell>
                <TableCell>
                  <Badge variant={STATUS_VARIANTS[run.status] ?? "outline"}>
                    {run.status}
                  </Badge>
                </TableCell>
                <TableCell className="text-sm text-muted-foreground">
                  {run.started_at
                    ? parseServerDate(run.started_at).toLocaleString()
                    : "—"}
                </TableCell>
                <TableCell className="max-w-sm text-sm text-muted-foreground">
                  {run.notes ?? (run.runtime_info ? summarize(run) : "—")}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {selected ? <RunDetail run={selected} /> : null}
    </div>
  )
}

function summarize(run: AnalysisRunPublic): string {
  const info = (run.runtime_info ?? {}) as Record<string, unknown>
  if (run.tool_name === "differential-expression") {
    return `tested ${String(info.tested_features)} features, ${String(info.significant_features_q_lt_0_05)} significant (q<0.05), top: ${String(info.top_feature ?? "—")}`
  }
  if (run.tool_name === "pca-svd") {
    const ratios = (info.explained_variance_ratio as number[] | undefined) ?? []
    return `${String(info.sample_count)} samples, ${String(info.feature_count)} features, variance PC1: ${String(ratios[0] ?? "—")}`
  }
  return "—"
}

function RunDetail({ run }: { run: AnalysisRunPublic }) {
  const artifacts = useQuery({
    queryKey: ["analysis-artifacts", run.id],
    queryFn: () => analysisApi.listRunArtifacts(run.id),
    refetchInterval: (query) =>
      (query.state.data?.count ?? 0) === 0 && run.status !== "failed"
        ? 2000
        : false,
  })
  const [payload, setPayload] = useState<AnalysisArtifactPayload | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setPayload(null)
    setError(null)
    const artifact = artifacts.data?.data?.[0]
    if (!artifact) return
    const artifactId = artifact.file_url.split("/").pop() ?? ""
    analysisApi
      .fetchArtifactPayload(run.id, artifactId)
      .then(setPayload)
      .catch(() => setError("Could not load the artifact payload"))
  }, [artifacts.data, run.id])

  if (artifacts.isPending) {
    return (
      <div className="py-4 text-sm text-muted-foreground">
        Loading artifacts…
      </div>
    )
  }
  if (artifacts.isError || (artifacts.data?.count ?? 0) === 0) {
    return null
  }
  return (
    <Card data-testid="analysis-run-detail">
      <CardHeader>
        <CardTitle className="text-base">Results</CardTitle>
        <CardDescription>
          Artifact sha256:{" "}
          <span className="font-mono">{artifacts.data!.data[0].sha256}</span>
        </CardDescription>
      </CardHeader>
      <CardContent>
        {error ? <div className="text-sm text-destructive">{error}</div> : null}
        {payload?.kind === "de_results" ? (
          <DeResults artifact={payload} />
        ) : null}
        {payload?.kind === "pca_results" ? (
          <PcaResults artifact={payload} />
        ) : null}
      </CardContent>
    </Card>
  )
}

function DeResults({ artifact }: { artifact: DeArtifact }) {
  const rows = artifact.results.slice(0, 20)
  return (
    <div className="flex flex-col gap-2" data-testid="de-results">
      <p className="text-sm text-muted-foreground">
        {artifact.group_a} vs {artifact.group_b} — {artifact.tested_features}{" "}
        features tested, {artifact.significant_features_q_lt_0_05} significant
        at q&lt;0.05.
        {artifact.excluded_features > 0
          ? ` ${artifact.excluded_features} features excluded (${artifact.excluded_reason}).`
          : ""}
      </p>
      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Feature</TableHead>
              <TableHead>log2FC</TableHead>
              <TableHead>t</TableHead>
              <TableHead>p</TableHead>
              <TableHead>q (BH)</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={row.feature}>
                <TableCell className="font-medium">{row.feature}</TableCell>
                <TableCell>{row.log2fc.toFixed(3)}</TableCell>
                <TableCell>{row.t_stat.toFixed(2)}</TableCell>
                <TableCell>{row.p_value.toExponential(2)}</TableCell>
                <TableCell>{row.q_value.toExponential(2)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <p className="text-xs text-muted-foreground">
        Showing the top {rows.length} of {artifact.results.length} rows (full
        artifact is stored content-addressed on the server).
      </p>
    </div>
  )
}

function PcaResults({ artifact }: { artifact: PcaArtifact }) {
  return (
    <div className="flex flex-col gap-2" data-testid="pca-results">
      <p className="text-sm text-muted-foreground">
        {artifact.sample_count} samples over {artifact.feature_count} features —
        PC1 explains {(artifact.explained_variance_ratio[0] * 100).toFixed(1)}%
        of variance.
        {artifact.excluded_features > 0
          ? ` ${artifact.excluded_features} features excluded (${artifact.excluded_reason}).`
          : ""}
      </p>
      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Sample</TableHead>
              {Array.from({ length: artifact.components }, (_, index) => (
                <TableHead key={index}>PC{index + 1}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {artifact.sample_labels.map((label, index) => (
              <TableRow key={label}>
                <TableCell className="font-medium">{label}</TableCell>
                {artifact.coordinates[index]
                  .slice(0, artifact.components)
                  .map((value, componentIndex) => (
                    <TableCell key={componentIndex}>
                      {value.toFixed(3)}
                    </TableCell>
                  ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  )
}
