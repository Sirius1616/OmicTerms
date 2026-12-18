"""Story 68-A — region consensus endpoints.

``POST /documents/{document_id}/consensus`` queues a background consensus
run on a variants document (mirrors the analysis-run pattern: in-process
executor, `AnalysisRun` lifecycle, content-addressed artifact). Request-time
validation fails fast with 422 for region/format/assembly problems that are
known before the run starts.
"""

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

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
from app.services import consensus, runs

router = APIRouter(tags=["consensus"])


class ConsensusRequest(BaseModel):
    """One region to reconstruct. ``start``/``end`` are 1-based inclusive;
    ``genome`` is optional when the document declares its assembly.
    ``include_filtered`` opts in to applying non-PASS records (FILTER
    neither "PASS" nor "."); default off, stamped in the run params."""

    chrom: str = Field(max_length=16)
    start: int = Field(ge=1)
    end: int = Field(ge=1)
    genome: str | None = Field(default=None, max_length=8)
    include_filtered: bool = False


def _declared_assembly(session: Session, document: Document) -> str | None:
    metadata = session.exec(
        select(DatasetMetadata).where(DatasetMetadata.document_id == document.id)
    ).first()
    return metadata.genome_assembly if metadata else None


def _validate_request(
    session: Session, document: Document, request_in: ConsensusRequest
) -> tuple[str, int, int, str | None]:
    """Request-time validation: fail fast with 422, never queue a doomed run."""
    chrom = request_in.chrom.strip()
    try:
        consensus.validate_region(chrom, request_in.start, request_in.end)
        genome, assembly, _declared_flag = consensus.resolve_genome(
            request_in.genome, _declared_assembly(session, document)
        )
        consensus.enforce_contig_bounds(
            chrom,
            request_in.start,
            request_in.end,
            assembly,
            consensus.header_contig_lengths(document),
        )
    except consensus.ConsensusInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return chrom, request_in.start, request_in.end, genome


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

    chrom, start, end, genome = _validate_request(session, document, request_in)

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
    )
    return AnalysisRunPublic.model_validate(run)
