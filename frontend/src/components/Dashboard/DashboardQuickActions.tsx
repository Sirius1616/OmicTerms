import { useNavigate } from "@tanstack/react-router"
import { FileBarChart, Link2, PlayCircle, Upload } from "lucide-react"

import { QuickAction } from "@/components/Common/QuickAction"
import UploadDocument from "@/components/Documents/UploadDocument"

export function DashboardQuickActions() {
  const navigate = useNavigate()
  return (
    <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
      <UploadDocument
        trigger={
          <QuickAction
            icon={Upload}
            label="Upload data"
            description="Add a file to a project, experiment, and sample"
          />
        }
      />
      <QuickAction
        icon={PlayCircle}
        label="Run analysis"
        description="Differential expression and PCA over your matrices"
        onClick={() => navigate({ to: "/analysis-tools" })}
      />
      <QuickAction
        icon={Link2}
        label="Link evidence"
        description="Connect datasets and runs to a finding"
        onClick={() => navigate({ to: "/findings" })}
      />
      <QuickAction
        icon={FileBarChart}
        label="Generate report"
        description="Build a report from your evidence"
        disabledReason="Report builder is planned (Story 36) — not available yet"
      />
    </div>
  )
}
