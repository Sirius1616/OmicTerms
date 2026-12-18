# Region Consensus Reconstruction — Rules

Story 68 (epic #95): given a variants document (VCF), a declared assembly,
and a genomic region, OmicTerms fetches the reference sequence, applies the
document's variant calls deterministically, and produces the consensus local
sequence — with every non-applied record given an explicit, machine-readable
reason. Tool `variant-consensus` (version `1.0`), adapter
`reference:ucsc:v1`, artifact kind `consensus_sequence` stored under an
`AnalysisRun`. No database migration: runs, artifacts, and finding-evidence
references reuse the existing analysis/findings models.

**Research annotation only — not for clinical use.** The panel, the FASTA
export, and this document all carry that label deliberately.

## Coordinates and region limits

- The API takes **1-based inclusive** `start`/`end` (VCF convention);
  internally everything is 0-based half-open (`start0 = start - 1`,
  `end0 = end`). The UCSC request uses the 0-based half-open span.
- Contigs are `chr1`–`chr22`, `chrX`, `chrY`, `chrM` (chr-prefixed in the
  request; VCF records match with or without the prefix, case-insensitively).
- A region is capped at **50,000 bp** (`REFERENCE_MAX_REGION_BP`). Oversized,
  inverted, or otherwise invalid regions are refused with 422 at request
  time — a doomed run is never queued.
- Regions beyond known contig lengths are refused, never truncated. Lengths
  come from the VCF's own `##contig=<ID=…,length=…>` declarations first, then
  the bundled GRCh38 lengths. (GRCh37 has no bundled lengths, so for `hg19`
  only declared lengths bound the region; an over-long request then fails
  honestly at the UCSC fetch instead of being silently clipped.)
- Only variants documents can run consensus. Another user's document is
  indistinguishable from a missing one (404); a non-variants document is 422.

## Assembly resolution

- Supported genomes: `hg38` (GRCh38) and `hg19` (GRCh37).
- If the request omits the genome, the document's declared assembly
  (dataset metadata) decides. If neither exists, `hg38` is used by default
  and the artifact stamps `assembly_declared: false` so the assumption is
  never mistaken for a verified choice.
- A requested genome that conflicts with the declared assembly refuses the
  run with 422. A declared assembly with no supported reference genome also
  refuses.

## Sample selection and het modes

- **Default: the first sample** in the VCF `#CHROM` header. A named sample
  selects that column; an unknown name refuses the run and lists the
  available samples; a duplicated header name cannot be selected
  unambiguously (rename the columns or use union).
- **`sample: "union"`** is the explicitly labelled synthetic union of all
  samples — not one genome. A record applies when any sample carries an ALT
  and every carrying sample selects the same ALT. `"union"` is therefore a
  reserved value: a sample literally named `union` cannot be selected
  individually.
- **Sites-only VCFs** (no sample columns): the ALT applies at each site.
  Requesting any sample (union included) for a sites-only file refuses the
  run, because there is no sample whose genome could be reconstructed.
- The selected sample's GT alone determines carriage and ALT selection. An
  all-reference/missing genotype for the selection is skipped
  `no_alt_genotype`. A sample too truncated to carry the GT field is missing
  for that record; in union mode it never hides a carrying later sample.
- A carrier is **het** when its GT mixes the selected ALT with REF, a
  missing allele, or another ALT (`0/1`, `./1`); **hom_alt** when every
  called allele is the selected ALT with none missing (`1/1`, haploid `1`).
  In union mode a record is `hom_alt` when any carrier is hom-alt, else het
  when every carrier is het.
- `het_mode` renders het sites:
  - `alt` (default): het sites show the ALT sequence.
  - `iupac`: het SNVs render as the IUPAC ambiguity code for REF/ALT
    (A/G=R, C/T=Y, G/C=S, A/T=W, G/T=K, A/C=M; a pair involving N renders
    N). Het indels/MNVs cannot be spelled with one ambiguity code, so the
    ALT sequence is applied and the entry is flagged
    `het_indel_iupac_fallback`.
  - `mask_n`: het sites are masked as N; indels/MNVs become Ns of ALT
    length, preserving the length change.
- Hom-alt and sites-only records are unaffected by het mode. Applied
  entries stamp `genotype_class`, `het_mode`, the `rendered_alt` actually
  spliced in, and a `het_note` whenever a het site was not simply shown as
  ALT. There is **no haplotype phasing**: phased GT separators (`0|1`) are
  read for carriage, but the output is one sequence, and the artifact's
  `phasing` field says so.

## FILTER and `include_filtered`

Records whose FILTER is neither `PASS` nor `.` (the VCF convention for "no
filters applied", treated as unfiltered) are skipped with `filter_not_pass`
unless the caller explicitly opts in with `include_filtered: true`. The
choice is stamped in the run parameters and artifact params. QUAL is
reported on applied/skipped entries but never used as a threshold.

## Allele and genotype validation

- REF and **every** ALT must match `^[ACGTN]+$` (case-insensitive). Anything
  else — `XYZ`, an IUPAC code like `R`, a breakend like `A[7:100[`, an empty
  allele — is skipped `invalid_allele` and never spliced into the sequence.
  Every ALT is validated, even one no sample selects: a corrupt ALT list
  makes the record untrustworthy.
- Symbolic/structural alleles (`<DEL>`, `*`, `.`) keep the more specific
  `symbolic_or_unrepresentable` reason. Structural variants are not
  reconstructed.
- Every GT allele **in scope for the selection** must be `.` (missing) or an
  integer index within the record's ALT list (0 = REF, 1..n = ALTs). Any
  other token, or an index past the last ALT (e.g. `0/2` with one ALT),
  skips the record `invalid_genotype`. In union mode every sample is in
  scope, so one corrupt sample skips the whole record; for a single
  selected sample, another sample's corrupt GT does not block that sample's
  consensus.
- A REF containing `N` anywhere (all-N or mixed, e.g. `AN`) cannot verify
  against the reference — N in the reference is unknown, not a match — so it
  is skipped `ref_unverifiable`. No REF base is ever taken on faith. (An ALT
  may contain N; it is spelled as written.)
- A REF that does not match the fetched reference at its position
  (case-insensitive) is skipped `ref_mismatch` — never force-applied. The
  check always compares against the original reference, so a length-changing
  indel never shifts where later records land or what they are checked
  against.
- No left-normalisation or trimming is performed: records apply exactly as
  written, anchored indels included. A record overlapping the region edge
  but extending past it is skipped `extends_outside_region` rather than
  applied partially.

## Multi-allelic resolution

One ALT at a time. A multi-allelic record applies only when the selection
unambiguously selects exactly one ALT (`1/1`, `0/1`, or `0/2` on `A>G,T`
apply `G`, `G`, `T` respectively). A selected sample carrying two different
ALTs (`1/2`), union carriers selecting different ALTs, and sites-only
multi-allelic records with no genotype to resolve them are skipped
`multi_allelic` — the consensus never guesses. An applied entry's `alt` is
the selected ALT; a skipped entry's `alt` shows the full comma-joined ALT
list.

## Application order and overlaps

Records are processed in ascending POS order (ties broken by REF, ALT, then
file line — fully deterministic). Overlapping spans resolve deterministically:
the first applied record wins and a later record overlapping it is skipped
`overlaps_previous`. The consensus is rebuilt from slices of the original
reference plus each applied rendered ALT, so indels cannot corrupt the
coordinates of downstream variants.

## Skip reasons

Every record in the file is accounted for: applied, listed as an in-region
skip with one of these reasons, or counted as out-of-region. Region
membership is decided before allele/FILTER/genotype checks, so an invalid
record far outside the region is counted, not listed — a real exome VCF
would otherwise emit ~100k skip rows into the artifact.

| Reason | Listed or counted | Meaning |
| --- | --- | --- |
| `not_in_region` | counted only (`counts.out_of_region`, and in `skipped_reasons`) | Record is on another contig or its span does not overlap the region at all. |
| `extends_outside_region` | listed | Record overlaps a region edge but extends past it; cannot be applied whole. |
| `symbolic_or_unrepresentable` | listed | Symbolic/structural allele (`<DEL>`, `*`, `.`) that cannot be spelled as bases. |
| `invalid_allele` | listed | REF or an ALT is not spelled with A/C/G/T/N bases (e.g. `XYZ`, IUPAC code, breakend, empty). |
| `filter_not_pass` | listed | FILTER is neither `PASS` nor `.` and `include_filtered` was not set. |
| `invalid_genotype` | listed | An in-scope GT token is not `.`/an integer, or indexes past the ALT list. |
| `no_alt_genotype` | listed | The selection carries no ALT (all-reference/missing/truncated; in union mode, no sample carries one). |
| `multi_allelic` | listed | The selection does not pick exactly one ALT (see above). |
| `ref_unverifiable` | listed | REF contains N, so it cannot be verified against the reference. |
| `ref_mismatch` | listed | REF does not match the fetched reference at this position. |
| `overlaps_previous` | listed | Span overlaps an already applied variant; the first was kept. |

Counts always reconcile: `records == applied + skipped`, where
`skipped == skipped_in_region + out_of_region`. The run's `runtime_info`
also carries `skipped_reasons` counts (including the bare `not_in_region`
count) that sum to `counts.skipped`. Applied and skipped entries carry the
record's ID (rsID when present), QUAL, FILTER, per-sample GT strings, and
file line number.

Checks run in a fixed order — region membership, symbolic, allele validity,
region-edge, FILTER, genotype/ALT resolution, REF verifiability, then (in
position order) overlap and REF match — so a record failing several rules
always reports the same single reason.

## Region suggestions

`GET /documents/{id}/consensus/regions` suggests starting regions from the
document's own variant positions (positions only; no allele/genotype
interpretation), so the panel prefills from the document instead of a fixed
default. The algorithm is deterministic:

- Contigs rank by variant count (ties by canonical order chr1..chr22, chrX,
  chrY, chrM, then name); at most 50 contigs are listed, with a
  `contigs_truncated` flag.
- The primary suggestion is the **densest cluster** on the main contig: the
  earliest window of `cap − 2 × 500 bp` holding the most variant POS,
  padded by 500 bp on each side and clamped to `[1, contig length]` and the
  50,000 bp cap.
- Further suggestions: the main contig's full variant span (capped at the
  region limit from its first variant, kind `variant_span_capped`, when it
  exceeds the cap) and the densest cluster of each other supported contig —
  deduplicated, at most 4 suggestions.
