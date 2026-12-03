"""Story 67-A — variant evidence dossier endpoint tests (offline fixtures).

Snapshot TSVs are written into a temporary ANNOTATION_SNAPSHOT_DIR and the
reference-flank fetch is stubbed, so these verify the full queue → run →
artifact lifecycle, truncation, honest gap statuses, the gnomAD assembly
refusal, listing, ownership, and the research-only language lint without
touching the network.
"""

import gzip
import hashlib
import json
import uuid
from pathlib import Path

import pytest

from app.core.config import settings
from app.models import AnalysisRunStatus

pytestmark = pytest.mark.integration

CLINVAR_HEADER = (
    "chrom\tpos\tref\talt\trsid\tclinical_significance\tcondition\treview_status"
)
GNOMAD_HEADER = "chrom\tpos\tref\talt\tgrpmax_af\tpopmax_af\tpopmax_pop\thom_count"
VEP_HEADER = "chrom\tpos\tref\talt\tconsequence\tamino_acids\tgene_id\tgene_symbol\ttranscript_id"


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture(autouse=True)
def _background_uses_test_db(monkeypatch):
    from app import crud
    from tests import conftest

    monkeypatch.setattr(crud, "engine", conftest.engine)


@pytest.fixture()
def snapshot_env(tmp_path, monkeypatch):
    """Empty annotation snapshot dir — tests add files as needed."""
    root = tmp_path / "annotations"
    root.mkdir()
    monkeypatch.setattr(settings, "ANNOTATION_SNAPSHOT_DIR", str(root))
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(
        "app.api.routes.documents.run_extraction_job", lambda job_id: None
    )
    return root


@pytest.fixture()
def stub_contexts(monkeypatch):
    """Deterministic trinucleotide contexts, no UCSC fetch."""
    monkeypatch.setattr(
        "app.services.variant_evidence._fetch_trinucleotide_contexts",
        lambda variants, genome: (
            {v.key: "A[C>T]G" for v in variants if v.key.endswith("SNV")},
            {"source": "stub"},
        ),
    )


