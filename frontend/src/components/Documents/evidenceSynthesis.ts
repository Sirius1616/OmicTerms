import type { AnnotationResult } from "@/components/Documents/ConsequencePanel"
import type { EvidenceResult } from "@/components/Documents/EvidencePanel"
import type { LiteratureResult } from "@/components/Documents/LiteraturePanel"
import type { ProteinResult } from "@/components/Documents/ProteinPanel"
import type { TranscriptomicsResult } from "@/components/Documents/TranscriptomicsPanel"
import type { AppliedVariant } from "@/services/consensus"

/** Story 67-F: evidence synthesis — conflict & knowledge-gap engine.
 * Deterministic rule table (docs/variant-evidence.md, version below)
 * over evidence already fetched by 67-A..E. Every item is classified
 * primary | supporting | contradicting | inconclusive (FindingEvidence
 * role semantics, plus inconclusive for context/uncertainty items).
 * Conflicts are surfaced explicitly, completeness is shown per
 * category, next evidence is prioritised deterministically.
 * No confidence percentage, no combined score, no verdict, no
 * classification is ever produced. Research annotation only. */

export const SYNTHESIS_RULE_TABLE_VERSION = "67f-rules-1"

export type EvidenceCategory =
  | "consequence"
  | "population"
  | "clinical"
  | "predictors"
  | "protein"
  | "expression"
  | "literature"
  | "functional"
  | "segregation"

export type EvidenceRole =
  | "primary"
  | "supporting"
  | "contradicting"
  | "inconclusive"

export type SynthesisItem = {
  id: string
  category: EvidenceCategory
  role: EvidenceRole
  text: string
  source: string
}

export type SynthesisConflict = {
  id: string
  kind: string
  title: string
  text: string
  sources: string[]
}

export type CategoryStatus = {
  category: EvidenceCategory
  label: string
  status: "fetched" | "missing" | "unavailable" | "not_applicable"
  detail: string
  source: string
}

export type NextEvidence = {
  rank: number
  action: string
  rationale: string
  category: EvidenceCategory
}

export type EvidenceSynthesis = {
  ruleTableVersion: string
  items: SynthesisItem[]
  conflicts: SynthesisConflict[]
  completeness: CategoryStatus[]
  nextEvidence: NextEvidence[]
  counts: Record<EvidenceRole, number>
}

const CODING = new Set([
  "missense_variant",
  "stop_gained",
  "stop_lost",
  "start_lost",
  "frameshift_variant",
  "inframe_insertion",
  "inframe_deletion",
  "splice_donor_variant",
  "splice_acceptor_variant",
])

function maxAf(evidence: EvidenceResult | null): number | null {
  const afs = [evidence?.gnomad.genome?.af, evidence?.gnomad.exome?.af].filter(
    (af): af is number => af !== null && af !== undefined,
  )
  return afs.length ? Math.max(...afs) : null
}

