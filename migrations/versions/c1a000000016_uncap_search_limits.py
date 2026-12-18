"""remove hardcoded upper caps on user search_limits

Revision ID: c1a000000016
Revises: c1a000000015
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000016"
down_revision: str | Sequence[str] | None = "c1a000000015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE r RECORD;
        BEGIN
            FOR r IN
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'search_limits'::regclass
                  AND contype = 'c'
            LOOP
                EXECUTE format('ALTER TABLE search_limits DROP CONSTRAINT %I', r.conname);
            END LOOP;
        END $$;

        ALTER TABLE search_limits
            ADD CONSTRAINT search_limits_serp_per_hour_nonneg
                CHECK (serp_per_hour IS NULL OR serp_per_hour >= 0),
            ADD CONSTRAINT search_limits_serp_per_day_nonneg
                CHECK (serp_per_day IS NULL OR serp_per_day >= 0),
            ADD CONSTRAINT search_limits_serp_per_month_nonneg
                CHECK (serp_per_month IS NULL OR serp_per_month >= 0);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE search_limits
            DROP CONSTRAINT IF EXISTS search_limits_serp_per_hour_nonneg,
            DROP CONSTRAINT IF EXISTS search_limits_serp_per_day_nonneg,
            DROP CONSTRAINT IF EXISTS search_limits_serp_per_month_nonneg;
        """
    )
