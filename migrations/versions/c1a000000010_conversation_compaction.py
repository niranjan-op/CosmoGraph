"""conversation summary and rolling compaction state

Revision ID: c1a000000010
Revises: c1a000000009
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000010"
down_revision: str | Sequence[str] | None = "c1a000000009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE conversations
        ADD COLUMN IF NOT EXISTS summary text,
        ADD COLUMN IF NOT EXISTS compacted_through_created_at timestamptz,
        ADD COLUMN IF NOT EXISTS compacted_message_count int NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS compacted_at timestamptz;
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE conversations
        DROP COLUMN IF EXISTS compacted_at,
        DROP COLUMN IF EXISTS compacted_message_count,
        DROP COLUMN IF EXISTS compacted_through_created_at,
        DROP COLUMN IF EXISTS summary;
    """)
