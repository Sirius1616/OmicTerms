import { Link } from "@tanstack/react-router"
import { Network } from "lucide-react"

import { EmptyState } from "@/components/Common/EmptyState"
import { Panel } from "@/components/Common/Panel"
import { EvidenceGraph } from "@/components/Evidence/EvidenceGraph"
import { Button } from "@/components/ui/button"
import type { DashboardFixtures } from "@/fixtures/dashboard"
import { useEvidenceGraph } from "@/hooks/useEvidenceGraph"

interface EvidenceMapPanelProps {
  fixtures: DashboardFixtures | null
}

export function EvidenceMapPanel({ fixtures }: EvidenceMapPanelProps) {
  const evidence = useEvidenceGraph()
  return (
    <Panel
      title="Multi-Omics Evidence Map"
      subtitle="How your datasets, runs, and findings connect"
      icon={<Network className="size-4 text-muted-foreground" />}
      className="xl:col-span-8"
    >
      {evidence.graph ? (
        <EvidenceGraph graph={evidence.graph} notice={evidence.notice} />
      ) : fixtures ? (
        <EvidenceGraph graph={fixtures.graph} notice={fixtures.notice} />
      ) : (
        <EmptyState
          icon={Network}
          compact
          title={
            evidence.isLoading
              ? "Loading your evidence graph…"
              : evidence.isError
                ? "Could not load your evidence graph"
                : "No evidence structure yet"
          }
          body={
            evidence.isError
              ? "The graph request failed — your records are safe. Retry to load the map."
              : "Create a project and upload documents under a sample — the map is built from your real projects, samples, documents, runs, and findings."
          }
          action={
            evidence.isError ? (
              <Button size="sm" onClick={evidence.retry}>
                Retry
              </Button>
            ) : (
              <Button size="sm" asChild>
                <Link to="/documents">Go to Data Sources</Link>
              </Button>
            )
          }
        />
      )}
    </Panel>
  )
}
