"""Story 68-A — consensus endpoint tests (offline fixtures).

The UCSC client is stubbed with a deterministic MockTransport serving a
synthetic reference, so these verify the wiring without touching the
network: queue → run lifecycle → artifact, cache hits, request-time
refusals, and honest skip reasons in the stored payload.
"""

import gzip
import hashlib
import json
import uuid
from pathlib import Path

import httpx
import pytest
from sqlmodel import select

from app.core.config import settings
from app.models import (
    AnalysisArtifact,
    AnalysisRunStatus,
    DatasetMetadata,
)

pytestmark = pytest.mark.integration

REFERENCE_30BP = "ACGTACGTACGTACGTACGTACGTACGTAC"  # chr1:1-30 synthetic


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture(autouse=True)
def _background_uses_test_db(monkeypatch):
    from app import crud
    from tests import conftest

    monkeypatch.setattr(crud, "engine", conftest.engine)


@pytest.fixture()
def upload_env(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "REFERENCE_CACHE_DIR", str(tmp_path / "refs"))
    monkeypatch.setattr(
        "app.api.routes.documents.run_extraction_job", lambda job_id: None
    )
    return tmp_path


@pytest.fixture()
def ucsc_mock(monkeypatch):
    """Serves the synthetic reference; counts calls for cache-hit asserts."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        params = dict(request.url.params)
        start0 = int(params["start"])
        end0 = int(params["end"])
        sequence = (REFERENCE_30BP * 100)[start0:end0]
        return httpx.Response(
            200,
            json={
                "genome": params["genome"],
                "chrom": params["chrom"],
                "start": start0,
                "end": end0,
                "numBytes": end0 - start0,
                # the real getData/sequence payload uses "dna"
                "dna": sequence,
            },
        )

    mock_client = _ucsc_client_with(handler)
    monkeypatch.setattr(
        "app.integration.repositories.ucsc.UcscClient", lambda: mock_client
    )
    return calls


class _StubClient:
    def __init__(self, handler: httpx.MockTransport) -> None:
        self._transport = handler

    def get_sequence(
        self, genome: str, chrom: str, start0: int, end0: int
    ) -> tuple[str, str, str]:
        request = httpx.Request(
            "GET",
            f"https://api.genome.ucsc.edu/getData/sequence"
            f"?genome={genome}&chrom={chrom}&start={start0}&end={end0}",
        )
        response = self._transport.handle_request(request)
        digest = hashlib.sha256(response.content).hexdigest()
        body = json.loads(response.content)
        return (
            body["dna"].upper(),
            str(request.url),
            digest,
        )


def _ucsc_client_with(handler) -> _StubClient:
    return _StubClient(httpx.MockTransport(handler))


def _owner(client, session):
    email = _email("owner")
    from tests.utils.user import create_user, login_headers

    create_user(session, email)
    return login_headers(client, email)


def _make_sample(client, headers) -> str:
    project_id = client.post(
        "/api/v1/projects/", json={"name": f"P-{uuid.uuid4().hex[:6]}"}, headers=headers
    ).json()["id"]
    experiment_id = client.post(
        f"/api/v1/projects/{project_id}/experiments",
        json={"name": "Experiment"},
        headers=headers,
    ).json()["id"]
    return client.post(
        f"/api/v1/experiments/{experiment_id}/samples",
        json={"name": "Sample"},
        headers=headers,
    ).json()["id"]


def _vcf() -> bytes:
    lines = [
        "##fileformat=VCFv4.2",
        "##contig=<ID=chr1,length=1000>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1",
        "chr1\t2\t.\tC\tG\t.\tPASS\t.\tGT\t0/1",  # applies
        "chr1\t5\t.\tA\tT\t.\tPASS\t.\tGT\t0/0",  # no_alt_genotype
        "chr1\t9\t.\tT\tA,T\t.\tPASS\t.\tGT\t1/2",  # multi_allelic
        "chr1\t20\t.\tT\t<DEL>\t.\tPASS\t.\tGT\t0/1",  # symbolic
    ]
    return ("\n".join(lines) + "\n").encode()


def _upload_variants(client, headers, sample_id: str, content: bytes) -> dict:
    response = client.post(
        "/api/v1/documents/",
        files={"file": ("calls.vcf", content, "text/plain")},
        data={"sample_id": sample_id, "data_type": "variants"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _queue_consensus(client, headers, document_id: str, body: dict) -> dict:
    """Queue the run and re-fetch it — the response body is serialised
    before the background executor runs."""
    response = client.post(
        f"/api/v1/documents/{document_id}/consensus", json=body, headers=headers
    )
    assert response.status_code == 201, response.text
    queued = response.json()
    fetched = client.get(f"/api/v1/runs/{queued['id']}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    return fetched.json()


def _artifact_payload(client, headers, run_id: str) -> tuple[dict, dict]:
    """(artifact row, parsed payload) for a succeeded run's one artifact."""
    response = client.get(f"/api/v1/runs/{run_id}/artifacts", headers=headers)
    assert response.status_code == 200, response.text
    artifacts = response.json()["data"]
    assert [artifact["kind"] for artifact in artifacts] == ["consensus_sequence"]
    payload_response = client.get(artifacts[0]["file_url"], headers=headers)
    assert payload_response.status_code == 200
    return artifacts[0], payload_response.json()


