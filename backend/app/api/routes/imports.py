from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlmodel import Session, col, select

from app import crud
from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.models import (
    ExternalRepoType,
    ImportJob,
    ImportJobPublic,
    ImportJobsPublic,
    RepositoryImport,
    RepositoryImportPublic,
    RepositoryImportsPublic,
)
from app.services import import_jobs as import_jobs_service

router = APIRouter(prefix="/imports", tags=["imports"])

_REPO_TYPES = {"geo", "ena", "sra", "pride"}
_EXECUTABLE_REPOS = {"geo"}


def _owned_project_or_none(session: Session, user_id: uuid.UUID, project_id: uuid.UUID | None) -> uuid.UUID | None:
    if project_id is None:
        return None
    project = crud.get_project_owned_by(session, user_id, project_id)
    if project is None:
        raise HTTPException(status_code=403, detail="Project not owned by user")
    return project_id


def _owned_experiment_or_none(
    session: Session, user_id: uuid.UUID, experiment_id: uuid.UUID | None
) -> uuid.UUID | None:
    if experiment_id is None:
        return None
    experiment = crud.get_experiment_owned_by(session, user_id, experiment_id)
    if experiment is None:
        raise HTTPException(status_code=403, detail="Experiment not owned by user")
    return experiment_id


def _public_with_job(session: Session, imp: RepositoryImport) -> RepositoryImportPublic:
    """Public shape plus the latest job's observable fields (no extra request)."""
    public = RepositoryImportPublic.model_validate(imp)
    latest = session.exec(
        select(ImportJob)
        .where(ImportJob.import_id == imp.id)
        .order_by(col(ImportJob.created_at).desc())
    ).first()
    if latest is not None:
        public.latest_job_status = latest.status.value
        public.downloaded_bytes = latest.downloaded_bytes
        public.last_error = latest.last_error
    return public


def _execute_queued_import(
    import_id: uuid.UUID,
    owner_id: uuid.UUID,
    accession: str,
    project_id: uuid.UUID | None,
    experiment_id: uuid.UUID | None,
) -> None:
    """In-process executor: runs after the response, in its own session.

    Mirrors the analysis-run executor: failures are recorded on the job and
    import rows by the service, so the UI can show honest terminal states.
    """
    from app.integration.repositories import geo

    with Session(crud.engine) as session:
        imp = import_jobs_service.get_import_owned(session, import_id, owner_id)
        if imp is None:
            return
        job = session.exec(
            select(ImportJob)
            .where(ImportJob.import_id == imp.id)
            .order_by(col(ImportJob.created_at).desc())
        ).first()
        if job is None:
            return
        try:
            document = geo.execute_geo_import(
                session,
                imp=imp,
                job=job,
                owner_id=owner_id,
                accession=accession,
                project_id=project_id,
                experiment_id=experiment_id,
                upload_dir=settings.UPLOAD_DIR,
            )
            # Imported files must go through the same extraction pipeline as
            # manual uploads — otherwise the document stays in `pending`
            # forever with no job queued. Extraction/validation failures are
            # recorded on the document/job by that pipeline and never flip
            # the import record back.
            from app.services.extraction_job import enqueue_extraction_job, process_job

            extraction_job = enqueue_extraction_job(session, document.id)
            process_job(session, extraction_job.id)
        except Exception as exc:  # noqa: BLE001 - recorded on the job below
            import traceback

            print("IMPORT-EXEC-ERR", traceback.format_exc()[:1500])
            # Honest terminal state (issue 108): without this the job and
            # import stayed "running" forever. fail_job only transitions
            # pending/running jobs, so a succeeded import is never flipped
            # by a later extraction failure.
            session.rollback()
            import_jobs_service.fail_job(
                session, job.id, f"Import failed: {exc}"[:2000]
            )
            return


@router.post("/", response_model=RepositoryImportPublic)
def create_import(
    session: SessionDep,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
    repo: str,
    accession: str,
    project_id: uuid.UUID | None = None,
    experiment_id: uuid.UUID | None = None,
    query: str | None = None,
) -> RepositoryImportPublic:
    if repo not in _REPO_TYPES:
        raise HTTPException(status_code=422, detail="Unsupported repository type")
    if repo not in _EXECUTABLE_REPOS:
        raise HTTPException(
            status_code=422,
            detail=f"Repository {repo!r} is planned but not yet supported",
        )
    if not accession or len(accession) > 256:
        raise HTTPException(status_code=422, detail="Invalid accession")
    owned_project_id = _owned_project_or_none(session, current_user.id, project_id)
    owned_experiment_id = _owned_experiment_or_none(session, current_user.id, experiment_id)
    imp = import_jobs_service.create_import(
        session,
        owner_id=current_user.id,
        repo=ExternalRepoType.geo,
        accession=accession,
        project_id=owned_project_id,
        experiment_id=owned_experiment_id,
        query=query,
    )
    background_tasks.add_task(
        _execute_queued_import,
        imp.id,
        current_user.id,
        accession,
        owned_project_id,
        owned_experiment_id,
    )
    return _public_with_job(session, imp)


@router.get("/", response_model=RepositoryImportsPublic)
def list_imports(
    session: SessionDep, current_user: CurrentUser
) -> RepositoryImportsPublic:
    # Unstick imports orphaned by restarts before reporting status, so the
    # UI never shows a perpetual fetching spinner (issue 108).
    import_jobs_service.recover_stale_import_jobs(session)
    imports = session.exec(
        select(RepositoryImport)
        .where(RepositoryImport.owner_id == current_user.id)
        .order_by(col(RepositoryImport.created_at).desc())
    ).all()
    return RepositoryImportsPublic(
        data=[_public_with_job(session, imp) for imp in imports],
        count=len(imports),
    )


@router.get("/{id}", response_model=RepositoryImportPublic)
def get_import(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> RepositoryImportPublic:
    imp = import_jobs_service.get_import_owned(session, id, current_user.id)
    if imp is None:
        raise HTTPException(status_code=404, detail="Import not found")
    return _public_with_job(session, imp)


@router.get("/{id}/jobs", response_model=ImportJobsPublic)
def list_import_jobs(
    session: SessionDep, current_user: CurrentUser, id: uuid.UUID
) -> ImportJobsPublic:
    imp = import_jobs_service.get_import_owned(session, id, current_user.id)
    if imp is None:
        raise HTTPException(status_code=404, detail="Import not found")
    jobs = session.exec(
        select(ImportJob)
        .where(ImportJob.import_id == id)
        .order_by(col(ImportJob.created_at).desc())
    ).all()
    return ImportJobsPublic(
        data=[ImportJobPublic.model_validate(j) for j in jobs],
        count=len(jobs),
    )
