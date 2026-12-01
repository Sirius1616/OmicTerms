"""Story 23 — compatibility pre-flight endpoint.

`GET /experiments/{experiment_id}/compatibility?targets=<uuid>,<uuid>`

Compares documents inside one experiment, pairwise, with the deterministic
rule table in ``app/services/compatibility.py``. No schema change, no
network calls, no persistence: the report is computed on request.
"""

import itertools
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from app import crud
from app.api.deps import CurrentUser, SessionDep
from app.models import (
    CompatibilityCheckPublic,
    CompatibilityPairReport,
    CompatibilityReportsPublic,
    Document,
    Sample,
)
from app.services import compatibility

MAX_TARGETS = 8

router = APIRouter(tags=["compatibility"])


def _owned_experiment(session: SessionDep, current_user: CurrentUser, experiment_id: UUID):
    experiment = crud.get_experiment_owned_by(session, current_user.id, experiment_id)
    if not experiment:
        raise HTTPException(status_code=404, detail="Experiment not found")
    return experiment


def _document_in_experiment(session: SessionDep, experiment_id: UUID, document_id: UUID) -> Document:
    document = session.get(Document, document_id)
    if not document or not document.sample_id:
        raise HTTPException(status_code=404, detail="Document not found in this experiment")
    sample = session.get(Sample, document.sample_id)
    if not sample or sample.experiment_id != experiment_id:
        raise HTTPException(status_code=404, detail="Document not found in this experiment")
    return document


@router.get(
    "/experiments/{experiment_id}/compatibility",
    response_model=CompatibilityReportsPublic,
)
def read_compatibility(
    session: SessionDep,
    current_user: CurrentUser,
    experiment_id: UUID,
    targets: str = Query(
        description="Comma-separated document UUIDs to compare pairwise (2–8, "
        "all belonging to this experiment)."
    ),
    intended_use: str | None = Query(default=None, description="Recorded in the report as context."),
) -> CompatibilityReportsPublic:
    """Deterministic pre-flight: can these datasets be compared or combined?

    Every check cites its provenance and carries remediation text; missing
    declarations produce honest "cannot determine" results, never a pass.
    """
    experiment = _owned_experiment(session, current_user, experiment_id)

    parts = [part.strip() for part in targets.split(",") if part.strip()]
    if len(parts) != len(set(parts)):
        raise HTTPException(status_code=422, detail="Duplicate document ids in targets")
    if len(parts) < 2:
        raise HTTPException(
            status_code=422,
            detail="Provide at least two document ids in targets (comma-separated)",
        )
    if len(parts) > MAX_TARGETS:
        raise HTTPException(
            status_code=422,
            detail=f"Limit to {MAX_TARGETS} documents per compatibility check",
        )

    documents = []
    try:
        document_ids = [UUID(part) for part in parts]
    except ValueError as error:
        raise HTTPException(
            status_code=422, detail=f"Invalid document id in targets: {error}"
        ) from error

    for document_id in document_ids:
        documents.append(
            _document_in_experiment(session, experiment.id, document_id)
        )

    pair_reports = []
    for document_a, document_b in itertools.combinations(documents, 2):
        pair_reports.append(
            compatibility.check_compatibility(
                session, experiment, document_a, document_b, intended_use=intended_use
            )
        )

    return CompatibilityReportsPublic(
        experiment_id=experiment.id,
        intended_use=intended_use,
        count=len(pair_reports),
        reports=[
            CompatibilityPairReport(
                dataset_a_id=report.dataset_a_id,
                dataset_a_name=report.dataset_a_name,
                dataset_b_id=report.dataset_b_id,
                dataset_b_name=report.dataset_b_name,
                intended_use=report.intended_use,
                verdict=report.verdict,
                checks=[
                    CompatibilityCheckPublic(
                        check=check.check,
                        code=check.code,
                        severity=check.severity,
                        result=check.result,
                        detail=check.detail,
                        remediation=check.remediation,
                        provenance=check.provenance,
                    )
                    for check in report.checks
                ],
            )
            for report in pair_reports
        ],
    )
