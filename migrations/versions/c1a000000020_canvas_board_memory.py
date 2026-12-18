"""per-board rolling memory summary on canvas_boards

Revision ID: c1a000000020
Revises: c1a000000019
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000020"
down_revision: str | Sequence[str] | None = "c1a000000019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE canvas_boards
        ADD COLUMN IF NOT EXISTS memory_summary text NOT NULL DEFAULT '',
        ADD COLUMN IF NOT EXISTS memory_updated_at timestamptz;
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE canvas_boards
        DROP COLUMN IF EXISTS memory_updated_at,
        DROP COLUMN IF EXISTS memory_summary;
    """)
