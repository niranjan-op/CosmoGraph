"""global daily budget and circuit breaker

Revision ID: c1a000000009
Revises: c1a000000008
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000009"
down_revision: str | Sequence[str] | None = "c1a000000008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE usage ALTER COLUMN used TYPE bigint;

    DO $$
    DECLARE
        c record;
    BEGIN
        FOR c IN
            SELECT conname
            FROM pg_constraint
            WHERE conrelid = 'usage'::regclass
              AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%kind%'
        LOOP
            EXECUTE format('ALTER TABLE usage DROP CONSTRAINT %I', c.conname);
        END LOOP;
    END $$;

    ALTER TABLE usage
        ADD CONSTRAINT usage_kind_check CHECK (
            kind IN (
                'llm_call',
                'doc_upload',
                'embed_query',
                'web_search',
                'serp_search',
                'upload_bytes',
                'worker_run',
                'worker_seconds',
                'api_request',
                'doc_export',
                'spend_micros'
            )
        );

    CREATE TABLE IF NOT EXISTS daily_circuit_breaker (
        day           date PRIMARY KEY,
        tripped       boolean NOT NULL DEFAULT false,
        reason_code   text,
        reason_detail text,
        tripped_at    timestamptz,
        updated_at    timestamptz NOT NULL DEFAULT now()
    );
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE IF EXISTS daily_circuit_breaker;

    ALTER TABLE usage DROP CONSTRAINT IF EXISTS usage_kind_check;
    ALTER TABLE usage
        ADD CONSTRAINT usage_kind_check CHECK (
            kind IN ('llm_call', 'doc_upload', 'embed_query', 'web_search', 'serp_search')
        );

    ALTER TABLE usage ALTER COLUMN used TYPE int USING LEAST(used, 2147483647)::int;
    """)
