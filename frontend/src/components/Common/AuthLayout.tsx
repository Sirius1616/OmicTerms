import { Database, Dna, Fingerprint, ShieldCheck } from "lucide-react"

import { Appearance } from "@/components/Common/Appearance"
import {
  BaseRain,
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
  { icon: Database, title: "Research Data Management" },
  { icon: Dna, title: "Genomic Data Validation" },
  { icon: Fingerprint, title: "Scientific Evidence & Provenance" },
  { icon: ShieldCheck, title: "Secure Research Workspaces" },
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
            <div className="h-44 px-8 pt-5">
              <HeroHelix className="h-full w-full" />
            </div>
            <div className="border-t border-border/50 px-5 py-2.5">
              <LabReadout />
            </div>
            <BaseRain className="h-5 border-t border-border/40" />
          </div>

          <p className="readout relative z-10 text-xs text-muted-foreground">
            provenance-first · reproducible by design
          </p>
        </div>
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
        <ul className="hidden lg:grid grid-cols-4 gap-2.5">
          {CAPABILITIES.map(({ icon: Icon, title }) => (
            <li
              key={title}
              className="flex items-center gap-2 rounded-xl border border-border/50 bg-card/50 px-3 py-2.5 backdrop-blur-sm"
            >
              <span className="flex size-7 shrink-0 items-center justify-center rounded-lg border border-primary/25 bg-primary/10 text-primary">
                <Icon aria-hidden="true" className="size-3.5" />
              </span>
              <span className="text-xs font-medium leading-tight">{title}</span>
            </li>
          ))}
        </ul>
        <Footer />
      </main>
    </div>
  )
}