def test_consensus_run_succeeds_end_to_end(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())

    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 30},
    )
    assert run["status"] == AnalysisRunStatus.succeeded.value
    assert run["tool_name"] == "variant-consensus"
    assert run["adapter_id"] == "reference:ucsc:v1"
    assert run["runtime_info"]["counts"] == {
        "records": 4,
        "applied": 1,
        "skipped": 3,
    "skipped_in_region": 3,
    "out_of_region": 0,
    }
    assert run["runtime_info"]["skipped_reasons"] == {
        "no_alt_genotype": 1,
        "multi_allelic": 1,
        "symbolic_or_unrepresentable": 1,
    }

    artifacts_response = client.get(
        f"/api/v1/runs/{run['id']}/artifacts", headers=owner
    )
    assert artifacts_response.status_code == 200, artifacts_response.text
    artifacts = artifacts_response.json()["data"]
    assert [artifact["kind"] for artifact in artifacts] == ["consensus_sequence"]

    artifact = artifacts[0]
    payload_response = client.get(artifact["file_url"], headers=owner)
    assert payload_response.status_code == 200
    payload = payload_response.json()
    # chr1:1-30 of the synthetic reference with pos2 C→G applied
    expected = "AGGT" + REFERENCE_30BP[4:30]
    assert payload["consensus_sequence"] == expected
    assert payload["reference_sequence"] == REFERENCE_30BP
    assert payload["reference"]["genome"] == "hg38"
    assert len(payload["reference"]["response_sha256"]) == 64
    # Issue 116 determinism: run-specific retrieval facts stay out of the
    # hashed payload; they live in runtime_info instead.
    assert "cache_hit" not in payload["reference"]
    assert "fetched_at" not in payload["reference"]
    assert run["runtime_info"]["reference"]["cache_hit"] is False
    assert run["runtime_info"]["reference"]["fetched_at"]
    # Sequence hashes in the payload verify against the sequences.
    assert payload["consensus_sequence_sha256"] == hashlib.sha256(
        expected.encode("utf-8")
    ).hexdigest()
    assert payload["reference_sequence_sha256"] == hashlib.sha256(
        REFERENCE_30BP.encode("utf-8")
    ).hexdigest()
    # Issue 118: input document provenance for the export manifest.
    assert payload["params"]["document_id"] == document["id"]
    assert payload["params"]["document_sha256"] == document["sha256"]
    assert (
        payload["reference"]["sequence_sha256"]
        == payload["reference_sequence_sha256"]
    )
    # Story 68-D: chemistry summary stamped onto the artifact
    chem = payload["chemistry"]
    assert chem["gc_percent"] == pytest.approx(
        100.0 * sum(1 for base in REFERENCE_30BP if base in "GC") / 30, abs=1e-9
    )
    assert chem["tm_celsius"] is not None
    assert chem["cpg"]["n"] == 30
    assert chem["cpg_island"] is None  # 30 bp < the 200 bp window
    assert any("SantaLucia 1998" in c for c in chem["citations"])
    assert [entry["reason"] for entry in payload["skipped"]] == [
        "no_alt_genotype",
        "multi_allelic",
        "symbolic_or_unrepresentable",
    ]


def test_consensus_artifact_bytes_verify_against_sha256(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 30},
    )

    artifact_row = session.exec(
        select(AnalysisArtifact).where(
            AnalysisArtifact.run_id == uuid.UUID(run["id"])
        )
    ).first()
    assert artifact_row is not None
    payload_response = client.get(artifact_row.file_url, headers=owner)
    assert payload_response.status_code == 200
    assert hashlib.sha256(payload_response.content).hexdigest() == artifact_row.sha256


