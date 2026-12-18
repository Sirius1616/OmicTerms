import { Info, ShieldCheck } from "lucide-react"

import { Panel } from "@/components/Common/Panel"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import type { IntegrityMetric } from "@/hooks/useDashboardData"

function MetricRow({
  label,
  metric,
  measurement,
  format,
}: {
  label: string
  metric: IntegrityMetric
  measurement: string
  format: (metric: IntegrityMetric) => string
}) {
  return (
    <div className="flex items-center justify-between gap-3 py-2">
      <div className="flex items-center gap-1.5">
        <span className="text-sm text-muted-foreground">{label}</span>
        <Tooltip>
          <TooltipTrigger asChild>
            <button
              type="button"
              aria-label={`How ${label} is measured`}
              className="text-muted-foreground/70 transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <Info className="size-3.5" />
            </button>
          </TooltipTrigger>
          <TooltipContent className="max-w-xs">{measurement}</TooltipContent>
        </Tooltip>
      </div>
      <div className="text-right">
        <span className="readout text-sm font-semibold tabular-nums">
          {format(metric)}
        </span>
        <span className="block text-[11px] text-muted-foreground">
          {metric.context}
        </span>
      </div>
    </div>
  )
}

export function EvidenceQualityPanel({
  integrity,
}: {
  integrity: Record<string, IntegrityMetric>
}) {
  return (
    <Panel
      title="Evidence quality"
      icon={<ShieldCheck className="size-4 text-muted-foreground" />}
      bodyClassName="divide-y py-1"
    >
      <MetricRow
        label="Datasets with checksums"
        metric={integrity.checksums}
        measurement="Share of uploaded files whose SHA-256 checksum was recorded at upload. The full checksum is shown on each document page."
        format={(metric) =>
          `${metric.numerator ?? 0} / ${metric.denominator ?? 0}`
        }
      />
      <MetricRow
        label="Validated datasets"
        metric={integrity.validationRuns}
        measurement="Datasets whose latest validation run is recorded, with how many currently have errors. Re-run validation from any document page."
        format={(metric) =>
          metric.value === null ? "—" : String(metric.value)
        }
      />
      <MetricRow
        label="Findings with evidence"
        metric={integrity.provenanceCoverage}
        measurement="Share of findings that cite at least one evidence reference. A finding cannot be published without primary evidence."
        format={(metric) =>
          metric.value === null ? "—" : `${Math.round(metric.value * 100)}%`
        }
      />
    </Panel>
  )
}