- Contigs outside chr1..chr22/X/Y/M are listed with counts but never
  suggested. A document with no variant records returns zero counts and no
  suggestions; manual entry always remains available.
- **Gene-name lookup is deferred**: it needs an external annotation source
  this service does not bundle, and guessing coordinates would be worse than
  none.

## Reference provenance, UCSC client, and determinism

- Reference sequence comes from the UCSC Genome Browser `getData/sequence`
  API (`https://api.genome.ucsc.edu`, configurable host only — genome/chrom
  are validated and parameters travel as encoded query params, so no user
  input reaches the URL host or path).
- Responses are stored in a **content-addressed cache** keyed by the exact
  request (genome, chrom, start, end). A cache hit is never trusted blindly:
  stored genome/chrom/coordinates must match the request, the sequence
  length must equal the requested span, and the sequence must hash to the
  stored `sequence_sha256`. Anything else (corrupt JSON, legacy entry,
  tampered base) is treated as a miss and refetched; corrupt bytes are never
  served.
- A shared rate limiter caps request spacing (default 0.5 s between
  requests) across all client instances. A 5xx response or timeout is
  retried exactly once; 4xx and other failures are reported immediately with
  the server's own message. Truncated sequences fail the run honestly.
- **Determinism**: the artifact payload is content-addressed by its
  canonical-JSON sha256, so it carries no run-specific retrieval facts —
  `fetched_at`/`cache_hit` live only in the run's `runtime_info`. Identical
  inputs produce a byte-identical payload (and hash) whether the reference
  came from cache or the network. The payload stamps
  `consensus_sequence_sha256`, `reference_sequence_sha256`, the reference
  accession/source URL, the raw-response sha256, the cache-key sha256, the
  input document id and sha256, and every run parameter (region, genome,
  assembly + declared flag, sample, het mode, phasing description,
  `include_filtered`).
