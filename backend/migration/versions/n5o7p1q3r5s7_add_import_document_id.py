"""add import document_id (Story 66)

``RepositoryImport.document_id`` links an import record to the Document its
execution produced, so the UI (and manifests) can go from import row to the
downloaded, checksummed file without re-parsing provenance JSON.

Revision ID: n5o7p1q3r5s7
Revises: m4n6o8p0r2s4
Create Date: 2026-12-02 00:00:00.000000

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "n5o7p1q3r5s7"
down_revision = "m4n6o8p0r2s4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "repositoryimport",
        sa.Column("document_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_repositoryimport_document_id_document",
        "repositoryimport",
        "document",
        ["document_id"],
        ["id"],
    )
    op.create_index(
        op.f("ix_repositoryimport_document_id"),
        "repositoryimport",
        ["document_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_repositoryimport_document_id"), table_name="repositoryimport"
    )
    op.drop_constraint(
        "fk_repositoryimport_document_id_document",
        "repositoryimport",
        type_="foreignkey",
    )
    op.drop_column("repositoryimport", "document_id")