def test_consensus_second_run_uses_reference_cache(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    body = {"chrom": "chr1", "start": 1, "end": 30}

    first = _queue_consensus(client, owner, document["id"], body)
    second = _queue_consensus(client, owner, document["id"], body)
    assert first["status"] == "succeeded"
    assert second["status"] == "succeeded"
    assert first["runtime_info"]["reference"]["cache_hit"] is False
    assert second["runtime_info"]["reference"]["cache_hit"] is True
    assert first["runtime_info"]["reference"]["fetched_at"]
    assert second["runtime_info"]["reference"]["fetched_at"]
    # Exactly one reference fetch for two runs: the second came from cache.
    assert len(ucsc_mock) == 1
    # Issue 116: identical inputs differing only in cache state produce a
    # byte-identical payload and therefore the same content hash.
    first_artifact, first_payload = _artifact_payload(
        client, owner, first["id"]
    )
    second_artifact, second_payload = _artifact_payload(
        client, owner, second["id"]
    )
    assert first_payload == second_payload
    assert first_artifact["sha256"] == second_artifact["sha256"]
    assert first_payload["consensus_sequence_sha256"] == hashlib.sha256(
        first_payload["consensus_sequence"].encode("utf-8")
    ).hexdigest()
    cache_dir = Path(upload_env / "refs")
    cached = list(cache_dir.glob("*.json"))
    assert len(cached) == 1


def test_consensus_genome_hg19_works_with_declared_assembly(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    session.add(
        DatasetMetadata(
            document_id=uuid.UUID(document["id"]), genome_assembly="GRCh37"
        )
    )
    session.commit()

    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 30},
    )
    assert run["status"] == "succeeded"
    assert run["runtime_info"]["region"]["genome"] == "hg19"
    assert run["runtime_info"]["region"]["assembly"] == "grch37"


def test_consensus_assembly_conflict_is_422_at_request_time(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    session.add(
        DatasetMetadata(
            document_id=uuid.UUID(document["id"]), genome_assembly="grch37"
        )
    )
    session.commit()

    response = client.post(
        f"/api/v1/documents/{document['id']}/consensus",
        json={"chrom": "chr1", "start": 1, "end": 30, "genome": "hg38"},
        headers=owner,
    )
    assert response.status_code == 422, response.text
    assert "conflicts" in response.json()["detail"]


def test_consensus_requires_variants_document(upload_env, client, session):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    response = client.post(
        "/api/v1/documents/",
        files={"file": ("counts.tsv", b"gene\tS1\nTP53\t1.0\n", "text/plain")},
        data={"sample_id": sample_id, "data_type": "expression"},
        headers=owner,
    )
    assert response.status_code == 201
    document = response.json()

    response = client.post(
        f"/api/v1/documents/{document['id']}/consensus",
        json={"chrom": "chr1", "start": 1, "end": 30},
        headers=owner,
    )
    assert response.status_code == 422, response.text
    assert "variant documents only" in response.json()["detail"]


def test_consensus_request_time_refusals(upload_env, client, session):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    url = f"/api/v1/documents/{document['id']}/consensus"

    oversized = client.post(
        url,
        json={"chrom": "chr1", "start": 1, "end": settings.REFERENCE_MAX_REGION_BP + 1},
        headers=owner,
    )
    assert oversized.status_code == 422
    assert "cap" in oversized.json()["detail"]

    bad_chrom = client.post(
        url, json={"chrom": "1", "start": 1, "end": 30}, headers=owner
    )
    assert bad_chrom.status_code == 422
    assert "Invalid contig" in bad_chrom.json()["detail"]

    invalid_range = client.post(
        url, json={"chrom": "chr1", "start": 5, "end": 4}, headers=owner
    )
    assert invalid_range.status_code == 422
    assert "Invalid region" in invalid_range.json()["detail"]

    beyond_contig = client.post(
        url, json={"chrom": "chr1", "start": 1, "end": 1001}, headers=owner
    )
    assert beyond_contig.status_code == 422
    assert "exceeds" in beyond_contig.json()["detail"]


def test_consensus_cross_user_and_unauthenticated_denied(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())

    intruder_email = _email("intruder")
    from tests.utils.user import create_user, login_headers

    create_user(session, intruder_email)
    intruder = login_headers(client, intruder_email)

    assert (
        client.post(
            f"/api/v1/documents/{document['id']}/consensus",
            json={"chrom": "chr1", "start": 1, "end": 30},
            headers=intruder,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/documents/{document['id']}/consensus",
            json={"chrom": "chr1", "start": 1, "end": 30},
        ).status_code
        in (401, 403)
    )


def test_consensus_gzipped_vcf_supported(upload_env, ucsc_mock, client, session):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(
        client, owner, sample_id, gzip.compress(_vcf())
    )
    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 30},
    )
    assert run["status"] == "succeeded"


def _vcf_with_filtered_record() -> bytes:
    lines = [
        "##fileformat=VCFv4.2",
        "##contig=<ID=chr1,length=1000>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1",
        "chr1\t2\trs1\tC\tG\t60\tPASS\t.\tGT\t0/1",  # applies
        "chr1\t5\trs2\tA\tT\t5\tLowQual\t.\tGT\t0/1",  # non-PASS
    ]
    return ("\n".join(lines) + "\n").encode()


