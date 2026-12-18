"""GEO (Gene Expression Omnibus) repository adapter.

Pilot: import one authentic public GEO series (GSE100001) with its study
metadata and a processed supplementary file. Data is fetched over HTTPS from
the public NCBI FTP mirror, checksummed on arrival, and mapped into the
Project -> Experiment -> Sample hierarchy. Repository responses are preserved
verbatim wherever possible; nothing is invented.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlmodel import Session, select

from app.core.config import settings
from app.models import (
    DataType,
    Document,
    Experiment,
    ExternalRepoType,
    ImportJob,
    Project,
    ProvenanceActorType,
    RepositoryImport,
    Sample,
)
from app.services import import_jobs as jobsvc
from app.services import provenance

GEO_BASE = "https://ftp.ncbi.nlm.nih.gov/geo/series/"
_RATE_INTERVAL_SECONDS = 0.34
_ACCESSION_RE = re.compile(r"^GSE\d+$")
_PROCESSED_RE = re.compile(r"\.(tsv|csv|txt)(\.gz)?$|fpkm", re.IGNORECASE)


class GeoImportError(Exception):
    """Raised when GEO content cannot be fetched, parsed, or imported."""


@dataclass
class GeoSample:
    accession: str
    title: str


@dataclass
class GeoSeries:
    accession: str
    title: str
    summary: str
    organism: str
    platform_id: str
    pubmed_id: str | None
    supplementary_files: list[str] = field(default_factory=list)
    samples: list[GeoSample] = field(default_factory=list)


def series_prefix(accession: str) -> str:
    """GSE100001 -> GSE100nnn (NCBI FTP family directory)."""
    digits = accession[3:]
    return f"{accession[: len(accession) - len(digits)]}{digits[:-3]}nnn"


def to_https_url(geo_url: str) -> str:
    if geo_url.startswith("ftp://ftp.ncbi.nlm.nih.gov/"):
        return "https://ftp.ncbi.nlm.nih.gov/" + geo_url[len("ftp://ftp.ncbi.nlm.nih.gov/") :]
    return geo_url


class GeoClient:
    """HTTPS client for the public GEO FTP mirror with a local rate cap."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            base_url=GEO_BASE,
            timeout=httpx.Timeout(30.0, read=120.0),
            transport=transport,
            follow_redirects=True,
        )
        self._last_request = 0.0

    def _respect_rate_cap(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < _RATE_INTERVAL_SECONDS:
            time.sleep(_RATE_INTERVAL_SECONDS - elapsed)
        self._last_request = time.monotonic()

    def get(self, path: str) -> httpx.Response:
        self._respect_rate_cap()
        response = self._http.get(path)
        response.raise_for_status()
        return response

    def fetch_series_matrix(self, accession: str) -> str:
        response = self.get(
            f"{series_prefix(accession)}/{accession}"
            f"/matrix/{accession}_series_matrix.txt.gz"
        )
        try:
            return gzip.decompress(response.content).decode("utf-8", errors="replace")
        except (OSError, UnicodeError) as exc:
            raise GeoImportError(f"Cannot decompress series matrix: {exc}") from exc

    def download_file(self, url: str, dest: Path, max_bytes: int) -> tuple[str, int]:
        local_path = url.removeprefix(GEO_BASE)
        digest = hashlib.sha256()
        size = 0
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self._http.stream("GET", local_path) as response:
            response.raise_for_status()
            content_length = response.headers.get("content-length")
            if content_length and int(content_length) > max_bytes:
                raise GeoImportError(
                    f"Remote file too large: {content_length} > {max_bytes} bytes"
                )
            with dest.open("wb") as buffer:
                for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                    size += len(chunk)
                    if size > max_bytes:
                        buffer.close()
                        dest.unlink(missing_ok=True)
                        raise GeoImportError("Download exceeded size cap")
                    buffer.write(chunk)
                    digest.update(chunk)
        return digest.hexdigest(), size


def parse_series_matrix(text: str) -> GeoSeries:
    if not text.lstrip().startswith("!"):
        raise GeoImportError("Not a GEO series matrix file")
    series_fields: dict[str, str] = {}
    supplementary: list[str] = []
    sample_accessions: list[str] = []
    sample_titles: list[str] = []
    organism = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("!"):
            continue
        if stripped in ("!series_matrix_table_begin", "!series_matrix_table_end",
                        "!sample_table_begin", "!sample_table_end"):
            continue
        parts = stripped[1:].split("\t")
        key = parts[0]
        values = [v.strip().strip('"').strip() for v in parts[1:]]
        key = key.removeprefix("!")
        if key == "Series_supplementary_file":
            supplementary.extend(v for v in values if v and v != "NONE")
        elif key in ("Series_geo_accession", "Series_title", "Series_summary",
                     "Series_platform_id", "Series_pubmed_id"):
            series_fields[key] = values[0] if values else ""
        elif key == "Sample_geo_accession":
            sample_accessions.extend(v for v in values if v)
        elif key == "Sample_title":
            sample_titles.extend(v for v in values if v)
        elif key == "Sample_organism_ch1" and not organism and values:
            organism = values[0]
    accession = series_fields.get("Series_geo_accession", "")
    if not accession:
        raise GeoImportError("Series matrix missing accession")
    if not sample_accessions:
        raise GeoImportError("Series matrix missing sample accessions")
    return GeoSeries(
        accession=accession,
        title=series_fields.get("Series_title", ""),
        summary=series_fields.get("Series_summary", ""),
        organism=organism,
        platform_id=series_fields.get("Series_platform_id", ""),
        pubmed_id=series_fields.get("Series_pubmed_id") or None,
        supplementary_files=[to_https_url(u) for u in supplementary],
        samples=[
            GeoSample(
                accession=acc,
                title=sample_titles[i] if i < len(sample_titles) else acc,
            )
            for i, acc in enumerate(sample_accessions)
        ],
    )


def select_processed_file(series: GeoSeries) -> str | None:
    candidates = [u for u in series.supplementary_files if _PROCESSED_RE.search(u)]
    if candidates:
        return candidates[0]
    return series.supplementary_files[0] if series.supplementary_files else None


def _upload_root(upload_dir: str | None) -> Path:
    root = Path(upload_dir or settings.UPLOAD_DIR)
    if root.is_absolute():
        return root
    # A relative UPLOAD_DIR must resolve identically everywhere: the upload
    # route and the extraction worker anchor it at the backend root (the app
    # package's parent), not at this module's directory — anchoring it here
    # wrote imported files into app/uploads/ where nothing could read them.
    from app.services.extraction_job import APP_ROOT

    return APP_ROOT / root


def _hierarchy_for(
    session: Session,
    owner_id: uuid.UUID,
    series: GeoSeries,
    project_id: uuid.UUID | None,
    experiment_id: uuid.UUID | None = None,
) -> tuple[Project, Experiment]:
    """Resolve the target Project/Experiment for an import.

    When ``experiment_id`` is given it wins: the owned experiment is reused
    as-is (its project must be consistent with ``project_id`` when both are
    provided). Otherwise the experiment is auto-created (inside the owned
    project when given, else inside a new project named after the accession).
    """
    experiment: Experiment | None = None
    if experiment_id is not None:
        experiment = session.get(Experiment, experiment_id)
        if experiment is None:
            raise GeoImportError("Experiment not found for owner")
        project_of_experiment = session.get(Project, experiment.project_id)
        if project_of_experiment is None or project_of_experiment.user_id != owner_id:
            raise GeoImportError("Experiment not found for owner")
        if project_id is not None and experiment.project_id != project_id:
            raise GeoImportError("Experiment does not belong to the given project")
        target_project = session.get(Project, experiment.project_id)
        if target_project is None:
            raise GeoImportError("Experiment project missing")
        return target_project, experiment

    project: Project | None = None
    if project_id is not None:
        statement = (
            select(Project)
            .where(Project.id == project_id)
            .where(Project.user_id == owner_id)
        )
        project = session.exec(statement).first()
        if project is None:
            raise GeoImportError("Project not found for owner")
    if project is None:
        project = Project(
            user_id=owner_id,
            name=series.accession,
            description=series.title or None,
        )
        session.add(project)
        session.flush()
    experiment_name = f"{series.accession} {series.title}".strip() or series.accession
    experiment = session.exec(
        select(Experiment)
        .where(Experiment.project_id == project.id)
        .where(Experiment.name == experiment_name)
    ).first()
    if experiment is None:
        experiment = Experiment(project_id=project.id, name=experiment_name)
        session.add(experiment)
        session.flush()
    return project, experiment


def _samples_for(
    session: Session, experiment: Experiment, series: GeoSeries
) -> list[Sample]:
    existing = session.exec(
        select(Sample).where(Sample.experiment_id == experiment.id)
    ).all()
    by_name = {s.name: s for s in existing}
    samples: list[Sample] = []
    for geo_sample in series.samples:
        name = geo_sample.accession
        sample = by_name.get(name)
        if sample is None:
            sample = Sample(experiment_id=experiment.id, name=name)
            session.add(sample)
            session.flush()
        samples.append(sample)
    return samples


def execute_geo_import(
    session: Session,
    *,
    imp: RepositoryImport,
    job: ImportJob,
    owner_id: uuid.UUID,
    accession: str,
    project_id: uuid.UUID | None = None,
    experiment_id: uuid.UUID | None = None,
    http: GeoClient | None = None,
    upload_dir: str | None = None,
    max_bytes: int | None = None,
) -> Document:
    """Run one pending import job to completion (Story 66).

    The caller has already created the RepositoryImport record and its first
    ImportJob (the route does so before scheduling this in-process executor).
    Fetches the series matrix and one processed supplementary file, stores the
    metadata in RepositoryImport.metadata_json, maps the series into the
    Project -> Experiment -> Sample hierarchy, records the file as a Document
    with checksum and repository origin, writes the resolved ids back onto the
    import record, and completes the ImportJob.
    """
    if not _ACCESSION_RE.match(accession or ""):
        # fail the job honestly instead of leaving it pending forever
        jobsvc.claim_job(session, job.id)
        jobsvc.fail_job(session, job.id, "Invalid GEO accession")
        raise GeoImportError("Invalid GEO accession")
    claimed = jobsvc.claim_job(session, job.id)
    if claimed is None:
        raise GeoImportError("Import job cannot be claimed")

    client = http or GeoClient()
    cap = (
        max_bytes
        if max_bytes is not None
        else min(settings.UPLOAD_MAX_SIZE, 20 * 1024 * 1024)
    )

    imported_project_id: uuid.UUID | None = project_id
    try:
        matrix_text = client.fetch_series_matrix(accession)
        series = parse_series_matrix(matrix_text)
        if series.accession != accession:
            raise GeoImportError(
                f"Series mismatch: requested {accession}, fetched {series.accession}"
            )

        fetched_at = datetime.now(UTC).isoformat()
        imp.metadata_json = json.dumps(
            {
                "accession": series.accession,
                "title": series.title,
                "summary": series.summary,
                "organism": series.organism,
                "platform_id": series.platform_id,
                "pubmed_id": series.pubmed_id,
                "samples": [s.accession for s in series.samples],
                "supplementary_files": series.supplementary_files,
                "matrix_url": (
                    f"{GEO_BASE}{series_prefix(accession)}/{accession}"
                    f"/matrix/{accession}_series_matrix.txt.gz"
                ),
                "fetched_at": fetched_at,
                "source": "geo-series-matrix",
            },
            ensure_ascii=False,
        )
        imp.updated_at = datetime.now(UTC)
        session.add(imp)
        session.commit()

        _, experiment = _hierarchy_for(
            session, owner_id, series, project_id, experiment_id
        )
        imported_project_id = experiment.project_id
        samples = _samples_for(session, experiment, series)
        if not samples:
            raise GeoImportError("No samples mapped")
        imp.project_id = experiment.project_id
        imp.experiment_id = experiment.id

        processed_url = select_processed_file(series)
        if processed_url is None:
            raise GeoImportError("No processed supplementary file listed")
        root = _upload_root(upload_dir)
        filename = processed_url.rsplit("/", 1)[-1]
        dest = root / f"{uuid.uuid4()}-{filename}"
        sha256, size = client.download_file(processed_url, dest, cap)

        file_url = f"{settings.API_V1_STR}/{settings.UPLOAD_DIR}/{dest.name}"
        document = Document(
            file_url=file_url,
            sample_id=samples[0].id,
            filename=filename,
            data_type=DataType.expression,
            sha256=sha256,
            size_bytes=size,
            source_repo=ExternalRepoType.geo,
            source_id=series.accession,
            source_url=processed_url,
            fetched_at=datetime.now(UTC),
        )
        session.add(document)
        session.flush()
        imp.document_id = document.id
        imp.provenance_json = json.dumps(
            {
                "type": "import.origin",
                "repo": "geo",
                "accession": series.accession,
                "source_urls": [processed_url],
                "fetched_at": fetched_at,
            },
            ensure_ascii=False,
        )
        session.add(imp)
        session.commit()
        session.refresh(document)

        downloaded_bytes = jobsvc.complete_job(session, job.id, downloaded_bytes=size)
        if downloaded_bytes is None:
            raise GeoImportError("Import job could not be completed")

        provenance.record_import_origin(
            session,
            project_id=imported_project_id,
            repo="geo",
            accession=series.accession,
            source_urls=[processed_url],
            import_id=str(imp.id),
            job_id=str(job.id),
            fetched_at=fetched_at,
        )
        provenance.record(
            session,
            project_id=imported_project_id,
            action="import.succeeded",
            entity_type="import",
            entity_id=str(imp.id),
            actor_type=ProvenanceActorType.job,
            payload={"import_id": str(imp.id), "job_id": str(job.id), "document_id": str(document.id)},
        )
        return document
    except GeoImportError as exc:
        jobsvc.fail_job(session, job.id, str(exc))
        if imported_project_id is not None:
            provenance.record(
                session,
                project_id=imported_project_id,
                action="import.failed",
                entity_type="import",
                entity_id=str(imp.id),
                actor_type=ProvenanceActorType.job,
                payload={"import_id": str(imp.id), "error": str(exc)[:500]},
            )
        raise
    except httpx.HTTPError as exc:
        jobsvc.fail_job(session, job.id, f"HTTP error: {exc}")
        if imported_project_id is not None:
            provenance.record(
                session,
                project_id=imported_project_id,
                action="import.failed",
                entity_type="import",
                entity_id=str(imp.id),
                actor_type=ProvenanceActorType.job,
                payload={"import_id": str(imp.id), "error": f"HTTP error: {exc}"[:500]},
            )
        raise GeoImportError(f"HTTP error: {exc}") from exc
    # Any other failure is recorded on the job below.
    except Exception as exc:
        # Any other failure (disk, DB, provenance) must still reach an
        # honest terminal state instead of leaving the job running.
        session.rollback()
        jobsvc.fail_job(session, job.id, f"Import failed: {exc}"[:2000])
        raise GeoImportError(f"Import failed: {exc}") from exc


def import_geo_series(
    session: Session,
    *,
    owner_id: uuid.UUID,
    accession: str,
    project_id: uuid.UUID | None = None,
    experiment_id: uuid.UUID | None = None,
    http: GeoClient | None = None,
    upload_dir: str | None = None,
    max_bytes: int | None = None,
) -> Document:
    """Convenience wrapper: create the import record + first job, then execute.

    The API route creates the record itself and schedules `execute_geo_import`
    in the background; this wrapper exists for direct service use and tests.
    """
    if not _ACCESSION_RE.match(accession or ""):
        raise GeoImportError("Invalid GEO accession")
    imp = jobsvc.create_import(
        session, owner_id=owner_id, repo=ExternalRepoType.geo, accession=accession
    )
    job = session.exec(
        select(ImportJob).where(ImportJob.import_id == imp.id)
    ).first()
    if job is None:
        raise GeoImportError("Import job missing")
    return execute_geo_import(
        session,
        imp=imp,
        job=job,
        owner_id=owner_id,
        accession=accession,
        project_id=project_id,
        experiment_id=experiment_id,
        http=http,
        upload_dir=upload_dir,
        max_bytes=max_bytes,
    )
