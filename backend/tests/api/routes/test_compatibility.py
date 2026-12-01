"""Story 23 — compatibility pre-flight endpoint.

Covers the acceptance criteria: the GRCh38-vs-hg19 error pair with
remediation text (AC 1), the undeclared-assembly warning that is NOT a
pass (AC 2), per-check provenance (AC 4), plus ownership, tenant scoping,
and request validation.
"""

import uuid

import pytest

from tests.utils.user import create_user, login_headers

pytestmark = pytest.mark.integration


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


def _user(client, session, prefix="compat-owner"):
    email = _email(prefix)
    create_user(session, email)
    return login_headers(client, email)


@pytest.fixture()
def upload_env(tmp_path, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.api.routes.documents.run_extraction_job", lambda job_id: None
    )
    return tmp_path


def _make_hierarchy(client, headers, name="Baseline"):
    response = client.post(
        "/api/v1/projects/", json={"name": f"P-{uuid.uuid4().hex[:6]}"}, headers=headers
    )
    project_id = response.json()["id"]
    response = client.post(
        f"/api/v1/projects/{project_id}/experiments",
        json={"name": name},
        headers=headers,
    )
    experiment_id = response.json()["id"]
    response = client.post(
        f"/api/v1/experiments/{experiment_id}/samples",
        json={"name": "Sample one"},
        headers=headers,
    )
    sample_id = response.json()["id"]
    return project_id, experiment_id, sample_id