def _consensus_payload(client, headers, run: dict) -> dict:
    artifacts = client.get(
        f"/api/v1/runs/{run['id']}/artifacts", headers=headers
    ).json()["data"]
    response = client.get(artifacts[0]["file_url"], headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_consensus_skips_non_pass_by_default_and_stamps_params(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(
        client, owner, sample_id, _vcf_with_filtered_record()
    )
    run = _queue_consensus(
        client, owner, document["id"], {"chrom": "chr1", "start": 1, "end": 30}
    )
    assert run["status"] == "succeeded"
    assert run["runtime_info"]["counts"] == {
        "records": 2,
        "applied": 1,
        "skipped": 1,
    "skipped_in_region": 1,
    "out_of_region": 0,
    }
    assert run["runtime_info"]["skipped_reasons"] == {"filter_not_pass": 1}
    assert run["runtime_info"]["region"]["include_filtered"] is False

    payload = _consensus_payload(client, owner, run)
    assert payload["params"]["include_filtered"] is False
    assert payload["applied"][0]["id"] == "rs1"
    assert payload["applied"][0]["qual"] == 60.0
    assert payload["applied"][0]["filter"] == "PASS"
    assert payload["applied"][0]["gt"] == ["0/1"]
    skipped = payload["skipped"][0]
    assert skipped["reason"] == "filter_not_pass"
    assert skipped["id"] == "rs2"
    assert skipped["qual"] == 5.0
    assert skipped["filter"] == "LowQual"
    assert skipped["gt"] == ["0/1"]
    # The LowQual ALT was not spliced in: pos5 stays the reference A.
    assert payload["consensus_sequence"][4] == "A"


def test_consensus_include_filtered_opt_in_applies_and_stamps_params(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(
        client, owner, sample_id, _vcf_with_filtered_record()
    )
    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 30, "include_filtered": True},
    )
    assert run["status"] == "succeeded"
    assert run["runtime_info"]["counts"] == {
        "records": 2,
        "applied": 2,
        "skipped": 0,
    "skipped_in_region": 0,
    "out_of_region": 0,
    }
    assert run["runtime_info"]["region"]["include_filtered"] is True

    payload = _consensus_payload(client, owner, run)
    assert payload["params"]["include_filtered"] is True
    low_qual = payload["applied"][1]
    assert low_qual["id"] == "rs2"
    assert low_qual["qual"] == 5.0
    assert low_qual["filter"] == "LowQual"
    assert low_qual["gt"] == ["0/1"]
    assert payload["consensus_sequence"][4] == "T"


def _vcf_with_allele_validation_probes() -> bytes:
    lines = [
        "##fileformat=VCFv4.2",
        "##contig=<ID=chr1,length=1000>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1",
        # Resolvable multi-allelic: GT 1/1 on C>G,T applies G.
        "chr1\t2\t.\tC\tG,T\t.\tPASS\t.\tGT\t1/1",
        "chr1\t5\t.\tA\tXYZ\t.\tPASS\t.\tGT\t0/1",  # invalid_allele
        "chr1\t9\t.\tA\tG\t.\tPASS\t.\tGT\t0/2",  # invalid_genotype
        "chr1\t13\t.\tN\tG\t.\tPASS\t.\tGT\t0/1",  # ref_unverifiable
    ]
    return ("\n".join(lines) + "\n").encode()


def test_consensus_allele_and_genotype_validation_end_to_end(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(
        client, owner, sample_id, _vcf_with_allele_validation_probes()
    )
    run = _queue_consensus(
        client, owner, document["id"], {"chrom": "chr1", "start": 1, "end": 30}
    )
    assert run["status"] == "succeeded"
    assert run["runtime_info"]["counts"] == {
        "records": 4,
        "applied": 1,
        "skipped": 3,
    "skipped_in_region": 3,
    "out_of_region": 0,
    }
    assert run["runtime_info"]["skipped_reasons"] == {
        "invalid_allele": 1,
        "invalid_genotype": 1,
        "ref_unverifiable": 1,
    }

    payload = _consensus_payload(client, owner, run)
    # Only the selected ALT (G at pos2) was spliced in; XYZ never appears.
    assert payload["consensus_sequence"] == "AGGT" + REFERENCE_30BP[4:30]
    assert "XYZ" not in payload["consensus_sequence"]
    assert payload["applied"][0]["alt"] == "G"
    assert payload["applied"][0]["gt"] == ["1/1"]
    assert [entry["reason"] for entry in payload["skipped"]] == [
        "invalid_allele",
        "invalid_genotype",
        "ref_unverifiable",
    ]


def _vcf_with_out_of_region_records() -> bytes:
    lines = [
        "##fileformat=VCFv4.2",
        "##contig=<ID=chr1,length=1000>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1",
        "chr1\t2\t.\tC\tG\t.\tPASS\t.\tGT\t0/1",  # applies
        "chr1\t5\t.\tA\tT\t.\tPASS\t.\tGT\t0/0",  # no_alt_genotype
        # Overlaps the region edge (29-32 vs region 1-30): listed.
        "chr1\t29\t.\tACGT\tA\t.\tPASS\t.\tGT\t0/1",
        "chr2\t5\t.\tA\tT\t.\tPASS\t.\tGT\t0/1",  # other contig
        "chr1\t500\t.\tA\tT\t.\tPASS\t.\tGT\t0/1",  # same contig, far
        "chr1\t900\t.\tA\tXYZ\t.\tPASS\t.\tGT\t0/1",  # invalid, far
    ]
    return ("\n".join(lines) + "\n").encode()


def test_consensus_out_of_region_records_counted_not_listed(
    upload_env, ucsc_mock, client, session
):
    # Issue 115: the artifact lists only in-region skips; out-of-region
    # records appear in counts (and as a bare not_in_region reason count)
    # so totals still account for every record in the file.
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(
        client, owner, sample_id, _vcf_with_out_of_region_records()
    )
    run = _queue_consensus(
        client, owner, document["id"], {"chrom": "chr1", "start": 1, "end": 30}
    )
    assert run["status"] == "succeeded"
    expected_counts = {
        "records": 6,
        "applied": 1,
        "skipped": 5,  # backward-compatible total
        "skipped_in_region": 2,
        "out_of_region": 3,
    }
    assert run["runtime_info"]["counts"] == expected_counts
    assert run["runtime_info"]["skipped_reasons"] == {
        "no_alt_genotype": 1,
        "extends_outside_region": 1,
        "not_in_region": 3,
    }

    payload = _consensus_payload(client, owner, run)
    assert payload["counts"] == expected_counts
    assert [(entry["pos"], entry["reason"]) for entry in payload["skipped"]] == [
        (5, "no_alt_genotype"),
        (29, "extends_outside_region"),
    ]
    counts = payload["counts"]
    assert counts["records"] == counts["applied"] + counts["skipped"]
    assert counts["skipped"] == (
        counts["skipped_in_region"] + counts["out_of_region"]
    )


# --- Issue 117: sample picker and het handling modes ---


def _vcf_two_samples() -> bytes:
    lines = [
        "##fileformat=VCFv4.2",
        "##contig=<ID=chr1,length=1000>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\tS2",
        "chr1\t2\t.\tC\tG\t.\tPASS\t.\tGT\t0/0\t0/1",  # S2 only, het
        "chr1\t5\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\t0/0",  # S1 only, het A/G
        "chr1\t9\t.\tA\tT\t.\tPASS\t.\tGT\t1/1\t0/0",  # S1 hom-alt
    ]
    return ("\n".join(lines) + "\n").encode()


def test_consensus_samples_endpoint_lists_header_samples(
    upload_env, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf_two_samples())

    response = client.get(
        f"/api/v1/documents/{document['id']}/consensus/samples", headers=owner
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document_id"] == document["id"]
    assert body["samples"] == ["S1", "S2"]
    assert body["sites_only"] is False
    assert body["default_sample"] == "S1"

    # Ownership matches the consensus run endpoint: 404 cross-user.
    intruder_email = _email("intruder")
    from tests.utils.user import create_user, login_headers

    create_user(session, intruder_email)
    intruder = login_headers(client, intruder_email)
    assert (
        client.get(
            f"/api/v1/documents/{document['id']}/consensus/samples",
            headers=intruder,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/documents/{document['id']}/consensus/samples"
        ).status_code
        in (401, 403)
    )


def test_consensus_defaults_to_first_sample_and_stamps_params(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf_two_samples())
    run = _queue_consensus(
        client, owner, document["id"], {"chrom": "chr1", "start": 1, "end": 30}
    )
    assert run["status"] == "succeeded"
    assert run["parameters"]["sample"] == "S1"
    assert run["parameters"]["het_mode"] == "alt"

    payload = _consensus_payload(client, owner, run)
    assert payload["params"]["sample"] == "S1"
    assert payload["params"]["het_mode"] == "alt"
    assert "single sample S1" in payload["params"]["phasing"]
    assert "het sites shown as ALT" in payload["params"]["phasing"]
    # S2-only variant at pos2 not applied; S1 het pos5 and hom pos9 are.
    sequence = payload["consensus_sequence"]
    assert sequence[1] == "C"
    assert sequence[4] == "G"
    assert sequence[8] == "T"
    assert [entry["pos"] for entry in payload["applied"]] == [5, 9]
    assert payload["applied"][0]["genotype_class"] == "het"
    assert payload["applied"][1]["genotype_class"] == "hom_alt"
    assert [(e["pos"], e["reason"]) for e in payload["skipped"]] == [
        (2, "no_alt_genotype")
    ]


def test_consensus_selected_sample_and_het_modes_end_to_end(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf_two_samples())

    # S2 carries only the pos2 het C>G.
    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 30, "sample": "S2"},
    )
    payload = _consensus_payload(client, owner, run)
    assert payload["params"]["sample"] == "S2"
    assert payload["consensus_sequence"][1] == "G"
    assert payload["consensus_sequence"][4] == "A"  # S1 het not applied
    assert [entry["pos"] for entry in payload["applied"]] == [2]

    # S1 with IUPAC: het A/G at pos5 renders R; hom pos9 stays T.
    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {
            "chrom": "chr1",
            "start": 1,
            "end": 30,
            "sample": "S1",
            "het_mode": "iupac",
        },
    )
    payload = _consensus_payload(client, owner, run)
    assert payload["params"]["sample"] == "S1"
    assert payload["params"]["het_mode"] == "iupac"
    assert "IUPAC" in payload["params"]["phasing"]
    assert payload["consensus_sequence"][4] == "R"
    assert payload["consensus_sequence"][8] == "T"
    het_entry = payload["applied"][0]
    assert het_entry["genotype_class"] == "het"
    assert het_entry["rendered_alt"] == "R"
    assert "IUPAC" in het_entry["het_note"]
    # Chemistry counts the ambiguity code as non-ACGT, never crashes.
    assert payload["chemistry"]["n_non_acgt_bases"] == 1
    assert payload["chemistry"]["tm_celsius"] is None

    # S1 masked: het pos5 becomes N, hom pos9 unaffected.
    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 30, "het_mode": "mask_n"},
    )
    payload = _consensus_payload(client, owner, run)
    assert payload["params"]["sample"] == "S1"  # default first sample
    assert payload["params"]["het_mode"] == "mask_n"
    assert payload["consensus_sequence"][4] == "N"
    assert payload["consensus_sequence"][8] == "T"


