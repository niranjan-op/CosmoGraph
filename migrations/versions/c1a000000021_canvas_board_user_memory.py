"""user-authored pinned memory notes alongside LLM rolling memory on canvas_boards

Revision ID: c1a000000021
Revises: c1a000000020
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000021"
down_revision: str | Sequence[str] | None = "c1a000000020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE canvas_boards
        ADD COLUMN IF NOT EXISTS user_memory_notes text NOT NULL DEFAULT '';
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE canvas_boards
        DROP COLUMN IF EXISTS user_memory_notes;
    """)