- The reference sequence is stored as fetched; the consensus is uppercase.
  Soft-masking in the fetched reference is therefore visible in the
  reference view but not preserved into the consensus.

## Chemistry summary limits

Computed on the consensus sequence; cheap, deterministic, citable — never a
thermodynamic prediction claim.

- **GC %**: (G+C) over callable (ACGT) bases. IUPAC codes and Ns are
  excluded from the denominator and counted in `n_non_acgt_bases`.
- **Tm**: SantaLucia 1998 unified nearest-neighbour model with salt
  correction ([Na⁺] = 0.05 M, total strand concentration 0.5 µM, both
  stamped in the payload). The model describes short oligonucleotides, so Tm
  is reported only for sequences **up to 100 bp**; longer sequences (and any
  sequence with non-ACGT bases) get `null` with an explanatory note rather
  than a meaningless kb-scale number.
- **CpG observed/expected**: Gardiner-Garden & Frommer 1987,
  `O/E = n_CpG / (n_C · n_G / n)` over overlapping CG dinucleotides;
  `null` when C or G is absent.
- **CpG island flag**: a real sliding-window scan — every 200 bp window
  (1 bp step) is judged on its own GC % and O/E, and the flag is true when
  any window has GC > 50 % **and** O/E > 0.6 (strict thresholds).
  Whole-sequence GC/O/E never substitute for a window. A consensus shorter
  than 200 bp cannot be judged and the flag is `null`; the best window and
  the qualifying-window count are reported either way. Ambiguity codes are
  never counted as C or G, so they can only dilute an island signal, never
  manufacture one.

