import type { ConsensusArtifact } from "@/services/consensus"

// Consensus export helpers (issue 118): FASTA text and the provenance
// manifest, built purely from the stored artifact payload so what the
// user downloads is exactly what the run produced — no recomputation,
// no new facts. Artifacts stored before a field existed export that
// field as explicitly not recorded rather than inventing a value.

export const FASTA_LINE_WIDTH = 60

/** Header values are space-separated key=value pairs, so whitespace in
 * a sample name (or a stray newline) must not break the field layout. */
function headerValue(value: string): string {
  return value.replace(/\s+/g, "_")
}

function sampleLabel(artifact: ConsensusArtifact): string {
  const sample = artifact.params.sample
  if (sample === null) {
    return "sites-only"
  }
  return sample ?? "not-recorded"
}

/**
 * FASTA for the consensus sequence, wrapped at 60 bp. The header
 * carries the region, genome/assembly, sample, het mode, tool and
 * version, and the consensus sequence sha256 stamped in the artifact,
 * so the file stays self-describing outside OmicTerms.
 */
export function buildConsensusFasta(artifact: ConsensusArtifact): string {
  const { params } = artifact
  const header = [
    ">OmicTerms",
    "consensus",
    `${params.chrom}:${params.start}-${params.end}`,
    `genome=${headerValue(params.genome)}`,
    `assembly=${headerValue(params.assembly)}`,
    `sample=${headerValue(sampleLabel(artifact))}`,
    `het_mode=${headerValue(params.het_mode ?? "not-recorded")}`,
    `tool=${headerValue(artifact.tool)}+${headerValue(artifact.tool_version)}`,
    `sha256:${artifact.consensus_sequence_sha256 ?? "not-recorded"}`,
  ].join(" ")
  const sequence = artifact.consensus_sequence
  const lines: string[] = []
  for (let offset = 0; offset < sequence.length; offset += FASTA_LINE_WIDTH) {
    lines.push(sequence.slice(offset, offset + FASTA_LINE_WIDTH))
  }
  return `${header}\n${lines.join("\n")}\n`
}

export function consensusFastaFilename(artifact: ConsensusArtifact): string {
  const { chrom, start, end } = artifact.params
  return `omicterms-consensus-${chrom}-${start}-${end}.fa`
}

export function consensusManifestFilename(artifact: ConsensusArtifact): string {
  const { chrom, start, end } = artifact.params
  return `omicterms-consensus-${chrom}-${start}-${end}.manifest.json`
}

export type ConsensusManifest = ReturnType<typeof buildConsensusManifest>

/**
 * Provenance manifest for one consensus artifact: input document
 * (id + sha256), run params, reference source/accession and its
 * sha256s, tool name/version/adapter, consensus sha256, and the
 * applied/skipped counts with the full applied/skipped lists.
 *
 * The input sha256 comes from the artifact payload when stamped
 * there; for artifacts stored before that stamp existed the caller
 * may pass the document's current sha256 as a fallback (labelled as
 * such), and when neither exists the manifest says so instead of
 * guessing.
 */
export function buildConsensusManifest(
  artifact: ConsensusArtifact,
  options?: { documentSha256?: string | null },
) {
  const stampedSha = artifact.params.document_sha256 ?? null
  const fallbackSha = options?.documentSha256 ?? null
  const documentSha256 = stampedSha ?? fallbackSha
  return {
    manifest_version: 1,
    kind: "omicterms_consensus_provenance",
    tool: {
      name: artifact.tool,
      version: artifact.tool_version,
      adapter: artifact.adapter,
    },
    input_document: {
      document_id: artifact.params.document_id,
      sha256: documentSha256,
      sha256_source: stampedSha
        ? "artifact"
        : fallbackSha
          ? "document"
          : "unavailable",
      ...(documentSha256
        ? {}
        : {
            note: "Input document sha256 was not stamped in this artifact and no document sha256 was available at export time.",
          }),
    },
    params: { ...artifact.params },
    reference: {
      genome: artifact.reference.genome,
      assembly: artifact.params.assembly,
      assembly_declared: artifact.params.assembly_declared,
      accession: artifact.reference.accession,
      source: artifact.reference.source,
      source_url: artifact.reference.source_url,
      response_sha256: artifact.reference.response_sha256,
      sequence_sha256:
        artifact.reference.sequence_sha256 ??
        artifact.reference_sequence_sha256 ??
        null,
      cache_key_sha256: artifact.reference.cache_key_sha256,
    },
    consensus: {
      sequence_length_bp: artifact.consensus_sequence.length,
      sequence_sha256: artifact.consensus_sequence_sha256 ?? null,
      reference_sequence_length_bp: artifact.reference_sequence.length,
      reference_sequence_sha256:
        artifact.reference_sequence_sha256 ??
        artifact.reference.sequence_sha256 ??
        null,
    },
    counts: {
      ...artifact.counts,
      applied_listed: artifact.applied.length,
      skipped_listed: artifact.skipped.length,
    },
    applied_variants: artifact.applied,
    skipped_variants: artifact.skipped,
  }
}
