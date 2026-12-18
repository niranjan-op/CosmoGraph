"""multiple chat threads per canvas session and board

Revision ID: c1a000000019
Revises: c1a000000018
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000019"
down_revision: str | Sequence[str] | None = "c1a000000018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE conversations
        ADD COLUMN IF NOT EXISTS canvas_session_uuid uuid REFERENCES canvas_sessions(session_uuid) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS board_uuid uuid REFERENCES canvas_boards(board_uuid) ON DELETE SET NULL;

    UPDATE conversations c
    SET canvas_session_uuid = cs.session_uuid
    FROM canvas_sessions cs
    WHERE cs.convo_uuid = c.convo_uuid
      AND c.canvas_session_uuid IS NULL;

    CREATE INDEX IF NOT EXISTS conversations_canvas_session_updated_idx
        ON conversations (canvas_session_uuid, updated_at DESC)
        WHERE deleted_at IS NULL AND canvas_session_uuid IS NOT NULL;

    CREATE INDEX IF NOT EXISTS conversations_board_updated_idx
        ON conversations (board_uuid, updated_at DESC)
        WHERE deleted_at IS NULL AND board_uuid IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
    DROP INDEX IF EXISTS conversations_board_updated_idx;
    DROP INDEX IF EXISTS conversations_canvas_session_updated_idx;
    ALTER TABLE conversations DROP COLUMN IF EXISTS board_uuid;
    ALTER TABLE conversations DROP COLUMN IF EXISTS canvas_session_uuid;
    """)
