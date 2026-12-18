import { useQuery } from "@tanstack/react-query"
import { Download, FileText } from "lucide-react"
import { useEffect } from "react"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { documentsApi } from "@/services/documents"

interface DocumentViewerProps {
  documentId: string
  fileUrl: string
  displayName?: string
}

const TEXT_EXTENSIONS = ["txt", "vcf", "bed", "csv", "tsv", "eml", "md"]
const TEXT_PREVIEW_CHARS = 20_000

function getFileName(fileUrl: string): string {
  return fileUrl.split("/").pop() || fileUrl
}

export function DocumentViewer({
  documentId,
  fileUrl,
  displayName,
}: DocumentViewerProps) {
  const filename = getFileName(fileUrl)
  const shownName = displayName || filename
  const extension =
    (displayName || filename).split(".").pop()?.toLowerCase() ?? ""
  const isPdf = extension === "pdf"
  const isText = TEXT_EXTENSIONS.includes(extension)

  const { data: objectUrl, isPending } = useQuery({
    queryKey: ["document-file", documentId],
    queryFn: async () => {
      const blob = await documentsApi.getFileBlob(filename)
      return URL.createObjectURL(blob)
    },
  })

  useEffect(() => {
    if (!objectUrl) return
    return () => URL.revokeObjectURL(objectUrl)
  }, [objectUrl])

  const { data: textPreview } = useQuery({
    queryKey: ["document-text-preview", documentId],
    enabled: isText,
    queryFn: async () => {
      const blob = await documentsApi.getFileBlob(filename)
      const text = await blob.text()
      return text.length > TEXT_PREVIEW_CHARS
        ? `${text.slice(0, TEXT_PREVIEW_CHARS)}\n… (preview truncated)`
        : text
    },
  })

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle className="flex items-center gap-2">
          <FileText className="size-4 text-primary" />
          Document
        </CardTitle>
        {objectUrl && (
          <Button variant="outline" size="sm" asChild>
            <a href={objectUrl} download={shownName}>
              <Download className="mr-2" />
              Download
            </a>
          </Button>
        )}
      </CardHeader>
      <CardContent>
        {isPending ? (
          <div className="flex items-center justify-center py-16 text-sm text-muted-foreground">
            Loading document...
          </div>
        ) : !objectUrl ? (
          <div className="flex flex-col items-center justify-center py-16 text-center">
            <h3 className="text-lg font-semibold">Could not load document</h3>
            <p className="text-muted-foreground max-w-sm">
              The file could not be retrieved from the server.
            </p>
          </div>
        ) : isPdf ? (
          <iframe
            src={objectUrl}
            className="h-[600px] w-full rounded-lg border bg-muted/30"
            title={shownName}
          />
        ) : isText ? (
          <pre className="max-h-[600px] overflow-auto rounded-lg border bg-muted/30 p-3 font-mono text-xs whitespace-pre-wrap break-all">
            {textPreview ?? "Loading preview…"}
          </pre>
        ) : (
          <div className="flex flex-col items-center justify-center py-16 text-center">
            <FileText className="size-8 text-muted-foreground mb-4" />
            <h3 className="text-lg font-semibold">Preview not available</h3>
            <p className="text-muted-foreground max-w-sm">
              {shownName} cannot be previewed in the browser. Use the download
              button to view it.
            </p>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
