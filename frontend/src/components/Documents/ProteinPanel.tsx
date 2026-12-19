import { useQuery } from "@tanstack/react-query"
import { Boxes } from "lucide-react"

import { OpenAPI } from "@/client"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import type { ConsensusArtifact } from "@/services/consensus"

export type ProteinFeature = {
  type: string
  start: number
  end: number
  description?: string
  ligand?: string | null
}

export type ProteinResult = {
  chrom: string
  pos: number
  ref: string
  alt: string
  status: string
  reason?: string
  gene_symbol?: string | null
  mane_select?: string | null
  residue?: number
  ref_amino_acid?: string | null
  alt_amino_acid?: string | null
  uniprot_accession?: string | null
  uniprot?: {
    status: string
    entry_name?: string | null
    protein_name?: string | null
    length?: number | null
    residue_match?: boolean | null
    features?: ProteinFeature[]
    pdb_count?: number
    pdb_examples?: string[]
    url?: string
    warning?: string
  }
  alphafold?: {
    status: string
    model_entity_id?: string | null
    version?: number | null
    global_plddt?: number | null
    residue_plddt?: number | null
    residue_plddt_band?: string
    url?: string
    pdb_url?: string | null
  }
}

export type ProteinResponse = {
  status: string
  stamps: {
    uniprot: { source: string; licence: string; retrieved_at: string }
    alphafold: { source: string; licence: string; retrieved_at: string }
  }
  results: ProteinResult[]
}

const MAX_PROTEIN_VARIANTS = 50

export async function fetchProteinForVariants(
  documentId: string,
  assembly: "GRCh38" | "GRCh37",
  variants: { chrom: string; pos: number; ref: string; alt: string }[],
): Promise<ProteinResponse> {
  const token = localStorage.getItem("access_token")
  const response = await fetch(
    `${OpenAPI.BASE}/api/v1/documents/${documentId}/consensus/protein`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        assembly,
        variants: variants.slice(0, MAX_PROTEIN_VARIANTS),
      }),
    },
  )
  if (!response.ok)
    throw new Error(`Protein evidence failed: ${response.status}`)
  return (await response.json()) as ProteinResponse
}

export function fetchProtein(
  documentId: string,
  artifact: ConsensusArtifact,
): Promise<ProteinResponse> {
  return fetchProteinForVariants(
    documentId,
    artifact.params.assembly === "GRCh37" ? "GRCh37" : "GRCh38",
    artifact.applied.map((v) => ({
      chrom: v.chrom,
      pos: v.pos,
      ref: v.ref,
      alt: v.alt,
    })),
  )
}

/** Story 67-C protein domain/structure evidence: UniProt features
 * overlapping the changed residue + AlphaFold DB pLDDT, link-out
 * only (no embedded 3D viewer). Non-missense = explicit n/a.
 * Research annotation only. */
