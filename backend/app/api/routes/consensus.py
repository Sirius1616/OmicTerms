"""Story 68-A — region consensus endpoints.

``POST /documents/{document_id}/consensus`` queues a background consensus
run on a variants document (mirrors the analysis-run pattern: in-process
executor, `AnalysisRun` lifecycle, content-addressed artifact). Request-time
validation fails fast with 422 for region/format/assembly/sample problems
that are known before the run starts. ``GET
/documents/{document_id}/consensus/samples`` lists the VCF header sample
names for the sample picker (issue 117). ``GET
/documents/{document_id}/consensus/regions`` suggests starting regions
from the document's own variant positions (issue 118). ``GET
/documents/{document_id}/consensus/runs`` lists the document's past
consensus runs, newest first, so the panel history survives reload
(issue 119).
"""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from app import crud
from app.api.deps import CurrentUser, SessionDep
from app.models import (
    AnalysisRun,
    AnalysisRunPublic,
    DatasetMetadata,
    DataType,
    Document,
    Experiment,
    Project,
    Sample,
)
from app.services import (
    consensus,
    literature_evidence,
    protein_evidence,
    runs,
    transcriptomics_evidence,
    variant_badges,
    vep,
)

router = APIRouter(tags=["consensus"])


class ConsensusRequest(BaseModel):
    """One region to reconstruct. ``start``/``end`` are 1-based inclusive;
    ``genome`` is optional when the document declares its assembly.
    ``include_filtered`` opts in to applying non-PASS records (FILTER
    neither "PASS" nor "."); default off, stamped in the run params.
    ``sample`` selects whose genome to reconstruct (issue 117): omitted
    means the first sample in the VCF header, a name selects that sample,
    and ``"union"`` is the labelled synthetic union of all samples; any
    sample request on a sites-only VCF is refused. ``het_mode`` renders
    het sites as the ALT (default), an IUPAC ambiguity code, or masked
    as N. Both are stamped in the run params and artifact payload."""

    chrom: str = Field(max_length=16)
    start: int = Field(ge=1)
    end: int = Field(ge=1)
    genome: str | None = Field(default=None, max_length=8)
    include_filtered: bool = False
    sample: str | None = Field(default=None, max_length=255)
    het_mode: Literal["alt", "iupac", "mask_n"] = "alt"


class ConsensusSamplesPublic(BaseModel):
    """VCF header sample names for the consensus sample picker."""

    document_id: UUID
    samples: list[str]
    sites_only: bool
    default_sample: str | None


class ConsensusContigPublic(BaseModel):
    """One contig present in the document, with its variant count."""

    chrom: str
    variant_count: int
    first_pos: int
    last_pos: int


class ConsensusFirstVariantPublic(BaseModel):
    """The first variant record in file order."""

    chrom: str
    pos: int


class ConsensusRegionSuggestionPublic(BaseModel):
    """One suggested starting region (1-based inclusive, within the
    per-run region cap). ``kind`` is ``densest_cluster``,
    ``variant_span``, or ``variant_span_capped``; ``variant_count`` is
    how many of the contig's variants fall inside the region."""

    chrom: str
    start: int
    end: int
    kind: Literal["densest_cluster", "variant_span", "variant_span_capped"]
    variant_count: int
    reason: str


class ConsensusRegionsPublic(BaseModel):
    """Variant-aware region suggestions for one document (issue 118).

    ``suggestions[0]`` is the primary suggestion (densest cluster on
    the main contig) the panel prefills; an empty ``suggestions`` with
    ``total_variants`` 0 means the document has no variant records.
    Gene-name lookup is deferred (no bundled annotation source)."""

    document_id: UUID
    total_variants: int
    contigs: list[ConsensusContigPublic]
    contigs_truncated: bool
    first_variant: ConsensusFirstVariantPublic | None
    suggestions: list[ConsensusRegionSuggestionPublic]
    region_cap_bp: int
    suggestion_padding_bp: int


class ConsensusRunsPublic(BaseModel):
    """One page of a document's consensus run history (issue 119).

    Each run is the full ``AnalysisRunPublic``: status, the stamped
    parameters (region, genome, sample, het mode, include_filtered),
    and ``runtime_info`` counts for succeeded runs — everything the
    panel needs to summarise a past run and reload its artifact.
    ``count`` is the document's total consensus runs, before paging."""

    document_id: UUID
    data: list[AnalysisRunPublic]
    count: int


