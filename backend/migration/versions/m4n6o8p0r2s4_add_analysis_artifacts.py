"""add analysis artifacts (Story 25)

``AnalysisArtifact`` stores computed results (differential expression rows,
PCA coordinates) content-addressed under ``uploads/analyses/``. The artifact
row carries the sha256 of the stored JSON so a run's input_refs (document
sha256) → artifact sha256 chain is verifiable against the bytes on disk.

Revision ID: m4n6o8p0r2s4
Revises: v4b7d8e0f2h6
Create Date: 2026-12-01 18:00:00.000000

"""
import sqlalchemy as sa
import sqlmodel.sql.sqltypes
from alembic import op

# revision identifiers, used by Alembic.
revision = "m4n6o8p0r2s4"
down_revision = "v4b7d8e0f2h6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "analysisartifact",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False
        ),
        sa.Column(
            "sha256", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False
        ),
        sa.Column(
            "file_url", sqlmodel.sql.sqltypes.AutoString(length=512), nullable=False
        ),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["analysisrun.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_analysisartifact_id"), "analysisartifact", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_analysisartifact_run_id"),
        "analysisartifact",
        ["run_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_analysisartifact_sha256"),
        "analysisartifact",
        ["sha256"],
        unique=False,
    )
    op.create_index(
        "ix_analysisartifact_run",
        "analysisartifact",
        ["run_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_analysisartifact_run", table_name="analysisartifact")
    op.drop_index(op.f("ix_analysisartifact_sha256"), table_name="analysisartifact")
    op.drop_index(op.f("ix_analysisartifact_run_id"), table_name="analysisartifact")
    op.drop_index(op.f("ix_analysisartifact_id"), table_name="analysisartifact")
    op.drop_table("analysisartifact")
