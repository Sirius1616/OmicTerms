import { Link } from "@tanstack/react-router"
import {
  Activity,
  ArrowRight,
  BadgeCheck,
  Database,
  Dna,
  ExternalLink,
  FileCheck,
  Fingerprint,
  FlaskConical,
  FolderTree,
  History,
  Link2,
  ListChecks,
  Network,
  Play,
  Scale,
  ShieldCheck,
  Sparkles,
  Upload,
} from "lucide-react"

import { Appearance } from "@/components/Common/Appearance"
import { Footer } from "@/components/Common/Footer"
import {
  BaseRain,
  LabReadout,
  ScanBeam,
} from "@/components/Common/GenomicsMotif"
import { Logo } from "@/components/Common/Logo"
import { HeroHelix } from "@/components/Dashboard/HeroHelix"
import { Button } from "@/components/ui/button"

const DEMO_URL = "https://www.loom.com/share/70930f00456d4da0a04183e5faaa8da9"
const REPO_URL = "https://github.com/Sirius1616/OmicTerms"

const WORKFLOW = [
  {
    icon: Upload,
    step: "01",
    title: "Import",
    body: "Upload VCF, BED, and expression matrices (CSV/TSV), or pull a public dataset from GEO by its GSE accession. Files land in a project, experiment, and sample hierarchy.",
  },
  {
    icon: ShieldCheck,
    step: "02",
    title: "Validate",
    body: "A deterministic validation engine checks structure and biology-aware rules, reporting rule-coded errors and warnings. Every file gets a SHA-256 checksum on arrival.",
  },
  {
    icon: Activity,
    step: "03",
    title: "Analyse",
    body: "Run differential expression (Welch t-test with Benjamini-Hochberg FDR) and PCA in the workspace, after a compatibility pre-flight confirms the data fits the method.",
  },
  {
    icon: Link2,
    step: "04",
    title: "Cite evidence",
    body: "Write findings that must cite primary evidence — a dataset, a run, a result — before they can be published. The evidence graph keeps every claim traceable.",
  },
] as const

const FEATURES = [
  {
    icon: FileCheck,
    title: "Rule-coded validation",
    body: "Invalid records are flagged with stable rule codes and severities, so a broken VCF looks broken everywhere it appears — never silently processed.",
  },
  {
    icon: Fingerprint,
    title: "Checksums and provenance",
    body: "SHA-256 checksums for files and analysis artifacts, with an append-only provenance record of what happened to your data and when.",
  },
  {
    icon: ListChecks,
    title: "Compatibility pre-flight",
    body: "Before an analysis runs, OmicTerms checks that the dataset's shape, groups, and metadata actually support the method you picked.",
  },
  {
    icon: FolderTree,
    title: "Research hierarchy",
    body: "Projects contain experiments, experiments contain samples and files — the structure of the study is part of the record, not a folder convention.",
  },
  {
    icon: Scale,
    title: "Honest statistics",
    body: "Differential expression with Welch's t-test and BH-FDR correction, PCA with explained variance, and downloadable artifacts you can verify by checksum.",
  },
  {
    icon: Network,
    title: "Evidence graph",
    body: "Projects, documents, runs, and findings connected in one graph, so any published claim can be walked back to the data behind it.",
  },
  {
    icon: Dna,
    title: "Inspect the molecule",
    body: "Consensus reconstruction applies your VCF to the reference and lets you pick any base pair: hydrogen bonds, atom lines, codon and consequence, synced across explorer, table and evidence.",
  },
  {
    icon: FlaskConical,
    title: "What-if mutation mode",
    body: "Change a base hypothetically and watch bonding, consequence and evidence update — revert in one click; your real data is never touched.",
  },
  {
    icon: Sparkles,
    title: "The Variant Wizard",
    body: "Summon the Variant Wizard. Every claim cited. No verdict invented. Sage and Skeptic argue an uncertain variant from fetched evidence only, name the gaps, and leave the decision to the human. Wizard v1 is deterministic rule-based synthesis (no LLM yet). Research annotation, never a clinical classification.",
  },
] as const

const SAMPLE_ROWS = [
  { gene: "EGFR", log2fc: "1.17", q: "1.3e-4" },
  { gene: "FOXP3", log2fc: "1.26", q: "8.9e-4" },
  { gene: "IL6", log2fc: "1.41", q: "8.9e-4" },
  { gene: "TP53", log2fc: "0.94", q: "1.1e-3" },
] as const

