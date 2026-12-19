"""Additive Section 3-4 migration for claim verification, answer expiry, and submission attempts."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "f3a9d7e21b04"
down_revision = "c4e8a9b12f01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "applications",
        sa.Column(
            "claims_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )
    op.add_column(
        "applications",
        sa.Column(
            "verification_report_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )
    op.add_column(
        "applications",
        sa.Column(
            "manual_confirmation_source",
            sa.String(32),
            nullable=False,
            server_default="none",
        ),
    )
    op.add_column(
        "saved_answers",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "submission_attempts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("approval_id", sa.Integer(), nullable=True),
        sa.Column("connector_key", sa.String(64), nullable=False, server_default="dry_run"),
        sa.Column("submission_mode", sa.String(32), nullable=False, server_default="dry_run"),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("attempt_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("target_url", sa.String(1000), nullable=False, server_default=""),
        sa.Column("payload_hash", sa.String(128), nullable=False, server_default=""),
        sa.Column("external_reference", sa.String(240), nullable=False, server_default=""),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "request_payload_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "response_payload_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["application_id"], ["applications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index(
        "ix_submission_attempts_application_id",
        "submission_attempts",
        ["application_id"],
        unique=False,
    )
    op.create_index(
        "ix_submission_attempts_approval_id",
        "submission_attempts",
        ["approval_id"],
        unique=False,
    )
    op.create_index(
        "ix_submission_attempts_attempt_status",
        "submission_attempts",
        ["attempt_status"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_submission_attempts_attempt_status", table_name="submission_attempts")
    op.drop_index("ix_submission_attempts_approval_id", table_name="submission_attempts")
    op.drop_index("ix_submission_attempts_application_id", table_name="submission_attempts")
    op.drop_table("submission_attempts")
    op.drop_column("saved_answers", "expires_at")
    op.drop_column("applications", "manual_confirmation_source")
    op.drop_column("applications", "verification_report_json")
    op.drop_column("applications", "claims_verified")
