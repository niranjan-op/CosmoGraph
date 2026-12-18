"""allow 'openrouter' as a web search source on search_cache and research_runs

Revision ID: c1a000000023
Revises: c1a000000022
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000023"
down_revision: str | Sequence[str] | None = "c1a000000022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE search_cache
        DROP CONSTRAINT IF EXISTS search_cache_source_check;
    ALTER TABLE search_cache
        ADD CONSTRAINT search_cache_source_check
        CHECK (source IN ('vertex', 'serpapi', 'openrouter'));

    ALTER TABLE research_runs
        DROP CONSTRAINT IF EXISTS research_runs_search_source_check;
    ALTER TABLE research_runs
        ADD CONSTRAINT research_runs_search_source_check
        CHECK (search_source IN ('vertex', 'serpapi', 'openrouter', 'none'));
    """)


def downgrade() -> None:
    op.execute("""
    DELETE FROM search_cache WHERE source = 'openrouter';
    UPDATE research_runs SET search_source = 'none' WHERE search_source = 'openrouter';

    ALTER TABLE search_cache
        DROP CONSTRAINT IF EXISTS search_cache_source_check;
    ALTER TABLE search_cache
        ADD CONSTRAINT search_cache_source_check
        CHECK (source IN ('vertex', 'serpapi'));

    ALTER TABLE research_runs
        DROP CONSTRAINT IF EXISTS research_runs_search_source_check;
    ALTER TABLE research_runs
        ADD CONSTRAINT research_runs_search_source_check
        CHECK (search_source IN ('vertex', 'serpapi', 'none'));
    """)
