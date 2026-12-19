"""Additive Section 5 migration for OAuth PKCE connections, Gmail classification, and interviews."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "f3a9d7e21b04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("communications", sa.Column("previous_application_id", sa.Integer(), nullable=True))
    op.add_column(
        "communications",
        sa.Column("snippet", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "communications",
        sa.Column("external_message_id", sa.String(160), nullable=False, server_default=""),
    )
    op.add_column(
        "communications",
        sa.Column("classification", sa.String(64), nullable=False, server_default="unclassified"),
    )
    op.add_column(
        "communications",
        sa.Column("classification_confidence", sa.Float(), nullable=False, server_default=sa.text("0.0")),
    )
    op.add_column(
        "communications",
        sa.Column("linkage_method", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "communications",
        sa.Column("is_unread", sa.Boolean(), nullable=False, server_default=sa.text("1")),
    )
    op.create_index(
        "ix_communications_external_message_id",
        "communications",
        ["external_message_id"],
        unique=False,
    )
    op.create_index(
        "ix_communications_classification",
        "communications",
        ["classification"],
        unique=False,
    )

    op.add_column(
        "interviews",
        sa.Column("source_timezone", sa.String(64), nullable=False, server_default="Asia/Kolkata"),
    )
    op.add_column(
        "interviews",
        sa.Column("scheduled_at_ist", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "interviews",
        sa.Column("is_practice", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "interviews",
        sa.Column("invite_status", sa.String(32), nullable=False, server_default="unconfirmed"),
    )
    op.add_column(
        "interviews",
        sa.Column("calendar_event_id", sa.String(160), nullable=False, server_default=""),
    )
    op.add_column(
        "interviews",
        sa.Column("source_communication_id", sa.Integer(), nullable=True),
    )

    op.create_table(
        "oauth_connections",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("profile_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False, server_default="google"),
        sa.Column("service", sa.String(32), nullable=False),
        sa.Column("account_email", sa.String(240), nullable=False, server_default=""),
        sa.Column("scope_mode", sa.String(64), nullable=False),
        sa.Column("scopes_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("state_token", sa.String(128), nullable=False, server_default=""),
        sa.Column("pkce_verifier_enc", sa.Text(), nullable=False, server_default=""),
        sa.Column("access_token_enc", sa.Text(), nullable=False, server_default=""),
        sa.Column("refresh_token_enc", sa.Text(), nullable=False, server_default=""),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("history_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("sync_paused", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_oauth_connections_profile_id", "oauth_connections", ["profile_id"], unique=False)
    op.create_index("ix_oauth_connections_provider", "oauth_connections", ["provider"], unique=False)
    op.create_index("ix_oauth_connections_service", "oauth_connections", ["service"], unique=False)
    op.create_index("ix_oauth_connections_state_token", "oauth_connections", ["state_token"], unique=False)
    op.create_index("ix_oauth_connections_status", "oauth_connections", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_oauth_connections_status", table_name="oauth_connections")
    op.drop_index("ix_oauth_connections_state_token", table_name="oauth_connections")
    op.drop_index("ix_oauth_connections_service", table_name="oauth_connections")
    op.drop_index("ix_oauth_connections_provider", table_name="oauth_connections")
    op.drop_index("ix_oauth_connections_profile_id", table_name="oauth_connections")
    op.drop_table("oauth_connections")

    op.drop_column("interviews", "source_communication_id")
    op.drop_column("interviews", "calendar_event_id")
    op.drop_column("interviews", "invite_status")
    op.drop_column("interviews", "is_practice")
    op.drop_column("interviews", "scheduled_at_ist")
    op.drop_column("interviews", "source_timezone")

    op.drop_index("ix_communications_classification", table_name="communications")
    op.drop_index("ix_communications_external_message_id", table_name="communications")
    op.drop_column("communications", "is_unread")
    op.drop_column("communications", "linkage_method")
    op.drop_column("communications", "classification_confidence")
    op.drop_column("communications", "classification")
    op.drop_column("communications", "external_message_id")
    op.drop_column("communications", "snippet")
    op.drop_column("communications", "previous_application_id")
