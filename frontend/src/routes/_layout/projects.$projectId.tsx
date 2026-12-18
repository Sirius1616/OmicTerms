import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, Link as RouterLink } from "@tanstack/react-router"
import {
  Activity,
  ChevronRight,
  FolderKanban,
  Microscope,
  Plus,
  TestTube,
} from "lucide-react"
import { useState } from "react"

import type { ApiError } from "@/client"
import { DataTable } from "@/components/Common/DataTable"
import { EmptyState } from "@/components/Common/EmptyState"
import { Panel } from "@/components/Common/Panel"
import { columns } from "@/components/Documents/columns"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import useCustomToast from "@/hooks/useCustomToast"
import { documentsApi } from "@/services/documents"
import { hierarchyApi } from "@/services/hierarchy"
import { handleError } from "@/utils"

export const Route = createFileRoute("/_layout/projects/$projectId")({
  component: ProjectDetail,
  head: () => ({
    meta: [{ title: "Project - OmicTerms" }],
  }),
})

type CreateLevel = "experiment" | "sample"

function CreateEntityDialog({
  level,
  parentId,
  onClose,
}: {
  level: CreateLevel
  parentId: string | null
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const { showSuccessToast, showErrorToast } = useCustomToast()
  const [name, setName] = useState("")

  const mutation = useMutation({
    mutationFn: async (): Promise<void> => {
      if (level === "experiment") {
        await hierarchyApi.createExperiment(parentId!, name)
        return
      }
      await hierarchyApi.createSample(parentId!, name)
    },
    onSuccess: async () => {
      // Await the refetch so the new experiment/sample is visible when the
      // dialog closes, not only after a manual reload (audit issue 106).
      await queryClient.invalidateQueries({ queryKey: ["project-tree"] })
      await queryClient.invalidateQueries({ queryKey: ["hierarchy"] })
      await queryClient.invalidateQueries({ queryKey: ["projectsTree"] })
      showSuccessToast(
        level === "experiment" ? "Experiment created" : "Sample created",
      )
      onClose()
    },
    onError: (error) => handleError.bind(showErrorToast)(error as ApiError),
  })

  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>
            {level === "experiment" ? "Add experiment" : "Add sample"}
          </DialogTitle>
          <DialogDescription>
            {level === "experiment"
              ? "Experiments group the samples of one study arm inside this project."
              : "Samples hold the actual data files you upload."}
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-2">
          <Label htmlFor="create-entity-name">Name</Label>
          <Input
            id="create-entity-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            autoFocus
            placeholder={
              level === "experiment" ? "e.g. Condition A" : "e.g. Sample 01"
            }
          />
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            onClick={() => mutation.mutate()}
            disabled={mutation.isPending || name.trim().length < 3}
            data-testid={`create-${level}-submit`}
          >
            Create
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function ProjectDetail() {
  const { projectId } = Route.useParams()

  const projectQuery = useQuery({
    queryKey: ["project-tree", projectId],
    queryFn: () => hierarchyApi.getProjectTree(projectId),
  })

  const documentsQuery = useQuery({
    queryKey: ["documents", { forProject: projectId }],
    queryFn: () => documentsApi.listDocuments({ limit: 100 }),
  })

  const [createTarget, setCreateTarget] = useState<{
    level: CreateLevel
    parentId: string | null
  } | null>(null)

  const project = projectQuery.data
  const projectDocuments = (documentsQuery.data?.data ?? []).filter(
    (document) =>
      (project?.experiments ?? []).some((experiment) =>
        (experiment.samples ?? []).some(
          (sample) => sample.id === document.sample_id,
        ),
      ),
  )

  if (projectQuery.isPending) {
    return (
      <div className="flex flex-col gap-6" aria-busy="true">
        <Skeleton className="h-9 w-72" />
        <Skeleton className="h-64 rounded-xl" />
        <Skeleton className="h-64 rounded-xl" />
      </div>
    )
  }

  if (projectQuery.isError || !project) {
    return (
      <EmptyState
        icon={FolderKanban}
        title="Project not available"
        body="It may have been deleted, or it belongs to another researcher."
        action={
          <Button variant="outline" size="sm" asChild>
            <RouterLink to="/projects">Back to projects</RouterLink>
          </Button>
        }
      />
    )
  }

  const experiments = project.experiments ?? []
  const sampleCount = experiments.reduce(
    (total, experiment) => total + (experiment.samples?.length ?? 0),
    0,
  )

  return (
    <div className="flex flex-col gap-6">
      <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-sm">
        <RouterLink
          to="/projects"
          className="text-muted-foreground hover:underline"
        >
          Projects
        </RouterLink>
        <ChevronRight className="size-3.5" aria-hidden />
        <span className="font-medium">{project.name}</span>
      </nav>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold tracking-tight">{project.name}</h1>
          {project.description ? (
            <p className="mt-1 text-sm text-muted-foreground">
              {project.description}
            </p>
          ) : null}
          <p className="mt-1 flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-1">
              <Microscope className="size-3.5" aria-hidden />
              {experiments.length}{" "}
              {experiments.length === 1 ? "experiment" : "experiments"}
            </span>
            <span className="inline-flex items-center gap-1">
              <TestTube className="size-3.5" aria-hidden />
              {sampleCount} {sampleCount === 1 ? "sample" : "samples"}
            </span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              setCreateTarget({ level: "experiment", parentId: project.id })
            }
            data-testid="add-experiment-button"
          >
            <Plus className="mr-2 size-4" />
            Add experiment
          </Button>
          <Button variant="outline" size="sm" asChild>
            <RouterLink
              to="/projects/$projectId/activity"
              params={{ projectId: project.id }}
            >
              <Activity className="mr-2 size-4" />
              View activity
            </RouterLink>
          </Button>
        </div>
      </div>

      <Panel
        title="Experiments"
        subtitle="Experiments and samples inside this project. Upload data files from the Documents page or a sample's upload dialog."
        icon={<Microscope className="size-4 text-muted-foreground" />}
        bodyClassName="p-0"
      >
        {experiments.length === 0 ? (
          <div className="px-4 py-8 text-center text-sm text-muted-foreground">
            No experiments yet — use “Add experiment” above, then upload data
            into its samples.
          </div>
        ) : (
          <ul className="flex flex-col divide-y">
            {experiments.map((experiment) => (
              <li key={experiment.id} className="px-4 py-3">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm font-medium">{experiment.name}</p>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setCreateTarget({
                        level: "sample",
                        parentId: experiment.id,
                      })
                    }
                    data-testid={`add-sample-button-${experiment.id}`}
                  >
                    <Plus className="mr-1 size-3.5" />
                    Add sample
                  </Button>
                </div>
                {(experiment.samples ?? []).length > 0 ? (
                  <ul className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                    {(experiment.samples ?? []).map((sample) => (
                      <li
                        key={sample.id}
                        className="inline-flex items-center gap-1 text-xs text-muted-foreground"
                      >
                        <TestTube className="size-3" aria-hidden />
                        {sample.name}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-1 text-xs text-muted-foreground">
                    No samples yet.
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel
        title="Documents"
        subtitle="Data files under this project, any experiment or sample."
        bodyClassName="p-0"
      >
        {documentsQuery.isPending ? (
          <div className="flex flex-col gap-2 p-4" aria-busy="true">
            {Array.from({ length: 3 }).map((_, index) => (
              <Skeleton key={index} className="h-10 rounded-lg" />
            ))}
          </div>
        ) : projectDocuments.length === 0 ? (
          <div className="px-4 py-8 text-center text-sm text-muted-foreground">
            No documents in this project yet.
          </div>
        ) : (
          <DataTable columns={columns} data={projectDocuments} />
        )}
      </Panel>

      {createTarget ? (
        <CreateEntityDialog
          level={createTarget.level}
          parentId={createTarget.parentId}
          onClose={() => setCreateTarget(null)}
        />
      ) : null}
    </div>
  )
}
