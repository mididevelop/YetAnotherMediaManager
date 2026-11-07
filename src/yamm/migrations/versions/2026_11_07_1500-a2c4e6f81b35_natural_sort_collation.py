"""natural sort collation: p2 before p10 when ordering file names.

Revision ID: a2c4e6f81b35
Revises: f1b3d5a79c24
Create Date: 2026-11-07 15:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a2c4e6f81b35"
down_revision: str | Sequence[str] | None = "f1b3d5a79c24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the ICU collation that compares digit runs as numbers."""
    op.execute(
        "CREATE COLLATION IF NOT EXISTS yamm_natural "
        "(provider = icu, locale = 'und-u-kn-true', deterministic = true)"
    )


def downgrade() -> None:
    """Drop the collation."""
    op.execute("DROP COLLATION IF EXISTS yamm_natural")
