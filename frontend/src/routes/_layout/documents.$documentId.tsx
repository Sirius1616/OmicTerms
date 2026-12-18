import { useSuspenseQuery } from "@tanstack/react-query"
import { createFileRoute, Link as RouterLink } from "@tanstack/react-router"
import { ArrowLeft, FileText } from "lucide-react"
import { Suspense } from "react"
import {
  ExtractionStatusBadge,
  ValidationBadge,
} from "@/components/Common/DataTypeBadge"
import { AnalyzingIndicator } from "@/components/Common/GenomicsMotif"
import ConsensusPanel from "@/components/Documents/ConsensusPanel"
import { DocumentChat } from "@/components/Documents/DocumentChat"
import DocumentMetadataPanel from "@/components/Documents/DocumentMetadataPanel"
import { DocumentViewer } from "@/components/Documents/DocumentViewer"
import { ExplanationPanel } from "@/components/Documents/ExplanationPanel"
import {
  CrossValidationBanner,
  ValidationPanel,
} from "@/components/Documents/ValidationPanel"
import VariantEvidencePanel from "@/components/Documents/VariantEvidencePanel"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { documentsApi } from "@/services/documents"
import type { DocumentPublic } from "@/types/documents"

export const Route = createFileRoute("/_layout/documents/$documentId")({
  component: DocumentDetail,
  head: () => ({
    meta: [
      {
        title: "Document - OmicTerms",
      },
    ],
  }),
})

function getDocumentQueryOptions(documentId: string) {
  return {
    queryFn: () => documentsApi.getDocument(documentId),
    queryKey: ["document", documentId],
  }
}

function getFileName(fileUrl: string): string {
  return fileUrl.split("/").pop() || fileUrl
}

function getDisplayName(document: DocumentPublic): string {
  return document.filename || getFileName(document.file_url)
}

function getSamplePath(document: DocumentPublic): string {
  return [document.project_name, document.experiment_name, document.sample_name]
    .filter((part): part is string => Boolean(part))
    .join(" / ")
}

function DocumentDetailContent() {
  const { documentId } = Route.useParams()
  const { data: document } = useSuspenseQuery(
    getDocumentQueryOptions(documentId),
  )

  if (!document) {
    return (
      <div className="flex flex-col items-center justify-center py-12 text-center">
        <h3 className="text-lg font-semibold">Document not found</h3>
        <Button variant="ghost" asChild className="mt-4">
          <RouterLink to="/documents">
            <ArrowLeft className="mr-2" />
            Back to documents
          </RouterLink>
        </Button>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center gap-3">
        <Button variant="ghost" size="icon" asChild>
          <RouterLink to="/documents" aria-label="Back to documents">
            <ArrowLeft className="size-4" />
          </RouterLink>
        </Button>
        <div className="flex items-center gap-3">
          <div className="rounded-md bg-muted p-2">
            <FileText className="size-5 text-muted-foreground" />
          </div>
          <div>
            <h1 className="text-2xl font-bold tracking-tight">
              {getDisplayName(document)}
            </h1>
            <div className="flex flex-wrap items-center gap-1">
              {document.extraction_status === "pending" ? (
                <AnalyzingIndicator />
              ) : (
                <ExtractionStatusBadge status={document.extraction_status} />
              )}
              <ValidationBadge
                errorCount={document.validation_error_count}
                warningCount={document.validation_warning_count}
              />
            </div>
            {document.sha256 ? (
              <p
                className="font-mono text-xs break-all text-muted-foreground"
                title={document.sha256}
              >
                SHA-256 {document.sha256}
                {document.size_bytes != null
                  ? ` · ${document.size_bytes.toLocaleString()} bytes`
                  : ""}
              </p>
            ) : (
              <p className="text-xs text-muted-foreground">
                No SHA-256 checksum recorded for this file.
              </p>
            )}
            {getSamplePath(document) && (
              <p className="text-xs text-muted-foreground">
                {getSamplePath(document)}
              </p>
            )}
          </div>
        </div>
      </div>

      <CrossValidationBanner documentId={document.id} />

      <div className={cn("grid gap-6", "lg:grid-cols-2")}>
        <div className="flex flex-col gap-6">
          <DocumentViewer
            documentId={document.id}
            fileUrl={document.file_url}
            displayName={getDisplayName(document)}
          />
          <ValidationPanel
            documentId={document.id}
            extractionPending={document.extraction_status === "pending"}
          />
          <DocumentMetadataPanel documentId={document.id} />
          <ExplanationPanel documentId={document.id} />
          {document.data_type === "variants" ? (
            <>
              <ConsensusPanel document={document} />
              <VariantEvidencePanel document={document} />
            </>
          ) : null}
        </div>
        <DocumentChat documentId={document.id} />
      </div>
    </div>
  )
}

function DocumentDetail() {
  return (
    <Suspense
      fallback={
        <div className="flex flex-col gap-6">
          <Skeleton className="h-9 w-64" />
          <div className="grid gap-6 lg:grid-cols-2">
            <Skeleton className="h-96 rounded-xl" />
            <Skeleton className="h-96 rounded-xl" />
          </div>
        </div>
      }
    >
      <DocumentDetailContent />
    </Suspense>
  )
}
