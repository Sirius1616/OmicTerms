"""Story 67-A — variant evidence dossier endpoints.

``POST /documents/{document_id}/variant-dossiers`` queues a background
dossier run on a variants document (same in-process executor and
``AnalysisRun`` lifecycle as consensus). ``GET`` lists the document's
dossier runs so the UI can show history; the artifact bytes are served by
the existing ownership-checked run-artifact route.
"""

from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlmodel import Session, col, select

from app import crud
from app.api.deps import CurrentUser, SessionDep
from app.models import (
    AnalysisRun,
    AnalysisRunPublic,
    DataType,
    Document,
    Experiment,
    Project,
    Sample,
)
from app.services import runs, variant_evidence

router = APIRouter(tags=["variant-evidence"])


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


def _list_document_dossier_runs(
    session: Session, project: Project, document_id: UUID
) -> list[AnalysisRun]:
    """The document's dossier runs, newest first (parameters JSON holds the
    document id; small per-project volumes make a Python-side filter fine
    for v1)."""
    candidate_runs = session.exec(
        select(AnalysisRun)
        .where(
            col(AnalysisRun.project_id) == project.id,
            col(AnalysisRun.tool_name) == variant_evidence.TOOL_NAME,
        )
        .order_by(col(AnalysisRun.created_at).desc())
        .limit(200)
    ).all()
    return [
        run
        for run in candidate_runs
        if (run.parameters or {}).get("document_id") == str(document_id)
    ]


def _execute_queued_dossier(run_id: UUID, document_id: UUID) -> None:
    """Background execution with a fresh session (runs after the request
    commits). Mirrors the consensus executor."""
    from app.crud import engine

    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        document = session.get(Document, document_id)
        if run is None or document is None:
            return
        variant_evidence.execute_variant_evidence(session, run, document)


@router.post(
    "/documents/{document_id}/variant-dossiers",
    response_model=AnalysisRunPublic,
    status_code=201,
)
def create_variant_dossier_run(
    session: SessionDep,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
    document_id: UUID,
) -> AnalysisRunPublic:
    """Queue a variant-evidence dossier for one variants document."""
    document = session.get(Document, document_id)
    if not document or not crud.get_doc_owned_by(session, current_user.id, document):
        raise HTTPException(status_code=404, detail="Document not found")
    if document.data_type != DataType.variants:
        raise HTTPException(
            status_code=422,
            detail="Variant evidence dossiers run on variant documents only",
        )

    project = _document_project(session, document)
    if project is None:
        raise HTTPException(status_code=500, detail="Document project missing")

    run = runs.create_run(
        session,
        project,
        tool_name=variant_evidence.TOOL_NAME,
        tool_version=variant_evidence.TOOL_VERSION,
        adapter_id=variant_evidence.ADAPTER_ID,
        parameters={"document_id": str(document.id)},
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
    background_tasks.add_task(_execute_queued_dossier, run.id, document.id)
    return AnalysisRunPublic.model_validate(run)


@router.get(
    "/documents/{document_id}/variant-dossiers",
    response_model=list[AnalysisRunPublic],
)
def list_variant_dossier_runs(
    session: SessionDep,
    current_user: CurrentUser,
    document_id: UUID,
) -> list[AnalysisRunPublic]:
    """The document's variant-evidence dossier runs, newest first."""
    document = session.get(Document, document_id)
    if not document or not crud.get_doc_owned_by(session, current_user.id, document):
        raise HTTPException(status_code=404, detail="Document not found")
    project = _document_project(session, document)
    if project is None:
        raise HTTPException(status_code=500, detail="Document project missing")
    history = _list_document_dossier_runs(session, project, document.id)
    return [AnalysisRunPublic.model_validate(run) for run in history]