def _declared_assembly(session: Session, document: Document) -> str | None:
    metadata = session.exec(
        select(DatasetMetadata).where(DatasetMetadata.document_id == document.id)
    ).first()
    return metadata.genome_assembly if metadata else None


def _validate_request(
    session: Session, document: Document, request_in: ConsensusRequest
) -> tuple[str, int, int, str | None, str | None]:
    """Request-time validation: fail fast with 422, never queue a doomed run.

    Returns (chrom, start, end, genome, resolved_sample_stamp): the stamp
    is the sample the payload will record (first sample by default, the
    requested name, ``"union"``, or ``None`` for sites-only)."""
    chrom = request_in.chrom.strip()
    try:
        consensus.validate_region(chrom, request_in.start, request_in.end)
        consensus.validate_het_mode(request_in.het_mode)
        genome, assembly, _declared_flag = consensus.resolve_genome(
            request_in.genome, _declared_assembly(session, document)
        )
        header_lengths, sample_names = consensus.document_header_info(document)
        consensus.enforce_contig_bounds(
            chrom,
            request_in.start,
            request_in.end,
            assembly,
            header_lengths,
        )
        sample_stamp, _index, _union = consensus.resolve_sample_selection(
            sample_names, request_in.sample
        )
    except consensus.ConsensusInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return chrom, request_in.start, request_in.end, genome, sample_stamp


def _document_project(session: Session, document: Document) -> Project | None:
    if not document.sample_id:
        return None
    sample = session.get(Sample, document.sample_id)
    if sample is None:
        return None
    experiment = session.get(Experiment, sample.experiment_id)
    if experiment is None:
        return None
    return session.get(Project, experiment.project_id)


def _execute_queued_consensus(
    run_id: UUID,
    document_id: UUID,
    chrom: str,
    start: int,
    end: int,
    genome: str | None,
    include_filtered: bool = False,
    sample: str | None = None,
    het_mode: str = "alt",
) -> None:
    """Background execution with a fresh session (runs after the request
    commits). Mirrors the analysis-run executor."""
    from app.crud import engine

    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        document = session.get(Document, document_id)
        if run is None or document is None:
            return
        consensus.execute_consensus(
            session,
            run,
            document,
            chrom=chrom,
            start=start,
            end=end,
            genome=genome,
            include_filtered=include_filtered,
            sample=sample,
            het_mode=het_mode,
        )


@router.post(
    "/documents/{document_id}/consensus",
    response_model=AnalysisRunPublic,
    status_code=201,
)
def create_consensus_run(
    session: SessionDep,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
    document_id: UUID,
    request_in: ConsensusRequest,
) -> AnalysisRunPublic:
    """Queue a consensus reconstruction for one region of a variants document."""
    document = session.get(Document, document_id)
    if not document or not crud.get_doc_owned_by(session, current_user.id, document):
        raise HTTPException(status_code=404, detail="Document not found")
    if document.data_type != DataType.variants:
        raise HTTPException(
            status_code=422,
            detail="Consensus runs on variant documents only",
        )

    chrom, start, end, genome, sample_stamp = _validate_request(
        session, document, request_in
    )

    project = _document_project(session, document)
    if project is None:
        raise HTTPException(status_code=500, detail="Document project missing")

    run = runs.create_run(
        session,
        project,
        tool_name=consensus.TOOL_NAME,
        tool_version=consensus.TOOL_VERSION,
        adapter_id=consensus.ADAPTER_ID,
        parameters={
            "chrom": chrom,
            "start": start,
            "end": end,
            "genome": genome,
            "include_filtered": request_in.include_filtered,
            "sample": sample_stamp,
            "het_mode": request_in.het_mode,
            "document_id": str(document.id),
        },
        config_hash=None,
        input_refs=[
            {
                "document_id": str(document.id),
                "sha256": document.sha256,
                "filename": document.filename,
            }
        ],
        actor_user_id=current_user.id,
    )
    background_tasks.add_task(
        _execute_queued_consensus,
        run.id,
        document.id,
        chrom,
        start,
        end,
        genome,
        request_in.include_filtered,
        sample_stamp,
        request_in.het_mode,
    )
    return AnalysisRunPublic.model_validate(run)


def _owned_variants_document(
    session: Session, current_user: CurrentUser, document_id: UUID
) -> Document:
    """The caller's variants document, or the consensus endpoints'
    shared refusals: another user's document is indistinguishable
    from a missing one (404); a non-variants document is 422."""
    document = session.get(Document, document_id)
    if not document or not crud.get_doc_owned_by(session, current_user.id, document):
        raise HTTPException(status_code=404, detail="Document not found")
    if document.data_type != DataType.variants:
        raise HTTPException(
            status_code=422,
            detail="Consensus runs on variant documents only",
        )
    return document


