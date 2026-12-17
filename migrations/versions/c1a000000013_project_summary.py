"""persisted llm-generated project summaries

Revision ID: c1a000000013
Revises: c1a000000012
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000013"
down_revision: str | Sequence[str] | None = "c1a000000012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE projects
        ADD COLUMN IF NOT EXISTS summary_md           text,
        ADD COLUMN IF NOT EXISTS summary_updated_at   timestamptz,
        ADD COLUMN IF NOT EXISTS summary_status       text NOT NULL DEFAULT 'idle',
        ADD COLUMN IF NOT EXISTS summary_error        text,
        ADD COLUMN IF NOT EXISTS summary_source_count int NOT NULL DEFAULT 0;

    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint WHERE conname = 'projects_summary_status_check'
        ) THEN
            ALTER TABLE projects
                ADD CONSTRAINT projects_summary_status_check
                CHECK (summary_status IN ('idle', 'queued', 'generating', 'ready', 'failed'));
        END IF;
    END $$;
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE projects
        DROP CONSTRAINT IF EXISTS projects_summary_status_check,
        DROP COLUMN IF EXISTS summary_source_count,
        DROP COLUMN IF EXISTS summary_error,
        DROP COLUMN IF EXISTS summary_status,
        DROP COLUMN IF EXISTS summary_updated_at,
        DROP COLUMN IF EXISTS summary_md;
    """)
