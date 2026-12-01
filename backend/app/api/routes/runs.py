"""Story 22 + 25 — AnalysisRun endpoints (provenance backbone + compute).

Runs are tenant-scoped through their project: cross-user access returns 404
rather than a 403 to avoid leaking existence. Story 25 adds the execution
endpoints: ``POST /experiments/{id}/analyses`` queues a real computation
(in-process via BackgroundTasks, size-capped in the service) and
``GET /runs/{id}/artifacts`` lists the content-addressed results.
"""

import uuid
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import FileResponse
from sqlmodel import Session, col, func, select

from app import crud
from app.api.deps import CurrentUser, SessionDep
from app.models import (
    AnalysisArtifact,
    AnalysisArtifactPublic,
    AnalysisArtifactsPublic,
    AnalysisRequest,
    AnalysisRun,
    AnalysisRunCreate,
    AnalysisRunPublic,
    AnalysisRunsPublic,
    DataType,
    Document,
    Project,
    Sample,
)
from app.services import analysis, runs

router = APIRouter(tags=["runs"])

TOOL_NAMES = {"de": "differential-expression", "pca": "pca-svd"}


def _execute_queued_analysis(
    run_id: uuid.UUID,
    document_id: uuid.UUID,
    analysis_type: str,
    groups: dict[str, list[str]],
) -> None:
    """Background execution with a fresh session (runs after the request
    commits). Mirrors the extraction-job pattern."""
    from app.crud import engine

    with Session(engine) as session:
        run = session.get(AnalysisRun, run_id)
        document = session.get(Document, document_id)
        if run is None or document is None:
            return
        analysis.execute_analysis(session, run, document, analysis_type, groups)


def _owned_project(
    session: SessionDep, current_user: CurrentUser, project_id: UUID
) -> Project:
    project = crud.get_project_owned_by(session, current_user.id, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _owned_run(
    session: SessionDep, current_user: CurrentUser, run_id: UUID
) -> AnalysisRun:
    run = session.get(AnalysisRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    project = session.get(Project, run.project_id)
    if project is None or project.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.post(
    "/projects/{project_id}/runs",
    response_model=AnalysisRunPublic,
    status_code=201,
)
def create_run(
    session: SessionDep,
    current_user: CurrentUser,
    project_id: UUID,
    run_in: AnalysisRunCreate,
) -> AnalysisRunPublic:
    project = _owned_project(session, current_user, project_id)
    run = runs.create_run(
        session,
        project,
        tool_name=run_in.tool_name,
        tool_version=run_in.tool_version,
        adapter_id=run_in.adapter_id,
        parameters=run_in.parameters,
        config_hash=run_in.config_hash,
        input_refs=run_in.input_refs,
        actor_user_id=current_user.id,
        notes=run_in.notes,
    )
    return AnalysisRunPublic.model_validate(run)


@router.get("/projects/{project_id}/runs", response_model=AnalysisRunsPublic)
def list_project_runs(
    session: SessionDep,
    current_user: CurrentUser,
    project_id: UUID,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> AnalysisRunsPublic:
    project = _owned_project(session, current_user, project_id)
    count = session.exec(
        select(func.count())
        .select_from(AnalysisRun)
        .where(col(AnalysisRun.project_id) == project.id)
    ).one()
    statement = (
        select(AnalysisRun)
        .where(col(AnalysisRun.project_id) == project.id)
        .order_by(col(AnalysisRun.created_at).desc())
        .offset(skip)
        .limit(limit)
    )
    data = [
        AnalysisRunPublic.model_validate(run)
        for run in session.exec(statement).all()
    ]
    return AnalysisRunsPublic(data=data, count=count)


@router.get("/runs/{run_id}", response_model=AnalysisRunPublic)
def read_run(
    session: SessionDep, current_user: CurrentUser, run_id: UUID
) -> AnalysisRunPublic:
    run = _owned_run(session, current_user, run_id)
    return AnalysisRunPublic.model_validate(run)


@router.post(
    "/experiments/{experiment_id}/analyses",
    response_model=AnalysisRunPublic,
    status_code=201,
)
def create_analysis(
    session: SessionDep,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
    experiment_id: UUID,
    request_in: AnalysisRequest,
) -> AnalysisRunPublic:
    """Queue a differential-expression or PCA run on one matrix document."""
    experiment = crud.get_experiment_owned_by(session, current_user.id, experiment_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")
    document = session.get(Document, request_in.dataset_id)
    if not document or not document.sample_id:
        raise HTTPException(status_code=404, detail="Document not found in this experiment")
    sample = session.get(Sample, document.sample_id)
    if not sample or sample.experiment_id != experiment.id:
        raise HTTPException(status_code=404, detail="Document not found in this experiment")
    if document.data_type not in (DataType.expression, DataType.methylation):
        raise HTTPException(
            status_code=422,
            detail="Analyses run on expression or methylation matrix documents only",
        )

    project = session.get(Project, experiment.project_id)
    if project is None:
        raise HTTPException(status_code=500, detail="Experiment project missing")
    run = runs.create_run(
        session,
        project,
        tool_name=TOOL_NAMES[request_in.type],
        tool_version=analysis.TOOL_VERSION,
        adapter_id="extraction-pipeline:v1",
        parameters={"type": request_in.type, "dataset_id": str(document.id), "groups": request_in.groups},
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
        _execute_queued_analysis,
        run.id,
        document.id,
        request_in.type,
        request_in.groups,
    )
    return AnalysisRunPublic.model_validate(run)


@router.get("/runs/{run_id}/artifacts", response_model=AnalysisArtifactsPublic)
def list_run_artifacts(
    session: SessionDep, current_user: CurrentUser, run_id: UUID
) -> AnalysisArtifactsPublic:
    run = _owned_run(session, current_user, run_id)
    artifacts = analysis.list_run_artifacts(session, run.id)
    return AnalysisArtifactsPublic(
        data=[AnalysisArtifactPublic.model_validate(artifact) for artifact in artifacts],
        count=len(artifacts),
    )


@router.get("/runs/{run_id}/artifacts/{artifact_id}")
def download_run_artifact(
    session: SessionDep, current_user: CurrentUser, run_id: UUID, artifact_id: UUID
) -> FileResponse:
    """Serve the stored artifact bytes; sha256 is verifiable client-side."""
    run = _owned_run(session, current_user, run_id)
    artifact = session.get(AnalysisArtifact, artifact_id)
    if not artifact or artifact.run_id != run.id:
        raise HTTPException(status_code=404, detail="Artifact not found")
    from app.services.analysis import artifact_file_path

    path = artifact_file_path(artifact.sha256)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Artifact file missing")
    return FileResponse(path=path, media_type="application/json")


@router.post("/runs/{run_id}/cancel", response_model=AnalysisRunPublic)
def cancel_run(
    session: SessionDep, current_user: CurrentUser, run_id: UUID
) -> AnalysisRunPublic:
    run = _owned_run(session, current_user, run_id)
    if run.status not in ("queued", "running"):
        raise HTTPException(
            status_code=422, detail="Only queued or running runs can be cancelled"
        )
    run = runs.cancel_run(session, run, actor_id=current_user.id)
    return AnalysisRunPublic.model_validate(run)
