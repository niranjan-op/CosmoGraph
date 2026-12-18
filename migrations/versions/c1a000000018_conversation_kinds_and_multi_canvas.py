"""conversation kinds (normal vs canvas), multi-canvas sessions per project, and board thumbnails

Revision ID: c1a000000018
Revises: c1a000000017
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000018"
down_revision: str | Sequence[str] | None = "c1a000000017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE conversations
        ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'normal';

    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint WHERE conname = 'conversations_kind_check'
        ) THEN
            ALTER TABLE conversations
                ADD CONSTRAINT conversations_kind_check
                CHECK (kind IN ('normal', 'canvas'));
        END IF;
    END $$;

    UPDATE conversations c
    SET kind = 'canvas'
    FROM canvas_sessions cs
    WHERE cs.convo_uuid = c.convo_uuid
      AND c.kind <> 'canvas';

    CREATE INDEX IF NOT EXISTS conversations_project_kind_updated_idx
        ON conversations (project_uuid, kind, updated_at DESC)
        WHERE deleted_at IS NULL;

    ALTER TABLE canvas_sessions
        DROP CONSTRAINT IF EXISTS canvas_sessions_project_uuid_key;

    CREATE UNIQUE INDEX IF NOT EXISTS canvas_sessions_convo_uuid_uidx
        ON canvas_sessions (convo_uuid);

    ALTER TABLE canvas_boards
        ADD COLUMN IF NOT EXISTS thumbnail_svg text;

    CREATE INDEX IF NOT EXISTS canvas_boards_project_updated_idx
        ON canvas_boards (project_uuid, updated_at DESC);
    """)


def downgrade() -> None:
    op.execute("""
    DROP INDEX IF EXISTS canvas_boards_project_updated_idx;
    ALTER TABLE canvas_boards DROP COLUMN IF EXISTS thumbnail_svg;
    DROP INDEX IF EXISTS canvas_sessions_convo_uuid_uidx;
    DROP INDEX IF EXISTS conversations_project_kind_updated_idx;
    ALTER TABLE conversations DROP CONSTRAINT IF EXISTS conversations_kind_check;
    ALTER TABLE conversations DROP COLUMN IF EXISTS kind;
    """)
