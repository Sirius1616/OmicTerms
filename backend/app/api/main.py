from fastapi import APIRouter

from app.api.routes import (
    compatibility,
    consensus,
    documents,
    evidence,
    experiments,
    findings,
    imports,
    jobs,
    login,
    manifest,
    private,
    projects,
    registry,
    runs,
    samples,
    users,
    utils,
    validations,
    variant_evidence,
)

api_router = APIRouter()


api_router.include_router(login.router)
api_router.include_router(jobs.router)
api_router.include_router(utils.router)
api_router.include_router(users.router)
api_router.include_router(private.router)
api_router.include_router(documents.router)
api_router.include_router(documents.upload_router)
api_router.include_router(consensus.router)
api_router.include_router(variant_evidence.router)
api_router.include_router(validations.router)
api_router.include_router(validations.validation_router)
api_router.include_router(projects.router)
api_router.include_router(evidence.router)
api_router.include_router(evidence.edge_router)
api_router.include_router(experiments.router)
api_router.include_router(samples.router)
api_router.include_router(imports.router)
api_router.include_router(runs.router)
api_router.include_router(findings.router)
api_router.include_router(registry.router)
api_router.include_router(compatibility.router)
api_router.include_router(manifest.router)