def test_consensus_union_is_explicit_and_labelled(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf_two_samples())
    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {
            "chrom": "chr1",
            "start": 1,
            "end": 30,
            "sample": "union",
            "het_mode": "iupac",
        },
    )
    assert run["parameters"]["sample"] == "union"
    payload = _consensus_payload(client, owner, run)
    assert payload["params"]["sample"] == "union"
    assert payload["params"]["het_mode"] == "iupac"
    assert "union of all samples" in payload["params"]["phasing"]
    assert "synthetic" in payload["params"]["phasing"]
    sequence = payload["consensus_sequence"]
    assert sequence[1] == "S"  # het C/G
    assert sequence[4] == "R"  # het A/G
    assert sequence[8] == "T"  # hom carrier wins over het rendering
    assert [entry["pos"] for entry in payload["applied"]] == [2, 5, 9]


def test_consensus_unknown_sample_and_bad_het_mode_are_422(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf_two_samples())
    url = f"/api/v1/documents/{document['id']}/consensus"

    unknown = client.post(
        url,
        json={"chrom": "chr1", "start": 1, "end": 30, "sample": "S3"},
        headers=owner,
    )
    assert unknown.status_code == 422, unknown.text
    assert "Unknown sample 'S3'" in unknown.json()["detail"]
    assert "S1, S2" in unknown.json()["detail"]

    bad_mode = client.post(
        url,
        json={"chrom": "chr1", "start": 1, "end": 30, "het_mode": "phased"},
        headers=owner,
    )
    assert bad_mode.status_code == 422, bad_mode.text


