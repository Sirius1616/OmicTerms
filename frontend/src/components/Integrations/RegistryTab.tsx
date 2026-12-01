import { useQuery } from "@tanstack/react-query"
import { BookOpen, Plug, RefreshCw } from "lucide-react"
import { useState } from "react"
import { EmptyState } from "@/components/Common/EmptyState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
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
import { registryApi } from "@/services/integrations"

// Story 20 registry statuses. "planned" entries are promises the code does
// not exercise yet — they render with an explicit "not yet implemented"
// note and no interaction affordances (AC 3: no control implies execution
// of external tools).
const STATUS_LABELS: Record<string, string> = {
  supported: "Supported",
  experimental: "Experimental",
  planned: "Planned",
}

function StatusChip({ status }: { status: string }) {
  const variant =
    status === "supported"
      ? "default"
      : status === "experimental"
        ? "secondary"
        : "outline"
  return (
    <Badge variant={variant} data-testid={`tool-status-${status}`}>
      {STATUS_LABELS[status] ?? status}
    </Badge>
  )
}

export default function RegistryTab() {
  const tools = useQuery({
    queryKey: ["registry-tools"],
    queryFn: registryApi.listTools,
  })
  const formats = useQuery({
    queryKey: ["registry-formats"],
    queryFn: registryApi.listFormats,
  })
  const [category, setCategory] = useState("all")

  if (tools.isPending || formats.isPending) {
    return (
      <div className="py-10 text-center text-sm text-muted-foreground">
        Loading registry…
      </div>
    )
  }

  if (tools.isError || formats.isError) {
    return (
      <EmptyState
        icon={Plug}
        title="Registry unavailable"
        body="The tool and format registry could not be loaded."
        action={
          <Button
            variant="outline"
            onClick={() => {
              tools.refetch()
              formats.refetch()
            }}
          >
            <RefreshCw /> Retry
          </Button>
        }
      />
    )
  }

  const toolRows = (tools.data?.data ?? []).filter(
    (tool) => category === "all" || tool.category === category,
  )
  const formatRows = formats.data?.data ?? []
  const categories = Array.from(
    new Set((tools.data?.data ?? []).map((tool) => tool.category)),
  ).sort()

  return (
    <div className="flex flex-col gap-8" data-testid="registry-tab">
      <section className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">Tools</h2>
          <Select value={category} onValueChange={setCategory}>
            <SelectTrigger
              className="w-48"
              data-testid="registry-category-filter"
            >
              <SelectValue placeholder="Filter by category" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All categories</SelectItem>
              {categories.map((item) => (
                <SelectItem key={item} value={item}>
                  {item}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {toolRows.length === 0 ? (
          <EmptyState icon={Plug} title="No tools in this category" />
        ) : (
          <div className="overflow-hidden rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Tool</TableHead>
                  <TableHead>Category</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Reads</TableHead>
                  <TableHead>Notes</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {toolRows.map((tool) => (
                  <TableRow key={tool.id} data-testid={`tool-row-${tool.name}`}>
                    <TableCell className="font-medium">
                      {tool.name}
                      <div className="text-xs text-muted-foreground">
                        {tool.version_policy}
                      </div>
                    </TableCell>
                    <TableCell>{tool.category}</TableCell>
                    <TableCell>
                      <StatusChip status={tool.support_status} />
                      {tool.support_status === "planned" ? (
                        <div className="mt-1 text-xs text-muted-foreground">
                          not yet implemented
                        </div>
                      ) : null}
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">
                      {(tool.input_formats ?? []).join(", ") || "—"}
                    </TableCell>
                    <TableCell className="max-w-xs text-sm text-muted-foreground">
                      {tool.notes ?? "—"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </section>

      <section className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">Formats</h2>
          <a
            href="https://github.com/Sirius1616/OmicTerms/blob/main/docs/adapters.md"
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
          >
            <BookOpen className="size-4" /> Adapter mapping reference
          </a>
        </div>
        <div className="overflow-hidden rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Format</TableHead>
                <TableHead>Extension</TableHead>
                <TableHead>Description</TableHead>
                <TableHead>Parser</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {formatRows.map((format) => (
                <TableRow
                  key={format.id}
                  data-testid={`format-row-${format.extension}`}
                >
                  <TableCell className="font-medium">
                    {format.extension.toUpperCase()}
                  </TableCell>
                  <TableCell>
                    <Badge variant="outline">.{format.extension}</Badge>
                  </TableCell>
                  <TableCell className="text-sm text-muted-foreground">
                    {format.description}
                  </TableCell>
                  <TableCell className="text-sm text-muted-foreground">
                    {format.parser_id}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </section>
    </div>
  )
}