export default function ProteinPanel({
  documentId,
  artifact,
  selectedVariantIndex,
  onSelectVariant,
}: {
  documentId: string
  artifact: ConsensusArtifact
  selectedVariantIndex: number | null
  onSelectVariant: (index: number) => void
}) {
  const query = useQuery({
    queryKey: [
      "consensus-protein",
      documentId,
      artifact.consensus_sequence_sha256 ?? artifact.params.start,
      artifact.applied.length,
    ],
    queryFn: () => fetchProtein(documentId, artifact),
    enabled: artifact.applied.length > 0,
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
  })

  if (artifact.applied.length === 0) return null
  const data = query.data

  return (
    <Card data-testid="protein-panel">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Boxes className="size-4 text-primary" />
          Protein domain &amp; structure (67-C)
        </CardTitle>
        <CardDescription>
          UniProt domains, sites and modifications overlapping the changed
          residue, plus AlphaFold DB structure confidence (pLDDT) — link-out
          only, no embedded 3D viewer and no structure prediction here. Research
          annotation only. Only variant coordinates leave the server.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {query.isPending ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="protein-loading"
          >
            Fetching UniProt and AlphaFold DB evidence…
          </p>
        ) : query.isError || !data ? (
          <p
            className="text-sm text-muted-foreground"
            data-testid="protein-unavailable"
          >
            Protein evidence unavailable right now — the reconstruction above is
            unaffected. Nothing is guessed.
          </p>
        ) : (
          <>
            <div className="flex flex-col gap-2">
              {data.results.map((r, i) => {
                const selected = selectedVariantIndex === i
                const features = r.uniprot?.features ?? []
                return (
                  <div
                    key={`${r.pos}-${i}`}
                    className={`rounded-lg border px-3 py-2 ${
                      selected
                        ? "border-[var(--color-omics-variants)]"
                        : "border-border/60"
                    }`}
                    data-testid="protein-row"
                    aria-current={selected || undefined}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        className="h-auto px-1 font-mono text-[13px]"
                        onClick={() => onSelectVariant(i)}
                      >
                        {r.chrom}:{r.pos.toLocaleString()} {r.ref}→{r.alt}
                      </Button>
                      {r.status === "not_applicable" ? (
                        <Badge variant="secondary" data-testid="protein-badge">
                          Protein: n/a (not missense)
                        </Badge>
                      ) : r.status !== "ok" ? (
                        <Badge variant="secondary" data-testid="protein-badge">
                          Protein: unavailable
                        </Badge>
                      ) : (
                        <>
                          <Badge variant="outline" data-testid="protein-badge">
                            {r.gene_symbol ?? ""} residue {r.residue}{" "}
                            {r.ref_amino_acid}→{r.alt_amino_acid} · UniProt{" "}
                            {r.uniprot_accession}
                          </Badge>
                          {features.map((f) => (
                            <Badge
                              key={`${f.type}-${f.start}-${f.end}`}
                              variant="outline"
                              data-testid="protein-feature-badge"
                            >
                              {f.type} {f.start}–{f.end}
                              {f.description ? `: ${f.description}` : ""}
                            </Badge>
                          ))}
                          {r.alphafold?.status === "ok" &&
                          r.alphafold.residue_plddt !== null &&
                          r.alphafold.residue_plddt !== undefined ? (
                            <Badge variant="outline" data-testid="plddt-badge">
                              AlphaFold pLDDT{" "}
                              {r.alphafold.residue_plddt.toFixed(1)} (
                              {(r.alphafold.residue_plddt_band ?? "").replace(
                                /_/g,
                                " ",
                              )}
                              )
                            </Badge>
                          ) : (
                            <Badge
                              variant="secondary"
                              data-testid="plddt-badge"
                            >
                              AlphaFold: unavailable
                            </Badge>
                          )}
                        </>
                      )}
                    </div>
                    <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13px]">
                      {r.status === "not_applicable" ? (
                        <>
                          <dt className="text-muted-foreground">Protein</dt>
                          <dd>{r.reason}</dd>
                        </>
                      ) : r.status === "ok" ? (
                        <>
                          <dt className="text-muted-foreground">UniProt</dt>
                          <dd>
                            {r.uniprot?.status === "ok" ? (
                              <>
                                {r.uniprot.protein_name ?? r.uniprot.entry_name}{" "}
                                ({r.uniprot_accession}
                                {r.uniprot.length
                                  ? `, ${r.uniprot.length} aa`
                                  : ""}
                                )
                                {features.length
                                  ? ` · overlapping: ${features
                                      .map(
                                        (f) =>
                                          `${f.type} ${f.start}–${f.end}${f.description ? ` (${f.description})` : ""}${f.ligand ? ` [${f.ligand}]` : ""}`,
                                      )
                                      .join("; ")}`
                                  : " · no annotated domain/site/PTM overlaps this residue"}
                                {r.uniprot.pdb_count
                                  ? ` · ${r.uniprot.pdb_count} PDB cross-references (e.g. ${(r.uniprot.pdb_examples ?? []).join(", ")})`
                                  : ""}
                                {r.uniprot.warning
                                  ? ` · ${r.uniprot.warning}`
                                  : ""}{" "}
                                <a
                                  href={r.uniprot.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="underline"
                                >
                                  UniProt entry
                                </a>{" "}
                                (CC BY 4.0)
                              </>
                            ) : (
                              "unavailable in this fetch — domain context unassessed, not absent."
                            )}
                          </dd>
                          <dt className="text-muted-foreground">
                            AlphaFold DB
                          </dt>
                          <dd>
                            {r.alphafold?.status === "ok" ? (
                              <>
                                {r.alphafold.model_entity_id} v
                                {r.alphafold.version} · residue {r.residue}{" "}
                                pLDDT{" "}
                                {r.alphafold.residue_plddt?.toFixed(2) ?? "—"} (
                                {(r.alphafold.residue_plddt_band ?? "").replace(
                                  /_/g,
                                  " ",
                                )}
                                ) · global pLDDT{" "}
                                {r.alphafold.global_plddt?.toFixed(1) ?? "—"}.
                                Predicted structure confidence, not measured
                                structure.{" "}
                                <a
                                  href={r.alphafold.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="underline"
                                >
                                  AlphaFold entry
                                </a>{" "}
                                (CC BY 4.0)
                              </>
                            ) : (
                              "unavailable in this fetch — structure confidence unassessed."
                            )}
                          </dd>
                        </>
                      ) : (
                        <>
                          <dt className="text-muted-foreground">Protein</dt>
                          <dd>{r.reason ?? "Unavailable."}</dd>
                        </>
                      )}
                    </dl>
                  </div>
                )
              })}
            </div>
            <p
              className="text-xs text-muted-foreground"
              data-testid="protein-stamp"
            >
              Sources: {data.stamps.uniprot.source} (
              {data.stamps.uniprot.licence}) · {data.stamps.alphafold.source} (
              {data.stamps.alphafold.licence}) · residue mapping via Ensembl VEP
              MANE transcript · retrieved{" "}
              {new Date(data.stamps.uniprot.retrieved_at).toLocaleString()}
            </p>
          </>
        )}
      </CardContent>
    </Card>
  )
}