def _vcf_sites_only() -> bytes:
    lines = [
        "##fileformat=VCFv4.2",
        "##contig=<ID=chr1,length=1000>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
        "chr1\t2\t.\tC\tG\t.\tPASS\t.",
    ]
    return ("\n".join(lines) + "\n").encode()


def test_consensus_sites_only_preserved_and_sample_request_refused(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf_sites_only())

    response = client.get(
        f"/api/v1/documents/{document['id']}/consensus/samples", headers=owner
    )
    assert response.status_code == 200, response.text
    assert response.json()["samples"] == []
    assert response.json()["sites_only"] is True
    assert response.json()["default_sample"] is None

    # No sample requested: ALT applies; het_mode stamped but inapplicable.
    run = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 30, "het_mode": "iupac"},
    )
    assert run["status"] == "succeeded"
    payload = _consensus_payload(client, owner, run)
    assert payload["params"]["sample"] is None
    assert payload["params"]["het_mode"] == "iupac"
    assert "sites-only" in payload["params"]["phasing"]
    assert payload["consensus_sequence"][1] == "G"
    assert payload["applied"][0]["genotype_class"] == "sites_only"

    url = f"/api/v1/documents/{document['id']}/consensus"
    for requested in ("S1", "union"):
        refused = client.post(
            url,
            json={"chrom": "chr1", "start": 1, "end": 30, "sample": requested},
            headers=owner,
        )
        assert refused.status_code == 422, refused.text
        assert "sites-only" in refused.json()["detail"]


# --- Issue 118: variant-aware region suggestions endpoint ---


def _vcf_clustered() -> bytes:
    lines = [
        "##fileformat=VCFv4.2",
        "##contig=<ID=chr17,length=83257441>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1",
        "chr17\t7676600\t.\tA\tG\t60\tPASS\t.\tGT\t0/1",
        "chr17\t7676800\t.\tA\tATTTT\t60\tPASS\t.\tGT\t0/1",
        "17\t7677000\t.\tACG\tA\t60\tPASS\t.\tGT\t0/1",
        "chr1\t5000\t.\tA\tG\t60\tPASS\t.\tGT\t0/1",
    ]
    return ("\n".join(lines) + "\n").encode()


