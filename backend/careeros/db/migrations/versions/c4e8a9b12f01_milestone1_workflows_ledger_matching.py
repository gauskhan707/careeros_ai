"""Additive Milestone 1 columns for scoped workflows, accounting ledger, leads, and DS/ML preset."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "c4e8a9b12f01"
down_revision = "214ebedb2f81"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "preferences",
        sa.Column("related_roles_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "preferences",
        sa.Column(
            "excluded_title_keywords_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text(
                '\'["analyst","bi","business intelligence","mis","reporting","intern","internship","unpaid","freelance","contract","part-time","senior","sr","lead","staff","principal","director","architect","manager"]\''
            ),
        ),
    )
    op.add_column(
        "preferences",
        sa.Column("scoring_preset", sa.String(32), nullable=False, server_default="ds_ml_preset"),
    )

    op.add_column(
        "task_runs",
        sa.Column("workflow_scope", sa.String(32), nullable=False, server_default="all"),
    )
    op.add_column(
        "provider_runs",
        sa.Column("funnel_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )

    op.add_column(
        "jobs_canonical",
        sa.Column("is_lead", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "jobs_canonical",
        sa.Column("retention_mode", sa.String(32), nullable=False, server_default="full"),
    )
    op.add_column(
        "jobs_canonical",
        sa.Column("legal_eligibility_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )

    op.add_column(
        "match_assessments",
        sa.Column("freshness_employer_score", sa.Float(), nullable=False, server_default="0.0"),
    )
    op.add_column(
        "match_assessments",
        sa.Column("strongest_evidence", sa.String(300), nullable=False, server_default=""),
    )
    op.add_column(
        "match_assessments",
        sa.Column("biggest_blocker", sa.String(300), nullable=False, server_default=""),
    )

    op.add_column(
        "budgets",
        sa.Column("currency", sa.String(16), nullable=False, server_default="USD"),
    )
    op.add_column(
        "budgets",
        sa.Column("unit_kind", sa.String(24), nullable=False, server_default="mixed"),
    )
    op.add_column(
        "budgets",
        sa.Column("resets_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "request_log",
        sa.Column("status", sa.String(24), nullable=False, server_default="attempted"),
    )
    op.add_column(
        "request_log",
        sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0.0"),
    )
    op.add_column(
        "request_log",
        sa.Column("credits_used", sa.Float(), nullable=False, server_default="0.0"),
    )
    op.add_column(
        "request_log",
        sa.Column("workflow_scope", sa.String(32), nullable=False, server_default="all"),
    )
    op.add_column(
        "request_log",
        sa.Column("task_run_id", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("request_log", "task_run_id")
    op.drop_column("request_log", "workflow_scope")
    op.drop_column("request_log", "credits_used")
    op.drop_column("request_log", "cost_usd")
    op.drop_column("request_log", "status")

    op.drop_column("budgets", "resets_at")
    op.drop_column("budgets", "unit_kind")
    op.drop_column("budgets", "currency")

    op.drop_column("match_assessments", "biggest_blocker")
    op.drop_column("match_assessments", "strongest_evidence")
    op.drop_column("match_assessments", "freshness_employer_score")

    op.drop_column("jobs_canonical", "legal_eligibility_json")
    op.drop_column("jobs_canonical", "retention_mode")
    op.drop_column("jobs_canonical", "is_lead")

    op.drop_column("provider_runs", "funnel_json")
    op.drop_column("task_runs", "workflow_scope")

    op.drop_column("preferences", "scoring_preset")
    op.drop_column("preferences", "excluded_title_keywords_json")
    op.drop_column("preferences", "related_roles_json")
