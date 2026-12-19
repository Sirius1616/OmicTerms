import { expect, test } from "@playwright/test"

import { buildWizardArgument } from "../src/components/Documents/variantWizard"

// Issue 137: Wizard v1 rule branches. Pure-function tests, no page.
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
  transcript_id: "ENST00000269305",
  mane_select: "NM_000546.6",
  strand: -1,
  impact: "MODERATE",
  consequence_terms: ["missense_variant"],
  hgvsp: "ENSP00000269305.4:p.Arg175His",
  alphamissense: { am_pathogenicity: 0.9857, am_class: "likely_pathogenic" },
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

test("wizard: R175H Sage strong, Skeptic still caveats, all cited", () => {
  const arg = buildWizardArgument(variant, annotation, evidence)
  expect(arg.sage.length).toBeGreaterThanOrEqual(4)
  expect(arg.skeptic.length).toBeGreaterThanOrEqual(2)
  for (const bullet of [...arg.sage, ...arg.skeptic, ...arg.gaps]) {
    expect(bullet.source.length).toBeGreaterThan(0)
  }
  expect(arg.sage.some((b) => b.text.includes("Pathogenic"))).toBe(true)
  expect(arg.skeptic.some((b) => b.text.includes("not functional proof"))).toBe(
    true,
  )
})

test("wizard: intron negative control manufactures no Sage argument", () => {
  const arg = buildWizardArgument(
    { ...variant, pos: 7677200, ref: "T", alt: "G" },
    {
      ...annotation,
      pos: 7677200,
      consequence_terms: ["intron_variant"],
      impact: "MODIFIER",
      hgvsp: null,
      alphamissense: null,
    },
    {
      chrom: "17",
      pos: 7677200,
      ref: "T",
      alt: "G",
      gnomad: { status: "not_observed" },
      clinvar: { status: "not_observed" },
    },
  )
  expect(arg.sage.length).toBe(0)
  expect(arg.gaps.length).toBeGreaterThanOrEqual(4)
  expect(arg.gaps.some((b) => b.text.includes("not AF 0"))).toBe(true)
})

test("wizard: unavailable sources become gaps, never arguments", () => {
  const arg = buildWizardArgument(variant, null, null)
  expect(arg.sage.length).toBe(0)
  expect(arg.gaps.length).toBeGreaterThanOrEqual(4)
})

test("wizard: common benign allele argues against impact", () => {
  const arg = buildWizardArgument(variant, annotation, {
    ...evidence,
    clinvar: { status: "ok", classification: "Benign", review_stars: 2 },
    gnomad: {
      status: "ok",
      genome: { af: 0.2, ac: 100, an: 500 },
      exome: { af: 0.18, ac: 90, an: 500 },
    },
  })
  expect(arg.skeptic.some((b) => b.text.includes("Common in gnomAD"))).toBe(
    true,
  )
})

test("wizard: 67-C domain Sage argument, low pLDDT skeptic, n/a silent", () => {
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
  const arg = buildWizardArgument(variant, annotation, evidence, protein)
  expect(
    arg.sage.some(
      (b) => b.source === "UniProt" && b.text.includes("DNA binding 102"),
    ),
  ).toBe(true)
  expect(arg.skeptic.some((b) => b.source === "AlphaFold DB")).toBe(false)

  const low = buildWizardArgument(variant, annotation, evidence, {
    ...protein,
    alphafold: { status: "ok", residue_plddt: 55.0, residue_plddt_band: "low" },
  })
  expect(low.skeptic.some((b) => b.source === "AlphaFold DB")).toBe(true)

  const na = buildWizardArgument(variant, annotation, evidence, {
    chrom: "17",
    pos: 7677200,
    ref: "T",
    alt: "G",
    status: "not_applicable",
  })
  const base = buildWizardArgument(variant, annotation, evidence)
  expect(na.sage.length).toBe(base.sage.length)
  expect(na.gaps.length).toBe(base.gaps.length)
})

test("wizard: 67-D expression is skeptic context + gaps, never Sage", () => {
  const tx = {
    chrom: "17",
    pos: 7675088,
    ref: "C",
    alt: "T",
    status: "ok",
    gene_symbol: "TP53",
    gtex: {
      status: "ok",
      tissue_count: 54,
      min_median_tpm: 2.03,
      max_median_tpm: 72.95,
      top_tissues: [
        { tissue: "Cells EBV-transformed lymphocytes", median_tpm: 72.95 },
      ],
    },
    own_rnaseq: { status: "ok" },
  }
  const base = buildWizardArgument(variant, annotation, evidence)
  const arg = buildWizardArgument(variant, annotation, evidence, null, tx)
  expect(arg.sage.length).toBe(base.sage.length)
  expect(
    arg.skeptic.some(
      (b) => b.source === "GTEx" && b.text.includes("does not establish"),
    ),
  ).toBe(true)
  expect(arg.gaps.some((b) => b.text.includes("measured splicing"))).toBe(true)
  expect(arg.gaps.some((b) => b.source === "Own RNA-seq")).toBe(false)

  const absent = buildWizardArgument(variant, annotation, evidence, null, {
    ...tx,
    gtex: { status: "not_observed" },
    own_rnaseq: { status: "not_available" },
  })
  expect(absent.gaps.some((b) => b.source === "GTEx")).toBe(true)
  expect(absent.gaps.some((b) => b.source === "Own RNA-seq")).toBe(true)
})

test("wizard: 67-E literature is context + gated gap, never Sage", () => {
  const lit = {
    chrom: "17",
    pos: 7675088,
    ref: "C",
    alt: "T",
    status: "ok",
    gene_symbol: "TP53",
    litvar: {
      status: "ok",
      rsid: "rs28934578",
      name: "p.R175H",
      pmids_count: 3097,
    },
    pubmed_exact: { status: "ok", count: 138, papers: [] },
  }
  const base = buildWizardArgument(variant, annotation, evidence)
  const arg = buildWizardArgument(
    variant,
    annotation,
    evidence,
    null,
    null,
    lit,
  )
  expect(arg.sage.length).toBe(base.sage.length)
  expect(
    arg.skeptic.some(
      (b) =>
        b.source === "LitVar / PubMed" &&
        b.text.includes("presence is context only"),
    ),
  ).toBe(true)
  expect(arg.gaps.some((b) => b.text.includes("not read or summarised"))).toBe(
    true,
  )
  const absent = buildWizardArgument(
    variant,
    annotation,
    evidence,
    null,
    null,
    {
      ...lit,
      litvar: { status: "not_observed" },
      pubmed_exact: { status: "not_observed", count: 0, papers: [] },
    },
  )
  expect(absent.sage.length).toBe(base.sage.length)
  expect(
    absent.gaps.some((b) => b.text.includes("No exact-variant literature")),
  ).toBe(true)
})