def test_consensus_regions_suggests_cluster_from_document_variants(
    upload_env, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf_clustered())

    response = client.get(
        f"/api/v1/documents/{document['id']}/consensus/regions", headers=owner
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document_id"] == document["id"]
    assert body["total_variants"] == 4
    assert body["first_variant"] == {"chrom": "chr17", "pos": 7676600}
    assert body["contigs"][0] == {
        "chrom": "chr17",
        "variant_count": 3,
        "first_pos": 7676600,
        "last_pos": 7677000,
    }
    assert body["region_cap_bp"] == 50_000
    primary = body["suggestions"][0]
    assert primary["kind"] == "densest_cluster"
    assert (primary["chrom"], primary["start"], primary["end"]) == (
        "chr17",
        7676100,
        7677502,
    )
    assert primary["variant_count"] == 3
    # The lone chr1 variant is offered as a further suggestion.
    assert any(s["chrom"] == "chr1" for s in body["suggestions"][1:])

    # Ownership matches the consensus run endpoint: 404 cross-user.
    intruder_email = _email("intruder")
    from tests.utils.user import create_user, login_headers

    create_user(session, intruder_email)
    intruder = login_headers(client, intruder_email)
    assert (
        client.get(
            f"/api/v1/documents/{document['id']}/consensus/regions",
            headers=intruder,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/documents/{document['id']}/consensus/regions"
        ).status_code
        in (401, 403)
    )


def test_consensus_regions_gzipped_and_no_variants(upload_env, client, session):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)

    gzipped = _upload_variants(
        client, owner, sample_id, gzip.compress(_vcf_clustered())
    )
    body = client.get(
        f"/api/v1/documents/{gzipped['id']}/consensus/regions", headers=owner
    ).json()
    assert body["total_variants"] == 4
    assert body["suggestions"][0]["chrom"] == "chr17"

    header_only = (
        b"##fileformat=VCFv4.2\n"
        b"#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\n"
    )
    empty = _upload_variants(client, owner, sample_id, header_only)
    body = client.get(
        f"/api/v1/documents/{empty['id']}/consensus/regions", headers=owner
    ).json()
    assert body["total_variants"] == 0
    assert body["contigs"] == []
    assert body["first_variant"] is None
    assert body["suggestions"] == []


# Issue 119: run history per document + finding-evidence linkage.


