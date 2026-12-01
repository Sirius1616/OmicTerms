"""Story 23 — deterministic compatibility pre-flight.

Answers "can these two datasets be compared or combined?" for two documents
in the same experiment, with typed findings, per-check provenance, and
static remediation text. Fully offline: the only inputs are database rows
(metadata, sample linkage, stored extraction previews, prior cross-file
runs) and the rule table below — no network calls, ever.

Design rules:

- Codes are reused from the Story 18 catalogue where the check semantics
  match (CROSS-ASSEMBLY-001, CROSS-ID-NS-001, CROSS-SAMPLE-001); the
  data-type pair and coordinate checks get COMPAT-* codes. The code
  identifies the check; ``severity`` and ``result`` carry the outcome.
- The report never guesses: a missing declaration produces a
  ``cannot determine`` result with remediation, never a pass.
- Assembly aliases (hg19 ≙ GRCh37, hg38 ≙ GRCh38) unify naming — they do
  NOT equate different assemblies. The full rule table is documented in
  docs/compatibility-rules.md.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, select

from app.integration.adapters.base import detect_namespace
from app.models import (
    DatasetMetadata,
    Document,
    Experiment,
    ValidationIssue,
    ValidationRun,
    ValidationSubjectType,
)

RECORD_CAP = 100

ASSEMBLY_ALIASES = {
    "hg19": "grch37",
    "hg38": "grch38",
    "hg18": "ncbi36",
    "hg17": "ncbi35",
}


@dataclass(frozen=True)
class PairRule:
    """One row of the data-type comparability matrix."""

    comparable: bool
    basis: str


# The comparability matrix. Keys are frozensets so lookups are symmetric;
# anything absent is "not comparable" by defensive default. Documented in
# docs/compatibility-rules.md.
DATA_TYPE_PAIR_RULES: dict[frozenset[str], PairRule] = {
    frozenset({"variants"}): PairRule(
        True, "same omics layer — co-variant comparison (genotypes, intensity)"
    ),
    frozenset({"expression"}): PairRule(
        True, "same omics layer — co-expression analysis"
    ),
    frozenset({"methylation"}): PairRule(
        True, "same omics layer — beta-value comparison"
    ),
    frozenset({"peaks"}): PairRule(
        True, "same omics layer — peak overlap"
    ),
    frozenset({"expression", "methylation"}): PairRule(
        True, "gene-level integration — correlate methylation with expression"
    ),
    frozenset({"variants", "expression"}): PairRule(
        True, "joinable via sample overlap only"
    ),
    frozenset({"variants", "methylation"}): PairRule(
        True, "joinable via sample overlap only"
    ),
    frozenset({"variants", "peaks"}): PairRule(
        True, "joinable via sample overlap only"
    ),
    frozenset({"expression", "peaks"}): PairRule(
        True, "joinable via sample overlap only"
    ),
    frozenset({"methylation", "peaks"}): PairRule(
        True, "joinable via sample overlap only"
    ),
}


def data_type_pair_rule(type_a: str, type_b: str) -> PairRule:
    """Look up the comparability rule; unknown pairs are not comparable."""
    return DATA_TYPE_PAIR_RULES.get(
        frozenset({type_a, type_b}),
        PairRule(False, "no defined comparison for this data-type pair"),
    )


def normalized_assembly(value: str | None) -> str | None:
    """Lowercase + alias-map an assembly declaration (hg19 ≙ GRCh37)."""
    if not value or not value.strip():
        return None
    token = value.strip().lower()
    return ASSEMBLY_ALIASES.get(token, token)


@dataclass(frozen=True)
class CompatibilityCheck:
    """One deterministic finding with its provenance."""

    check: str
    code: str
    severity: str
    result: str
    detail: str
    remediation: str | None
    provenance: str


@dataclass(frozen=True)
class CompatibilityPairReport:
    dataset_a_id: str
    dataset_a_name: str
    dataset_b_id: str
    dataset_b_name: str
    intended_use: str | None
    verdict: str
    checks: list[CompatibilityCheck]


def _verdict(checks: list[CompatibilityCheck]) -> str:
    severities = {check.severity for check in checks}
    if "error" in severities:
        return "incompatible"
    if "warning" in severities:
        return "review-required"
    # A check that does not apply is neutral; a check that *could not run*
    # (missing declaration, missing extraction) blocks a clean pass.
    if any(
        check.severity == "skipped" and check.result != "not applicable"
        for check in checks
    ):
        return "review-required"
    return "compatible"


def _metadata_for(session: Session, document: Document) -> DatasetMetadata | None:
    return session.exec(
        select(DatasetMetadata).where(col(DatasetMetadata.document_id) == document.id)
    ).first()


def _raw_structure(document: Document) -> dict[str, Any] | None:
    raw = getattr(document, "raw_extracted_json", None)
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _namespace_from_raw(
    raw: dict[str, Any] | None,
) -> tuple[str | None, str]:
    """Dominant identifier namespace from the stored extraction preview."""
    if not raw:
        return None, "extracted content not available (extraction pending or failed)"
    kind = raw.get("kind")
    values: list[str] = []
    if kind == "vcf":
        header = raw.get("header") or []
        if "ID" in header:
            index = header.index("ID")
            values = [
                str(row[index])
                for row in raw.get("preview_rows") or []
                if index < len(row) and str(row[index]) not in ("", ".")
            ]
    elif kind == "matrix":
        values = [
            str(row[0])
            for row in raw.get("preview_rows") or []
            if row and str(row[0]).strip()
        ]
    else:
        return None, f"no identifier column in {kind or 'this'} content"

    if not values:
        return None, "no identifier values in the stored preview"

    counts = Counter(detect_namespace(value).namespace for value in values)
    namespace = counts.most_common(1)[0][0]
    evidence = ", ".join(f"{name}×{count}" for name, count in counts.most_common())
    return namespace, f"identifier namespace {namespace} ({evidence})"


def _identifier_overlap(
    raw_a: dict[str, Any] | None, raw_b: dict[str, Any] | None
) -> int:
    """Preview identifier overlap between two matrix-kind documents, in %."""
    ids_a = {
        str(row[0])
        for row in (raw_a or {}).get("preview_rows") or []
        if row and str(row[0]).strip()
    }
    ids_b = {
        str(row[0])
        for row in (raw_b or {}).get("preview_rows") or []
        if row and str(row[0]).strip()
    }
    union = ids_a | ids_b
    if not union:
        return 0
    return round(len(ids_a & ids_b) / len(union) * 100)


def _prior_cross_file_findings(
    session: Session, experiment: Experiment
) -> CompatibilityCheck | None:
    """Surface unresolved CROSS-* findings from prior experiment-scoped
    cross-file validation runs (Story 18 integration — reuse, no duplicate)."""
    runs = session.exec(
        select(ValidationRun).where(
            col(ValidationRun.subject_type) == ValidationSubjectType.experiment,
            col(ValidationRun.subject_id) == experiment.id,
        )
    ).all()
    findings: list[tuple[str, str | Any]] = []
    for run in runs:
        issues = session.exec(
            select(ValidationIssue).where(col(ValidationIssue.run_id) == run.id)
        ).all()
        for issue in issues:
            if issue.code.startswith("CROSS-") and issue.severity in (
                "error",
                "warning",
            ):
                findings.append((f"{issue.code} ({issue.severity})", run.id))

    if not findings:
        return None
    codes = ", ".join(sorted({str(code) for code, _ in findings}))
    return CompatibilityCheck(
        check="prior_cross_file",
        code=str(findings[0][0]).split(" ")[0],
        severity="warning",
        result="prior findings",
        detail=(
            f"Prior cross-file validation runs flagged {len(findings)} issue(s): "
            f"{codes}. Resolve these before trusting a combined analysis."
        ),
        remediation=(
            "Review the experiment's validation issues (Data integrity panel) "
            "and re-run cross-file validation after fixing them."
        ),
        provenance="cross-file validation runs (Story 18)",
    )


def check_compatibility(
    session: Session,
    experiment: Experiment,
    dataset_a: Document,
    dataset_b: Document,
    intended_use: str | None = None,
) -> CompatibilityPairReport:
    """Run every deterministic check on one dataset pair. No network calls."""
    checks: list[CompatibilityCheck] = []
    type_a = dataset_a.data_type.value if dataset_a.data_type else None
    type_b = dataset_b.data_type.value if dataset_b.data_type else None
    meta_a = _metadata_for(session, dataset_a)
    meta_b = _metadata_for(session, dataset_b)
    unclassified = type_a is None or type_b is None or type_a == "document" or type_b == "document"

    # ---- 1. data-type pair (rule table) ------------------------------------
    if type_a is None or type_b is None:
        checks.append(
            CompatibilityCheck(
                check="data_type_pair",
                code="COMPAT-PAIR-001",
                severity="skipped",
                result="cannot determine",
                detail=(
                    "Data type not classified yet for "
                    f"{dataset_a.filename if type_a is None else dataset_b.filename} "
                    "— wait for extraction to finish."
                ),
                remediation="Re-run the document extraction, then re-check.",
                provenance="compatibility rule table v1 (docs/compatibility-rules.md)",
            )
        )
    elif type_a == "document" or type_b == "document":
        checks.append(
            CompatibilityCheck(
                check="data_type_pair",
                code="COMPAT-PAIR-001",
                severity="skipped",
                result="cannot determine",
                detail=(
                    "Document-type files carry no comparable omics layer — "
                    "extract their content or classify them first."
                ),
                remediation="Re-run the document extraction, then re-check.",
                provenance="compatibility rule table v1 (docs/compatibility-rules.md)",
            )
        )
    else:
        rule = data_type_pair_rule(type_a, type_b)
        severity = "info" if rule.comparable else "warning"
        result = "comparable" if rule.comparable else "not comparable"
        checks.append(
            CompatibilityCheck(
                check="data_type_pair",
                code="COMPAT-PAIR-001",
                severity=severity,
                result=result,
                detail=f"{type_a} + {type_b}: {rule.basis}.",
                remediation=(
                    None
                    if rule.comparable
                    else "Choose datasets of the same omics layer, or analyze "
                    "them separately."
                ),
                provenance="compatibility rule table v1 (docs/compatibility-rules.md)",
            )
        )

    # ---- 2. genome assembly -------------------------------------------------
    if unclassified:
        checks.append(
            CompatibilityCheck(
                check="assembly",
                code="COMPAT-SCOPE-001",
                severity="skipped",
                result="not applicable",
                detail="Genome assembly does not apply to unclassified documents.",
                remediation=None,
                provenance="dataset metadata (DatasetMetadata)",
            )
        )
    else:
        declared_a = (meta_a.genome_assembly or "").strip() if meta_a else ""
        declared_b = (meta_b.genome_assembly or "").strip() if meta_b else ""
        norm_a = normalized_assembly(declared_a)
        norm_b = normalized_assembly(declared_b)

        if norm_a and norm_b:
            if norm_a == norm_b:
                checks.append(
                    CompatibilityCheck(
                        check="assembly",
                        code="CROSS-ASSEMBLY-001",
                        severity="info",
                        result="match",
                        detail=f"Both datasets declare the {norm_a} assembly.",
                        remediation=None,
                        provenance="dataset metadata (DatasetMetadata)",
                    )
                )
            else:
                checks.append(
                    CompatibilityCheck(
                        check="assembly",
                        code="CROSS-ASSEMBLY-001",
                        severity="error",
                        result="mismatch",
                        detail=(
                            f"{dataset_a.filename or 'Dataset A'} declares "
                            f"{norm_a}; {dataset_b.filename or 'Dataset B'} "
                            f"declares {norm_b}."
                        ),
                        remediation=(
                            "Harmonize the genome assemblies (lift both to the "
                            "same build) or keep the analyses separate."
                        ),
                        provenance="dataset metadata (DatasetMetadata)",
                    )
                )
        else:
            missing = []
            if not norm_a:
                missing.append(dataset_a.filename or "dataset A")
            if not norm_b:
                missing.append(dataset_b.filename or "dataset B")
            checks.append(
                CompatibilityCheck(
                    check="assembly",
                    code="CROSS-ASSEMBLY-001",
                    severity="warning",
                    result="undeclared",
                    detail=(
                        f"Assembly not declared for {' and '.join(missing)} — "
                        "assembly comparison skipped. This is not a pass: "
                        "mixing assemblies silently corrupts joint analyses."
                    ),
                    remediation=(
                        "Declare the genome assembly in dataset metadata "
                        "(Data Sources → dataset metadata), then re-run this "
                        "check."
                    ),
                    provenance="dataset metadata (DatasetMetadata)",
                )
            )

    # ---- 3. coordinate system (position-based data only) --------------------
    position_based = {"variants", "peaks"}
    if unclassified:
        checks.append(
            CompatibilityCheck(
                check="coordinate_system",
                code="COMPAT-COORD-001",
                severity="skipped",
                result="not applicable",
                detail="Coordinate system does not apply to unclassified documents.",
                remediation=None,
                provenance="dataset metadata (DatasetMetadata)",
            )
        )
    elif type_a in position_based and type_b in position_based:
        coord_a = (
            meta_a.coordinate_system.value
            if meta_a and meta_a.coordinate_system
            else None
        )
        coord_b = (
            meta_b.coordinate_system.value
            if meta_b and meta_b.coordinate_system
            else None
        )
        if coord_a in (None, "unknown") or coord_b in (None, "unknown"):
            checks.append(
                CompatibilityCheck(
                    check="coordinate_system",
                    code="COMPAT-COORD-001",
                    severity="warning",
                    result="undeclared",
                    detail=(
                        "Coordinate system not declared for both position-based "
                        "datasets — comparison skipped. Mixing 0-based and "
                        "1-based coordinates is a classic off-by-one bug."
                    ),
                    remediation=(
                        "Declare the coordinate system in dataset metadata, "
                        "then re-run this check."
                    ),
                    provenance="dataset metadata (DatasetMetadata)",
                )
            )
        elif coord_a == coord_b:
            checks.append(
                CompatibilityCheck(
                    check="coordinate_system",
                    code="COMPAT-COORD-001",
                    severity="info",
                    result="match",
                    detail=f"Both datasets use {coord_a} coordinates.",
                    remediation=None,
                    provenance="dataset metadata (DatasetMetadata)",
                )
            )
        else:
            checks.append(
                CompatibilityCheck(
                    check="coordinate_system",
                    code="COMPAT-COORD-001",
                    severity="warning",
                    result="mismatch",
                    detail=(
                        f"{coord_a} vs {coord_b} — mixing conventions shifts "
                        "every interval by one."
                    ),
                    remediation=(
                        "Convert both datasets to a shared coordinate system "
                        "before joint interval analysis."
                    ),
                    provenance="dataset metadata (DatasetMetadata)",
                )
            )
    else:
        checks.append(
            CompatibilityCheck(
                check="coordinate_system",
                code="COMPAT-COORD-001",
                severity="skipped",
                result="not applicable",
                detail="Coordinate comparison applies to position-based data only.",
                remediation=None,
                provenance="dataset metadata (DatasetMetadata)",
            )
        )

    # ---- 4. identifier namespace (from stored extraction previews) ----------
    namespaced = {"variants", "expression", "methylation"}
    if unclassified or (
        type_a not in namespaced and type_b not in namespaced
    ):
        # Namespaces only exist for structured content (VCF ID column, matrix
        # row identifiers); BED peaks carry no identifier column.
        checks.append(
            CompatibilityCheck(
                check="identifier_namespace",
                code="CROSS-ID-NS-001",
                severity="skipped",
                result=(
                    "cannot determine"
                    if type_a in namespaced or type_b in namespaced
                    else "not applicable"
                ),
                detail=(
                    "Identifier namespace unresolved — extraction pending, or "
                    "the content has no identifier column."
                ),
                remediation=(
                    "Re-run extraction so the content preview is stored, then "
                    "re-check."
                ),
                provenance="extracted content preview (Story 21 adapter)",
            )
        )
    else:
        raw_a = _raw_structure(dataset_a)
        raw_b = _raw_structure(dataset_b)
        ns_a, evidence_a = _namespace_from_raw(raw_a)
        ns_b, evidence_b = _namespace_from_raw(raw_b)
        if ns_a is None or ns_b is None:
            missing_name = (
                dataset_a.filename or "dataset A"
                if ns_a is None
                else dataset_b.filename or "dataset B"
            )
            checks.append(
                CompatibilityCheck(
                    check="identifier_namespace",
                    code="CROSS-ID-NS-001",
                    severity="skipped",
                    result="cannot determine",
                    detail=f"Identifier namespace unresolved for {missing_name}.",
                    remediation=(
                        "Re-run extraction so the content preview is stored, "
                        "then re-check."
                    ),
                    provenance="extracted content preview (Story 21 adapter)",
                )
            )
        elif ns_a == ns_b:
            detail = f"{evidence_a}; {evidence_b}"
            if type_a in ("expression", "methylation") and type_b in (
                "expression",
                "methylation",
            ):
                overlap = _identifier_overlap(raw_a, raw_b)
                detail += f" Preview identifier overlap: {overlap}%."
            checks.append(
                CompatibilityCheck(
                    check="identifier_namespace",
                    code="CROSS-ID-NS-001",
                    severity="info",
                    result="match",
                    detail=detail,
                    remediation=None,
                    provenance="extracted content preview (Story 21 adapter)",
                )
            )
        else:
            checks.append(
                CompatibilityCheck(
                    check="identifier_namespace",
                    code="CROSS-ID-NS-001",
                    severity="warning",
                    result="mismatch",
                    detail=(
                        f"{dataset_a.filename or 'Dataset A'} uses {ns_a}; "
                        f"{dataset_b.filename or 'Dataset B'} uses {ns_b}."
                    ),
                    remediation=(
                        "Map both datasets to a shared identifier space "
                        "(e.g. via gene annotation) before joining."
                    ),
                    provenance="extracted content preview (Story 21 adapter)",
                )
            )

    # ---- 5. sample overlap ---------------------------------------------------
    if dataset_a.sample_id == dataset_b.sample_id:
        checks.append(
            CompatibilityCheck(
                check="sample_overlap",
                code="COMPAT-SAMPLE-001",
                severity="info",
                result="shared sample",
                detail=(
                    "Both documents belong to the same sample — the strongest "
                    "join."
                ),
                remediation=None,
                provenance="document sample linkage",
            )
        )
    else:
        checks.append(
            CompatibilityCheck(
                check="sample_overlap",
                code="COMPAT-SAMPLE-001",
                severity="info",
                result="different samples",
                detail=(
                    "Different samples in the same experiment — overlap is via "
                    "experimental design, not sample identity."
                ),
                remediation=None,
                provenance="document sample linkage",
            )
        )

    # ---- 6. prior cross-file findings (Story 18 integration) -----------------
    prior = _prior_cross_file_findings(session, experiment)
    if prior:
        checks.append(prior)

    return CompatibilityPairReport(
        dataset_a_id=str(dataset_a.id),
        dataset_a_name=dataset_a.filename or dataset_a.file_url,
        dataset_b_id=str(dataset_b.id),
        dataset_b_name=dataset_b.filename or dataset_b.file_url,
        intended_use=intended_use,
        verdict=_verdict(checks),
        checks=checks,
    )
