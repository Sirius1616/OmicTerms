import type { AnnotationResult } from "@/components/Documents/ConsequencePanel"
import type { EvidenceResult } from "@/components/Documents/EvidencePanel"
import type { LiteratureResult } from "@/components/Documents/LiteraturePanel"
import type { ProteinResult } from "@/components/Documents/ProteinPanel"
import type { TranscriptomicsResult } from "@/components/Documents/TranscriptomicsPanel"
import type { AppliedVariant } from "@/services/consensus"

/** The Variant Wizard v1 (issue 137): deterministic rule-based
 * adversarial argument synthesis. Sage argues for functional impact,
 * Skeptic argues against / attacks weak claims. Every bullet cites the
 * source evidence item it came from; gaps are named; no verdict, no
 * classification, no confidence percentage is ever produced.
 * No LLM is involved in v1 — AI infra stories are still open. */

function formatAf(af: number | null | undefined): string {
  if (af === null || af === undefined) return "—"
  if (af === 0) return "0 (observed, AC 0)"
  return af < 0.001 ? af.toExponential(2) : af.toFixed(4)
}

export type WizardBullet = {
  text: string
  source: string
}

export type WizardArgument = {
  sage: WizardBullet[]
  skeptic: WizardBullet[]
  gaps: WizardBullet[]
  nextSteps: string[]
}

