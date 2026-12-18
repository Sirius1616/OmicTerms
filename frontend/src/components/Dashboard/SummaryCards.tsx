import { Link } from "@tanstack/react-router"
import {
  FileText,
  FolderKanban,
  GraduationCap,
  RotateCcw,
  ShieldCheck,
  Target,
} from "lucide-react"

import { MetricCard } from "@/components/Common/MetricCard"
import { Button } from "@/components/ui/button"
import type { DashboardFixtures } from "@/fixtures/dashboard"
import type { IntegrityMetric } from "@/hooks/useDashboardData"

interface SummaryCardsProps {
  loading: boolean
  error: boolean
  onRetry: () => void
  counts: {
    projects: number
    experiments: number
    samples: number
    documents: number
    extracting: number
    failed: number
  }
  integrity: Record<string, IntegrityMetric>
  findingsCount: number
  fixtures: DashboardFixtures | null
}

export function SummaryCards({
  loading,
  error,
  onRetry,
  counts,
  integrity,
  findingsCount,
  fixtures,
}: SummaryCardsProps) {
  if (error) {
    return (
      <div className="flex items-center justify-between rounded-xl border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm">
        <span>Could not load summary metrics.</span>
        <Button variant="outline" size="sm" onClick={onRetry}>
          <RotateCcw className="size-4" />
          Retry
        </Button>
      </div>
    )
  }

  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
      <MetricCard
        label="Active projects"
        icon={FolderKanban}
        state={loading ? "loading" : "value"}
        value={counts.projects}
        context={`${counts.experiments} experiments · ${counts.samples} samples`}
        footer={
          <Button
            variant="link"
            size="sm"
            className="h-auto p-0 text-xs"
            asChild
          >
            <Link to="/projects">View projects</Link>
          </Button>
        }
      />

      <MetricCard
        label="Data files"
        icon={FileText}
        state={loading ? "loading" : "value"}
        value={counts.documents}
        context={`${counts.extracting} extracting · ${counts.failed} failed`}
        footer={
          <Button
            variant="link"
            size="sm"
            className="h-auto p-0 text-xs"
            asChild
          >
            <Link to="/documents">Open data sources</Link>
          </Button>
        }
      />

      {fixtures ? (
        <MetricCard
          label="Data integrity"
          icon={ShieldCheck}
          state="value"
          value={`${fixtures.integrity.datasetsWithChecksums.have} / ${
            fixtures.integrity.datasetsWithChecksums.total
          }`}
          context="fixture data — checksums recorded"
        />
      ) : (
        <MetricCard
          label="Data integrity"
          icon={ShieldCheck}
          state={loading ? "loading" : "value"}
          value={`${integrity.checksums.numerator ?? 0} / ${
            integrity.checksums.denominator ?? 0
          }`}
          context={`checksums recorded · ${integrity.validationRuns.context}`}
        />
      )}

      {fixtures ? (
        <MetricCard
          label="Key findings"
          icon={Target}
          state="value"
          value={fixtures.keyFindingsCount}
          context="fixture data"
          footer={
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0 text-xs"
              asChild
            >
              <Link to="/evidence">Inspect evidence</Link>
            </Button>
          }
        />
      ) : (
        <MetricCard
          label="Key findings"
          icon={Target}
          state={loading ? "loading" : findingsCount ? "value" : "empty"}
          value={findingsCount || undefined}
          context={
            findingsCount
              ? integrity.provenanceCoverage.context
              : "No findings yet — findings link claims to their evidence."
          }
          footer={
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0 text-xs"
              asChild
            >
              <Link to="/findings">Inspect findings</Link>
            </Button>
          }
        />
      )}

      {fixtures ? (
        <MetricCard
          label="Learning progress"
          icon={GraduationCap}
          state="value"
          value={`${fixtures.academy.percent}%`}
          context={`${fixtures.academy.completedModules} of ${fixtures.academy.totalModules} modules (fixture)`}
          footer={
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0 text-xs"
              asChild
            >
              <Link to="/academy">Open Academy</Link>
            </Button>
          }
        />
      ) : (
        <MetricCard
          label="Learning progress"
          icon={GraduationCap}
          state="empty"
          context="Start the Academy path"
          footer={
            <Button
              variant="link"
              size="sm"
              className="h-auto p-0 text-xs"
              asChild
            >
              <Link to="/academy">Start learning</Link>
            </Button>
          }
        />
      )}
    </div>
  )
}
