"""project description and user profiles for workspace manifest

Revision ID: c1a000000011
Revises: c1a000000010
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000011"
down_revision: str | Sequence[str] | None = "c1a000000010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE projects
        ADD COLUMN IF NOT EXISTS description text;

    CREATE TABLE IF NOT EXISTS user_profiles (
        user_uuid   uuid PRIMARY KEY REFERENCES users(user_uuid) ON DELETE CASCADE,
        name        text,
        profession  text,
        interests   text[] NOT NULL DEFAULT '{}',
        expertise   jsonb NOT NULL DEFAULT '[]'::jsonb,
        updated_at  timestamptz NOT NULL DEFAULT now()
    );
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE IF EXISTS user_profiles;

    ALTER TABLE projects
        DROP COLUMN IF EXISTS description;
    """)
