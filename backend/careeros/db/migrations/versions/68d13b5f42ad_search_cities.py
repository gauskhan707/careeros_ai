"""Keep public search targets separate from residence and authorization."""

from alembic import op
import sqlalchemy as sa

revision = "68d13b5f42ad"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "preferences",
        sa.Column("search_cities_json", sa.JSON(), server_default="[]", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("preferences", "search_cities_json")
