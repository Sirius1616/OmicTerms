"""Story 35 / issue #53 slice 1 — Reproducibility Passport manifest API.

Covers the slice-1 acceptance surface:

1. a seeded project manifest assembles documents (sha256 + declared
   metadata), validation runs, analysis/consensus runs with the
   input→artifact hash chain, variant-evidence source stamps (stamps
   and counts only, no per-variant values), findings with cited
   evidence, and the provenance-event subset;
2. the manifest validates against the published JSON schema in the repo;
3. determinism — two exports differ only in ``generated_at`` and carry
   the identical ``content_hash`` (recomputed independently in the test);
4. ownership — cross-user and unauthenticated access is 404/401 with no
   data leak, for every entity type;
5. a legacy document (no checksum/metadata/upload event) yields
   ``missing_provenance`` warnings instead of failing;
6. an empty project yields an empty, valid manifest;
7. no secrets and no extracted text anywhere in the payload;
8. ``?download=true`` sets Content-Disposition.
"""

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime

import pytest

from app.models import (
    AnalysisArtifact,
    AnalysisRun,
    AnalysisRunStatus,
    CoordinateSystem,
    DatasetMetadata,
    DataType,
    Document,
    Experiment,
    Finding,
    FindingEvidence,
    FindingEvidenceRole,
    FindingEvidenceTarget,
    Project,
    ProvenanceActorType,
    ProvenanceEvent,
    Sample,
    ValidationIssue,
    ValidationRun,
    ValidationSeverity,
)
from app.services import artifacts, manifest
from tests.utils.user import create_user, login_headers

pytestmark = pytest.mark.integration

DOC_SHA = "a" * 64
CLINVAR_SHA = "b" * 64
GNOMAD_SHA = "c" * 64


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


def _user(client, session, prefix="manifest-owner"):
    email = _email(prefix)
    user = create_user(session, email)
    return user, login_headers(client, email)


