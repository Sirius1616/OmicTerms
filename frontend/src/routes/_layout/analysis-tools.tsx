import { createFileRoute } from "@tanstack/react-router"

import AnalysisTools from "@/components/Analysis/AnalysisTools"
import { PageHeader } from "@/components/Common/PageHeader"

export const Route = createFileRoute("/_layout/analysis-tools")({
  component: () => (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Analysis Tools"
        description="Real compute with recorded provenance: differential expression and PCA over your matrix datasets. Statistics are computed server-side from the stored file bytes, and every run keeps a verifiable input → artifact sha256 chain."
      />
      <AnalysisTools />
    </div>
  ),
  head: () => ({ meta: [{ title: "Analysis Tools - OmicTerms" }] }),
})