## Diff view, run history, and evidence linkage

- The track offers Reference | Consensus | **Diff** views. The diff is an
  aligned reference-vs-consensus display computed deterministically from the
  artifact's applied list (no generic aligner): common prefix/suffix of each
  variant span aligns as matches (the indel anchor base), the middle pairs
  as substitutions, and length excess becomes insertion columns (gap in the
  reference row) or deletion columns (gap in the consensus row). Het
  rendering shows through `rendered_alt`, so an IUPAC code or mask Ns appear
  exactly as spliced. Selecting an applied variant in the table pages the
  track to it, highlights its span, and moves focus to its anchor.
- `GET /documents/{id}/consensus/runs` lists the document's past consensus
  runs newest first (paginated, `skip`/`limit`), each with status, stamped
  parameters, and runtime counts — history survives reload, queued/running
  runs poll, and loading a succeeded run re-displays its artifact.
- A succeeded consensus run attaches as **finding evidence** from the panel
  through the existing findings API (`target_type: "run"`, role
  primary/supporting/contradicting, with a `quote_or_field` recording the
  region, genome, sample, het mode, consensus sha256, and counts).
  Cross-project attachment is rejected server-side; published findings'
  evidence is frozen until retraction.

## FASTA and provenance manifest export

- **FASTA**: consensus sequence wrapped at 60 bp; the header carries region,
  genome/assembly, sample, het mode, tool+version, and the consensus
  sequence sha256 (`sha256:not-recorded` for artifacts stored before the
  stamp existed — never invented). Copy-to-clipboard exports the same text.
- **Manifest JSON** (`manifest_version: 1`): input document id + sha256
  (labelled by source: artifact stamp, document fallback, or explicitly
  unavailable), run params, reference source/accession and sha256s, tool
  name/version/adapter, consensus/reference lengths and sha256s, counts,
  and the full applied/skipped lists. Exports are built purely from the
  stored artifact payload — no recomputation, no new facts.

## Limitations (deliberate)

- **No phasing / no haplotypes**: one sequence per run. Union mode is a
  labelled synthetic composite, not a genome.
- **Symbolic/structural variants are skipped**, never approximated.
- **50,000 bp region cap** per run; larger loci need multiple runs.
- **Human assemblies only** (`hg38`/`hg19`), standard contigs only.
- **No normalisation**: records apply as written; equivalent representations
  of the same indel produce the sequence their spelling implies, and
  overlapping representations resolve first-wins with `overlaps_previous`.
- **No consequence/protein translation, gene/transcript overlay, or
  methylation overlay** in this story (68-E methylation drift is explicitly
  deferred; gene lookup is deferred with it).
- The Level 2 helix is **illustrative**: real sequence (first 210 bp),
  schematic geometry, always captioned. No 3D engine.
- Malformed VCF lines fail the run with an actionable message rather than
  being silently dropped; documents are read with a 50 MB cap
  (gzip-aware).
- **Research-only**: outputs are annotations for data exploration, not a
  diagnosis, not medical advice, and not for clinical use.
