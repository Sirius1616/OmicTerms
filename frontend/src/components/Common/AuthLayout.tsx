import { Database, Dna, Fingerprint, ShieldCheck } from "lucide-react"

import { Appearance } from "@/components/Common/Appearance"
import {
  BaseRain,
  FlowLane,
  HelixSpinner,
  LabReadout,
  ScanBeam,
} from "@/components/Common/GenomicsMotif"
import { Logo } from "@/components/Common/Logo"
import { HeroHelix } from "@/components/Dashboard/HeroHelix"
import { Footer } from "./Footer"

interface AuthLayoutProps {
  children: React.ReactNode
}

const CAPABILITIES = [
  {
    icon: Database,
    title: "Research Data Management",
    description:
      "Projects, samples, and experiments in one traceable hierarchy.",
  },
  {
    icon: Dna,
    title: "Genomic Data Validation",
    description:
      "Variant calls, coverage, and matrices checked before they enter your workspace.",
  },
  {
    icon: Fingerprint,
    title: "Scientific Evidence & Provenance",
    description:
      "Every result keeps its sources, artifacts, and analysis history.",
  },
  {
    icon: ShieldCheck,
    title: "Secure Research Workspaces",
    description: "Role-scoped access with auditable data handling.",
  },
] as const

export function AuthLayout({ children }: AuthLayoutProps) {
  return (
    <div className="grid min-h-svh lg:grid-cols-2">
      <aside className="relative hidden overflow-hidden border-r border-border bg-gradient-to-br from-primary/15 via-card to-card lg:flex lg:flex-col lg:justify-between lg:p-12">
        <ScanBeam />
        <HelixSpinner className="pointer-events-none absolute -right-10 top-10 h-44 w-44 opacity-40" />

        <div className="relative z-10">
          <Logo variant="full" className="h-8" asLink={false} />
        </div>

        <div className="relative z-10 flex max-w-lg flex-col gap-6">
          <div className="flex flex-col gap-3">
            <p className="readout text-[11px] font-medium uppercase tracking-[0.3em] text-primary">
              Genomics &amp; Multi-Omics Research Platform
            </p>
            <p className="text-3xl font-semibold leading-tight tracking-tight text-foreground">
              Bring clarity, integrity, and traceability to scientific research
              data.
            </p>
            <p className="text-sm leading-relaxed text-muted-foreground">
              Organize research projects, validate genomic datasets, manage
              scientific evidence, and maintain traceable records throughout
              your research workflow.
            </p>
          </div>

          <div className="overflow-hidden rounded-2xl border border-border/60 bg-card/70 shadow-lg shadow-primary/5 backdrop-blur-sm">
            <div className="h-36 px-8 pt-5">
              <HeroHelix className="h-full w-full" />
            </div>
            <div className="border-t border-border/50 px-5 py-2.5">
              <LabReadout />
            </div>
            <BaseRain className="h-5 border-t border-border/40" />
          </div>

          <ul className="grid grid-cols-2 gap-3">
            {CAPABILITIES.map(({ icon: Icon, title, description }) => (
              <li
                key={title}
                className="flex flex-col gap-1.5 rounded-xl border border-border/50 bg-card/50 p-3.5 backdrop-blur-sm"
              >
                <span className="flex size-8 items-center justify-center rounded-lg border border-primary/25 bg-primary/10 text-primary">
                  <Icon aria-hidden="true" className="size-4" />
                </span>
                <span className="text-sm font-medium leading-snug">
                  {title}
                </span>
                <span className="text-xs leading-relaxed text-muted-foreground">
                  {description}
                </span>
              </li>
            ))}
          </ul>

          <FlowLane className="hidden h-6 xl:block" />
        </div>

        <p className="readout relative z-10 text-xs text-muted-foreground">
          provenance-first · reproducible by design
        </p>
      </aside>

      <main className="flex flex-col gap-4 p-6 md:p-10">
        <div className="flex items-center justify-between">
          <Logo variant="full" className="h-6 lg:hidden" asLink={false} />
          <div className="flex flex-1 justify-end">
            <Appearance />
          </div>
        </div>
        <div className="flex flex-1 items-center justify-center">
          <div className="w-full max-w-sm rounded-2xl border border-border/60 bg-card/80 p-8 shadow-xl shadow-primary/5 backdrop-blur-sm">
            {children}
          </div>
        </div>
        <Footer />
      </main>
    </div>
  )
}