@router.get(
    "/documents/{document_id}/consensus/samples",
    response_model=ConsensusSamplesPublic,
)
def read_consensus_samples(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
) -> ConsensusSamplesPublic:
    """List the VCF header sample names for the sample picker (issue 117).

    Same ownership rule as the consensus run endpoint: another user's
    document is indistinguishable from a missing one (404). A sites-only
    VCF returns an empty list with ``sites_only`` true."""
    document = _owned_variants_document(session, current_user, document_id)
    try:
        samples = consensus.document_sample_names(document)
    except consensus.ConsensusInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return ConsensusSamplesPublic(
        document_id=document.id,
        samples=samples,
        sites_only=not samples,
        default_sample=samples[0] if samples else None,
    )


@router.get(
    "/documents/{document_id}/consensus/regions",
    response_model=ConsensusRegionsPublic,
)
def read_consensus_regions(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
) -> ConsensusRegionsPublic:
    """Suggest starting regions from the document's variants (issue 118).

    Contigs present with variant counts, the first variant, and
    deterministic suggested regions (densest cluster on the main
    contig first) so the panel prefills from the document instead of
    chr1:1-1000. Same ownership rule as the consensus run endpoint:
    another user's document is 404. A document with no variant
    records returns zero counts and no suggestions."""
    document = _owned_variants_document(session, current_user, document_id)
    try:
        regions = consensus.document_variant_regions(
            document, _declared_assembly(session, document)
        )
    except consensus.ConsensusInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return ConsensusRegionsPublic(document_id=document.id, **regions)


def _run_belongs_to_document(run: AnalysisRun, document_id: UUID) -> bool:
    """A consensus run names its input document twice: stamped in the
    parameters at queue time and in ``input_refs`` with the document
    sha256. Either stamp identifies the run as this document's (the
    input_refs check keeps runs queued before the parameter stamp
    discoverable)."""
    if (run.parameters or {}).get("document_id") == str(document_id):
        return True
    return any(
        isinstance(ref, dict) and ref.get("document_id") == str(document_id)
        for ref in run.input_refs or []
    )


