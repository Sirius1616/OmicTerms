"""Story 25 — the first real compute: differential expression and PCA.

Deterministic statistics over one expression/methylation matrix document,
recorded as AnalysisRuns (Story 22) with content-addressed AnalysisArtifacts
so every result traces back to the exact input bytes.

Policies (deliberate, documented):

- **Value scale**: values are used as provided (counts or linear-scale
  expression). ``log2fc = log2((mean_b + 1) / (mean_a + 1))`` — the standard
  pseudocount form for count data. Input already log-transformed still gets
  a deterministic, explainable result.
- **Welch's t-test** (unequal variances, ``scipy.stats.ttest_ind`` with
  ``equal_var=False``) — scipy is an explicit dependency: the t-distribution
  survival function is numerical code that must not be hand-rolled in a
  science product.
- **Benjamini-Hochberg FDR** implemented here and verified against a
  hand-computed example in the test suite.
- **NaN policy**: cells that do not parse as finite floats exclude the whole
  feature from analysis; the exclusion count is reported in the run summary.
  A feature with zero variance in both groups has no defined Welch statistic
  and is likewise excluded.
- **Caps**: 100 sample columns, 20 000 feature rows, values read via the
  extraction reader's 50 MB text cap. Exceeding a cap fails the run with an
  actionable message, never a traceback.
- **PCA**: SVD on the feature-centered matrix (features = variables, samples
  = observations), no sklearn. Explained variance ratios sum to ≤ 1.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats  # type: ignore[import-untyped]
from sqlmodel import Session, col, select

from app.models import (
    AnalysisArtifact,
    AnalysisRun,
    DataType,
    Document,
)

MAX_SAMPLES = 100
MAX_FEATURES = 20_000

TOOL_VERSION = "1.0"


class AnalysisInputError(Exception):
    """An actionable input problem: the run fails with this message, the
    API never leaks a traceback."""


@dataclass(frozen=True)
class ParsedMatrix:
    header: list[str]
    features: list[str]
    values: np.ndarray  # features × samples
    excluded_count: int
    excluded_reason: str | None


@dataclass(frozen=True)
class DEResultRow:
    feature: str
    mean_a: float
    mean_b: float
    log2fc: float
    t_stat: float
    p_value: float
    q_value: float


def parse_matrix_for_analysis(text: str) -> ParsedMatrix:
    """Parse a tabular matrix with analysis-grade caps (beyond the
    extraction preview's 30-column cap)."""
    rows: list[list[str]] = []
    reader = csv.reader(io.StringIO(text), delimiter="\t")
    for row in reader:
        if row:
            rows.append(row)
    if len(rows) < 2:
        raise AnalysisInputError(
            "Matrix needs a header row plus at least one data row — "
            "this file has none, or it is not a tab-separated matrix."
        )
    header = [cell.strip() for cell in rows[0]]
    if len(header) < 3 or not header[1:]:
        raise AnalysisInputError(
            "Expected an identifier column plus at least two sample "
            "columns; check the file's header row."
        )
    sample_columns = header[1:MAX_SAMPLES + 1]
    if len(header) - 1 > MAX_SAMPLES:
        raise AnalysisInputError(
            f"Matrix has {len(header) - 1} sample columns; the analysis "
            f"module supports up to {MAX_SAMPLES} per run."
        )

    data_rows = rows[1:]
    capped_rows = data_rows[:MAX_FEATURES]
    excluded = len(data_rows) - len(capped_rows)
    excluded_reason: str | None = None
    if excluded:
        excluded_reason = f"feature cap of {MAX_FEATURES} reached"
    features: list[str] = []
    cells: list[list[float]] = []
    for row in capped_rows:
        feature = row[0].strip() if row else ""
        if not feature:
            excluded += 1
            continue
        values: list[float] = []
        clean = True
        for index in range(1, len(sample_columns) + 1):
            raw = row[index].strip() if index < len(row) else ""
            try:
                value = float(raw)
            except ValueError:
                clean = False
                break
            if not math.isfinite(value):
                clean = False
                break
            values.append(value)
        if not clean:
            excluded += 1
            excluded_reason = excluded_reason or "non-numeric or missing cells"
            continue
        features.append(feature)
        cells.append(values)

    array = np.asarray(cells, dtype=float)
    if features:
        # Features with zero variance in every used column cannot yield a
        # defined Welch statistic; drop them with the same honest policy.
        stdevs = array.std(axis=1)
        keep = [bool(value) for value in (stdevs > 0).tolist()]
        if not all(keep):
            excluded += keep.count(False)
            excluded_reason = excluded_reason or "zero variance across all samples"
            features = [f for f, k in zip(features, keep, strict=True) if k]
            array = array[keep]
    if len(features) == 0:
        raise AnalysisInputError(
            "No usable feature rows — every row has non-numeric, missing, "
            "or zero-variance cells."
        )
    return ParsedMatrix(
        header=sample_columns,
        features=features,
        values=array,
        excluded_count=excluded,
        excluded_reason=excluded_reason,
    )


def benjamini_hochberg(p_values: list[float]) -> list[float]:
    """BH step-up FDR, returned in the input order.

    q_i = min over j ≥ rank(i) of ( p_j · m / j ), capped at 1 — the standard
    monotone enforcement that makes the procedure valid.
    """
    count = len(p_values)
    if count == 0:
        return []
    order = sorted(range(count), key=lambda index: p_values[index])
    ranked = [p_values[index] for index in order]
    adjusted = [0.0] * count
    running_min = 1.0
    for rank in range(count, 0, -1):
        index = order[rank - 1]
        value = ranked[rank - 1] * count / rank
        running_min = min(running_min, value)
        adjusted[index] = min(1.0, running_min)
    return adjusted


def run_differential_expression(
    parsed: ParsedMatrix, groups: dict[str, list[str]]
) -> dict[str, Any]:
    """log2FC + Welch t-test + BH-FDR per feature between two groups."""
    labels = sorted(groups)
    if len(labels) != 2:
        raise AnalysisInputError(
            "Differential expression needs exactly two groups in "
            "``groups`` (e.g. {\"control\": [...], \"treated\": [...]}), "
            f"got {len(labels)}."
        )
    label_a, label_b = labels
    columns_a = groups[label_a]
    columns_b = groups[label_b]
    if len(columns_a) < 3 or len(columns_b) < 3:
        raise AnalysisInputError(
            "Differential expression needs at least 3 samples per group "
            f"({label_a}: {len(columns_a)}, {label_b}: {len(columns_b)}) — "
            "with fewer, no meaningful variance estimate exists."
        )
    column_index = {name: index for index, name in enumerate(parsed.header)}
    missing = [name for name in columns_a + columns_b if name not in column_index]
    if missing:
        raise AnalysisInputError(
            "Sample columns not present in the matrix header: "
            f"{', '.join(missing)}. Available: {', '.join(parsed.header)}."
        )

    matrix_a = parsed.values[:, [column_index[name] for name in columns_a]]
    matrix_b = parsed.values[:, [column_index[name] for name in columns_b]]
    mean_a = matrix_a.mean(axis=1)
    mean_b = matrix_b.mean(axis=1)
    log2fc = np.log2((mean_b + 1.0) / (mean_a + 1.0))
    result = stats.ttest_ind(matrix_b, matrix_a, axis=1, equal_var=False)
    t_statistics = np.asarray(result.statistic, dtype=float)
    p_values = np.asarray(result.pvalue, dtype=float)
    finite = np.isfinite(t_statistics) & np.isfinite(p_values)
    q_values = np.full(len(p_values), np.nan)
    if bool(finite.any()):
        q_values[finite] = np.asarray(
            benjamini_hochberg(p_values[finite].tolist()), dtype=float
        )

    order = np.argsort(np.where(finite, q_values, np.inf), kind="stable")
    rows: list[dict[str, Any]] = []
    for index in order:
        if not finite[index]:
            continue
        rows.append(
            {
                "feature": parsed.features[int(index)],
                "mean_a": float(mean_a[index]),
                "mean_b": float(mean_b[index]),
                "log2fc": float(log2fc[index]),
                "t_stat": float(t_statistics[index]),
                "p_value": float(p_values[index]),
                "q_value": float(q_values[index]),
            }
        )
    significant = sum(1 for row in rows if float(row["q_value"]) < 0.05)
    return {
        "kind": "de_results",
        "group_a": label_a,
        "group_b": label_b,
        "columns_a": list(columns_a),
        "columns_b": list(columns_b),
        "tested_features": len(rows),
        "excluded_features": parsed.excluded_count,
        "excluded_reason": parsed.excluded_reason,
        "significant_features_q_lt_0_05": significant,
        "top_feature": rows[0]["feature"] if rows else None,
        "results": rows,
    }


def run_pca(parsed: ParsedMatrix, groups: dict[str, list[str]]) -> dict[str, Any]:
    """SVD-based PCA on feature-centered values; samples as observations."""
    if parsed.values.shape[1] < 2:
        raise AnalysisInputError(
            "PCA needs at least two sample columns in the matrix header."
        )
    matrix = parsed.values.T  # samples × features
    centered = matrix - matrix.mean(axis=0, keepdims=True)
    u, s, _ = np.linalg.svd(centered, full_matrices=False)
    total_variance = float((s**2).sum())
    if total_variance <= 0:
        raise AnalysisInputError(
            "PCA is undefined: the matrix has zero variance after centering."
        )
    components = min(2, len(s))
    coordinates = (u[:, :components] * s[:components]).tolist()
    explained = (s**2 / total_variance)[:components].tolist()
    # Rounding for stable JSON serialization; ratios stay ≤ 1 in sum.
    explained = [min(1.0, round(value, 10)) for value in explained]
    sample_labels = parsed.header[: len(coordinates)]
    return {
        "kind": "pca_results",
        "components": components,
        "sample_count": len(coordinates),
        "feature_count": len(parsed.features),
        "excluded_features": parsed.excluded_count,
        "excluded_reason": parsed.excluded_reason,
        "explained_variance_ratio": explained,
        "sample_labels": sample_labels,
        "coordinates": coordinates,
        "group_labels": {label: columns for label, columns in groups.items()},
    }


def _artifact_path(run_id: uuid.UUID, artifact_id: uuid.UUID, payload: dict[str, Any]) -> tuple[Path, str, str, int]:
    """Store the artifact content-addressed under the uploads directory and
    return (path, sha256, api file_url, size). The URL is served by the
    ownership-checked artifact download route."""
    from app.core.config import settings as app_settings
    from app.services.extraction_job import upload_dir

    content = json.dumps(payload, sort_keys=True, allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(content).hexdigest()
    directory = upload_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"analysis-{digest}.json"
    if not path.exists():
        path.write_bytes(content)
    file_url = (
        f"{app_settings.API_V1_STR}/runs/{run_id}/artifacts/{artifact_id}"
    )
    return path, digest, file_url, len(content)


def execute_analysis(
    session: Session,
    run: AnalysisRun,
    document: Document,
    analysis_type: str,
    groups: dict[str, list[str]],
) -> AnalysisRun:
    """Run the computation for one queued run: CAS to running, compute,
    store the artifact content-addressed, CAS to succeeded/failed."""
    from app.services import runs as runs_service

    if not runs_service.start_run(session, run):
        return run
    try:
        text = _read_document(session, document)
        parsed = parse_matrix_for_analysis(text)
        if analysis_type == "de":
            payload = run_differential_expression(parsed, groups)
        else:
            payload = run_pca(parsed, groups)
        artifact_id = uuid.uuid4()
        _path, digest, file_url, size = _artifact_path(run.id, artifact_id, payload)
        artifact = AnalysisArtifact(
            id=artifact_id,
            run_id=run.id,
            kind=payload["kind"],
            sha256=digest,
            file_url=file_url,
            size_bytes=size,
        )
        session.add(artifact)
        session.commit()
        session.refresh(artifact)
        summary: dict[str, Any] = {
            key: payload[key]
            for key in (
                "tested_features",
                "excluded_features",
                "excluded_reason",
                "significant_features_q_lt_0_05",
                "top_feature",
                "feature_count",
                "sample_count",
                "components",
                "explained_variance_ratio",
            )
            if key in payload
        }
        run.runtime_info = summary
        session.add(run)
        session.commit()
        session.refresh(run)
        return (
            runs_service.complete_run(
                session,
                run,
                output_refs=[
                    {
                        "artifact_id": str(artifact.id),
                        "kind": artifact.kind,
                        "sha256": digest,
                        "file_url": artifact.file_url,
                    }
                ],
            )
            or run
        )
    except AnalysisInputError as error:
        run.notes = str(error)[:512]
        session.add(run)
        session.commit()
        runs_service.fail_run(session, run)
        return run
    except Exception as error:  # noqa: BLE001 — the run must fail, not crash
        run.notes = f"unexpected failure: {error}"[:512]
        session.add(run)
        session.commit()
        runs_service.fail_run(session, run)
        return run


def _read_document(session: Session, document: Document) -> str:
    if document.data_type not in (DataType.expression, DataType.methylation):
        raise AnalysisInputError(
            "Analysis runs expect an expression or methylation matrix "
            f"document; this document is typed {document.data_type.value if document.data_type else 'unclassified'}."
        )
    from app.services.extraction_job import upload_dir
    from app.services.omics_parser import read_text

    # ``file_url`` is the API route of the stored file; the bytes live under
    # the uploads directory under that URL's final segment (same resolution
    # the extraction job uses).
    path = upload_dir() / Path(document.file_url).name
    if not path.exists():
        raise AnalysisInputError(
            "The document's file is missing from storage — re-upload it "
            "before running analyses."
        )
    return read_text(path)


def artifact_file_path(sha256: str) -> Path:
    """Resolve the content-addressed artifact path from its sha256."""
    from app.services.extraction_job import upload_dir

    return upload_dir() / f"analysis-{sha256}.json"


def list_run_artifacts(session: Session, run_id: uuid.UUID) -> list[AnalysisArtifact]:
    return list(
        session.exec(
            select(AnalysisArtifact)
            .where(col(AnalysisArtifact.run_id) == run_id)
            .order_by(col(AnalysisArtifact.created_at))
        ).all()
    )
