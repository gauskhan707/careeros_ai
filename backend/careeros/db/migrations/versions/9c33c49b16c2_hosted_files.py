"""Protect new documents and preferences across cloud disk replacement."""

from alembic import op
import sqlalchemy as sa

revision = "9c33c49b16c2"
down_revision = "17c8d98564bf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_copies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("resume_id", sa.Integer(), sa.ForeignKey("resume_versions.id", ondelete="CASCADE"), unique=True),
        sa.Column("artifact_id", sa.Integer(), sa.ForeignKey("artifacts.id", ondelete="CASCADE"), unique=True),
        sa.Column("encrypted", sa.LargeBinary(), nullable=False),
        sa.CheckConstraint("(resume_id IS NULL) <> (artifact_id IS NULL)", name="one_document_owner"),
        if_not_exists=True,
    )
    op.create_table(
        "search_geography",
        sa.Column("profile_id", sa.Integer(), sa.ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("overrides", sa.JSON(), nullable=False),
        if_not_exists=True,
    )
    op.create_table(
        "workspace_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("feature_flags", sa.JSON(), nullable=False),
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_table("search_geography")
    op.drop_table("workspace_settings")
    op.drop_table("document_copies")
