import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { Download, RefreshCw } from "lucide-react"
import { useMemo, useState } from "react"
import type { RepositoryImportPublic } from "@/client"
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
import { Input } from "@/components/ui/input"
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
import { importsApi, parseSeriesMetadata } from "@/services/imports"

const STATUS_VARIANTS: Record<
  string,
  "default" | "destructive" | "secondary" | "outline"
> = {
  succeeded: "default",
  failed: "destructive",
  running: "secondary",
  pending: "outline",
  cancelled: "outline",
}

const ACCESSION_RE = /^GSE\d+$/

const PLANNED_REPOS = [
  { id: "ena", label: "ENA" },
  { id: "sra", label: "SRA" },
  { id: "pride", label: "PRIDE" },
]

function formatBytes(bytes: number): string {
  if (bytes === 0) return "—"
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatTitle(row: RepositoryImportPublic): string {
  const metadata = parseSeriesMetadata(row)
  if (metadata?.title) return metadata.title
  return row.accession
}

function formatSamples(row: RepositoryImportPublic): string {
  const metadata = parseSeriesMetadata(row)
  if (!metadata?.samples?.length) return "—"
  return String(metadata.samples.length)
}

function ImportStatusChip({ status }: { status: string }) {
  return (
    <Badge
      variant={STATUS_VARIANTS[status] ?? "outline"}
      data-testid={`import-status-${status}`}
    >
      {status}
    </Badge>
  )
}

export default function ImportTab() {
  const queryClient = useQueryClient()
  const [accession, setAccession] = useState("")
  const [projectId, setProjectId] = useState<string | null>(null)
  const [experimentId, setExperimentId] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)

  const imports = useQuery({
    queryKey: ["imports"],
    queryFn: importsApi.list,
    refetchInterval: (query) => {
      const data = query.state.data?.data ?? []
      const active = data.some(
        (imp) => imp.status === "pending" || imp.status === "running",
      )
      return active ? 2000 : false
    },
  })
  const tree = useQuery({
    queryKey: ["imports-projects"],
    queryFn: importsApi.listProjectsTree,
  })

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

  const createImport = useMutation({
    mutationFn: importsApi.create,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["imports"] })
    },
    onError: (error) => {
      const detail =
        (error as { body?: { detail?: string } }).body?.detail ??
        "Import failed to queue"
      setFormError(detail)
    },
  })

  const submit = () => {
    setFormError(null)
    const trimmed = accession.trim().toUpperCase()
    if (!ACCESSION_RE.test(trimmed)) {
      setFormError("GEO accessions look like GSE100001 (GSE + digits)")
      return
    }
    createImport.mutate({
      accession: trimmed,
      projectId: projectId ?? undefined,
      experimentId: experimentId ?? undefined,
    })
  }

  const activeImport = (imports.data?.data ?? []).find(
    (imp) => imp.status === "pending" || imp.status === "running",
  )
  const accessionInvalid =
    accession.trim() !== "" &&
    !ACCESSION_RE.test(accession.trim().toUpperCase())

  return (
    <div className="flex flex-col gap-6" data-testid="import-tab">
      <Card>
        <CardHeader>
          <CardTitle>Import from GEO</CardTitle>
          <CardDescription>
            Paste a public GEO series accession. OmicTerms fetches the study
            metadata, maps the series into a Project → Experiment → Samples
            hierarchy, and downloads one processed file with its checksum and
            repository origin recorded. The import runs server-side; leave the
            pickers empty and a project named after the accession is created.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div
            className="flex flex-wrap items-center gap-2"
            data-testid="import-repos"
          >
            <Badge variant="default" data-testid="import-repo-geo">
              GEO — live
            </Badge>
            {PLANNED_REPOS.map((repo) => (
              <Badge
                key={repo.id}
                variant="outline"
                data-testid={`import-repo-${repo.id}`}
              >
                {repo.label} — planned
              </Badge>
            ))}
          </div>
          <div className="grid gap-4 md:grid-cols-3">
            <div className="flex flex-col gap-2">
              <Label htmlFor="import-accession">GEO accession</Label>
              <Input
                id="import-accession"
                placeholder="GSE100001"
                value={accession}
                onChange={(event) => setAccession(event.target.value)}
                data-testid="import-accession"
                aria-invalid={accessionInvalid}
              />
              {accessionInvalid ? (
                <p
                  className="text-xs text-destructive"
                  data-testid="import-form-error"
                >
                  GEO accessions look like GSE100001 (GSE + digits)
                </p>
              ) : null}
            </div>
            <div className="flex flex-col gap-2">
              <Label>Target project (optional)</Label>
              <Select
                value={projectId ?? undefined}
                onValueChange={(value) => {
                  setProjectId(value === "none" ? null : value)
                  setExperimentId(null)
                }}
              >
                <SelectTrigger
                  data-testid="import-project"
                  aria-label="Target project"
                >
                  <SelectValue placeholder="Auto-create project" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">Auto-create project</SelectItem>
                  {(tree.data?.data ?? []).map((project) => (
                    <SelectItem key={project.id} value={project.id}>
                      {project.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-col gap-2">
              <Label>Target experiment (optional)</Label>
              <Select
                value={experimentId ?? undefined}
                onValueChange={(value) =>
                  setExperimentId(value === "none" ? null : value)
                }
                disabled={projectId === null}
              >
                <SelectTrigger
                  data-testid="import-experiment"
                  aria-label="Target experiment"
                >
                  <SelectValue placeholder="Create inside the series experiment" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">
                    Create inside the series experiment
                  </SelectItem>
                  {experiments
                    .filter((experiment) => experiment.projectId === projectId)
                    .map((experiment) => (
                      <SelectItem key={experiment.id} value={experiment.id}>
                        {experiment.label}
                      </SelectItem>
                    ))}
                </SelectContent>
              </Select>
            </div>
          </div>
          {formError && (
            <p
              className="text-sm text-destructive"
              data-testid="import-form-error"
            >
              {formError}
            </p>
          )}
          <div className="flex items-center gap-3">
            <Button
              onClick={submit}
              disabled={
                createImport.isPending || accessionInvalid || !accession.trim()
              }
              data-testid="import-submit"
            >
              <Download className="mr-2 size-4" />
              {createImport.isPending ? "Queueing…" : "Start import"}
            </Button>
            {activeImport && (
              <span className="flex items-center gap-2 text-sm text-muted-foreground">
                <RefreshCw className="size-3 animate-spin" />
                Fetching {activeImport.accession} from NCBI…
              </span>
            )}
          </div>
        </CardContent>
      </Card>

      {imports.isPending ? (
        <div className="py-10 text-center text-sm text-muted-foreground">
          Loading imports…
        </div>
      ) : imports.isError ? (
        <EmptyState
          icon={Download}
          title="Could not load imports"
          body="Try refreshing the page."
        />
      ) : (imports.data?.data ?? []).length === 0 ? (
        <EmptyState
          icon={Download}
          title="No repository imports yet"
          body="Import a public GEO series above — the fetched file lands in your Data Sources with its origin and checksum recorded."
        />
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>Import history</CardTitle>
            <CardDescription>
              Rows poll while a fetch is in flight. Succeeded rows link to the
              project and the imported document.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Repo</TableHead>
                  <TableHead>Accession</TableHead>
                  <TableHead>Series</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Samples</TableHead>
                  <TableHead>Bytes</TableHead>
                  <TableHead>Links</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {(imports.data?.data ?? []).map((imp) => (
                  <TableRow key={imp.id} data-testid="import-row">
                    <TableCell>{imp.repo.toUpperCase()}</TableCell>
                    <TableCell className="font-mono">{imp.accession}</TableCell>
                    <TableCell className="max-w-[24rem] truncate">
                      {formatTitle(imp)}
                    </TableCell>
                    <TableCell>
                      <ImportStatusChip status={imp.status} />
                      {imp.status === "failed" && imp.last_error && (
                        <p
                          className="mt-1 max-w-[20rem] truncate text-xs text-destructive"
                          data-testid="import-row-error"
                        >
                          {imp.last_error}
                        </p>
                      )}
                    </TableCell>
                    <TableCell>{formatSamples(imp)}</TableCell>
                    <TableCell>
                      {formatBytes(imp.downloaded_bytes ?? 0)}
                    </TableCell>
                    <TableCell>
                      <div className="flex gap-3 text-sm">
                        {imp.project_id && (
                          <Link
                            to="/projects/$projectId"
                            params={{ projectId: imp.project_id }}
                            className="underline underline-offset-2"
                            data-testid="import-link-project"
                          >
                            Project
                          </Link>
                        )}
                        {imp.document_id && (
                          <Link
                            to="/documents/$documentId"
                            params={{ documentId: imp.document_id }}
                            className="underline underline-offset-2"
                            data-testid="import-link-document"
                          >
                            Document
                          </Link>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
