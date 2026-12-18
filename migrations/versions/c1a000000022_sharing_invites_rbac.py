"""sharing invite tokens, lifecycle timestamps, and pending lookup indexes

Revision ID: c1a000000022
Revises: c1a000000021
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000022"
down_revision: str | Sequence[str] | None = "c1a000000021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE invites
        ADD COLUMN IF NOT EXISTS token_hash text,
        ADD COLUMN IF NOT EXISTS declined_at timestamptz,
        ADD COLUMN IF NOT EXISTS revoked_at timestamptz,
        ADD COLUMN IF NOT EXISTS last_sent_at timestamptz;

    CREATE UNIQUE INDEX IF NOT EXISTS invites_token_hash_uniq
        ON invites (token_hash)
        WHERE token_hash IS NOT NULL;

    CREATE UNIQUE INDEX IF NOT EXISTS invites_active_project_email_uniq
        ON invites (project_uuid, lower(email))
        WHERE accepted_at IS NULL AND declined_at IS NULL AND revoked_at IS NULL;

    CREATE INDEX IF NOT EXISTS invites_pending_email_idx
        ON invites (lower(email))
        WHERE accepted_at IS NULL AND declined_at IS NULL AND revoked_at IS NULL;
    """)


def downgrade() -> None:
    op.execute("""
    DROP INDEX IF EXISTS invites_pending_email_idx;
    DROP INDEX IF EXISTS invites_active_project_email_uniq;
    DROP INDEX IF EXISTS invites_token_hash_uniq;

    ALTER TABLE invites
        DROP COLUMN IF EXISTS last_sent_at,
        DROP COLUMN IF EXISTS revoked_at,
        DROP COLUMN IF EXISTS declined_at,
        DROP COLUMN IF EXISTS token_hash;
    """)