function ProductPreview() {
  return (
    <figure
      aria-label="Illustrative preview of the OmicTerms workspace with sample data"
      className="relative overflow-hidden rounded-2xl border border-border/70 bg-card/80 shadow-2xl shadow-primary/10 backdrop-blur-sm"
    >
      <div className="flex items-center gap-2 border-b border-border/60 px-4 py-3">
        <span
          aria-hidden="true"
          className="size-2.5 rounded-full bg-destructive/70"
        />
        <span
          aria-hidden="true"
          className="size-2.5 rounded-full bg-warning/70"
        />
        <span
          aria-hidden="true"
          className="size-2.5 rounded-full bg-valid/70"
        />
        <span className="readout ml-2 truncate text-xs text-muted-foreground">
          omicterms.online — workspace preview
        </span>
        <span className="ml-auto shrink-0 rounded-full border border-primary/30 bg-primary/10 px-2 py-0.5 text-[11px] font-medium text-primary">
          Sample data
        </span>
      </div>

      <div className="grid gap-4 p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-1.5 rounded-lg border border-border/60 bg-background/60 px-2.5 py-1.5">
            <Database aria-hidden="true" className="size-3.5 text-primary" />
            expression-matrix.csv
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-lg border border-valid/40 bg-valid/10 px-2.5 py-1.5 font-medium text-valid">
            <BadgeCheck aria-hidden="true" className="size-3.5" />
            Valid
          </span>
          <span className="readout inline-flex items-center gap-1.5 rounded-lg border border-border/60 bg-background/60 px-2.5 py-1.5 text-muted-foreground">
            <Fingerprint aria-hidden="true" className="size-3.5" />
            sha256:da939574…c9ac
          </span>
        </div>

        <div className="overflow-hidden rounded-xl border border-border/60">
          <div className="flex items-center justify-between gap-2 border-b border-border/60 bg-background/60 px-3.5 py-2.5">
            <p className="text-xs font-medium">
              Differential expression — treatment vs control
            </p>
            <span className="readout text-[11px] text-muted-foreground">
              Welch + BH-FDR
            </span>
          </div>
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-border/50 text-muted-foreground">
                <th scope="col" className="px-3.5 py-2 font-medium">
                  Gene
                </th>
                <th scope="col" className="px-3.5 py-2 font-medium">
                  log2 fold change
                </th>
                <th scope="col" className="px-3.5 py-2 font-medium">
                  q-value
                </th>
              </tr>
            </thead>
            <tbody>
              {SAMPLE_ROWS.map((row) => (
                <tr
                  key={row.gene}
                  className="border-b border-border/40 last:border-0"
                >
                  <th scope="row" className="px-3.5 py-2 font-semibold">
                    {row.gene}
                  </th>
                  <td className="readout px-3.5 py-2">{row.log2fc}</td>
                  <td className="readout px-3.5 py-2">{row.q}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div
          aria-hidden="true"
          className="flex flex-wrap items-center gap-x-2 gap-y-2 text-xs"
        >
          <span className="rounded-lg border border-omics-document/40 bg-omics-document/10 px-2.5 py-1.5 font-medium text-omics-document">
            Dataset
          </span>
          <ArrowRight className="size-3.5 text-muted-foreground" />
          <span className="rounded-lg border border-omics-analysis/40 bg-omics-analysis/10 px-2.5 py-1.5 font-medium text-omics-analysis">
            Analysis run
          </span>
          <ArrowRight className="size-3.5 text-muted-foreground" />
          <span className="rounded-lg border border-omics-finding/40 bg-omics-finding/10 px-2.5 py-1.5 font-medium text-omics-finding">
            Finding with cited evidence
          </span>
        </div>
      </div>
      <figcaption className="border-t border-border/60 px-4 py-2.5 text-xs text-muted-foreground">
        Illustrative preview with sample data — your workspace shows your own
        projects, files, and findings.
      </figcaption>
    </figure>
  )
}

export function LandingPage() {
  return (
    <div className="flex min-h-svh flex-col bg-background text-foreground">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-primary focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-primary-foreground"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-40 border-b border-border/60 bg-background/85 backdrop-blur">
        <div className="mx-auto flex h-16 w-full max-w-6xl items-center gap-3 px-4 sm:px-6">
          <Logo variant="full" className="h-7" asLink={false} />
          <nav
            aria-label="Landing page sections"
            className="ml-6 hidden items-center gap-5 text-sm text-muted-foreground md:flex"
          >
            <a
              href="#workflow"
              className="transition-colors hover:text-foreground"
            >
              Workflow
            </a>
            <a
              href="#features"
              className="transition-colors hover:text-foreground"
            >
              Features
            </a>
            <a
              href="#evidence"
              className="transition-colors hover:text-foreground"
            >
              Evidence
            </a>
            <a
              href={REPO_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 transition-colors hover:text-foreground"
            >
              GitHub
              <ExternalLink aria-hidden="true" className="size-3.5" />
            </a>
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <Appearance />
            <Button asChild variant="ghost" className="hidden sm:inline-flex">
              <Link to="/login">Sign in</Link>
            </Button>
            <Button asChild>
              <Link to="/signup">
                Get started
                <ArrowRight aria-hidden="true" />
              </Link>
            </Button>
          </div>
        </div>
      </header>

      <main id="main-content" className="flex-1">
        {/* Hero */}
        <section className="relative overflow-hidden">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-gradient-to-br from-primary/15 via-background to-background"
          />
          <ScanBeam />
          <div className="relative mx-auto grid w-full max-w-6xl items-center gap-10 px-4 pb-16 pt-14 sm:px-6 lg:grid-cols-2 lg:pb-20 lg:pt-20">
            <div className="flex flex-col items-start gap-6">
              <p className="readout text-[11px] font-medium uppercase tracking-[0.3em] text-primary">
                Provenance-first multi-omics workspace
              </p>
              <h1 className="text-4xl font-semibold leading-tight tracking-tight sm:text-5xl">
                Findings your data can stand behind.
              </h1>
              <p className="max-w-xl text-base leading-relaxed text-muted-foreground">
                OmicTerms brings genomics and multi-omics files into one
                traceable workspace: import and validate datasets, run
                differential expression and PCA, and publish findings that must
                cite their primary evidence. If a claim cannot be walked back to
                data, it does not ship. Reconstruct a sample's DNA sequence from
                its variants, inspect any base pair and its bonds, test
                hypothetical mutations, and summon The Variant Wizard to argue
                both sides of an uncertain variant — every claim cited.
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <Button asChild size="lg">
                  <Link to="/signup">
                    Get started
                    <ArrowRight aria-hidden="true" />
                  </Link>
                </Button>
                <Button asChild size="lg" variant="outline">
                  <a href={DEMO_URL} target="_blank" rel="noopener noreferrer">
                    <Play aria-hidden="true" />
                    Watch demo
                  </a>
                </Button>
                <Button asChild size="lg" variant="ghost">
                  <Link to="/login">Sign in</Link>
                </Button>
              </div>
              <p className="readout text-xs text-muted-foreground">
                VCF · BED · CSV/TSV expression matrices · GEO import by GSE
                accession
              </p>
            </div>
            <ProductPreview />
          </div>
          <BaseRain className="relative h-5 border-t border-border/40" />
        </section>

        {/* Workflow */}
        <section
          id="workflow"
          aria-labelledby="workflow-heading"
          className="scroll-mt-20"
        >
          <div className="mx-auto w-full max-w-6xl px-4 py-16 sm:px-6">
            <div className="mb-10 flex max-w-2xl flex-col gap-3">
              <p className="readout text-[11px] font-medium uppercase tracking-[0.3em] text-primary">
                Workflow
              </p>
              <h2
                id="workflow-heading"
                className="text-3xl font-semibold tracking-tight"
              >
                From raw files to cited findings
              </h2>
              <p className="text-sm leading-relaxed text-muted-foreground">
                Four steps, one record. Validation, checksums, and provenance
                are not add-ons — they happen on the way in.
              </p>
            </div>
            <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {WORKFLOW.map(({ icon: Icon, step, title, body }) => (
                <li
                  key={title}
                  className="flex flex-col gap-3 rounded-2xl border border-border/60 bg-card/70 p-5"
                >
                  <div className="flex items-center justify-between">
                    <span className="flex size-10 items-center justify-center rounded-xl border border-primary/25 bg-primary/10 text-primary">
                      <Icon aria-hidden="true" className="size-5" />
                    </span>
                    <span className="readout text-xs text-muted-foreground">
                      {step}
                    </span>
                  </div>
                  <h3 className="text-base font-semibold">{title}</h3>
                  <p className="text-sm leading-relaxed text-muted-foreground">
                    {body}
                  </p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* Features */}
        <section
          id="features"
          aria-labelledby="features-heading"
          className="scroll-mt-20 border-y border-border/60 bg-card/40"
        >
          <div className="mx-auto w-full max-w-6xl px-4 py-16 sm:px-6">
            <div className="mb-10 flex max-w-2xl flex-col gap-3">
              <p className="readout text-[11px] font-medium uppercase tracking-[0.3em] text-primary">
                Features
              </p>
              <h2
                id="features-heading"
                className="text-3xl font-semibold tracking-tight"
              >
                Built for research data integrity
              </h2>
              <p className="text-sm leading-relaxed text-muted-foreground">
                Everything below is live in the workspace today, including
                transcript consequence (Ensembl VEP),
                ClinVar/gnomAD/AlphaMissense evidence badges, and The Variant
                Wizard's cited Sage-vs-Skeptic argument. In progress: richer 3D
                visualisation, reports and export, and a full LLM explanation
                layer.
              </p>
            </div>
            <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {FEATURES.map(({ icon: Icon, title, body }) => (
                <li
                  key={title}
                  className="flex flex-col gap-3 rounded-2xl border border-border/60 bg-card p-5"
                >
                  <span className="flex size-10 items-center justify-center rounded-xl border border-primary/25 bg-primary/10 text-primary">
                    <Icon aria-hidden="true" className="size-5" />
                  </span>
                  <h3 className="text-base font-semibold">{title}</h3>
                  <p className="text-sm leading-relaxed text-muted-foreground">
                    {body}
                  </p>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Evidence differentiator */}
        <section
          id="evidence"
          aria-labelledby="evidence-heading"
          className="scroll-mt-20"
        >
          <div className="mx-auto grid w-full max-w-6xl items-center gap-10 px-4 py-16 sm:px-6 lg:grid-cols-2">
            <div className="flex flex-col items-start gap-5">
              <p className="readout text-[11px] font-medium uppercase tracking-[0.3em] text-primary">
                Why provenance-first
              </p>
              <h2
                id="evidence-heading"
                className="text-3xl font-semibold tracking-tight"
              >
                No evidence, no publication.
              </h2>
              <p className="text-sm leading-relaxed text-muted-foreground">
                Most tools stop at analysis output. OmicTerms treats the finding
                as the product — and a finding cannot be published until it
                cites primary evidence. Reviewers, collaborators, and your
                future self can trace every claim to the exact file, checksum,
                and run behind it.
              </p>
              <ul className="flex flex-col gap-3 text-sm">
                <li className="flex items-start gap-2.5">
                  <History
                    aria-hidden="true"
                    className="mt-0.5 size-4 shrink-0 text-primary"
                  />
                  <span>
                    <strong className="font-semibold">
                      Append-only provenance
                    </strong>{" "}
                    <span className="text-muted-foreground">
                      records imports, validation, runs, and edits as they
                      happen.
                    </span>
                  </span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Fingerprint
                    aria-hidden="true"
                    className="mt-0.5 size-4 shrink-0 text-primary"
                  />
                  <span>
                    <strong className="font-semibold">
                      Verifiable artifacts
                    </strong>{" "}
                    <span className="text-muted-foreground">
                      — downloadable results carry checksums, so what you share
                      is what was computed.
                    </span>
                  </span>
                </li>
                <li className="flex items-start gap-2.5">
                  <Dna
                    aria-hidden="true"
                    className="mt-0.5 size-4 shrink-0 text-primary"
                  />
                  <span>
                    <strong className="font-semibold">Open codebase</strong>{" "}
                    <span className="text-muted-foreground">
                      — FastAPI and PostgreSQL behind a React and TypeScript
                      frontend, developed in the open on GitHub.
                    </span>
                  </span>
                </li>
              </ul>
              <Button asChild variant="outline">
                <a href={REPO_URL} target="_blank" rel="noopener noreferrer">
                  View the source on GitHub
                  <ExternalLink aria-hidden="true" />
                </a>
              </Button>
            </div>
            <div className="overflow-hidden rounded-2xl border border-border/60 bg-card/70 shadow-lg shadow-primary/5">
              <div className="h-52 px-8 pt-6" aria-hidden="true">
                <HeroHelix className="h-full w-full" />
              </div>
              <div className="border-t border-border/50 px-5 py-3">
                <LabReadout />
              </div>
              <p className="readout border-t border-border/40 px-5 py-3 text-xs text-muted-foreground">
                provenance-first · reproducible by design
              </p>
            </div>
          </div>
        </section>

        {/* Final CTA */}
        <section
          aria-labelledby="cta-heading"
          className="border-t border-border/60"
        >
          <div className="mx-auto flex w-full max-w-6xl flex-col items-center gap-5 px-4 py-16 text-center sm:px-6">
            <h2
              id="cta-heading"
              className="max-w-2xl text-3xl font-semibold tracking-tight"
            >
              Start a workspace where every claim cites its evidence.
            </h2>
            <p className="max-w-xl text-sm leading-relaxed text-muted-foreground">
              Create an account, import your first dataset, and see validation
              and provenance happen on the way in — or watch the walkthrough
              first.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-3">
              <Button asChild size="lg">
                <Link to="/signup">
                  Get started
                  <ArrowRight aria-hidden="true" />
                </Link>
              </Button>
              <Button asChild size="lg" variant="outline">
                <a href={DEMO_URL} target="_blank" rel="noopener noreferrer">
                  <Play aria-hidden="true" />
                  Watch demo
                </a>
              </Button>
              <Button asChild size="lg" variant="ghost">
                <Link to="/login">Sign in</Link>
              </Button>
            </div>
          </div>
        </section>
      </main>

      <Footer />
    </div>
  )
}
