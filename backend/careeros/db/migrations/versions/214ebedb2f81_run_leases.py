"""Atomic execution leases and outbound request ledger."""
from alembic import op
import sqlalchemy as sa

revision = "214ebedb2f81"
down_revision = "3ade01d47e5f"
branch_labels = depends_on = None


def upgrade():
    op.create_table("run_leases", sa.Column("name",sa.String(80),primary_key=True),
        sa.Column("owner",sa.String(64),nullable=False),sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False))
    op.create_table("request_log",sa.Column("id",sa.Integer,primary_key=True),
        sa.Column("provider",sa.String(80),nullable=False,index=True),
        sa.Column("requested_at",sa.DateTime(timezone=True),nullable=False,index=True))


def downgrade():
    op.drop_table("request_log")
    op.drop_table("run_leases")
