"""Story 66 — repository import execution endpoint (GEO).

Route-level tests for the in-process executor. The network is fully stubbed
with the recorded real-response fixtures (GSE100001), so these verify the
wiring: POST creates the record, the scheduled executor runs it to
`succeeded`, the resolved ids and the imported Document land on the record,
and failures become honest terminal states — without touching NCBI.
"""

import gzip
import json
import uuid
from pathlib import Path

import httpx
import pytest
from sqlmodel import select

from app.core.config import settings
from app.integration.repositories import geo
from app.models import (
    Document,
    EvidenceNode,
    Experiment,
    ExternalRepoType,
    ExtractionStatus,
    ImportJob,
    ImportJobStatus,
    Project,
    RepositoryImport,
    RepositoryImportStatus,
    Sample,
)

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
MATRIX_FIXTURE = FIXTURES / "GSE100001_series_matrix.txt"
FPKM_FIXTURE = FIXTURES / "GSE100001_fpkm_head50.txt.gz"


@pytest.fixture(autouse=True)
def _background_uses_test_db(monkeypatch):
    """The import executor opens a fresh session from ``crud.engine``; point
    that at the test engine so in-process execution lands in the same
    (StaticPool) database."""
    from app import crud
    from tests import conftest

    monkeypatch.setattr(crud, "engine", conftest.engine)


@pytest.fixture()
def upload_env(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.api.routes.documents.run_extraction_job", lambda job_id: None
    )
    return tmp_path


@pytest.fixture()
def relative_upload_env(monkeypatch):
    """Production-like config: a relative UPLOAD_DIR, as the deployed service
    uses. Anchors writes/reads at the backend root; created files are cleaned
    up afterwards so the repository stays clean."""
    monkeypatch.setattr(settings, "UPLOAD_DIR", "uploads")
    monkeypatch.setattr(
        "app.api.routes.documents.run_extraction_job", lambda job_id: None
    )

    from app.services.extraction_job import APP_ROOT

    root = APP_ROOT / "uploads"
    known_before = {p.name for p in root.glob("*")} if root.exists() else set()

    yield root

    for path in root.glob("*"):
        if path.name not in known_before:
            path.unlink()


@pytest.fixture()
def geo_mock_client(monkeypatch):
    """Patches GeoClient so the executor serves recorded real GSE100001
    responses instead of touching the network."""
    matrix_bytes = gzip.compress(MATRIX_FIXTURE.read_bytes())
    fpkm_bytes = FPKM_FIXTURE.read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url.path)
        if "/matrix/" in url and url.endswith("series_matrix.txt.gz"):
            return httpx.Response(200, content=matrix_bytes)
        if url.endswith("GSE100001_genes-2.fpkm_tracking.gz"):
            return httpx.Response(200, content=fpkm_bytes)
        return httpx.Response(404)

    mock_client = geo.GeoClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(geo, "GeoClient", lambda: mock_client)


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


def _user(client, session):
    from tests.utils.user import create_user, login_headers

    email = _email("importer")
    create_user(session, email)
    return login_headers(client, email)


def _make_experiment(client, headers):
    project = client.post(
        "/api/v1/projects/", json={"name": f"P-{uuid.uuid4().hex[:6]}"}, headers=headers
    ).json()
    experiment = client.post(
        f"/api/v1/projects/{project['id']}/experiments",
        json={"name": "Experiment"},
        headers=headers,
    ).json()
    return project["id"], experiment["id"]


def _get_import(client, headers, import_id):
    return client.get(f"/api/v1/imports/{import_id}", headers=headers).json()


