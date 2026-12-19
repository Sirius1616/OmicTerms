import { expect, test } from "@playwright/test"

import {
  buildEvidenceSynthesis,
  buildSynthesisDossier,
  SYNTHESIS_RULE_TABLE_VERSION,
} from "../src/components/Documents/evidenceSynthesis"

// Story 67-F: conflict/gap engine rule branches. Pure-function tests.
const variant = {
  chrom: "17",
  pos: 7675088,
  id: null,
  ref: "C",
  alt: "T",
  qual: null,
  filter: "PASS",
  gt: ["0/1"],
  line: 1,
  genotype_class: "het" as const,
}

const annotation = {
  chrom: "17",
  pos: 7675088,
  ref: "C",
  alt: "T",
  status: "ok",
  gene_symbol: "TP53",
  mane_select: "NM_000546.6",
  impact: "MODERATE",
  consequence_terms: ["missense_variant"],
  hgvsp: "ENSP00000269305.4:p.Arg175His",
  alphamissense: { am_pathogenicity: 0.9857, am_class: "likely_pathogenic" },
  predictors: {
    cadd: { status: "ok", phred: 28.4, direction: "deleterious_direction" },
    revel: { status: "ok", score: 0.932, direction: "deleterious_direction" },
    alphamissense: {
      status: "ok",
      score: 0.9857,
      class: "likely_pathogenic",
      direction: "deleterious_direction",
    },
    esm: { status: "unavailable", direction: "unavailable" },
    spliceai: {
      status: "ok",
      max_delta: 0.01,
      direction: "no_splice_direction",
    },
    agreement: {
      deleterious_direction: 3,
      benign_direction: 0,
      indeterminate: 0,
      unavailable_or_not_applicable: 1,
      concordant: true,
    },
  },
}

const evidence = {
  chrom: "17",
  pos: 7675088,
  ref: "C",
  alt: "T",
  gnomad: {
    status: "ok",
    genome: { af: 6.57e-6, ac: 1, an: 152204 },
    exome: { af: 4.1e-6, ac: 6, an: 1461858 },
  },
  clinvar: {
    status: "ok",
    classification: "Pathogenic",
    review_status: "reviewed by expert panel",
    review_stars: 3,
    conditions: ["Li-Fraumeni syndrome"],
    conflicting: false,
  },
}

const protein = {
  chrom: "17",
  pos: 7675088,
  ref: "C",
  alt: "T",
  status: "ok",
  residue: 175,
  uniprot_accession: "P04637",
  uniprot: {
    status: "ok",
    features: [{ type: "DNA binding", start: 102, end: 292 }],
  },
  alphafold: {
    status: "ok",
    residue_plddt: 96.62,
    residue_plddt_band: "very_high",
  },
}

const tx = {
  chrom: "17",
  pos: 7675088,
  ref: "C",
  alt: "T",
  status: "ok",
  gene_symbol: "TP53",
  gtex: { status: "ok", tissue_count: 54 },
  own_rnaseq: { status: "ok" },
}

const lit = {
  chrom: "17",
  pos: 7675088,
  ref: "C",
  alt: "T",
  status: "ok",
  gene_symbol: "TP53",
  litvar: { status: "ok", rsid: "rs28934578", pmids_count: 3097 },
  pubmed_exact: { status: "ok", count: 138, papers: [] },
}

test("67-F R175H: no conflicts, completeness fetched except functional/segregation", () => {
  const s = buildEvidenceSynthesis(
    variant,
    annotation,
    evidence,
    protein,
    tx,
    lit,
  )
  expect(s.conflicts).toEqual([])
  expect(s.ruleTableVersion).toBe(SYNTHESIS_RULE_TABLE_VERSION)
  const byCat = Object.fromEntries(
    s.completeness.map((c) => [c.category, c.status]),
  )
  expect(byCat).toEqual({
    consequence: "fetched",
    population: "fetched",
    clinical: "fetched",
    predictors: "fetched",
    protein: "fetched",
    expression: "fetched",
    literature: "fetched",
    functional: "missing",
    segregation: "missing",
  })
  expect(s.counts.primary).toBe(2) // consequence + clinical
  expect(s.counts.supporting).toBeGreaterThanOrEqual(3)
  // next evidence: read literature before functional before segregation
  const actions = s.nextEvidence.map((n) => n.category)
  expect(actions.indexOf("literature")).toBeLessThan(
    actions.indexOf("functional"),
  )
  expect(actions.indexOf("functional")).toBeLessThan(
    actions.indexOf("segregation"),
  )
  expect(s.nextEvidence.map((n) => n.rank)).toEqual(
    s.nextEvidence.map((_, i) => i + 1),
  )
})

test("67-F intron negative control: no conflicts, honest missing/n-a matrix", () => {
  const s = buildEvidenceSynthesis(
    { ...variant, pos: 7677200, ref: "T", alt: "G" },
    {
      ...annotation,
      pos: 7677200,
      consequence_terms: ["intron_variant"],
      impact: "MODIFIER",
      hgvsp: null,
      alphamissense: null,
      predictors: {
        ...annotation.predictors,
        cadd: { status: "ok", phred: 2.1, direction: "benign_direction" },
        revel: { status: "not_applicable", direction: "not_applicable" },
        alphamissense: {
          status: "not_applicable",
          direction: "not_applicable",
        },
        spliceai: {
          status: "ok",
          max_delta: 0.02,
          direction: "no_splice_direction",
        },
        agreement: {
          deleterious_direction: 0,
          benign_direction: 1,
          indeterminate: 0,
          unavailable_or_not_applicable: 3,
          concordant: true,
        },
      },
    },
    {
      chrom: "17",
      pos: 7677200,
      ref: "T",
      alt: "G",
      gnomad: { status: "not_observed" },
      clinvar: { status: "not_observed" },
    },
    { chrom: "17", pos: 7677200, ref: "T", alt: "G", status: "not_applicable" },
    { ...tx, pos: 7677200 },
    {
      ...lit,
      pos: 7677200,
      litvar: { status: "not_observed" },
      pubmed_exact: { status: "not_observed", count: 0, papers: [] },
    },
  )
  expect(s.conflicts).toEqual([])
  const byCat = Object.fromEntries(
    s.completeness.map((c) => [c.category, c.status]),
  )
  expect(byCat.protein).toBe("not_applicable")
  expect(byCat.clinical).toBe("missing")
  expect(byCat.population).toBe("missing")
  expect(byCat.literature).toBe("missing")
  expect(s.counts.primary).toBe(0)
})

