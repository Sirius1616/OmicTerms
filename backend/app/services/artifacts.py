"""Shared content-addressed artifact storage (Stories 25 / 68-A).

Every computed result (DE/PCA matrix analyses, region consensus sequences)
is stored under the uploads directory keyed by the sha256 of its canonical
JSON bytes, so identical results share one file and any artifact's bytes can
be verified client-side against the recorded hash. The URL is served by the
ownership-checked artifact download route.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

ARTIFACT_PREFIX = "analysis-"


def store_artifact(
    run_id: uuid.UUID, artifact_id: uuid.UUID, payload: dict[str, Any]
) -> tuple[Path, str, str, int]:
    """Store the artifact content-addressed under the uploads directory and
    return (path, sha256, api file_url, size). The URL is served by the
    ownership-checked artifact download route."""
    from app.core.config import settings
    from app.services.extraction_job import upload_dir

    content = json.dumps(payload, sort_keys=True, allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(content).hexdigest()
    directory = upload_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{ARTIFACT_PREFIX}{digest}.json"
    if not path.exists():
        path.write_bytes(content)
    file_url = f"{settings.API_V1_STR}/runs/{run_id}/artifacts/{artifact_id}"
    return path, digest, file_url, len(content)


def artifact_file_path(sha256: str) -> Path:
    """Resolve the content-addressed artifact path from its sha256."""
    from app.services.extraction_job import upload_dir

    return upload_dir() / f"{ARTIFACT_PREFIX}{sha256}.json"