def _upload(client, headers, sample_id, filename, body, data_type=None):
    data = {"sample_id": sample_id}
    if data_type:
        data["data_type"] = data_type
    response = client.post(
        "/api/v1/documents/",
        files={"file": (filename, body, "text/plain")},
        data=data,
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _set_metadata(client, headers, document_id, assembly, coordinate="unknown"):
    response = client.put(
        f"/api/v1/documents/{document_id}/metadata",
        json={"genome_assembly": assembly, "coordinate_system": coordinate},
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _seed_preview(session, document_id, raw):
    """Simulate a completed extraction: store the parsed-content preview."""
    import json as jsonlib

    from app.models import Document

    row = session.get(Document, uuid.UUID(document_id))
    row.raw_extracted_json = jsonlib.dumps(raw)
    session.add(row)
    session.commit()


def _vcf_preview():
    return {
        "kind": "vcf",
        "header": ["CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO"],
        "preview_rows": [["1", 100, "rs123", "A", "G"], ["1", 200, "rs456", "C", "T"]],
    }


def _matrix_preview(genes):
    return {
        "kind": "matrix",
        "preview_rows": [[gene, "1.0"] for gene in genes],
    }


def _check(client, headers, experiment_id, *document_ids, **params):
    query = "targets=" + ",".join(d["id"] for d in document_ids)
    for key, value in params.items():
        query += f"&{key}={value}"
    return client.get(
        f"/api/v1/experiments/{experiment_id}/compatibility?{query}",
        headers=headers,
    )


def _assembly_check(report):
    return next(c for c in report["checks"] if c["check"] == "assembly")


def test_assembly_mismatch_is_error_with_remediation(
    client, session, upload_env
):
    """AC 1 — GRCh38 vs hg19 → error pair with remediation."""
    headers = _user(client, session, "mismatch-owner")
    _, experiment_id, sample_id = _make_hierarchy(client, headers)
    doc_a = _upload(
        client, headers, sample_id, "a.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    doc_b = _upload(
        client, headers, sample_id, "b.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    _set_metadata(client, headers, doc_a["id"], "GRCh38")
    _set_metadata(client, headers, doc_b["id"], "hg19")

    response = _check(client, headers, experiment_id, doc_a, doc_b)
    assert response.status_code == 200, response.text
    report = response.json()["reports"][0]
    assembly = _assembly_check(report)
    assert assembly["severity"] == "error"
    assert assembly["result"] == "mismatch"
    assert "Harmonize the genome assemblies" in assembly["remediation"]
    assert report["verdict"] == "incompatible"
    # hg19 must be recognized as GRCh37, not passed off as a naming variant
    assert "grch37" in assembly["detail"]


def test_undeclared_assembly_is_warning_not_pass(client, session, upload_env):
    """AC 2 — undeclared assembly → warning + skipped comparison, never a pass."""
    headers = _user(client, session, "undeclared-owner")
    _, experiment_id, sample_id = _make_hierarchy(client, headers)
    doc_a = _upload(
        client, headers, sample_id, "a.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    doc_b = _upload(
        client, headers, sample_id, "b.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    _set_metadata(client, headers, doc_a["id"], "GRCh38")

    response = _check(client, headers, experiment_id, doc_a, doc_b)
    assert response.status_code == 200, response.text
    report = response.json()["reports"][0]
    assembly = _assembly_check(report)
    assert assembly["severity"] == "warning"
    assert assembly["result"] == "undeclared"
    assert "skipped" in assembly["detail"]
    assert report["verdict"] != "compatible"


def test_alias_normalized_assemblies_match(client, session, upload_env):
    headers = _user(client, session, "alias-owner")
    _, experiment_id, sample_id = _make_hierarchy(client, headers)
    doc_a = _upload(
        client, headers, sample_id, "a.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    doc_b = _upload(
        client, headers, sample_id, "b.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    _set_metadata(client, headers, doc_a["id"], "GRCh37", coordinate="1-based")
    _set_metadata(client, headers, doc_b["id"], "hg19", coordinate="1-based")
    _seed_preview(session, doc_a["id"], _vcf_preview())
    _seed_preview(session, doc_b["id"], _vcf_preview())

    response = _check(client, headers, experiment_id, doc_a, doc_b)
    report = response.json()["reports"][0]
    assembly = _assembly_check(report)
    assert assembly["severity"] == "info"
    assert assembly["result"] == "match"
    assert report["verdict"] == "compatible"


def test_every_check_carries_provenance(client, session, upload_env):
    """AC 4 — per-check provenance (which validator produced it)."""
    headers = _user(client, session, "provenance-owner")
    _, experiment_id, sample_id = _make_hierarchy(client, headers)
    doc_a = _upload(
        client, headers, sample_id, "a.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    doc_b = _upload(
        client, headers, sample_id, "b.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    _set_metadata(client, headers, doc_a["id"], "GRCh38")
    _set_metadata(client, headers, doc_b["id"], "GRCh38")

    response = _check(client, headers, experiment_id, doc_a, doc_b)
    report = response.json()["reports"][0]
    assert report["checks"]
    for check in report["checks"]:
        assert check["provenance"], check
        assert check["code"], check


def test_expression_pair_is_compatible(client, session, upload_env):
    headers = _user(client, session, "expr-owner")
    _, experiment_id, sample_id = _make_hierarchy(client, headers)
    doc_a = _upload(
        client,
        headers,
        sample_id,
        "a.tsv",
        b"gene\tS1\nTP53\t1.0\nEGFR\t2.0\n",
        "expression",
    )
    doc_b = _upload(
        client,
        headers,
        sample_id,
        "b.tsv",
        b"gene\tS1\nTP53\t3.0\nEGFR\t4.0\n",
        "expression",
    )
    _set_metadata(client, headers, doc_a["id"], "GRCh38")
    _set_metadata(client, headers, doc_b["id"], "GRCh38")
    _seed_preview(session, doc_a["id"], _matrix_preview(["TP53", "EGFR"]))
    _seed_preview(session, doc_b["id"], _matrix_preview(["TP53", "EGFR"]))

    response = _check(client, headers, experiment_id, doc_a, doc_b)
    assert response.status_code == 200, response.text
    report = response.json()["reports"][0]
    pair_check = next(c for c in report["checks"] if c["check"] == "data_type_pair")
    assert pair_check["result"] == "comparable"
    namespace = next(c for c in report["checks"] if c["check"] == "identifier_namespace")
    assert "overlap" in namespace["detail"]
    assert report["verdict"] == "compatible"


def test_intended_use_is_recorded(client, session, upload_env):
    headers = _user(client, session, "intent-owner")
    _, experiment_id, sample_id = _make_hierarchy(client, headers)
    doc_a = _upload(
        client,
        headers,
        sample_id,
        "a.tsv",
        b"gene\tS1\nTP53\t1.0\n",
        "expression",
    )
    doc_b = _upload(
        client,
        headers,
        sample_id,
        "b.tsv",
        b"gene\tS1\nTP53\t2.0\n",
        "expression",
    )

    response = _check(
        client, headers, experiment_id, doc_a, doc_b, intended_use="co-expression"
    )
    report = response.json()["reports"][0]
    assert report["intended_use"] == "co-expression"


def test_requires_ownership(client, session, upload_env):
    owner = _user(client, session, "compat-owner-a")
    stranger = _user(client, session, "compat-owner-b")
    _, experiment_id, sample_id = _make_hierarchy(client, owner)
    doc_a = _upload(
        client, owner, sample_id, "a.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    doc_b = _upload(
        client, owner, sample_id, "b.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )

    response = _check(client, stranger, experiment_id, doc_a, doc_b)
    assert response.status_code == 404


def test_documents_must_belong_to_experiment(client, session, upload_env):
    headers = _user(client, session, "scope-owner")
    _, experiment_id, sample_id = _make_hierarchy(client, headers)
    other = _make_hierarchy(client, headers, name="Other")
    doc_a = _upload(
        client, headers, sample_id, "a.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )
    foreign = _upload(
        client, headers, other[2], "b.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )

    response = _check(client, headers, experiment_id, doc_a, foreign)
    assert response.status_code == 404


def test_targets_validation(client, session, upload_env):
    headers = _user(client, session, "targets-owner")
    _, experiment_id, sample_id = _make_hierarchy(client, headers)
    doc = _upload(
        client, headers, sample_id, "a.vcf", b"##fileformat=VCFv4.2\n", "variants"
    )

    # single target
    response = client.get(
        f"/api/v1/experiments/{experiment_id}/compatibility?targets={doc['id']}",
        headers=headers,
    )
    assert response.status_code == 422

    # malformed id
    response = client.get(
        f"/api/v1/experiments/{experiment_id}/compatibility"
        f"?targets={doc['id']},not-a-uuid",
        headers=headers,
    )
    assert response.status_code == 422

    # duplicates
    response = client.get(
        f"/api/v1/experiments/{experiment_id}/compatibility"
        f"?targets={doc['id']},{doc['id']}",
        headers=headers,
    )
    assert response.status_code == 422


def test_unknown_experiment_is_404(client, session):
    headers = _user(client, session, "missing-exp-owner")
    response = client.get(
        f"/api/v1/experiments/{uuid.uuid4()}/compatibility"
        f"?targets={uuid.uuid4()},{uuid.uuid4()}",
        headers=headers,
    )
    assert response.status_code == 404