test("67-F synthetic conflicts: each kind fires exactly once", () => {
  const kinds = (s: ReturnType<typeof buildEvidenceSynthesis>) =>
    s.conflicts.map((c) => c.kind)

  // ClinVar conflicting
  expect(
    kinds(
      buildEvidenceSynthesis(variant, annotation, {
        ...evidence,
        clinvar: {
          status: "ok",
          classification: "Conflicting interpretations of pathogenicity",
          conflicting: true,
        },
      }),
    ),
  ).toContain("clinvar_conflicting")

  // Predictor discordance
  const discordant = {
    ...annotation,
    predictors: {
      ...annotation.predictors,
      agreement: {
        deleterious_direction: 2,
        benign_direction: 1,
        indeterminate: 0,
        unavailable_or_not_applicable: 1,
        concordant: false,
      },
    },
  }
  expect(
    kinds(buildEvidenceSynthesis(variant, discordant, evidence)),
  ).toContain("predictor_discordance")

  // Frequency vs pathogenic
  expect(
    kinds(
      buildEvidenceSynthesis(variant, annotation, {
        ...evidence,
        gnomad: {
          status: "ok",
          genome: { af: 0.05, ac: 100, an: 2000 },
          exome: { af: 0.04, ac: 100, an: 2500 },
        },
      }),
    ),
  ).toContain("frequency_vs_pathogenic")

  // Domain vs benign + predictors vs benign
  const benignKinds = kinds(
    buildEvidenceSynthesis(
      variant,
      annotation,
      {
        ...evidence,
        clinvar: { status: "ok", classification: "Benign", review_stars: 2 },
        gnomad: {
          status: "ok",
          genome: { af: 0.2, ac: 100, an: 500 },
          exome: { af: 0.18, ac: 90, an: 500 },
        },
      },
      protein,
    ),
  )
  expect(benignKinds).toContain("domain_vs_benign")
  expect(benignKinds).toContain("predictors_vs_clinical")

  // Literature absence vs pathogenic
  expect(
    kinds(
      buildEvidenceSynthesis(variant, annotation, evidence, protein, tx, {
        ...lit,
        litvar: { status: "not_observed" },
        pubmed_exact: { status: "not_observed", count: 0, papers: [] },
      }),
    ),
  ).toContain("literature_absence_vs_pathogenic")

  // Non-coding vs pathogenic
  expect(
    kinds(
      buildEvidenceSynthesis(
        variant,
        {
          ...annotation,
          consequence_terms: ["intron_variant"],
          impact: "MODIFIER",
        },
        evidence,
      ),
    ),
  ).toContain("consequence_vs_clinical")

  // SpliceAI signal without splice term
  expect(
    kinds(
      buildEvidenceSynthesis(
        variant,
        {
          ...annotation,
          predictors: {
            ...annotation.predictors,
            spliceai: {
              status: "ok",
              max_delta: 0.82,
              direction: "splice_direction",
            },
          },
        },
        evidence,
      ),
    ),
  ).toContain("splice_prediction_vs_consequence")

  // Domain on very-low-confidence structure
  expect(
    kinds(
      buildEvidenceSynthesis(variant, annotation, evidence, {
        ...protein,
        alphafold: {
          status: "ok",
          residue_plddt: 41.2,
          residue_plddt_band: "very_low",
        },
      }),
    ),
  ).toContain("domain_vs_structure_confidence")
})

test("67-F unavailable sources: matrix unavailable, retry ranked before functional", () => {
  const s = buildEvidenceSynthesis(variant, null, null, null, null, null)
  const byCat = Object.fromEntries(
    s.completeness.map((c) => [c.category, c.status]),
  )
  expect(byCat.consequence).toBe("unavailable")
  expect(byCat.population).toBe("unavailable")
  expect(byCat.clinical).toBe("unavailable")
  expect(s.conflicts).toEqual([])
  const cats = s.nextEvidence.map((n) => n.category)
  expect(cats.indexOf("consequence")).toBeLessThan(cats.indexOf("functional"))
})

test("67-F dossier: provenance, rule version, no score/verdict/confidence", () => {
  const s = buildEvidenceSynthesis(
    variant,
    annotation,
    evidence,
    protein,
    tx,
    lit,
  )
  const dossier = buildSynthesisDossier(variant, s, {
    vep: { ensembl_release: 116 },
  })
  expect(dossier.rule_table_version).toBe(SYNTHESIS_RULE_TABLE_VERSION)
  expect(dossier.research_only).toBe(true)
  expect(dossier).not.toHaveProperty("confidence_percentage")
  expect(dossier).not.toHaveProperty("combined_score")
  expect(dossier).not.toHaveProperty("verdict")
  expect(dossier.no_confidence_percentage).toBe(true)
  expect(dossier.no_combined_score).toBe(true)
  expect(dossier.no_verdict).toBe(true)
  expect((dossier.completeness as unknown[]).length).toBe(9)
})
