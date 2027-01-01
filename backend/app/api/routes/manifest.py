"""Story 35 / issue #53 slice 1 — Reproducibility Passport manifest API.

``GET /entities/{entity_type}/{entity_id}/manifest`` with entity_type in
``project`` / ``document`` / ``run`` / ``finding`` (the issue names
document/run/finding; the project passport is the same assembly over the
whole project). Ownership is tenant-scoped through the owning project:
cross-user or missing entities return 404, never 403, so existence is
not leaked — the same rule as the runs/findings routes and issue #53
acceptance criterion 5.

``?download=true`` sets ``Content-Disposition: attachment`` for the
export surface (slice 3 wires the UI buttons to it).
"""

from enum import Enum
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from app import crud
from app.api.deps import CurrentUser, SessionDep
from app.models import AnalysisRun, Document, Project
from app.services import findings, manifest

router = APIRouter(tags=["manifest"])


class ManifestEntityType(str, Enum):
    project = "project"
    document = "document"
    run = "run"
    finding = "finding"


def _not_found(entity_type: ManifestEntityType) -> HTTPException:
    return HTTPException(
        status_code=404, detail=f"{entity_type.value.capitalize()} not found"
    )


def _owning_project(
    session: SessionDep,
    current_user: CurrentUser,
    entity_type: ManifestEntityType,
    entity_id: UUID,
) -> Project:
    """Resolve the entity's owning project, 404-ing anything not owned."""
    if entity_type is ManifestEntityType.project:
        project = crud.get_project_owned_by(session, current_user.id, entity_id)
        if project is None:
            raise _not_found(entity_type)
        return project
    if entity_type is ManifestEntityType.document:
        document = session.get(Document, entity_id)
        if document is None or not crud.get_doc_owned_by(
            session, current_user.id, document
        ):
            raise _not_found(entity_type)
        sample = crud.get_sample_owned_by(session, current_user.id, document.sample_id)
        experiment = (
            crud.get_experiment_owned_by(session, current_user.id, sample.experiment_id)
            if sample is not None
            else None
        )
        project = (
            crud.get_project_owned_by(session, current_user.id, experiment.project_id)
            if experiment is not None
            else None
        )
        if project is None:
            raise _not_found(entity_type)
        return project
    if entity_type is ManifestEntityType.run:
        run = session.get(AnalysisRun, entity_id)
        project = (
            crud.get_project_owned_by(session, current_user.id, run.project_id)
            if run is not None
            else None
        )
        if project is None:
            raise _not_found(entity_type)
        return project
    finding = findings.get_owned_finding(session, entity_id, current_user.id)
    project = (
        crud.get_project_owned_by(session, current_user.id, finding.project_id)
        if finding is not None
        else None
    )
    if project is None:
        raise _not_found(entity_type)
    return project


@router.get("/entities/{entity_type}/{entity_id}/manifest")
def read_entity_manifest(
    session: SessionDep,
    current_user: CurrentUser,
    entity_type: ManifestEntityType,
    entity_id: UUID,
    download: bool = Query(default=False),
) -> JSONResponse:
    project = _owning_project(session, current_user, entity_type, entity_id)
    payload: dict[str, Any] = manifest.build_manifest(
        session,
        entity_type=entity_type.value,
        entity_id=entity_id,
        project=project,
    )
    headers: dict[str, str] = {}
    if download:
        filename = f"omicterms-manifest-{entity_type.value}-{entity_id}.json"
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return JSONResponse(content=payload, headers=headers)