export function buildEvidenceSynthesis(
  variant: AppliedVariant,
  annotation: AnnotationResult | null,
  evidence: EvidenceResult | null,
  protein?: ProteinResult | null,
  transcriptomics?: TranscriptomicsResult | null,
  literature?: LiteratureResult | null,
): EvidenceSynthesis {
  const items: SynthesisItem[] = []
  const conflicts: SynthesisConflict[] = []
  const completeness: CategoryStatus[] = []
  const add = (item: SynthesisItem) => items.push(item)
  const conflict = (c: SynthesisConflict) => conflicts.push(c)

  const terms = annotation?.consequence_terms ?? []
  const coding = terms.some((t) => CODING.has(t))
  const missense = terms.includes("missense_variant")
  const clinvar = evidence?.clinvar
  const classification = (clinvar?.classification ?? "").toLowerCase()
  const clinvarPathogenic =
    clinvar?.status === "ok" &&
    classification.includes("pathogenic") &&
    !classification.includes("conflicting")
  const clinvarBenign =
    clinvar?.status === "ok" && classification.includes("benign")
  const af = maxAf(evidence)
  const predictors = annotation?.predictors
  const deleterious = predictors?.agreement.deleterious_direction ?? 0
  const benignDir = predictors?.agreement.benign_direction ?? 0
  const features = protein?.uniprot?.features ?? []
  const litPresent =
    literature?.status === "ok" &&
    (literature.litvar?.status === "ok" ||
      literature.pubmed_exact?.status === "ok")
  const litAbsent =
    literature?.status === "ok" &&
    !litPresent &&
    (literature.litvar?.status === "not_observed" ||
      literature.pubmed_exact?.status === "not_observed")

  // --- Consequence ---
  if (annotation?.status === "ok") {
    completeness.push({
      category: "consequence",
      label: "Consequence",
      status: "fetched",
      detail: `${terms.join(", ") || "annotated"}${annotation.impact ? ` · impact ${annotation.impact}` : ""}${annotation.mane_select ? ` · MANE ${annotation.mane_select}` : ""}`,
      source: "Ensembl VEP",
    })
    add({
      id: "consequence",
      category: "consequence",
      role: coding ? "primary" : "contradicting",
      text: coding
        ? `Coding consequence ${terms.join(", ")}${annotation.hgvsp ? ` (${annotation.hgvsp.split(":").pop()})` : ""} — protein sequence altered.`
        : `Non-coding consequence ${terms.join(", ") || "—"} — no amino-acid change claimed on the annotated transcript.`,
      source: "Ensembl VEP",
    })
  } else {
    completeness.push({
      category: "consequence",
      label: "Consequence",
      status: "unavailable",
      detail: "VEP returned nothing usable — coding impact unassessed.",
      source: "Ensembl VEP",
    })
  }

  // --- Population ---
  const gnomad = evidence?.gnomad
  if (gnomad?.status === "ok" && af !== null) {
    completeness.push({
      category: "population",
      label: "Population",
      status: "fetched",
      detail: `gnomAD max AF ${af < 0.001 ? af.toExponential(2) : af.toFixed(4)}`,
      source: "gnomAD",
    })
    add({
      id: "population",
      category: "population",
      role:
        af < 0.0001
          ? "supporting"
          : af >= 0.01
            ? "contradicting"
            : "inconclusive",
      text:
        af < 0.0001
          ? "Very rare in gnomAD — consistent with, not proof of, impact."
          : af >= 0.01
            ? "Common in gnomAD (AF ≥ 1%) — argues against a rare severe phenotype driven by this allele alone."
            : "Observed in gnomAD at intermediate frequency — neither convicts nor clears.",
      source: "gnomAD",
    })
  } else if (gnomad?.status === "not_observed") {
    completeness.push({
      category: "population",
      label: "Population",
      status: "missing",
      detail: "Not observed in gnomAD (absence, not AF 0).",
      source: "gnomAD",
    })
    add({
      id: "population",
      category: "population",
      role: "inconclusive",
      text: "Not observed in gnomAD — absence of observation, not AF 0.",
      source: "gnomAD",
    })
  } else {
    completeness.push({
      category: "population",
      label: "Population",
      status: "unavailable",
      detail: "gnomAD lookup unavailable — frequency unassessed, not zero.",
      source: "gnomAD",
    })
  }

  // --- Clinical ---
  if (clinvar?.status === "ok") {
    completeness.push({
      category: "clinical",
      label: "Clinical",
      status: "fetched",
      detail: `${clinvar.classification ?? "record"}${clinvar.review_stars != null ? ` · ${clinvar.review_stars}★` : ""}`,
      source: "ClinVar",
    })
    add({
      id: "clinical",
      category: "clinical",
      role: clinvarPathogenic
        ? "primary"
        : clinvarBenign
          ? "contradicting"
          : "inconclusive",
      text: `ClinVar: ${clinvar.classification ?? "unclassified"}${clinvar.review_status ? ` (${clinvar.review_status})` : ""}.`,
      source: "ClinVar",
    })
  } else if (clinvar?.status === "not_observed") {
    completeness.push({
      category: "clinical",
      label: "Clinical",
      status: "missing",
      detail: "No ClinVar record for this exact allele.",
      source: "ClinVar",
    })
  } else {
    completeness.push({
      category: "clinical",
      label: "Clinical",
      status: "unavailable",
      detail: "ClinVar lookup unavailable — assertions unassessed, not absent.",
      source: "ClinVar",
    })
  }

  // --- Predictors ---
  if (predictors) {
    const anyOk = [
      predictors.cadd,
      predictors.revel,
      predictors.alphamissense,
      predictors.spliceai,
    ].some((p) => p.status === "ok")
    completeness.push({
      category: "predictors",
      label: "Predictors",
      status: anyOk ? "fetched" : "missing",
      detail: anyOk
        ? `${deleterious} deleterious-direction · ${benignDir} benign-direction · ${predictors.agreement.indeterminate} indeterminate (ESM unavailable)`
        : "No predictor score returned (ESM unavailable).",
      source: "CADD / REVEL / AlphaMissense / SpliceAI",
    })
    if (anyOk) {
      add({
        id: "predictors",
        category: "predictors",
        role:
          deleterious > 0 && benignDir === 0
            ? "supporting"
            : benignDir > 0 && deleterious === 0
              ? "contradicting"
              : "inconclusive",
        text: `Computational predictors: ${deleterious} deleterious-direction, ${benignDir} benign-direction — individual scores only, never combined; prediction is not functional proof.`,
        source: "Predictor panel",
      })
    }
  } else {
    completeness.push({
      category: "predictors",
      label: "Predictors",
      status: annotation?.status === "ok" ? "missing" : "unavailable",
      detail: "Predictor panel not returned with this annotation.",
      source: "Predictor panel",
    })
  }

  // --- Protein ---
  if (protein?.status === "ok") {
    completeness.push({
      category: "protein",
      label: "Protein",
      status: "fetched",
      detail: features.length
        ? `${features.length} UniProt feature(s) overlap residue ${protein.residue}`
        : `No annotated UniProt feature overlaps residue ${protein.residue}`,
      source: "UniProt / AlphaFold DB",
    })
    add({
      id: "protein",
      category: "protein",
      role: features.length ? "supporting" : "contradicting",
      text: features.length
        ? `Residue ${protein.residue} in ${features.map((f) => `${f.type} ${f.start}–${f.end}`).join("; ")} — plausible mechanism to test.`
        : `No annotated domain/site overlaps residue ${protein.residue} — domain context does not support impact.`,
      source: "UniProt",
    })
  } else if (
    protein?.status === "not_applicable" ||
    (annotation?.status === "ok" && !missense)
  ) {
    completeness.push({
      category: "protein",
      label: "Protein",
      status: "not_applicable",
      detail: "Not a missense variant — no residue-level protein claim exists.",
      source: "UniProt / AlphaFold DB",
    })
  } else {
    completeness.push({
      category: "protein",
      label: "Protein",
      status: "unavailable",
      detail: "UniProt/AlphaFold context unavailable — unassessed, not absent.",
      source: "UniProt / AlphaFold DB",
    })
  }

  // --- Expression ---
  const gtex = transcriptomics?.gtex
  if (transcriptomics?.status === "ok" && gtex?.status === "ok") {
    completeness.push({
      category: "expression",
      label: "Expression",
      status: "fetched",
      detail: `${transcriptomics.gene_symbol} expressed in ${gtex.tissue_count} GTEx tissues (context only)`,
      source: "GTEx / own RNA-seq",
    })
    add({
      id: "expression",
      category: "expression",
      role: "inconclusive",
      text: "Gene expression context fetched — expression alone does not establish variant impact; no measured splicing evidence.",
      source: "GTEx",
    })
  } else if (transcriptomics?.status === "not_applicable") {
    completeness.push({
      category: "expression",
      label: "Expression",
      status: "not_applicable",
      detail: "No annotated gene for expression context.",
      source: "GTEx / own RNA-seq",
    })
  } else if (gtex?.status === "not_observed") {
    completeness.push({
      category: "expression",
      label: "Expression",
      status: "missing",
      detail: "No GTEx rows for this gene — absence reported, not zero-filled.",
      source: "GTEx / own RNA-seq",
    })
  } else {
    completeness.push({
      category: "expression",
      label: "Expression",
      status: "unavailable",
      detail:
        "Expression context unavailable/refused — unassessed, not absent.",
      source: "GTEx / own RNA-seq",
    })
  }

  // --- Literature ---
  if (litPresent) {
    completeness.push({
      category: "literature",
      label: "Literature",
      status: "fetched",
      detail: "Exact-variant papers listed (not read/summarised — AI gate).",
      source: "LitVar / PubMed",
    })
    add({
      id: "literature",
      category: "literature",
      role: "inconclusive",
      text: "Exact-variant literature exists — presence is context only; papers listed, not read, so no claim is taken from them.",
      source: "LitVar / PubMed",
    })
  } else if (litAbsent) {
    completeness.push({
      category: "literature",
      label: "Literature",
      status: "missing",
      detail:
        "No exact-variant literature in LitVar/PubMed; gene-level papers not borrowed.",
      source: "LitVar / PubMed",
    })
  } else {
    completeness.push({
      category: "literature",
      label: "Literature",
      status: "unavailable",
      detail: "Literature lookup unavailable — published evidence unassessed.",
      source: "LitVar / PubMed",
    })
  }

  // --- Functional / segregation: never held in this workspace ---
  completeness.push({
    category: "functional",
    label: "Functional",
    status: "missing",
    detail: "No functional assay data in this workspace.",
    source: "Workspace",
  })
  completeness.push({
    category: "segregation",
    label: "Segregation",
    status: "missing",
    detail: `No phenotype/segregation data held${variant.genotype_class === "het" ? " (observed het)" : ""}.`,
    source: "Workspace",
  })

  // ================= Conflicts (explicit, deterministic) =================
  if (
    clinvar?.status === "ok" &&
    (classification.includes("conflicting") || clinvar.conflicting)
  ) {
    conflict({
      id: "clinvar-conflicting",
      kind: "clinvar_conflicting",
      title: "ClinVar submitters conflict",
      text: `ClinVar records conflicting interpretations (${clinvar.classification ?? "flagged conflicting"}) — the disagreement itself is the finding; no side is picked here.`,
      sources: ["ClinVar"],
    })
  }
  if (predictors && deleterious > 0 && benignDir > 0) {
    conflict({
      id: "predictor-discordance",
      kind: "predictor_discordance",
      title: "Predictors disagree",
      text: `${deleterious} deleterious-direction vs ${benignDir} benign-direction computational predictions — reported side by side, never averaged into a combined score.`,
      sources: ["CADD", "REVEL", "AlphaMissense"],
    })
  }
  if (clinvarPathogenic && af !== null && af >= 0.01) {
    conflict({
      id: "frequency-vs-pathogenic",
      kind: "frequency_vs_pathogenic",
      title: "Common frequency vs pathogenic assertion",
      text: `ClinVar asserts pathogenicity while gnomAD AF is ≥ 1% (${af.toFixed(4)}) — frequency and clinical assertion pull in opposite directions; founder/recessive/low-penetrance explanations would need evidence, not assumption.`,
      sources: ["ClinVar", "gnomAD"],
    })
  }
  if (clinvarBenign && af !== null && af < 0.0001 && coding) {
    conflict({
      id: "rarity-vs-benign",
      kind: "rarity_vs_benign",
      title: "Very rare coding allele vs benign assertion",
      text: "ClinVar asserts benign while this coding allele is very rare in gnomAD — rarity does not refute benignity, but the pairing warrants reading the benign submission's evidence.",
      sources: ["ClinVar", "gnomAD", "Ensembl VEP"],
    })
  }
  if (clinvarBenign && features.length > 0) {
    conflict({
      id: "domain-vs-benign",
      kind: "domain_vs_benign",
      title: "Functional domain vs benign assertion",
      text: `Residue lies in ${features.map((f) => `${f.type} ${f.start}–${f.end}`).join("; ")} yet ClinVar asserts benign — domain location alone does not override the assertion, and the assertion does not erase the mechanism question.`,
      sources: ["UniProt", "ClinVar"],
    })
  }
  if (clinvarPathogenic && litAbsent) {
    conflict({
      id: "literature-absence-vs-pathogenic",
      kind: "literature_absence_vs_pathogenic",
      title: "Pathogenic assertion without exact-variant literature",
      text: "ClinVar asserts pathogenicity but no exact-variant literature was found in LitVar/PubMed — the assertion's underlying evidence is not visible in the published record retrieved here.",
      sources: ["ClinVar", "LitVar / PubMed"],
    })
  }
  if (clinvarPathogenic && annotation?.status === "ok" && !coding) {
    conflict({
      id: "consequence-vs-clinical",
      kind: "consequence_vs_clinical",
      title: "Non-coding consequence vs pathogenic assertion",
      text: `VEP consequence is ${terms.join(", ") || "non-coding"} on the annotated transcript while ClinVar asserts pathogenicity — transcript choice or a non-coding mechanism must explain the pairing; neither is assumed here.`,
      sources: ["Ensembl VEP", "ClinVar"],
    })
  }
  if (clinvarBenign && annotation?.impact === "HIGH") {
    conflict({
      id: "consequence-vs-clinical-benign",
      kind: "consequence_vs_clinical",
      title: "HIGH-impact consequence vs benign assertion",
      text: `VEP rates impact HIGH (${terms.join(", ")}) while ClinVar asserts benign — loss-of-function tolerance, transcript rescue, or annotation choice would need evidence.`,
      sources: ["Ensembl VEP", "ClinVar"],
    })
  }
  if (clinvarPathogenic && benignDir > 0 && deleterious === 0) {
    conflict({
      id: "predictors-vs-clinical",
      kind: "predictors_vs_clinical",
      title: "Benign-direction predictors vs pathogenic assertion",
      text: "All directional computational predictions lean benign while ClinVar asserts pathogenicity — prediction does not override clinical assertion, and the tension is named rather than resolved.",
      sources: ["Predictor panel", "ClinVar"],
    })
  }
  if (clinvarBenign && deleterious > 0 && benignDir === 0) {
    conflict({
      id: "predictors-vs-clinical-benign",
      kind: "predictors_vs_clinical",
      title: "Deleterious-direction predictors vs benign assertion",
      text: "All directional computational predictions lean deleterious while ClinVar asserts benign — prediction does not override clinical assertion, and the tension is named rather than resolved.",
      sources: ["Predictor panel", "ClinVar"],
    })
  }
  const splice = predictors?.spliceai
  if (
    splice?.status === "ok" &&
    splice.direction === "splice_direction" &&
    annotation?.status === "ok" &&
    !terms.some((t) => t.includes("splice"))
  ) {
    conflict({
      id: "splice-prediction-vs-consequence",
      kind: "splice_prediction_vs_consequence",
      title: "SpliceAI signal without splice consequence term",
      text: `SpliceAI max Δ ${splice.max_delta?.toFixed(2)} predicts a splice effect while VEP terms (${terms.join(", ")}) carry no splice term — a prediction in search of measured splicing evidence.`,
      sources: ["SpliceAI", "Ensembl VEP"],
    })
  }
  const plddt = protein?.alphafold?.residue_plddt
  if (
    features.length > 0 &&
    protein?.alphafold?.status === "ok" &&
    plddt != null &&
    plddt < 50
  ) {
    conflict({
      id: "domain-vs-structure-confidence",
      kind: "domain_vs_structure_confidence",
      title: "Domain claim on very-low-confidence structure",
      text: `UniProt feature overlap supports a mechanism, but AlphaFold pLDDT at this residue is ${plddt.toFixed(1)} (very low) — structural arguments built on this region are weak.`,
      sources: ["UniProt", "AlphaFold DB"],
    })
  }

  // ============ Deterministic next-evidence prioritisation ============
  // Rank order: resolve conflicts → retry unavailable → fill missing
  // clinical/population/literature → read literature → functional →
  // segregation. Ties broken by category order above. No scoring.
  const next: Omit<NextEvidence, "rank">[] = []
  for (const c of conflicts) {
    next.push({
      action: `Resolve conflict: ${c.title.toLowerCase()} — read the cited source records (${c.sources.join(", ")}) before adding new evidence.`,
      rationale:
        "Existing evidence disagrees; new evidence cannot adjudicate until the disagreement is understood.",
      category: "clinical",
    })
  }
  for (const cat of completeness) {
    if (cat.status === "unavailable") {
      next.push({
        action: `Retry ${cat.label.toLowerCase()} lookup (${cat.source}) — currently unassessed, not absent.`,
        rationale: "Unavailable is a fetch state, not a knowledge state.",
        category: cat.category,
      })
    }
  }
  const byCat = new Map(completeness.map((c) => [c.category, c]))
  if (byCat.get("clinical")?.status === "missing") {
    next.push({
      action:
        "Check literature for this exact allele; consider ClinVar submission if novel.",
      rationale: "No clinical assertion exists to agree or disagree with.",
      category: "clinical",
    })
  }
  if (byCat.get("literature")?.status === "fetched") {
    next.push({
      action:
        "Read the exact-variant papers (functional assays first) — listed, not yet read.",
      rationale:
        "Literature presence is context until a human reads it; AI summarisation is gated.",
      category: "literature",
    })
  }
  if (byCat.get("literature")?.status === "missing" && !clinvarPathogenic) {
    next.push({
      action:
        "Broaden literature search (synonyms, legacy numbering) before concluding absence.",
      rationale: "Exact-term absence can be a naming artefact.",
      category: "literature",
    })
  }
  next.push({
    action: missense
      ? "Seek functional evidence: published assays for this residue, or a targeted experiment if the gene warrants it."
      : "Seek functional evidence appropriate to the consequence (e.g. splicing assay for intronic alleles) before claiming mechanism.",
    rationale: "Nothing fetched measures what the variant does in a cell.",
    category: "functional",
  })
  next.push({
    action:
      "Obtain phenotype/segregation data if this allele is to be interpreted beyond research annotation.",
    rationale: "Inheritance evidence is entirely missing from this workspace.",
    category: "segregation",
  })

  const counts: Record<EvidenceRole, number> = {
    primary: 0,
    supporting: 0,
    contradicting: 0,
    inconclusive: 0,
  }
  for (const item of items) counts[item.role] += 1

  return {
    ruleTableVersion: SYNTHESIS_RULE_TABLE_VERSION,
    items,
    conflicts,
    completeness,
    nextEvidence: next.map((n, i) => ({ ...n, rank: i + 1 })),
    counts,
  }
}

/** Dossier export (67-F): JSON with full provenance. Report
 * integration (Stories 35/36/39) consumes this shape later. */
export function buildSynthesisDossier(
  variant: AppliedVariant,
  synthesis: EvidenceSynthesis,
  stamps: Record<string, unknown>,
): Record<string, unknown> {
  return {
    artifact: "variant-evidence-synthesis",
    rule_table_version: synthesis.ruleTableVersion,
    research_only: true,
    no_confidence_percentage: true,
    no_combined_score: true,
    no_verdict: true,
    variant: {
      chrom: variant.chrom,
      pos: variant.pos,
      ref: variant.ref,
      alt: variant.alt,
      genotype_class: variant.genotype_class,
    },
    counts: synthesis.counts,
    items: synthesis.items,
    conflicts: synthesis.conflicts,
    completeness: synthesis.completeness,
    next_evidence: synthesis.nextEvidence,
    source_stamps: stamps,
  }
}