def test_consensus_run_history_lists_document_runs_newest_first(
    upload_env, ucsc_mock, client, session
):
    from datetime import UTC, datetime, timedelta

    from app.models import AnalysisRun

    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    other_document = _upload_variants(client, owner, sample_id, _vcf())

    first = _queue_consensus(
        client, owner, document["id"], {"chrom": "chr1", "start": 1, "end": 30}
    )
    second = _queue_consensus(
        client,
        owner,
        document["id"],
        {"chrom": "chr1", "start": 1, "end": 20, "het_mode": "iupac"},
    )
    # A consensus run on another document in the same project and a
    # non-consensus run must not leak into this document's history.
    _queue_consensus(
        client,
        owner,
        other_document["id"],
        {"chrom": "chr1", "start": 1, "end": 30},
    )
    project_id = first["project_id"]
    other_tool = client.post(
        f"/api/v1/projects/{project_id}/runs",
        json={"tool_name": "matrix-de", "input_refs": []},
        headers=owner,
    )
    assert other_tool.status_code == 201, other_tool.text

    # A failed run and a legacy run identified only by its input_refs
    # stamp (no document_id parameter) both belong in the history.
    # Relative to now, not a fixed date: a hard-coded base collided with
    # the real clock once the calendar reached it (2026-12-19).
    base_time = datetime.now(UTC) - timedelta(days=1)
    failed = AnalysisRun(
        project_id=uuid.UUID(project_id),
        tool_name="variant-consensus",
        tool_version="1.0",
        adapter_id="reference:ucsc:v1",
        parameters={
            "chrom": "chr1",
            "start": 1,
            "end": 10,
            "document_id": document["id"],
        },
        input_refs=[{"document_id": document["id"]}],
        status=AnalysisRunStatus.failed,
        notes="reference fetch failed",
        created_at=base_time + timedelta(days=1),
    )
    legacy = AnalysisRun(
        project_id=uuid.UUID(project_id),
        tool_name="variant-consensus",
        tool_version="1.0",
        parameters={"chrom": "chr1", "start": 1, "end": 5},
        input_refs=[{"document_id": document["id"], "sha256": "a" * 64}],
        status=AnalysisRunStatus.succeeded,
        created_at=base_time,
    )
    session.add(failed)
    session.add(legacy)
    session.commit()

    response = client.get(
        f"/api/v1/documents/{document['id']}/consensus/runs", headers=owner
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["document_id"] == document["id"]
    assert body["count"] == 4
    ids = [run["id"] for run in body["data"]]
    # Newest first: the failed run (explicit future created_at), then
    # the two queued runs in reverse queue order, then the legacy run.
    assert ids == [str(failed.id), second["id"], first["id"], str(legacy.id)]
    by_id = {run["id"]: run for run in body["data"]}
    assert by_id[str(failed.id)]["status"] == "failed"
    assert by_id[str(failed.id)]["notes"] == "reference fetch failed"
    assert by_id[second["id"]]["parameters"]["het_mode"] == "iupac"
    assert by_id[second["id"]]["parameters"]["end"] == 20
    assert by_id[first["id"]]["runtime_info"]["counts"]["applied"] == 1

    # Pagination slices the same newest-first list; count stays total.
    page = client.get(
        f"/api/v1/documents/{document['id']}/consensus/runs",
        params={"skip": 1, "limit": 2},
        headers=owner,
    ).json()
    assert page["count"] == 4
    assert [run["id"] for run in page["data"]] == [second["id"], first["id"]]

    # The other document sees only its own run.
    other = client.get(
        f"/api/v1/documents/{other_document['id']}/consensus/runs",
        headers=owner,
    ).json()
    assert other["count"] == 1


def test_consensus_run_history_ownership_and_type_refusals(
    upload_env, ucsc_mock, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    _queue_consensus(
        client, owner, document["id"], {"chrom": "chr1", "start": 1, "end": 30}
    )

    intruder_email = _email("history-intruder")
    from tests.utils.user import create_user, login_headers

    create_user(session, intruder_email)
    intruder = login_headers(client, intruder_email)
    assert (
        client.get(
            f"/api/v1/documents/{document['id']}/consensus/runs",
            headers=intruder,
        ).status_code
        == 404
    )
    assert client.get(
        f"/api/v1/documents/{document['id']}/consensus/runs"
    ).status_code in (401, 403)
    assert (
        client.get(
            f"/api/v1/documents/{uuid.uuid4()}/consensus/runs", headers=owner
        ).status_code
        == 404
    )

    expression = client.post(
        "/api/v1/documents/",
        files={"file": ("counts.tsv", b"gene\tS1\nTP53\t1.0\n", "text/plain")},
        data={"sample_id": sample_id, "data_type": "expression"},
        headers=owner,
    ).json()
    response = client.get(
        f"/api/v1/documents/{expression['id']}/consensus/runs", headers=owner
    )
    assert response.status_code == 422, response.text
    assert "variant documents only" in response.json()["detail"]


def test_consensus_run_attaches_as_finding_evidence(
    upload_env, ucsc_mock, client, session
):
    """Issue 119: a succeeded consensus run is ordinary run evidence —
    the existing findings API accepts it (label resolves to the tool
    name), and cross-project attachment is still rejected."""
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    run = _queue_consensus(
        client, owner, document["id"], {"chrom": "chr1", "start": 1, "end": 30}
    )
    assert run["status"] == AnalysisRunStatus.succeeded.value
    project_id = run["project_id"]

    finding = client.post(
        f"/api/v1/projects/{project_id}/findings",
        json={
            "title": "chr1 consensus carries the S1 call",
            "summary": "Reconstructed region shows the applied variant.",
            "evidence": [],
        },
        headers=owner,
    )
    assert finding.status_code == 201, finding.text
    finding_id = finding.json()["id"]

    quote = {
        "field": "consensus_sequence",
        "region": "chr1:1-30",
        "genome": "hg38",
        "sample": "S1",
        "het_mode": "alt",
        "consensus_sequence_sha256": run["runtime_info"]["consensus_sequence_sha256"],
    }
    attached = client.post(
        f"/api/v1/findings/{finding_id}/evidence",
        json={
            "target_type": "run",
            "target_id": run["id"],
            "role": "supporting",
            "quote_or_field": quote,
        },
        headers=owner,
    )
    assert attached.status_code == 200, attached.text
    body = attached.json()
    assert body["target_type"] == "run"
    assert body["target_id"] == run["id"]
    assert body["role"] == "supporting"
    assert body["label"] == "variant-consensus"
    assert body["quote_or_field"] == quote

    # The finding now lists the consensus run among its evidence.
    fetched = client.get(f"/api/v1/findings/{finding_id}", headers=owner).json()
    assert [e["target_id"] for e in fetched["evidence"]] == [run["id"]]

    # A finding in another project cannot cite this run.
    other_project = client.post(
        "/api/v1/projects/",
        json={"name": f"Other-{uuid.uuid4().hex[:6]}"},
        headers=owner,
    ).json()
    other_finding = client.post(
        f"/api/v1/projects/{other_project['id']}/findings",
        json={"title": "Elsewhere", "summary": "Different project.", "evidence": []},
        headers=owner,
    ).json()
    rejected = client.post(
        f"/api/v1/findings/{other_finding['id']}/evidence",
        json={
            "target_type": "run",
            "target_id": run["id"],
            "role": "supporting",
        },
        headers=owner,
    )
    assert rejected.status_code == 422, rejected.text
    assert "Cross-project" in rejected.json()["detail"]