def _write_source(root: Path, source: str, lines: list[str]) -> None:
    target = root / source
    target.mkdir(parents=True, exist_ok=True)
    (target / "snapshot.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_demo_snapshots(root: Path) -> None:
    _write_source(
        root,
        "clinvar",
        [
            "#source_url=https://example.org/clinvar",
            "#fetched_at=2026-01-01T00:00:00+00:00",
            CLINVAR_HEADER,
            "11\t5227002\tT\tA\trs334\tPathogenic/Likely_pathogenic\tSickle_cell_anemia\tcriteria_provided,_single_submitter",
            "7\t140453136\tT\tC\t.\tLikely_benign\tnot_provided\tcriteria_provided,_single_submitter",
        ],
    )
    _write_source(
        root,
        "gnomad",
        [
            "#assembly=grch38",
            "#fetched_at=2026-01-01T00:00:00+00:00",
            GNOMAD_HEADER,
            "11\t5227002\tT\tA\t0.0075\t0.0312\tAFR\t17",
        ],
    )
    _write_source(
        root,
        "vep",
        [
            "#fetched_at=2026-01-01T00:00:00+00:00",
            VEP_HEADER,
            "11\t5227002\tT\tA\tmissense_variant\tE/V\tENSG00000288602\tHBB\tENST00000335295",
        ],
    )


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
        "##contig=<ID=11,length=135086622>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
        "chr11\t5227002\trs334\tT\tA,G\t.\tPASS\tAF=0.01,0.02",  # split: A matches all sources; G absent
        "chr11\t5227005\t.\tA\t<DEL>\t.\tPASS\t.",  # symbolic → dropped
        "7\t140453136\trs1\tT\tC\t.\tPASS\tAF=0.5",  # clinvar only
        "7\t140453200\t.\tC\tN\t.\tPASS\t.",  # non-ACGT → dropped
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


def _queue_dossier(client, headers, document_id: str) -> dict:
    response = client.post(
        f"/api/v1/documents/{document_id}/variant-dossiers", headers=headers
    )
    assert response.status_code == 201, response.text
    queued = response.json()
    fetched = client.get(f"/api/v1/runs/{queued['id']}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    return fetched.json()


def _artifact_payload(client, headers, run: dict) -> tuple[dict, dict]:
    listing = client.get(f"/api/v1/runs/{run['id']}/artifacts", headers=headers)
    assert listing.status_code == 200, listing.text
    artifacts = listing.json()["data"]
    assert [artifact["kind"] for artifact in artifacts] == ["variant_evidence_dossier"]
    artifact = artifacts[0]
    response = client.get(artifact["file_url"], headers=headers)
    assert response.status_code == 200
    return response.json(), artifact


def test_dossier_run_succeeds_end_to_end(snapshot_env, stub_contexts, client, session):
    root = snapshot_env
    _write_demo_snapshots(root)
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    from app.models import DatasetMetadata

    session.add(
        DatasetMetadata(document_id=uuid.UUID(document["id"]), genome_assembly="GRCh38")
    )
    session.commit()

    run = _queue_dossier(client, owner, document["id"])
    assert run["status"] == AnalysisRunStatus.succeeded.value
    assert run["tool_name"] == "variant-evidence"
    assert run["adapter_id"] == "reference:open:v1"
    assert run["runtime_info"]["counts"]["included"] == 3
    assert run["runtime_info"]["counts"]["dropped"] == 2
    assert run["runtime_info"]["clinvar_matched"] == 2

    payload, artifact = _artifact_payload(client, owner, run)
    assert (
        hashlib.sha256(
            client.get(artifact["file_url"], headers=owner).content
        ).hexdigest()
        == artifact["sha256"]
    )

    assert payload["kind"] == "variant_evidence_dossier"
    assert payload["tool"] == "variant-evidence"
    assert payload["adapter"] == "reference:open:v1"
    assert payload["params"]["assembly"] == "grch38"
    assert payload["params"]["assembly_declared"] is True
    assert payload["disclaimer"].startswith("Research annotation")

    by_key = {item["key"]: item for item in payload["variants"]}
    sickle = by_key["11:5227002:T:A"]
    assert sickle["clinvar"]["status"] == "matched"
    assert sickle["clinvar"]["clinical_significance"] == "Pathogenic/Likely_pathogenic"
    assert sickle["gnomad"]["status"] == "matched"
    assert sickle["gnomad"]["grpmax_af"] == pytest.approx(0.0075)
    assert sickle["vep"]["status"] == "matched"
    assert sickle["vep"]["consequence"] == "missense_variant"
    assert sickle["rsid"] == "rs334"
    # The second ALT of the same record is a distinct variant, honestly absent
    other_alt = by_key["11:5227002:T:G"]
    assert other_alt["clinvar"]["status"] == "absent"
    assert other_alt["gnomad"]["status"] == "absent"
    assert other_alt["vep"]["status"] == "absent"
    clinvar_only = by_key["7:140453136:T:C"]
    assert clinvar_only["clinvar"]["status"] == "matched"
    assert clinvar_only["gnomad"]["status"] == "absent"

    # retrieval metadata per evidence item: version sha256 + source
    retrieval = sickle["clinvar"]["retrieval"]
    assert retrieval["source"] == "clinvar"
    assert len(retrieval["version_sha256"]) == 64
    assert retrieval["fetched_at"] == "2026-01-01T00:00:00+00:00"

    dropped_reasons = [entry["reason"] for entry in payload["dropped"]]
    assert dropped_reasons.count("symbolic_or_unrepresentable") == 1
    assert dropped_reasons.count("non_acgt_allele") == 1
    assert payload["truncation"] == {
        "flagged": False,
        "total_records": 3,
        "included": 3,
        "cap": settings.VARIANT_EVIDENCE_MAX_VARIANTS,
        "prioritized_by": "consequence severity, then chromosomal order",
    }
    # QC: 3 SNVs, AF spectrum honest about missing
    assert payload["qc"]["ti_tv"]["snv_count"] == 3
    assert payload["qc"]["af_spectrum"]["af_missing"] == 0
    assert payload["qc"]["af_spectrum"]["af_0.5_to_1"] == 1
    assert payload["qc"]["af_spectrum"]["af_0.01_to_0.1"] == 2


def test_dossier_input_refs_carry_document_sha256(
    snapshot_env, stub_contexts, client, session
):
    _write_demo_snapshots(snapshot_env)
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    run = _queue_dossier(client, owner, document["id"])
    ref = run["input_refs"][0]
    assert ref["document_id"] == document["id"]
    assert ref["sha256"] == document["sha256"]


def test_dossier_truncation_at_cap_is_flagged(
    snapshot_env, stub_contexts, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    lines = [
        "##fileformat=VCFv4.2",
        "##contig=<ID=1,length=300000000>",
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO",
    ]
    for i in range(1, 506):
        lines.append(f"1\t{i * 3}\t.\t{'ACGT'[i % 4]}\t{'TGCA'[i % 4]}\t.\tPASS\t.")
    document = _upload_variants(
        client, owner, sample_id, ("\n".join(lines) + "\n").encode()
    )
    run = _queue_dossier(client, owner, document["id"])
    assert run["status"] == "succeeded"
    payload, _artifact = _artifact_payload(client, owner, run)
    assert payload["truncation"]["flagged"] is True
    assert payload["truncation"]["total_records"] == 505
    assert payload["truncation"]["included"] == 500
    assert len(payload["variants"]) == 500


def test_dossier_unconfigured_sources_report_not_configured(
    snapshot_env, stub_contexts, client, session
):
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    run = _queue_dossier(client, owner, document["id"])
    assert run["status"] == "succeeded"
    payload, _artifact = _artifact_payload(client, owner, run)
    for source in ("clinvar", "gnomad", "vep"):
        assert payload["sources"][source]["note"].startswith("no snapshot file")
    for item in payload["variants"]:
        for source in ("clinvar", "gnomad", "vep"):
            assert item[source]["status"] == "not_configured"


def test_dossier_gnomad_assembly_conflict_fails_the_run(
    snapshot_env, stub_contexts, client, session
):
    _write_demo_snapshots(snapshot_env)
    _write_source(
        snapshot_env,
        "gnomad",
        [
            "#assembly=grch37",
            GNOMAD_HEADER,
            "11\t5227002\tT\tA\t0.0075\t0.0312\tAFR\t17",
        ],
    )
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    session.exec  # noqa: B018 — session fixture must stay referenced
    from app.models import DatasetMetadata

    session.add(
        DatasetMetadata(document_id=uuid.UUID(document["id"]), genome_assembly="GRCh38")
    )
    session.commit()

    run = _queue_dossier(client, owner, document["id"])
    assert run["status"] == "failed"
    assert "conflicts" in run["notes"]
    assert "cross-assembly" in run["notes"]


def test_dossier_undeclared_assembly_reports_gnomad_gap(
    snapshot_env, stub_contexts, client, session
):
    _write_demo_snapshots(snapshot_env)
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    run = _queue_dossier(client, owner, document["id"])
    assert run["status"] == "succeeded"
    payload, _artifact = _artifact_payload(client, owner, run)
    for item in payload["variants"]:
        assert item["gnomad"]["status"] in ("absent", "assembly_undeclared")
    sickle = next(
        item for item in payload["variants"] if item["key"] == "11:5227002:T:A"
    )
    assert sickle["gnomad"]["status"] == "assembly_undeclared"


def test_dossier_malformed_configured_snapshot_fails_run(
    snapshot_env, stub_contexts, client, session
):
    _write_source(
        snapshot_env,
        "clinvar",
        [
            "chrom\tpos\tref\talt\trsid\tclinical_significance",
            "11\tabc\tT\tA\trs1\tPathogenic",
        ],
    )
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    run = _queue_dossier(client, owner, document["id"])
    assert run["status"] == "failed"
    assert "could not be read" in run["notes"]


def test_dossier_listing_is_document_scoped(
    snapshot_env, stub_contexts, client, session
):
    _write_demo_snapshots(snapshot_env)
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document_a = _upload_variants(client, owner, sample_id, _vcf())
    document_b = _upload_variants(client, owner, sample_id, gzip.compress(_vcf()))
    _queue_dossier(client, owner, document_a["id"])
    _queue_dossier(client, owner, document_a["id"])
    _queue_dossier(client, owner, document_b["id"])

    listing_a = client.get(
        f"/api/v1/documents/{document_a['id']}/variant-dossiers", headers=owner
    )
    assert listing_a.status_code == 200, listing_a.text
    assert len(listing_a.json()) == 2
    listing_b = client.get(
        f"/api/v1/documents/{document_b['id']}/variant-dossiers", headers=owner
    )
    assert len(listing_b.json()) == 1
    # gzipped upload got the same treatment
    assert listing_b.json()[0]["status"] == "succeeded"


def test_dossier_requires_variants_document(snapshot_env, client, session):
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
        f"/api/v1/documents/{document['id']}/variant-dossiers", headers=owner
    )
    assert response.status_code == 422, response.text
    assert "variant documents only" in response.json()["detail"]


def test_dossier_cross_user_and_unauthenticated_denied(
    snapshot_env, stub_contexts, client, session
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
            f"/api/v1/documents/{document['id']}/variant-dossiers",
            headers=intruder,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/documents/{document['id']}/variant-dossiers",
            headers=intruder,
        ).status_code
        == 404
    )
    assert client.post(
        f"/api/v1/documents/{document['id']}/variant-dossiers"
    ).status_code in (401, 403)


def test_dossier_language_lint(snapshot_env, stub_contexts, client, session):
    """No diagnosis/ACMG wording authored by us; disclaimer always present."""
    owner = _owner(client, session)
    sample_id = _make_sample(client, owner)
    document = _upload_variants(client, owner, sample_id, _vcf())
    run = _queue_dossier(client, owner, document["id"])
    payload, _artifact = _artifact_payload(client, owner, run)

    serialized = json.dumps(payload)
    assert "ACMG" not in serialized
    assert payload["disclaimer"] == (
        "Research annotation for data exploration only — not a diagnosis, not "
        "medical advice, and not for clinical use."
    )

    # The only authored occurrence of diagnosis-adjacent wording is the
    # disclaimer itself.
    def walk(node, path=""):
        if isinstance(node, dict):
            for key, value in node.items():
                yield from walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                yield from walk(value, f"{path}[{index}]")
        elif isinstance(node, str):
            yield path, node

    for path, text in walk(payload):
        lowered = text.lower()
        if "diagnos" in lowered and path not in (
            ".disclaimer",
            ".params.disclaimer",
        ):
            # ClinVar condition names may quote disease names; our authored
            # statuses/notes may not.
            assert path.endswith((".condition", ".clinical_significance")), (
                f"banned wording in authored field {path}: {text!r}"
            )