@router.get(
    "/documents/{document_id}/consensus/runs",
    response_model=ConsensusRunsPublic,
)
def list_consensus_runs(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> ConsensusRunsPublic:
    """The document's past consensus runs, newest first (issue 119).

    History survives reload: every queued/running/succeeded/failed
    ``variant-consensus`` run for this document, with status, stamped
    parameters, and runtime counts. Same ownership rule as the other
    consensus endpoints: another user's document is 404, a
    non-variants document is 422. The document id lives in JSON
    parameters/input_refs, so candidates are the project's consensus
    runs filtered in Python (per-project volumes are small; the
    variant-dossier history uses the same pattern)."""
    document = _owned_variants_document(session, current_user, document_id)
    project = _document_project(session, document)
    if project is None:
        raise HTTPException(status_code=500, detail="Document project missing")
    candidates = session.exec(
        select(AnalysisRun)
        .where(
            col(AnalysisRun.project_id) == project.id,
            col(AnalysisRun.tool_name) == consensus.TOOL_NAME,
        )
        .order_by(col(AnalysisRun.created_at).desc(), col(AnalysisRun.id).desc())
    ).all()
    history = [run for run in candidates if _run_belongs_to_document(run, document.id)]
    page = history[skip : skip + limit]
    return ConsensusRunsPublic(
        document_id=document.id,
        data=[AnalysisRunPublic.model_validate(run) for run in page],
        count=len(history),
    )


class AnnotateVariantIn(BaseModel):
    chrom: str = Field(max_length=16)
    pos: int = Field(ge=1)
    ref: str = Field(max_length=1000)
    alt: str = Field(max_length=1000)


class AnnotateRequest(BaseModel):
    """Applied variants to annotate (issue 129). Only coordinates and
    alleles are sent upstream to Ensembl VEP."""

    assembly: Literal["GRCh38", "GRCh37"] = "GRCh38"
    variants: list[AnnotateVariantIn] = Field(max_length=200)


@router.post("/documents/{document_id}/consensus/annotate")
def annotate_consensus_variants(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    body: AnnotateRequest,
) -> dict[str, Any]:
    """Transcript/consequence annotation for applied variants via
    Ensembl VEP REST (issue 129). Same ownership rule as the other
    consensus endpoints. Upstream failure returns status
    ``unavailable`` with a source stamp, never a 5xx that blocks the
    reconstruction view."""
    _owned_variants_document(session, current_user, document_id)
    return vep.annotate_variants(
        body.assembly, [v.model_dump() for v in body.variants]
    )


class EvidenceRequest(BaseModel):
    """Applied variants for evidence badges (issue 133). Capped at 50:
    gnomAD/ClinVar are per-variant lookups, not bulk annotation. Only
    coordinates and alleles are sent upstream."""

    assembly: Literal["GRCh38", "GRCh37"] = "GRCh38"
    variants: list[AnnotateVariantIn] = Field(max_length=50)


@router.post("/documents/{document_id}/consensus/evidence")
def evidence_consensus_variants(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    body: EvidenceRequest,
) -> dict[str, Any]:
    """gnomAD + ClinVar evidence badges for applied variants (issue
    133). Same ownership rule as the other consensus endpoints. Each
    source degrades independently to ``unavailable``/``not_observed``
    with stamps; never a 5xx that blocks the reconstruction view."""
    _owned_variants_document(session, current_user, document_id)
    return variant_badges.annotate_evidence(
        body.assembly, [v.model_dump() for v in body.variants]
    )


@router.post("/documents/{document_id}/consensus/protein")
def protein_consensus_variants(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    body: EvidenceRequest,
) -> dict[str, Any]:
    """Protein domain/structure evidence for applied variants
    (Story 67-C, issue 90): UniProt features + AlphaFold pLDDT,
    link-out only, no embedded 3D. Non-missense variants return
    explicit ``not_applicable``; each source degrades independently
    with stamps; never a 5xx that blocks the reconstruction view."""
    _owned_variants_document(session, current_user, document_id)
    return protein_evidence.annotate_protein(
        body.assembly, [v.model_dump() for v in body.variants]
    )


def _project_expression_documents(
    session: Session, document: Document
) -> list[dict[str, Any]]:
    """Own RNA-seq inputs (Story 67-D): expression documents in the
    same project as the variants document, with declared assembly
    for the compatibility gate. Unreadable files are skipped, never
    guessed at."""
    from pathlib import Path

    from app.services.extraction_job import upload_dir
    from app.services.omics_parser import read_text

    project = _document_project(session, document)
    if project is None:
        return []
    rows = session.exec(
        select(Document, Sample, Experiment)
        .join(Sample, col(Document.sample_id) == col(Sample.id))
        .join(Experiment, col(Sample.experiment_id) == col(Experiment.id))
        .where(
            col(Experiment.project_id) == project.id,
            col(Document.data_type) == DataType.expression,
        )
    ).all()
    out: list[dict[str, Any]] = []
    for doc, _sample, _experiment in rows[:10]:
        path = upload_dir() / Path(doc.file_url).name
        if not path.exists():
            continue
        try:
            text = read_text(path)
        except (OSError, ValueError):
            continue
        out.append({
            "filename": doc.filename,
            "text": text,
            "declared_assembly": _declared_assembly(session, doc),
            "sha256": doc.sha256,
        })
    return out


@router.post("/documents/{document_id}/consensus/transcriptomics")
def transcriptomics_consensus_variants(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    body: EvidenceRequest,
) -> dict[str, Any]:
    """Transcriptomics evidence for applied variants (Story 67-D,
    issue 91): GTEx median TPM by tissue for the annotated gene
    plus own RNA-seq gene row from same-project expression
    documents behind a compatibility gate. Splicing evidence is
    explicitly refused (gene-level data cannot measure splicing).
    Expression is context only, never an impact claim."""
    document = _owned_variants_document(session, current_user, document_id)
    return transcriptomics_evidence.annotate_transcriptomics(
        body.assembly,
        [v.model_dump() for v in body.variants],
        _project_expression_documents(session, document),
    )


@router.post("/documents/{document_id}/consensus/literature")
def literature_consensus_variants(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
    body: EvidenceRequest,
) -> dict[str, Any]:
    """Exact-variant literature retrieval (Story 67-E, issue 92),
    non-LLM slice: LitVar 2 + PubMed counts/citations only. No
    summarisation or claim extraction — that remains gated by
    AI-infra stories #58/#62/#63. Gene-level counts are context
    only, never variant evidence."""
    _owned_variants_document(session, current_user, document_id)
    return literature_evidence.annotate_literature(
        body.assembly, [v.model_dump() for v in body.variants]
    )
