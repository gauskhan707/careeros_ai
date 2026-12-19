"""Keep an encrypted Gmail page continuation separate from the committed history cursor."""

from alembic import op
import sqlalchemy as sa

revision = "17c8d98564bf"
down_revision = "68d13b5f42ad"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "oauth_connections",
        sa.Column("sync_resume_enc", sa.Text(), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("oauth_connections", "sync_resume_enc")