def test_post_import_executes_to_success(
    upload_env, geo_mock_client, client, session
):
    headers = _user(client, session)
    response = client.post(
        "/api/v1/imports/",
        params={"repo": "geo", "accession": "GSE100001"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    created = response.json()
    assert created["status"] == "pending"

    imp = _get_import(client, headers, created["id"])
    assert imp["status"] == RepositoryImportStatus.succeeded.value
    assert imp["latest_job_status"] == ImportJobStatus.succeeded.value
    assert imp["downloaded_bytes"] > 0
    assert imp["project_id"] is not None
    assert imp["experiment_id"] is not None
    assert imp["document_id"] is not None

    metadata = json.loads(imp["metadata_json"])
    assert metadata["accession"] == "GSE100001"
    assert metadata["organism"] == "Rattus"
    assert metadata["title"].startswith("mRNA expression profiling")

    document = session.get(Document, uuid.UUID(imp["document_id"]))
    assert document is not None
    assert document.source_repo == ExternalRepoType.geo
    assert document.source_id == "GSE100001"
    assert document.source_url is not None and document.source_url.startswith(
        "https://ftp.ncbi.nlm.nih.gov/"
    )
    assert document.sha256 and len(document.sha256) == 64
    assert document.size_bytes == imp["downloaded_bytes"]

    # regression: imported files must run through the same extraction
    # pipeline as manual uploads — never stuck in `pending` forever, and the
    # gzip-wrapped FPKM matrix must be parsed into machine-readable structure
    assert document.extraction_status == ExtractionStatus.success
    structure = json.loads(document.raw_extracted_json or "{}")
    assert structure["__meta"]["dataset_kind"] == "expression"
    assert structure["kind"] == "matrix"

    samples = session.exec(
        select(Sample).where(Sample.experiment_id == uuid.UUID(imp["experiment_id"]))
    ).all()
    assert len(samples) == 6
    assert samples[0].name.startswith("GSM")

    jobs = client.get(f"/api/v1/imports/{created['id']}/jobs", headers=headers).json()
    assert jobs["count"] == 1
    assert jobs["data"][0]["status"] == ImportJobStatus.succeeded.value


def test_post_import_targets_existing_experiment(
    upload_env, geo_mock_client, client, session
):
    headers = _user(client, session)
    project_id, experiment_id = _make_experiment(client, headers)
    created = client.post(
        "/api/v1/imports/",
        params={
            "repo": "geo",
            "accession": "GSE100001",
            "project_id": project_id,
            "experiment_id": experiment_id,
        },
        headers=headers,
    ).json()

    imp = _get_import(client, headers, created["id"])
    assert imp["status"] == RepositoryImportStatus.succeeded.value
    assert imp["project_id"] == project_id
    assert imp["experiment_id"] == experiment_id

    samples = session.exec(
        select(Sample).where(Sample.experiment_id == uuid.UUID(experiment_id))
    ).all()
    assert len(samples) == 6

    from app.models import Project

    owned_projects = session.exec(
        select(Project).where(Project.user_id == uuid.UUID(created["owner_id"]))
    ).all()
    assert len(owned_projects) == 1, "no auto-created project expected"


def test_post_import_failure_records_last_error(
    upload_env, client, session, monkeypatch
):
    """A fetch that cannot produce a processed file lands in `failed` with an
    actionable message on both job and import rows."""
    headers = _user(client, session)
    matrix_bytes = gzip.compress(MATRIX_FIXTURE.read_bytes())

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url.path)
        if "/matrix/" in url:
            return httpx.Response(200, content=matrix_bytes)
        return httpx.Response(404)

    mock_client = geo.GeoClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(geo, "GeoClient", lambda: mock_client)

    created = client.post(
        "/api/v1/imports/",
        params={"repo": "geo", "accession": "GSE100001"},
        headers=headers,
    ).json()

    imp = _get_import(client, headers, created["id"])
    assert imp["status"] == RepositoryImportStatus.failed.value
    assert imp["latest_job_status"] == ImportJobStatus.failed.value
    assert imp["last_error"] is not None and imp["last_error"].strip()
    assert imp["document_id"] is None
    # the partially-mapped hierarchy persists (honest partial state), but no
    # document was produced:
    assert imp["project_id"] is not None


def test_invalid_accession_fails_without_network(
    upload_env, client, session, monkeypatch
):
    """Accession validation fails the run before any HTTP request is made."""

    def factory() -> geo.GeoClient:
        raise AssertionError("no network client may be constructed")

    monkeypatch.setattr(geo, "GeoClient", factory)
    headers = _user(client, session)
    created = client.post(
        "/api/v1/imports/",
        params={"repo": "geo", "accession": "not-a-gse"},
        headers=headers,
    ).json()
    imp = _get_import(client, headers, created["id"])
    assert imp["status"] == RepositoryImportStatus.failed.value
    assert "Invalid GEO accession" in (imp["last_error"] or "")


def test_non_geo_repo_returns_422(upload_env, client, session):
    headers = _user(client, session)
    response = client.post(
        "/api/v1/imports/",
        params={"repo": "ena", "accession": "ERR123456"},
        headers=headers,
    )
    assert response.status_code == 422
    assert "not yet supported" in response.json()["detail"]

    unknown = client.post(
        "/api/v1/imports/",
        params={"repo": "zenodo", "accession": "X"},
        headers=headers,
    )
    assert unknown.status_code == 422


def test_delete_imported_document_clears_import_link(
    upload_env, geo_mock_client, client, session
):
    """Regression: the RepositoryImport.document_id FK must not block
    document deletion — deleting an imported file succeeds and the import
    record keeps its history with the link cleared."""
    headers = _user(client, session)
    created = client.post(
        "/api/v1/imports/",
        params={"repo": "geo", "accession": "GSE100001"},
        headers=headers,
    ).json()
    imp = _get_import(client, headers, created["id"])
    assert imp["document_id"] is not None
    document_id = imp["document_id"]

    response = client.delete(f"/api/v1/documents/{document_id}", headers=headers)
    assert response.status_code == 204, response.text

    imp = _get_import(client, headers, created["id"])
    assert imp["document_id"] is None
    assert imp["status"] == RepositoryImportStatus.succeeded.value
    assert session.get(Document, uuid.UUID(document_id)) is None


def test_delete_experiment_with_import_succeeds(
    upload_env, geo_mock_client, client, session
):
    """Regression: the RepositoryImport.experiment_id FK must not block
    experiment deletion — an experiment that received imports deletes cleanly
    together with its import records (and their job rows); the history stays
    in the provenance event log."""
    headers = _user(client, session)
    project_id, experiment_id = _make_experiment(client, headers)
    created = client.post(
        "/api/v1/imports/",
        params={
            "repo": "geo",
            "accession": "GSE100001",
            "project_id": project_id,
            "experiment_id": experiment_id,
        },
        headers=headers,
    ).json()
    imp = _get_import(client, headers, created["id"])
    assert imp["status"] == RepositoryImportStatus.succeeded.value
    assert imp["experiment_id"] == experiment_id

    response = client.delete(f"/api/v1/experiments/{experiment_id}", headers=headers)
    assert response.status_code == 204, response.text

    assert session.get(Experiment, uuid.UUID(experiment_id)) is None
    imports = session.exec(
        select(RepositoryImport).where(RepositoryImport.id == uuid.UUID(created["id"]))
    ).all()
    assert imports == []
    jobs = session.exec(
        select(ImportJob).where(ImportJob.import_id == uuid.UUID(created["id"]))
    ).all()
    assert jobs == []
    samples = session.exec(
        select(Sample).where(Sample.experiment_id == uuid.UUID(experiment_id))
    ).all()
    assert samples == []


def test_delete_project_with_project_level_import_succeeds(
    upload_env, geo_mock_client, client, session
):
    """Regression: the RepositoryImport.project_id FK must not block project
    deletion for imports that were never bound to an experiment. The import
    route always binds an experiment, so this one is created through the
    service directly (owner: the logged-in user)."""
    from tests.utils.user import create_user, login_headers

    email = f"project-importer-{uuid.uuid4().hex[:8]}@example.com"
    user = create_user(session, email)
    headers = login_headers(client, email)
    project = client.post(
        "/api/v1/projects/", json={"name": f"P-{uuid.uuid4().hex[:6]}"}, headers=headers
    ).json()

    from app.services import import_jobs

    imp_row = import_jobs.create_import(
        session,
        owner_id=user.id,
        repo=ExternalRepoType.geo,
        accession="GSE100001",
        project_id=uuid.UUID(project["id"]),
        experiment_id=None,
    )
    assert imp_row.experiment_id is None
    import_id = imp_row.id

    response = client.delete(f"/api/v1/projects/{project['id']}", headers=headers)
    assert response.status_code == 204, response.text

    assert session.get(Project, uuid.UUID(project["id"])) is None
    assert session.get(RepositoryImport, import_id) is None
    jobs = session.exec(
        select(ImportJob).where(ImportJob.import_id == import_id)
    ).all()
    assert jobs == []


def test_delete_experiment_removes_tree_evidence_nodes(
    upload_env, geo_mock_client, client, session
):
    """Deleting an experiment must remove the evidence nodes of everything in
    its tree (samples, documents), not just the experiment node — no ghost
    entities left in the graph."""
    headers = _user(client, session)
    project_id, experiment_id = _make_experiment(client, headers)
    client.post(
        "/api/v1/imports/",
        params={
            "repo": "geo",
            "accession": "GSE100001",
            "project_id": project_id,
            "experiment_id": experiment_id,
        },
        headers=headers,
    ).json()

    nodes_before = session.exec(
        select(EvidenceNode).where(EvidenceNode.project_id == uuid.UUID(project_id))
    ).all()
    assert len(nodes_before) > 0

    response = client.delete(f"/api/v1/experiments/{experiment_id}", headers=headers)
    assert response.status_code == 204, response.text

    nodes_after = session.exec(
        select(EvidenceNode).where(EvidenceNode.project_id == uuid.UUID(project_id))
    ).all()
    # The project node and project-scoped run nodes (the extraction run of the
    # import) legitimately outlive the experiment; every tree entity's node
    # must be gone.
    ghosts = [
        node
        for node in nodes_after
        if node.entity_type in ("document", "sample", "experiment")
    ]
    assert ghosts == []


def test_import_with_relative_upload_dir_serves_file_and_extracts(
    relative_upload_env, geo_mock_client, client, session
):
    """Regression: with the production-like relative UPLOAD_DIR, the imported
    file must land where the extraction worker and the download route read it
    (the backend root), not inside the app package directory. Previously the
    import row said `succeeded` while extraction failed with FileNotFoundError
    and the file download 404'd."""
    from app.services.extraction_job import APP_ROOT

    headers = _user(client, session)
    created = client.post(
        "/api/v1/imports/",
        params={"repo": "geo", "accession": "GSE100001"},
        headers=headers,
    ).json()
    imp = _get_import(client, headers, created["id"])
    assert imp["status"] == RepositoryImportStatus.succeeded.value

    document_id = imp["document_id"]
    assert document_id
    doc = client.get(f"/api/v1/documents/{document_id}", headers=headers).json()
    assert doc["extraction_status"] == ExtractionStatus.success.value

    filename = Path(doc["file_url"]).name
    stored = APP_ROOT / "uploads" / filename
    assert stored.exists()

    response = client.get(f"/api/v1/uploads/{filename}", headers=headers)
    assert response.status_code == 200, response.text
    assert len(response.content) > 0


def test_delete_project_with_full_import_and_extraction_run_succeeds(
    upload_env, geo_mock_client, client, session
):
    """Regression: AnalysisRun.project_id is a real FK and every import creates
    an extraction run (even a failed one), so deleting a project that contains
    an import must remove the run history too — artifacts first — or the FK
    blocks the delete with a 500."""
    from app.models import AnalysisArtifact, AnalysisRun

    headers = _user(client, session)
    created = client.post(
        "/api/v1/imports/",
        params={"repo": "geo", "accession": "GSE100001"},
        headers=headers,
    ).json()
    imp = _get_import(client, headers, created["id"])
    assert imp["status"] == RepositoryImportStatus.succeeded.value
    project_id = imp["project_id"]
    assert project_id

    runs = session.exec(
        select(AnalysisRun).where(AnalysisRun.project_id == uuid.UUID(project_id))
    ).all()
    assert len(runs) > 0
    run_ids = [run.id for run in runs]

    response = client.delete(f"/api/v1/projects/{project_id}", headers=headers)
    assert response.status_code == 204, response.text

    assert session.get(Project, uuid.UUID(project_id)) is None
    remaining_runs = session.exec(
        select(AnalysisRun).where(AnalysisRun.project_id == uuid.UUID(project_id))
    ).all()
    assert remaining_runs == []
    artifacts = session.exec(
        select(AnalysisArtifact).where(AnalysisArtifact.run_id.in_(run_ids))
    ).all()
    assert artifacts == []
