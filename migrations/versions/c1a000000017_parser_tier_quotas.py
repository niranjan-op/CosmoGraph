"""parser tier quotas (llamaparse monthly credits + reducto budget)

Revision ID: c1a000000017
Revises: c1a000000016
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000017"
down_revision: str | Sequence[str] | None = "c1a000000016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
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
                    'spend_micros',
                    'llamaparse_credits',
                    'reducto_micros'
                )
            );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DELETE FROM usage WHERE kind IN ('llamaparse_credits', 'reducto_micros');

        ALTER TABLE usage DROP CONSTRAINT IF EXISTS usage_kind_check;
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
        """
    )