const CODING_IMPACT = new Set([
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

function maxAf(evidence: EvidenceResult): number | null {
  const afs = [evidence.gnomad.genome?.af, evidence.gnomad.exome?.af].filter(
    (af): af is number => af !== null && af !== undefined,
  )
  return afs.length ? Math.max(...afs) : null
}

export function buildWizardArgument(
  variant: AppliedVariant,
  annotation: AnnotationResult | null,
  evidence: EvidenceResult | null,
  protein?: ProteinResult | null,
  transcriptomics?: TranscriptomicsResult | null,
  literature?: LiteratureResult | null,
): WizardArgument {
  const sage: WizardBullet[] = []
  const skeptic: WizardBullet[] = []
  const gaps: WizardBullet[] = []
  const nextSteps: string[] = []

  // --- Consequence (Ensembl VEP) ---
  const terms = annotation?.consequence_terms ?? []
  const missense = terms.includes("missense_variant")
  if (annotation?.status !== "ok") {
    gaps.push({
      text: "No transcript consequence available — Ensembl VEP returned nothing usable for this variant, so coding impact is unassessed here.",
      source: "Ensembl VEP",
    })
    nextSteps.push(
      "Re-run annotation when Ensembl VEP is reachable, or annotate offline with a pinned VEP cache.",
    )
  } else if (terms.some((t) => CODING_IMPACT.has(t))) {
    sage.push({
      text: `Coding consequence ${terms.join(", ")}${annotation.hgvsp ? ` (${annotation.hgvsp.split(":").pop()})` : ""} in ${annotation.gene_symbol ?? "the annotated gene"}${annotation.mane_select ? `, MANE Select ${annotation.mane_select}` : ""} — the protein sequence is altered.`,
      source: "Ensembl VEP",
    })
    if (annotation.impact === "HIGH" || annotation.impact === "MODERATE") {
      sage.push({
        text: `VEP impact rated ${annotation.impact}.`,
        source: "Ensembl VEP",
      })
    }
  } else {
    skeptic.push({
      text: `Consequence is ${terms.join(", ") || "non-coding"} — no amino-acid change is claimed for this allele on the annotated transcript.`,
      source: "Ensembl VEP",
    })
    if (annotation.impact === "LOW" || annotation.impact === "MODIFIER") {
      skeptic.push({
        text: `VEP impact rated ${annotation.impact}, the lowest impact tiers.`,
        source: "Ensembl VEP",
      })
    }
  }

  // --- ClinVar ---
  const clinvar = evidence?.clinvar
  if (!evidence || !clinvar || clinvar.status === "unavailable") {
    gaps.push({
      text: "ClinVar evidence unavailable in this fetch — clinical assertions are unassessed, not absent.",
      source: "ClinVar",
    })
    nextSteps.push("Retry the ClinVar lookup when NCBI E-utilities responds.")
  } else if (clinvar.status === "not_observed") {
    gaps.push({
      text: `No ClinVar record for this exact allele${clinvar.other_alleles_at_position ? ` (${clinvar.other_alleles_at_position} other allele(s) at this position are not this variant and were not borrowed)` : ""}.`,
      source: "ClinVar",
    })
    nextSteps.push(
      "Check literature (PubMed/LitVar) for this exact allele; consider submitting the variant to ClinVar if it is novel.",
    )
  } else if (clinvar.status === "ok") {
    const classification = clinvar.classification ?? ""
    const lower = classification.toLowerCase()
    const stars = clinvar.review_stars
    const detail = `${classification}${stars !== null && stars !== undefined ? `, ${stars}★ review` : ""}${clinvar.review_status ? ` (${clinvar.review_status})` : ""}${clinvar.conditions?.length ? ` for ${clinvar.conditions.join("; ")}` : ""}`
    if (lower.includes("conflicting")) {
      skeptic.push({
        text: `ClinVar submitters conflict: ${detail}. The disagreement itself is the finding — no side is picked here.`,
        source: "ClinVar",
      })
      gaps.push({
        text: "Conflicting ClinVar assertions are unresolved in this workspace.",
        source: "ClinVar",
      })
      nextSteps.push(
        "Read the individual ClinVar submissions and their evidence summaries to see where submitters diverge.",
      )
    } else if (lower.includes("pathogenic")) {
      sage.push({
        text: `ClinVar assertion: ${detail}.`,
        source: "ClinVar",
      })
      if (stars !== null && stars !== undefined && stars >= 2) {
        sage.push({
          text: `Review strength is ${stars}★ — above single-submitter level.`,
          source: "ClinVar",
        })
      } else {
        skeptic.push({
          text: "ClinVar review strength is low (single submitter / no assertion criteria shown) — treat the assertion as preliminary.",
          source: "ClinVar",
        })
      }
    } else if (lower.includes("benign")) {
      skeptic.push({
        text: `ClinVar assertion: ${detail}.`,
        source: "ClinVar",
      })
    } else {
      gaps.push({
        text: `ClinVar records this allele as "${classification || "unclassified"}" — uncertainty is the current state of knowledge, not evidence either way.`,
        source: "ClinVar",
      })
      nextSteps.push(
        "Look for functional assay data or segregation evidence that could move this allele out of uncertain significance.",
      )
    }
    if (clinvar.conflicting && !lower.includes("conflicting")) {
      skeptic.push({
        text: "ClinVar flags conflicting interpretations among submitters — see the source record.",
        source: "ClinVar",
      })
    }
  }

  // --- gnomAD ---
  const gnomad = evidence?.gnomad
  if (!evidence || !gnomad || gnomad.status === "unavailable") {
    gaps.push({
      text: "gnomAD evidence unavailable in this fetch — population frequency is unassessed, not zero.",
      source: "gnomAD",
    })
    nextSteps.push("Retry the gnomAD lookup when the API responds.")
  } else if (gnomad.status === "not_observed") {
    gaps.push({
      text: "Not observed in gnomAD (this is absence of observation, not AF 0) — rarity is consistent with, but does not prove, impact.",
      source: "gnomAD",
    })
  } else if (gnomad.status === "ok") {
    const af = maxAf(evidence)
    if (af !== null && af < 0.0001) {
      sage.push({
        text: `Very rare in gnomAD: genome AF ${formatAf(gnomad.genome?.af)}, exome AF ${formatAf(gnomad.exome?.af)} — far below common-polymorphism frequency.`,
        source: "gnomAD",
      })
    } else if (af !== null && af >= 0.01) {
      skeptic.push({
        text: `Common in gnomAD (max AF ${formatAf(af)}) — a variant this frequent in the general population is unlikely to drive a rare severe phenotype on its own.`,
        source: "gnomAD",
      })
    } else if (af !== null) {
      skeptic.push({
        text: `Observed in gnomAD at AF ${formatAf(af)} — not vanishingly rare; frequency alone neither convicts nor clears it.`,
        source: "gnomAD",
      })
    }
  }

  // --- AlphaMissense ---
  const am = annotation?.alphamissense
  if (am && am.am_pathogenicity !== undefined) {
    const score = am.am_pathogenicity.toFixed(3)
    if (am.am_class === "likely_pathogenic") {
      sage.push({
        text: `AlphaMissense ${score} likely_pathogenic — computational prediction supports impact.`,
        source: "AlphaMissense",
      })
      skeptic.push({
        text: "AlphaMissense is a computational prediction, not functional proof — it cannot carry the argument alone.",
        source: "AlphaMissense",
      })
    } else if (am.am_class === "likely_benign") {
      skeptic.push({
        text: `AlphaMissense ${score} likely_benign — computational prediction argues against impact.`,
        source: "AlphaMissense",
      })
    } else {
      gaps.push({
        text: `AlphaMissense ${score} is in the ambiguous zone — the model does not resolve this residue change.`,
        source: "AlphaMissense",
      })
    }
  } else if (missense) {
    gaps.push({
      text: "Missense variant with no AlphaMissense score returned — computational prediction is missing, not neutral.",
      source: "AlphaMissense",
    })
  } else if (annotation?.status === "ok") {
    gaps.push({
      text: "AlphaMissense not applicable (not a missense variant) — no computational missense prediction exists for this allele.",
      source: "AlphaMissense",
    })
  }

  // --- Predictor panel (Story 67-B): individual scores, no combined ---
  const predictors = annotation?.predictors
  if (predictors) {
    const cadd = predictors.cadd
    if (
      cadd.status === "ok" &&
      cadd.phred !== null &&
      cadd.phred !== undefined
    ) {
      const bullet = {
        text: `CADD PHRED ${cadd.phred.toFixed(1)} — ${cadd.direction.replace(/_/g, " ")} computational evidence (non-commercial via Ensembl VEP).`,
        source: "CADD",
      }
      if (cadd.direction === "deleterious_direction") sage.push(bullet)
      else if (cadd.direction === "benign_direction") skeptic.push(bullet)
      else gaps.push(bullet)
    }
    const revel = predictors.revel
    if (
      revel.status === "ok" &&
      revel.score !== null &&
      revel.score !== undefined
    ) {
      const bullet = {
        text: `REVEL ${revel.score.toFixed(3)} — ${revel.direction.replace(/_/g, " ")} computational evidence for this missense change.`,
        source: "REVEL",
      }
      if (revel.direction === "deleterious_direction") sage.push(bullet)
      else skeptic.push(bullet)
    }
    const splice = predictors.spliceai
    if (
      splice.status === "ok" &&
      splice.max_delta !== null &&
      splice.max_delta !== undefined
    ) {
      const bullet = {
        text: `SpliceAI max Δ ${splice.max_delta.toFixed(2)} — ${splice.direction.replace(/_/g, " ")} (heuristic splice prediction, not measured splicing).`,
        source: "SpliceAI",
      }
      if (splice.direction === "splice_direction") sage.push(bullet)
      else if (splice.direction === "no_splice_direction") skeptic.push(bullet)
      else gaps.push(bullet)
    }
    if (!predictors.agreement.concordant) {
      skeptic.push({
        text: `Predictors disagree: ${predictors.agreement.deleterious_direction} deleterious-direction vs ${predictors.agreement.benign_direction} benign-direction. The disagreement is reported, never averaged into a combined score.`,
        source: "Predictor panel",
      })
    }
    gaps.push({
      text: "ESM predictor unavailable — no open per-variant API; its absence is a gap, not a neutral score.",
      source: "ESM",
    })
  }

  // --- Protein domain/structure (Story 67-C) ---
  if (protein && protein.status === "ok") {
    const features = protein.uniprot?.features ?? []
    for (const f of features) {
      sage.push({
        text: `Residue ${protein.residue} lies in UniProt ${f.type} ${f.start}–${f.end}${f.description ? ` (${f.description})` : ""} of ${protein.uniprot_accession} — an annotated functional region, so a residue change here has a plausible mechanism to test.`,
        source: "UniProt",
      })
    }
    if (protein.uniprot?.status === "ok" && features.length === 0) {
      skeptic.push({
        text: `No annotated UniProt domain, site, or modification overlaps residue ${protein.residue} in ${protein.uniprot_accession} — domain context does not support impact here.`,
        source: "UniProt",
      })
    }
    const plddt = protein.alphafold?.residue_plddt
    if (
      protein.alphafold?.status === "ok" &&
      plddt !== null &&
      plddt !== undefined &&
      plddt < 70
    ) {
      skeptic.push({
        text: `AlphaFold pLDDT at residue ${protein.residue} is ${plddt.toFixed(1)} (${(protein.alphafold.residue_plddt_band ?? "low").replace(/_/g, " ")}) — predicted structure around this residue is low-confidence, so structural arguments are weak here.`,
        source: "AlphaFold DB",
      })
    }
  } else if (protein && protein.status === "unavailable" && missense) {
    gaps.push({
      text: "Protein domain/structure evidence unavailable in this fetch — UniProt/AlphaFold context is unassessed, not absent.",
      source: "UniProt / AlphaFold DB",
    })
  }
  // not_applicable (non-missense): no bullet — no protein claim exists.

  // --- Transcriptomics (Story 67-D): context only, never impact ---
  if (transcriptomics && transcriptomics.status === "ok") {
    const gtex = transcriptomics.gtex
    if (gtex?.status === "ok") {
      const top = gtex.top_tissues?.[0]
      skeptic.push({
        text: `${transcriptomics.gene_symbol} is expressed across ${gtex.tissue_count} GTEx tissues (median ${gtex.min_median_tpm?.toFixed(1)}–${gtex.max_median_tpm?.toFixed(1)} TPM${top ? `, highest ${top.tissue}` : ""}) — gene expression context only; expression alone does not establish that this variant has impact, and no relevant-tissue claim is made without phenotype context.`,
        source: "GTEx",
      })
    } else if (gtex?.status === "unavailable" || gtex?.status === "refused") {
      gaps.push({
        text: `GTEx expression context ${gtex.status} for ${transcriptomics.gene_symbol} — tissue expression is unassessed, not absent.`,
        source: "GTEx",
      })
    } else if (gtex?.status === "not_observed") {
      gaps.push({
        text: `No GTEx median expression rows for ${transcriptomics.gene_symbol} — absence is reported, not zero-filled.`,
        source: "GTEx",
      })
    }
    const own = transcriptomics.own_rnaseq
    if (own?.status !== "ok") {
      gaps.push({
        text: "No own RNA-seq gene row linked in this project — sample-level expression of this gene is unmeasured here.",
        source: "Own RNA-seq",
      })
    }
    gaps.push({
      text: "No measured splicing evidence — gene-level expression cannot measure splicing and no junction-level data is held; SpliceAI remains a prediction.",
      source: "Transcriptomics",
    })
  }

  // --- Literature (Story 67-E): presence is context, never impact ---
  if (literature && literature.status === "ok") {
    const litvar = literature.litvar
    const pubmed = literature.pubmed_exact
    if (litvar?.status === "ok" || pubmed?.status === "ok") {
      skeptic.push({
        text: `Exact-variant literature exists (${litvar?.status === "ok" ? `LitVar ${litvar.rsid ?? ""} lists ${litvar.pmids_count?.toLocaleString()} papers` : "no exact LitVar record"}${pubmed?.status === "ok" ? `; PubMed title/abstract exact-term count ${pubmed.count?.toLocaleString()}` : ""}) — presence is context only: papers were listed, not read, so no functional claim is taken from them here.`,
        source: "LitVar / PubMed",
      })
      gaps.push({
        text: "Papers not read or summarised — AI summarisation and claim extraction remain gated by AI-infra stories #58/#62/#63, so literature findings are unassessed, not absent.",
        source: "Literature (67-E gate)",
      })
      nextSteps.push(
        "Read the exact-variant papers listed in the Literature panel (start with functional assays) before treating literature as evidence either way.",
      )
    } else if (
      litvar?.status === "not_observed" ||
      litvar?.status === "not_applicable" ||
      pubmed?.status === "not_observed"
    ) {
      gaps.push({
        text: "No exact-variant literature found in LitVar/PubMed for this allele — gene-level papers were not borrowed as variant evidence.",
        source: "LitVar / PubMed",
      })
    } else {
      gaps.push({
        text: "Literature lookup unavailable in this fetch — published evidence is unassessed, not absent.",
        source: "LitVar / PubMed",
      })
    }
  }

  // --- Sample / workspace context (always honest caveats) ---
  if (variant.genotype_class === "het") {
    skeptic.push({
      text: "Observed heterozygous in this sample; this workspace holds no phenotype, segregation, or family data to test co-inheritance.",
      source: "Run artifact",
    })
  }
  gaps.push({
    text: "No functional assay data in this workspace — nothing here measures what the variant does in a cell.",
    source: "Workspace",
  })
  gaps.push({
    text: "No segregation or phenotype data in this workspace — inheritance evidence is out of scope for this panel.",
    source: "Workspace",
  })
  if (missense) {
    nextSteps.push(
      "Seek functional evidence: published assays for this residue, or a targeted experiment (e.g. saturation mutagenesis / reporter assay) if the gene warrants it.",
    )
  }
  if (sage.length === 0) {
    nextSteps.push(
      "Evidence is sparse: prioritise literature search and population/clinical database re-checks before investing in functional work.",
    )
  }

  return { sage, skeptic, gaps, nextSteps }
}