@pytest.fixture()
def upload_env(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    return tmp_path


def _seed_project(session, owner) -> dict:
    """A project with one of everything the manifest assembles."""
    project = Project(user_id=owner.id, name=f"P-{uuid.uuid4().hex[:6]}",
                      description="TP53 audit")
    session.add(project)
    session.commit()
    session.refresh(project)
    experiment = Experiment(name="Baseline", project_id=project.id)
    session.add(experiment)
    session.commit()
    session.refresh(experiment)
    sample = Sample(name="Sample one", experiment_id=experiment.id)
    session.add(sample)
    session.commit()
    session.refresh(sample)

    document = Document(
        file_url="/api/v1/uploads/internal-secret-path.vcf",
        filename="tp53.vcf",
        sample_id=sample.id,
        data_type=DataType.variants,
        sha256=DOC_SHA,
        size_bytes=1234,
        raw_extracted_json='{"extracted": "FULL EXTRACTED TEXT MARKER"}',
    )
    session.add(document)
    session.commit()
    session.refresh(document)
    session.add(DatasetMetadata(
        document_id=document.id,
        genome_assembly="GRCh38",
        coordinate_system=CoordinateSystem.one_based,
        source_tool="bcftools",
        source_tool_version="1.19",
        reference_database="Ensembl",
    ))

    validation = ValidationRun(
        subject_id=document.id,
        document_id=document.id,
        validator_set_version="1.0",
        finished_at=datetime.now(UTC),
    )
    session.add(validation)
    session.commit()
    session.refresh(validation)
    session.add(ValidationIssue(
        run_id=validation.id,
        code="vcf.contig_length_mismatch",
        severity=ValidationSeverity.warning,
        message="Contig length differs from assembly",
        field="##contig",
    ))

    consensus_run = AnalysisRun(
        project_id=project.id,
        tool_name="variant-consensus",
        tool_version="1.0",
        adapter_id="reference:ucsc:v1",
        parameters={"document_id": str(document.id), "chrom": "17",
                    "api_token": "should-never-appear"},
        config_hash="d" * 64,
        input_refs=[{"document_id": str(document.id), "sha256": DOC_SHA,
                     "filename": "tp53.vcf"}],
        status=AnalysisRunStatus.succeeded,
        runtime_info={"counts": {"records": 6, "applied": 4, "skipped": 2}},
        actor_user_id=owner.id,
    )
    session.add(consensus_run)
    session.commit()
    session.refresh(consensus_run)
    _path, digest, file_url, size = artifacts.store_artifact(
        consensus_run.id, uuid.uuid4(),
        {"kind": "consensus_sequence", "counts": {"applied": 4}},
    )
    consensus_artifact = AnalysisArtifact(
        run_id=consensus_run.id, kind="consensus_sequence", sha256=digest,
        file_url=file_url, size_bytes=size,
    )
    session.add(consensus_artifact)
    consensus_run.output_refs = [
        {"artifact_id": str(consensus_artifact.id),
         "kind": "consensus_sequence", "sha256": digest}
    ]
    session.add(consensus_run)

    dossier_run = AnalysisRun(
        project_id=project.id,
        tool_name=manifest.VARIANT_EVIDENCE_TOOL,
        tool_version="1.0",
        adapter_id="reference:open:v1",
        parameters={"document_id": str(document.id)},
        input_refs=[{"document_id": str(document.id), "sha256": DOC_SHA}],
        status=AnalysisRunStatus.succeeded,
        runtime_info={
            "assembly": "grch38",
            "assembly_declared": True,
            "counts": {"records": 6, "included": 6},
            "clinvar_matched": 1,
            "sources": {"clinvar": CLINVAR_SHA, "gnomad": GNOMAD_SHA,
                        "vep": None},
        },
        actor_user_id=owner.id,
    )
    session.add(dossier_run)
    session.commit()
    session.refresh(dossier_run)
    _path, dossier_digest, dossier_url, dossier_size = artifacts.store_artifact(
        dossier_run.id, uuid.uuid4(),
        {
            "kind": "variant_evidence_dossier",
            "sources": {
                "clinvar": {
                    "source": "clinvar",
                    "version_sha256": CLINVAR_SHA,
                    "fetched_at": "2026-12-01T00:00:00Z",
                    "source_url": "https://example.org/clinvar",
                    "records": 100,
                },
                "gnomad": {
                    "source": "gnomad",
                    "version_sha256": GNOMAD_SHA,
                    "fetched_at": "2026-12-02T00:00:00Z",
                    "records": 200,
                },
                "vep": {"source": "vep",
                        "note": "no snapshot file is configured"},
            },
            # Per-variant values must never reach the manifest.
            "variants": [{"key": "17:7674220:C:T",
                          "clinvar": {"clinical_significance": "Pathogenic"},
                          "gnomad": {"grpmax_af": 0.0001},
                          "alpha_missense": 0.986}],
        },
    )
    dossier_artifact = AnalysisArtifact(
        run_id=dossier_run.id, kind="variant_evidence_dossier",
        sha256=dossier_digest, file_url=dossier_url, size_bytes=dossier_size,
    )
    session.add(dossier_artifact)
    dossier_run.output_refs = [
        {"artifact_id": str(dossier_artifact.id),
         "kind": "variant_evidence_dossier", "sha256": dossier_digest}
    ]
    session.add(dossier_run)

    finding = Finding(
        project_id=project.id,
        title="TP53 R175H is present",
        summary="Variant called in the audit sample.",
        created_by=owner.id,
    )
    session.add(finding)
    session.commit()
    session.refresh(finding)
    session.add(FindingEvidence(
        finding_id=finding.id,
        target_type=FindingEvidenceTarget.document,
        target_id=str(document.id),
        role=FindingEvidenceRole.primary,
        quote_or_field={"field": "17:7674220", "source_sha256": DOC_SHA},
        added_by=owner.id,
    ))
    session.add(FindingEvidence(
        finding_id=finding.id,
        target_type=FindingEvidenceTarget.run,
        target_id=str(dossier_run.id),
        role=FindingEvidenceRole.supporting,
        added_by=owner.id,
    ))

    for action, entity_type, entity_id in [
        ("project.created", "project", str(project.id)),
        ("document.uploaded", "document", str(document.id)),
        ("run.succeeded", "run", str(consensus_run.id)),
        ("finding.created", "finding", str(finding.id)),
    ]:
        session.add(ProvenanceEvent(
            project_id=project.id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_type=ProvenanceActorType.user,
            actor_id=owner.id,
            payload={"filename": "tp53.vcf", "password": "should-never-appear"},
        ))
    session.commit()
    return {
        "project": project,
        "document": document,
        "validation": validation,
        "consensus_run": consensus_run,
        "consensus_artifact": consensus_artifact,
        "dossier_run": dossier_run,
        "dossier_artifact": dossier_artifact,
        "finding": finding,
    }


def _get(client, headers, entity_type, entity_id, **params):
    return client.get(
        f"/api/v1/entities/{entity_type}/{entity_id}/manifest",
        headers=headers,
        params=params,
    )


# --- minimal JSON-schema checker for the subset the published schema uses ---

def _check_schema(schema, value, root, path="$"):
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/$defs/"), ref
        _check_schema(root["$defs"][ref.removeprefix("#/$defs/")],
                      value, root, path)
        return
    types = schema.get("type")
    if types is not None:
        if isinstance(types, str):
            types = [types]
        def _matches(kind):
            return {
                "object": isinstance(value, dict),
                "array": isinstance(value, list),
                "string": isinstance(value, str),
                "integer": isinstance(value, int) and not isinstance(value, bool),
                "boolean": isinstance(value, bool),
                "null": value is None,
            }[kind]
        assert any(_matches(kind) for kind in types), (
            f"{path}: {value!r} is not {'/'.join(types)}"
        )
        if value is None:
            return
    if "enum" in schema:
        assert value in schema["enum"], f"{path}: {value!r} not in enum"
    if "pattern" in schema and isinstance(value, str):
        assert re.fullmatch(schema["pattern"], value), f"{path}: pattern"
    if isinstance(value, dict):
        for key in schema.get("required", []):
            assert key in value, f"{path}: missing required {key}"
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(properties)
            assert not extra, f"{path}: unexpected keys {extra}"
        for key, item in value.items():
            if key in properties:
                _check_schema(properties[key], item, root, f"{path}.{key}")
            elif isinstance(schema.get("additionalProperties"), dict):
                _check_schema(schema["additionalProperties"], item, root,
                              f"{path}.{key}")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            _check_schema(schema["items"], item, root, f"{path}[{index}]")


def test_project_manifest_assembles_full_closure(upload_env, client, session):
    owner, headers = _user(client, session)
    seeded = _seed_project(session, owner)
    response = _get(client, headers, "project", seeded["project"].id)
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["schema_version"] == "1.0"
    assert body["kind"] == "reproducibility_manifest"
    assert "not a guarantee of reproducibility" in body["integrity_statement"]
    assert body["entity"] == {
        "type": "project", "id": str(seeded["project"].id), "sha256": None,
    }
    assert body["counts"] == {
        "documents": 1, "validation_runs": 1, "runs": 2, "artifacts": 2,
        "findings": 1, "events": 4,
    }

    document = body["documents"][0]
    assert document["sha256"] == DOC_SHA
    assert document["metadata"]["genome_assembly"] == "GRCh38"
    assert document["metadata"]["coordinate_system"] == "1-based"
    assert document["metadata"]["source_tool"] == "bcftools"

    validation = body["validation_runs"][0]
    assert validation["validator_set_version"] == "1.0"
    assert validation["issue_counts"] == {
        "error": 0, "warning": 1, "info": 0, "skipped": 0, "total": 1,
    }

    runs = {run["tool_name"]: run for run in body["runs"]}
    consensus = runs["variant-consensus"]
    assert consensus["hash_chain"]["input_sha256"] == [DOC_SHA]
    assert consensus["hash_chain"]["output_sha256"] == [
        seeded["consensus_artifact"].sha256
    ]
    assert consensus["hash_chain"]["config_hash"] == "d" * 64
    assert consensus["artifacts"][0]["kind"] == "consensus_sequence"

    dossier = body["variant_evidence"]
    assert len(dossier) == 1
    entry = dossier[0]
    assert entry["run_id"] == str(seeded["dossier_run"].id)
    assert entry["stamp_source"] == "artifact"
    assert entry["sources"]["clinvar"]["version_sha256"] == CLINVAR_SHA
    assert entry["sources"]["clinvar"]["fetched_at"] == "2026-12-01T00:00:00Z"
    assert entry["sources"]["gnomad"]["version_sha256"] == GNOMAD_SHA
    assert entry["counts"] == {"records": 6, "included": 6}
    assert entry["artifact_refs"][0]["sha256"] == seeded["dossier_artifact"].sha256

    finding = body["findings"][0]
    assert [e["role"] for e in finding["evidence"]] == ["primary", "supporting"]
    assert {e["action"] for e in body["events"]} == {
        "project.created", "document.uploaded", "run.succeeded",
        "finding.created",
    }
    # The only gap in this seed: VEP was never configured/stamped.
    assert [w["code"] for w in body["missing_provenance"]] == [
        "variant_evidence_source_unstamped"
    ]
    assert body["missing_provenance_count"] == 1


def test_manifest_validates_against_published_schema(upload_env, client, session):
    owner, headers = _user(client, session)
    seeded = _seed_project(session, owner)
    schema = json.loads(manifest.SCHEMA_PATH.read_text())
    for entity_type, entity in [
        ("project", seeded["project"]),
        ("document", seeded["document"]),
        ("run", seeded["consensus_run"]),
        ("finding", seeded["finding"]),
    ]:
        response = _get(client, headers, entity_type, entity.id)
        assert response.status_code == 200, response.text
        _check_schema(schema, response.json(), schema)


def test_manifest_is_deterministic_and_hash_verifiable(upload_env, client, session):
    owner, headers = _user(client, session)
    seeded = _seed_project(session, owner)
    first = _get(client, headers, "project", seeded["project"].id).json()
    second = _get(client, headers, "project", seeded["project"].id).json()
    assert first["content_hash"] == second["content_hash"]
    stripped_first = {k: v for k, v in first.items()
                      if k not in {"generated_at", "content_hash"}}
    stripped_second = {k: v for k, v in second.items()
                       if k not in {"generated_at", "content_hash"}}
    assert stripped_first == stripped_second
    # Independently recompute the content hash from the wire payload.
    canonical = json.dumps(stripped_first, sort_keys=True,
                           allow_nan=False).encode("utf-8")
    assert hashlib.sha256(canonical).hexdigest() == first["content_hash"]


def test_entity_manifests_scope_their_closure(upload_env, client, session):
    owner, headers = _user(client, session)
    seeded = _seed_project(session, owner)

    document_manifest = _get(
        client, headers, "document", seeded["document"].id).json()
    assert document_manifest["entity"]["sha256"] == DOC_SHA
    assert document_manifest["counts"]["documents"] == 1
    assert document_manifest["counts"]["runs"] == 2
    assert document_manifest["counts"]["findings"] == 1

    run_manifest = _get(
        client, headers, "run", seeded["consensus_run"].id).json()
    assert [r["id"] for r in run_manifest["runs"]] == [
        str(seeded["consensus_run"].id)
    ]
    assert [d["id"] for d in run_manifest["documents"]] == [
        str(seeded["document"].id)
    ]
    assert run_manifest["variant_evidence"] == []

    finding_manifest = _get(
        client, headers, "finding", seeded["finding"].id).json()
    assert [f["id"] for f in finding_manifest["findings"]] == [
        str(seeded["finding"].id)
    ]
    # Evidence cites the document and the dossier run; both are included.
    assert [d["id"] for d in finding_manifest["documents"]] == [
        str(seeded["document"].id)
    ]
    assert [r["id"] for r in finding_manifest["runs"]] == [
        str(seeded["dossier_run"].id)
    ]
    assert len(finding_manifest["variant_evidence"]) == 1


def test_cross_user_and_unauthenticated_denied_without_leak(
        upload_env, client, session):
    owner, _headers = _user(client, session)
    seeded = _seed_project(session, owner)
    _other, other_headers = _user(client, session, prefix="manifest-other")

    for entity_type, entity in [
        ("project", seeded["project"]),
        ("document", seeded["document"]),
        ("run", seeded["consensus_run"]),
        ("finding", seeded["finding"]),
    ]:
        response = _get(client, other_headers, entity_type, entity.id)
        assert response.status_code == 404, (entity_type, response.text)
        assert "tp53" not in response.text
        assert DOC_SHA not in response.text
        # Indistinguishable from a genuinely missing entity.
        missing = _get(client, other_headers, entity_type, uuid.uuid4())
        assert missing.status_code == 404
        assert missing.json() == response.json()

    unauthenticated = client.get(
        f"/api/v1/entities/project/{seeded['project'].id}/manifest")
    assert unauthenticated.status_code == 401


def test_legacy_document_yields_missing_provenance_not_failure(
        upload_env, client, session):
    owner, headers = _user(client, session)
    project = Project(user_id=owner.id, name=f"P-{uuid.uuid4().hex[:6]}")
    session.add(project)
    session.commit()
    session.refresh(project)
    experiment = Experiment(name="Legacy", project_id=project.id)
    session.add(experiment)
    session.commit()
    session.refresh(experiment)
    sample = Sample(name="Old sample", experiment_id=experiment.id)
    session.add(sample)
    session.commit()
    session.refresh(sample)
    # Pre-provenance upload: no checksum, no metadata, no upload event.
    document = Document(file_url="/api/v1/uploads/legacy.vcf",
                        filename="legacy.vcf", sample_id=sample.id)
    session.add(document)
    session.commit()
    session.refresh(document)

    response = _get(client, headers, "document", document.id)
    assert response.status_code == 200, response.text
    body = response.json()
    codes = {warning["code"] for warning in body["missing_provenance"]}
    assert codes == {
        "document_missing_sha256",
        "document_metadata_missing",
        "document_uploaded_event_missing",
    }
    assert body["documents"][0]["sha256"] is None
    assert body["documents"][0]["metadata"] is None


def test_empty_project_manifest(upload_env, client, session):
    owner, headers = _user(client, session)
    project = Project(user_id=owner.id, name=f"P-{uuid.uuid4().hex[:6]}")
    session.add(project)
    session.commit()
    session.refresh(project)

    response = _get(client, headers, "project", project.id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["documents"] == []
    assert body["validation_runs"] == []
    assert body["runs"] == []
    assert body["variant_evidence"] == []
    assert body["findings"] == []
    assert body["events"] == []
    assert body["missing_provenance"] == []
    assert body["counts"] == {
        "documents": 0, "validation_runs": 0, "runs": 0, "artifacts": 0,
        "findings": 0, "events": 0,
    }
    schema = json.loads(manifest.SCHEMA_PATH.read_text())
    _check_schema(schema, body, schema)


def test_manifest_contains_no_secrets_or_extracted_text(
        upload_env, client, session):
    owner, headers = _user(client, session)
    seeded = _seed_project(session, owner)
    response = _get(client, headers, "project", seeded["project"].id)
    assert response.status_code == 200, response.text
    text = response.text
    for marker in [
        "should-never-appear",
        "FULL EXTRACTED TEXT MARKER",
        "internal-secret-path",
        "raw_extracted_json",
        "hashed_password",
        # Per-variant annotation values stay in the dossier artifact.
        "Pathogenic",
        "grpmax_af",
        "0.986",
    ]:
        assert marker not in text, marker

    def _scan_keys(value):
        if isinstance(value, dict):
            for key, item in value.items():
                assert not re.search(
                    r"password|secret|token", key, re.IGNORECASE), key
                _scan_keys(item)
        elif isinstance(value, list):
            for item in value:
                _scan_keys(item)

    _scan_keys(response.json())


def test_download_sets_content_disposition(upload_env, client, session):
    owner, headers = _user(client, session)
    seeded = _seed_project(session, owner)
    plain = _get(client, headers, "project", seeded["project"].id)
    assert "content-disposition" not in plain.headers
    download = _get(client, headers, "project", seeded["project"].id,
                    download="true")
    assert download.status_code == 200
    disposition = download.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert str(seeded["project"].id) in disposition
    assert download.json()["content_hash"] == plain.json()["content_hash"]


def test_malformed_stored_refs_degrade_not_500(upload_env, client, session):
    """input_refs/parameters are caller-supplied free-form JSON; bogus ids
    and non-string hashes must not crash manifest assembly."""
    owner, headers = _user(client, session)
    project = Project(user_id=owner.id, name=f"P-{uuid.uuid4().hex[:6]}")
    session.add(project)
    session.commit()
    session.refresh(project)
    run = AnalysisRun(
        project_id=project.id,
        tool_name="caller-defined",
        parameters={"document_id": "not-a-uuid"},
        input_refs=[{"document_id": "bogus", "sha256": 123}, "junk", {}],
        output_refs=[{"sha256": ["not", "a", "string"]}],
        status=AnalysisRunStatus.succeeded,
    )
    session.add(run)
    session.commit()
    session.refresh(run)

    for entity_type, entity_id in [("project", project.id), ("run", run.id)]:
        response = _get(client, headers, entity_type, entity_id)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["runs"][0]["hash_chain"]["input_sha256"] == []
        assert body["runs"][0]["hash_chain"]["output_sha256"] == []
        assert body["documents"] == []
