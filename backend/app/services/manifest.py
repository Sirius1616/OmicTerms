"""Story 35 / issue #53 slice 1 — Reproducibility Passport manifest.

Assembles a deterministic, machine-readable record of how a project,
document, analysis run, or finding was produced, from records already
stored in the database (documents + declared metadata, validation runs,
analysis/consensus/dossier runs with their input→artifact hash chain,
variant-evidence source stamps, findings with cited evidence, and the
provenance-event subset for the included entities).

Design rules:

* **Deterministic.** Every section is sorted by stable keys and the
  ``content_hash`` is the sha256 of the canonical JSON of the payload
  (``json.dumps(..., sort_keys=True)`` — the same canonical form the
  content-addressed artifact store uses). ``generated_at`` and
  ``content_hash`` itself are the only fields excluded from the hashed
  payload, so two exports of an unchanged entity differ only in
  ``generated_at`` and carry the identical ``content_hash``.
* **No secrets, no extracted text.** Document ``raw_extracted_json`` and
  internal ``file_url`` paths are never included, user ids are omitted,
  and free-form JSON copied from stored records (run parameters,
  runtime info, refs, event payloads, finding quotes) is passed through
  a recursive redactor that drops secret-looking keys.
* **No predictor-score redistribution.** Variant-evidence entries carry
  source/version/retrieval stamps and counts only — never per-variant
  annotation values. The full dossier stays in its own artifact,
  referenced here by id + sha256.
* **Honest gaps.** Fields that are not stored stay ``None`` and the
  obvious provenance holes (missing checksum, undeclared assembly, no
  ``document.uploaded`` event, unstamped source, …) are reported in
  ``missing_provenance`` instead of being silently omitted. Slice 2 of
  #53 registers these as Story 15 validator warnings and surfaces them
  in the UI; this slice only stamps them into the manifest.
* **Export ≠ replay.** The manifest states plainly that it is a record
  of inputs, not a guarantee of reproducibility.

Ownership is resolved by the route layer before assembly; this service
additionally scopes every query to the owning project so a manifest can
never pull in another tenant's records through a stray reference.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlmodel import Session, col, select

from app.models import (
    AnalysisArtifact,
    AnalysisRun,
    DatasetMetadata,
    Document,
    Experiment,
    Finding,
    FindingEvidence,
    FindingEvidenceRole,
    Project,
    ProvenanceEvent,
    Sample,
    ValidationIssue,
    ValidationRun,
    ValidationSubjectType,
)
from app.services import artifacts

SCHEMA_VERSION = "1.0"
GENERATOR_NAME = "omicterms-manifest"
GENERATOR_VERSION = "1.0"
SCHEMA_PATH = (
    Path(__file__).resolve().parent.parent
    / "schemas"
    / "reproducibility_manifest.schema.json"
)
INTEGRITY_STATEMENT = (
    "Record of inputs, not a guarantee of reproducibility: this manifest "
    "records what was stored about how the entity was produced; it does "
    "not re-execute anything and cannot prove the same outputs would be "
    "produced again."
)

# Tool name stamped on variant-evidence dossier runs
# (app.services.variant_evidence.TOOL_NAME). Kept as a literal so the
# manifest assembler does not import the dossier computation stack.
VARIANT_EVIDENCE_TOOL = "variant-evidence"

_SECRET_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|authorization|credential"
    r"|hashed_password|private[_-]?key)",
    re.IGNORECASE,
)

# Retrieval-stamp fields copied from a dossier artifact's ``sources``
# section. Anything else in the artifact (per-variant values above all)
# stays out of the manifest.
_SOURCE_STAMP_FIELDS = (
    "source",
    "version_sha256",
    "snapshot_file",
    "fetched_at",
    "source_url",
    "records",
    "status",
    "note",
)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _sanitize(value: Any) -> Any:
    """Recursively drop secret-looking keys from stored free-form JSON."""
    if isinstance(value, dict):
        return {
            key: _sanitize(item)
            for key, item in value.items()
            if not _SECRET_KEY_RE.search(str(key))
        }
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


def canonical_json(payload: dict[str, Any]) -> bytes:
    """Canonical JSON bytes — same form as the artifact store hashes."""
    return json.dumps(payload, sort_keys=True, allow_nan=False).encode("utf-8")


def content_hash(payload: dict[str, Any]) -> str:
    """sha256 of the canonical JSON of ``payload`` (hash fields excluded
    by the caller)."""
    return hashlib.sha256(canonical_json(payload)).hexdigest()


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------


def _document_entry(
    document: Document,
    experiment_id: uuid.UUID | None,
    metadata: DatasetMetadata | None,
) -> dict[str, Any]:
    return {
        "id": str(document.id),
        "filename": document.filename,
        "data_type": document.data_type.value if document.data_type else None,
        "extraction_status": document.extraction_status.value,
        "sha256": document.sha256,
        "size_bytes": document.size_bytes,
        "uploaded_at": _iso(document.uploaded_at),
        "sample_id": str(document.sample_id),
        "experiment_id": str(experiment_id) if experiment_id else None,
        "source": {
            "repo": document.source_repo.value if document.source_repo else None,
            "source_id": document.source_id,
            "source_url": document.source_url,
            "fetched_at": _iso(document.fetched_at),
        },
        "metadata": (
            {
                "genome_assembly": metadata.genome_assembly,
                "coordinate_system": metadata.coordinate_system.value,
                "source_tool": metadata.source_tool,
                "source_tool_version": metadata.source_tool_version,
                "reference_database": metadata.reference_database,
                "recorded_at": _iso(metadata.recorded_at),
            }
            if metadata is not None
            else None
        ),
    }


def _validation_entry(
    run: ValidationRun, issues: list[ValidationIssue]
) -> dict[str, Any]:
    counts = {"error": 0, "warning": 0, "info": 0, "skipped": 0}
    for issue in issues:
        counts[issue.severity.value] = counts.get(issue.severity.value, 0) + 1
    return {
        "id": str(run.id),
        "subject_type": run.subject_type.value,
        "subject_id": str(run.subject_id),
        "document_id": str(run.document_id) if run.document_id else None,
        "trigger": run.trigger.value,
        "status": run.status,
        "validator_set_version": run.validator_set_version,
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "issue_counts": {**counts, "total": len(issues)},
        "issues": [
            {
                "code": issue.code,
                "severity": issue.severity.value,
                "message": issue.message,
                "detail": issue.detail,
                "field": issue.field,
                "path": issue.path,
                "suggestion": issue.suggestion,
            }
            for issue in issues
        ],
    }


def _run_entry(
    run: AnalysisRun, run_artifacts: list[AnalysisArtifact]
) -> dict[str, Any]:
    input_refs = _sanitize(run.input_refs or [])
    output_refs = _sanitize(run.output_refs or [])
    return {
        "id": str(run.id),
        "tool_name": run.tool_name,
        "tool_version": run.tool_version,
        "adapter_id": run.adapter_id,
        "status": run.status.value,
        "parameters": _sanitize(run.parameters or {}),
        "config_hash": run.config_hash,
        "input_refs": input_refs,
        "output_refs": output_refs,
        "runtime_info": _sanitize(run.runtime_info),
        "notes": run.notes,
        "created_at": _iso(run.created_at),
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "artifacts": [
            {
                "id": str(artifact.id),
                "kind": artifact.kind,
                "sha256": artifact.sha256,
                "size_bytes": artifact.size_bytes,
                "created_at": _iso(artifact.created_at),
            }
            for artifact in run_artifacts
        ],
        # The verifiable chain in one place: input document hashes →
        # output artifact hashes (config_hash identifies the run config
        # where the producing tool stamped one).
        "hash_chain": {
            "input_sha256": sorted(
                {
                    ref["sha256"]
                    for ref in input_refs
                    if isinstance(ref, dict)
                    and isinstance(ref.get("sha256"), str)
                }
            ),
            "output_sha256": sorted(
                {artifact.sha256 for artifact in run_artifacts}
                | {
                    ref["sha256"]
                    for ref in output_refs
                    if isinstance(ref, dict)
                    and isinstance(ref.get("sha256"), str)
                }
            ),
            "config_hash": run.config_hash,
        },
    }


def _finding_entry(
    finding: Finding, evidence: list[FindingEvidence]
) -> dict[str, Any]:
    return {
        "id": str(finding.id),
        "title": finding.title,
        "summary": finding.summary,
        "status": finding.status.value,
        "validation_state": finding.validation_state.value,
        "version": finding.version,
        "supersedes_id": str(finding.supersedes_id)
        if finding.supersedes_id
        else None,
        "created_at": _iso(finding.created_at),
        "updated_at": _iso(finding.updated_at),
        "evidence": [
            {
                "id": str(item.id),
                "target_type": item.target_type.value,
                "target_id": item.target_id,
                "role": item.role.value,
                "quote_or_field": _sanitize(item.quote_or_field),
                "created_at": _iso(item.created_at),
            }
            for item in evidence
        ],
    }


def _event_entry(event: ProvenanceEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "action": event.action,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "actor_type": event.actor_type.value,
        "occurred_at": _iso(event.occurred_at),
        "payload": _sanitize(event.payload or {}),
    }


def _dossier_source_stamps(
    run: AnalysisRun, run_artifacts: list[AnalysisArtifact]
) -> tuple[dict[str, Any], str]:
    """Source/version/retrieval stamps for one dossier run.

    Prefers the dossier artifact's ``sources`` section (full retrieval
    stamps), copying only whitelisted stamp fields — per-variant values
    are never read into the manifest. Falls back to the version hashes
    the run recorded in ``runtime_info`` when the artifact file is not
    readable, and says which source the stamps came from.
    """
    for artifact in run_artifacts:
        if artifact.kind != "variant_evidence_dossier":
            continue
        path = artifacts.artifact_file_path(artifact.sha256)
        try:
            payload = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        sources = payload.get("sources") if isinstance(payload, dict) else None
        if isinstance(sources, dict):
            stamps = {
                name: {
                    field: stamp.get(field)
                    for field in _SOURCE_STAMP_FIELDS
                    if isinstance(stamp, dict) and stamp.get(field) is not None
                }
                for name, stamp in sorted(sources.items())
            }
            return stamps, "artifact"
    runtime_sources = (run.runtime_info or {}).get("sources") or {}
    stamps = {
        name: ({"source": name, "version_sha256": version}
               if version else {"source": name})
        for name, version in sorted(runtime_sources.items())
    }
    return stamps, "runtime_info" if stamps else "unavailable"


def _variant_evidence_entry(
    run: AnalysisRun, run_artifacts: list[AnalysisArtifact]
) -> dict[str, Any]:
    stamps, stamp_source = _dossier_source_stamps(run, run_artifacts)
    runtime = run.runtime_info or {}
    document_id = (run.parameters or {}).get("document_id")
    if document_id is None:
        for ref in run.input_refs or []:
            if isinstance(ref, dict) and ref.get("document_id"):
                document_id = ref["document_id"]
                break
    return {
        "run_id": str(run.id),
        "document_id": document_id if isinstance(document_id, str) else None,
        "tool_name": run.tool_name,
        "tool_version": run.tool_version,
        "status": run.status.value,
        "assembly": runtime.get("assembly"),
        "assembly_declared": runtime.get("assembly_declared"),
        "counts": _sanitize(runtime.get("counts")),
        "truncation": _sanitize(runtime.get("truncation")),
        "clinvar_matched": runtime.get("clinvar_matched"),
        "sources": stamps,
        "stamp_source": stamp_source,
        "artifact_refs": [
            {"id": str(a.id), "kind": a.kind, "sha256": a.sha256}
            for a in run_artifacts
        ],
        "note": (
            "Source stamps and counts only; per-variant annotation values "
            "stay in the referenced dossier artifact and are not "
            "redistributed in this manifest."
        ),
    }


# ---------------------------------------------------------------------------
# Missing-provenance warnings (basic set; Story 15 registration is slice 2)
# ---------------------------------------------------------------------------


def _warning(code: str, entity_type: str, entity_id: str, message: str) -> dict[str, Any]:
    return {
        "code": code,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "message": message,
    }


def _missing_provenance(
    documents: list[Document],
    metadata_by_document: dict[uuid.UUID, DatasetMetadata],
    runs: list[AnalysisRun],
    artifacts_by_run: dict[uuid.UUID, list[AnalysisArtifact]],
    findings: list[Finding],
    evidence_by_finding: dict[uuid.UUID, list[FindingEvidence]],
    variant_evidence: list[dict[str, Any]],
    uploaded_document_ids: set[str],
) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    for document in documents:
        doc_id = str(document.id)
        if not document.sha256:
            warnings.append(_warning(
                "document_missing_sha256", "document", doc_id,
                "Document has no stored SHA-256 checksum; its bytes cannot "
                "be verified against this manifest.",
            ))
        metadata = metadata_by_document.get(document.id)
        if metadata is None:
            warnings.append(_warning(
                "document_metadata_missing", "document", doc_id,
                "No dataset metadata declared (assembly, coordinate system "
                "and source tool are unrecorded).",
            ))
        else:
            if not metadata.genome_assembly:
                warnings.append(_warning(
                    "assembly_undeclared", "document", doc_id,
                    "Genome assembly is not declared for this document.",
                ))
            if metadata.coordinate_system.value == "unknown":
                warnings.append(_warning(
                    "coordinate_system_unknown", "document", doc_id,
                    "Coordinate system is recorded as unknown.",
                ))
            if not metadata.source_tool:
                warnings.append(_warning(
                    "source_tool_undeclared", "document", doc_id,
                    "Source tool that produced this document is not declared.",
                ))
        if doc_id not in uploaded_document_ids:
            warnings.append(_warning(
                "document_uploaded_event_missing", "document", doc_id,
                "No document.uploaded provenance event (pre-provenance or "
                "imported record); upload origin is unrecorded.",
            ))
    for run in runs:
        run_id = str(run.id)
        if not run.tool_version:
            warnings.append(_warning(
                "run_tool_version_missing", "run", run_id,
                f"Run of {run.tool_name} has no recorded tool version.",
            ))
        if run.status.value == "succeeded" and not run.input_refs:
            warnings.append(_warning(
                "run_input_refs_missing", "run", run_id,
                "Succeeded run records no input references; its inputs "
                "cannot be traced from this manifest.",
            ))
        if (
            run.status.value == "succeeded"
            and not artifacts_by_run.get(run.id)
            and not run.output_refs
        ):
            warnings.append(_warning(
                "run_output_artifact_missing", "run", run_id,
                "Succeeded run records no output artifact or output "
                "reference.",
            ))
    for finding in findings:
        evidence = evidence_by_finding.get(finding.id, [])
        if not any(item.role == FindingEvidenceRole.primary for item in evidence):
            warnings.append(_warning(
                "finding_primary_evidence_missing", "finding", str(finding.id),
                "Finding cites no primary evidence.",
            ))
    for entry in variant_evidence:
        for name, stamp in sorted(entry["sources"].items()):
            if name == "reference":
                continue
            if not stamp.get("version_sha256"):
                warnings.append(_warning(
                    "variant_evidence_source_unstamped", "run", entry["run_id"],
                    f"Variant-evidence source '{name}' has no version "
                    "stamp (not configured or unrecorded).",
                ))
        if entry["stamp_source"] == "unavailable":
            warnings.append(_warning(
                "variant_evidence_stamps_unavailable", "run", entry["run_id"],
                "No variant-evidence source stamps are stored for this run.",
            ))
    warnings.sort(key=lambda w: (w["entity_type"], w["entity_id"], w["code"]))
    return warnings


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def _parse_uuid(value: Any) -> uuid.UUID | None:
    """Stored refs are free-form JSON a caller supplied; a malformed id
    must degrade to 'unresolvable reference', never a 500."""
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def _run_references_document(run: AnalysisRun, document_id: uuid.UUID) -> bool:
    """Same identification rule as the consensus/dossier histories: the
    document is stamped in parameters and/or input_refs."""
    if (run.parameters or {}).get("document_id") == str(document_id):
        return True
    return any(
        isinstance(ref, dict) and ref.get("document_id") == str(document_id)
        for ref in run.input_refs or []
    )


def build_manifest(
    session: Session,
    *,
    entity_type: str,
    entity_id: uuid.UUID,
    project: Project,
) -> dict[str, Any]:
    """Assemble the manifest for one owned entity.

    ``entity_type`` is one of ``project`` / ``document`` / ``run`` /
    ``finding``; ``project`` is the owning project (ownership already
    verified by the caller). The closure is:

    * project — everything in the project;
    * document — the document, its validation runs, runs that consumed
      it, and findings citing it;
    * run — the run, its input documents (+ their validation runs), and
      findings citing the run or its artifacts;
    * finding — the finding, the documents/runs its evidence cites
      (artifact citations resolve to their run), and validation runs
      for the finding and those documents.
    """
    experiments = session.exec(
        select(Experiment).where(Experiment.project_id == project.id)
    ).all()
    experiment_ids = [experiment.id for experiment in experiments]
    samples = (
        session.exec(
            select(Sample).where(col(Sample.experiment_id).in_(experiment_ids))
        ).all()
        if experiment_ids
        else []
    )
    experiment_by_sample = {sample.id: sample.experiment_id for sample in samples}
    sample_ids = [sample.id for sample in samples]
    all_documents = (
        session.exec(
            select(Document).where(col(Document.sample_id).in_(sample_ids))
        ).all()
        if sample_ids
        else []
    )
    all_runs = session.exec(
        select(AnalysisRun).where(col(AnalysisRun.project_id) == project.id)
    ).all()
    all_findings = session.exec(
        select(Finding).where(col(Finding.project_id) == project.id)
    ).all()
    all_artifacts = (
        session.exec(
            select(AnalysisArtifact).where(
                col(AnalysisArtifact.run_id).in_([run.id for run in all_runs])
            )
        ).all()
        if all_runs
        else []
    )
    artifacts_by_run: dict[uuid.UUID, list[AnalysisArtifact]] = {}
    for artifact in all_artifacts:
        artifacts_by_run.setdefault(artifact.run_id, []).append(artifact)
    for run_artifacts in artifacts_by_run.values():
        run_artifacts.sort(key=lambda a: (a.created_at, str(a.id)))
    artifact_owner = {a.id: a.run_id for a in all_artifacts}

    finding_ids = [finding.id for finding in all_findings]
    all_evidence = (
        session.exec(
            select(FindingEvidence).where(
                col(FindingEvidence.finding_id).in_(finding_ids)
            )
        ).all()
        if finding_ids
        else []
    )
    evidence_by_finding: dict[uuid.UUID, list[FindingEvidence]] = {}
    for item in all_evidence:
        evidence_by_finding.setdefault(item.finding_id, []).append(item)
    for items in evidence_by_finding.values():
        items.sort(key=lambda e: (e.created_at, str(e.id)))

    documents_by_id = {document.id: document for document in all_documents}
    runs_by_id = {run.id: run for run in all_runs}
    findings_by_id = {finding.id: finding for finding in all_findings}

    # ---- closure selection -------------------------------------------------
    if entity_type == "project":
        documents = list(all_documents)
        runs = list(all_runs)
        findings = list(all_findings)
    elif entity_type == "document":
        documents = [documents_by_id[entity_id]] if entity_id in documents_by_id else []
        runs = [r for r in all_runs if _run_references_document(r, entity_id)]
        findings = [
            f for f in all_findings
            if any(
                e.target_type.value == "document"
                and e.target_id == str(entity_id)
                for e in evidence_by_finding.get(f.id, [])
            )
        ]
    elif entity_type == "run":
        run = runs_by_id.get(entity_id)
        runs = [run] if run else []
        input_document_ids = {
            parsed
            for ref in (run.input_refs if run else [])
            if isinstance(ref, dict)
            and (parsed := _parse_uuid(ref.get("document_id"))) is not None
        }
        param_document = (run.parameters or {}).get("document_id") if run else None
        if (parsed_param := _parse_uuid(param_document)) is not None:
            input_document_ids.add(parsed_param)
        documents = [
            documents_by_id[doc_id]
            for doc_id in input_document_ids
            if doc_id in documents_by_id
        ]
        artifact_ids = {str(a.id) for a in artifacts_by_run.get(entity_id, [])}
        findings = [
            f for f in all_findings
            if any(
                (e.target_type.value == "run" and e.target_id == str(entity_id))
                or (e.target_type.value == "artifact"
                    and e.target_id in artifact_ids)
                for e in evidence_by_finding.get(f.id, [])
            )
        ]
    elif entity_type == "finding":
        finding = findings_by_id.get(entity_id)
        findings = [finding] if finding else []
        cited_documents: set[uuid.UUID] = set()
        cited_runs: set[uuid.UUID] = set()
        for item in evidence_by_finding.get(entity_id, []):
            target = _parse_uuid(item.target_id)
            if target is None:
                continue
            if item.target_type.value == "document":
                cited_documents.add(target)
            elif item.target_type.value == "run":
                cited_runs.add(target)
            elif item.target_type.value == "artifact" and target in artifact_owner:
                cited_runs.add(artifact_owner[target])
        runs = [runs_by_id[r] for r in cited_runs if r in runs_by_id]
        for run in runs:
            for ref in run.input_refs or []:
                if isinstance(ref, dict) and (
                    parsed := _parse_uuid(ref.get("document_id"))
                ) is not None:
                    cited_documents.add(parsed)
        documents = [
            documents_by_id[d] for d in cited_documents if d in documents_by_id
        ]
    else:  # pragma: no cover - route validates the type
        raise ValueError(f"unknown manifest entity type: {entity_type}")

    documents.sort(key=lambda d: (d.uploaded_at, str(d.id)))
    runs.sort(key=lambda r: (r.created_at, str(r.id)))
    findings.sort(key=lambda f: (f.created_at, str(f.id)))

    # ---- validation runs for the closure -----------------------------------
    document_ids = [document.id for document in documents]
    validation_runs: list[ValidationRun] = []
    seen_validation: set[uuid.UUID] = set()
    if document_ids:
        for vrun in session.exec(
            select(ValidationRun).where(
                col(ValidationRun.document_id).in_(document_ids)
            )
        ).all():
            if vrun.id not in seen_validation:
                seen_validation.add(vrun.id)
                validation_runs.append(vrun)
    subject_ids = [finding.id for finding in findings]
    if entity_type == "project":
        subject_ids += experiment_ids
    if subject_ids:
        for vrun in session.exec(
            select(ValidationRun).where(
                col(ValidationRun.subject_id).in_(subject_ids),
                col(ValidationRun.subject_type).in_(
                    [ValidationSubjectType.finding,
                     ValidationSubjectType.experiment]
                ),
            )
        ).all():
            if vrun.id not in seen_validation:
                seen_validation.add(vrun.id)
                validation_runs.append(vrun)
    validation_runs.sort(key=lambda v: (v.started_at, str(v.id)))
    issues_by_run: dict[uuid.UUID, list[ValidationIssue]] = {}
    if validation_runs:
        for issue in session.exec(
            select(ValidationIssue).where(
                col(ValidationIssue.run_id).in_(
                    [vrun.id for vrun in validation_runs]
                )
            )
        ).all():
            issues_by_run.setdefault(issue.run_id, []).append(issue)
        for issues in issues_by_run.values():
            issues.sort(
                key=lambda i: (i.code, i.field or "", i.path or "", str(i.id))
            )

    # ---- metadata, events ---------------------------------------------------
    metadata_by_document: dict[uuid.UUID, DatasetMetadata] = {}
    if document_ids:
        for metadata in session.exec(
            select(DatasetMetadata).where(
                col(DatasetMetadata.document_id).in_(document_ids)
            )
        ).all():
            metadata_by_document[metadata.document_id] = metadata

    included_entity_ids = (
        {str(project.id)}
        | {str(d.id) for d in documents}
        | {str(r.id) for r in runs}
        | {str(f.id) for f in findings}
        | {str(a.id) for r in runs for a in artifacts_by_run.get(r.id, [])}
        | {str(v.id) for v in validation_runs}
    )
    project_events = session.exec(
        select(ProvenanceEvent).where(
            col(ProvenanceEvent.project_id) == project.id
        )
    ).all()
    if entity_type == "project":
        events = list(project_events)
    else:
        events = [
            event for event in project_events
            if event.entity_id in included_entity_ids
        ]
    events.sort(key=lambda e: (e.occurred_at, str(e.id)))
    uploaded_document_ids = {
        event.entity_id
        for event in project_events
        if event.action == "document.uploaded"
    }

    variant_evidence = [
        _variant_evidence_entry(run, artifacts_by_run.get(run.id, []))
        for run in runs
        if run.tool_name == VARIANT_EVIDENCE_TOOL
    ]

    entity_sha256: str | None = None
    if entity_type == "document" and documents:
        entity_sha256 = documents[0].sha256

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": "reproducibility_manifest",
        "generator": {"name": GENERATOR_NAME, "version": GENERATOR_VERSION},
        "integrity_statement": INTEGRITY_STATEMENT,
        "entity": {
            "type": entity_type,
            "id": str(entity_id),
            "sha256": entity_sha256,
        },
        "project": {
            "id": str(project.id),
            "name": project.name,
            "description": project.description,
            "created_at": _iso(project.created_at),
        },
        "documents": [
            _document_entry(
                document,
                experiment_by_sample.get(document.sample_id),
                metadata_by_document.get(document.id),
            )
            for document in documents
        ],
        "validation_runs": [
            _validation_entry(vrun, issues_by_run.get(vrun.id, []))
            for vrun in validation_runs
        ],
        "runs": [
            _run_entry(run, artifacts_by_run.get(run.id, [])) for run in runs
        ],
        "variant_evidence": variant_evidence,
        "findings": [
            _finding_entry(finding, evidence_by_finding.get(finding.id, []))
            for finding in findings
        ],
        "events": [_event_entry(event) for event in events],
        "missing_provenance": _missing_provenance(
            documents,
            metadata_by_document,
            runs,
            artifacts_by_run,
            findings,
            evidence_by_finding,
            variant_evidence,
            uploaded_document_ids,
        ),
        "counts": {
            "documents": len(documents),
            "validation_runs": len(validation_runs),
            "runs": len(runs),
            "artifacts": sum(
                len(artifacts_by_run.get(run.id, [])) for run in runs
            ),
            "findings": len(findings),
            "events": len(events),
        },
    }
    payload["missing_provenance_count"] = len(payload["missing_provenance"])
    # Hash first, then stamp the volatile fields: generated_at and
    # content_hash are excluded from the hashed payload by construction.
    digest = content_hash(payload)
    return {
        **payload,
        "generated_at": _iso(datetime.now(UTC)),
        "content_hash": digest,
    }
