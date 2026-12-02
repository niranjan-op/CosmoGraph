"""deep research v2: run columns, event log, per-user model prefs

Revision ID: c1a000000012
Revises: c1a000000011
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000012"
down_revision: str | Sequence[str] | None = "c1a000000011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    -- Old in-flight runs have no v2 state; cancel them before the new CHECK applies.
    UPDATE research_runs SET status = 'cancelled' WHERE status IN ('planned', 'running', 'paused');

    ALTER TABLE research_runs DROP CONSTRAINT research_runs_status_check;
    ALTER TABLE research_runs
        ADD COLUMN model_set          text CHECK (model_set IN ('nvidia', 'gemini')),
        ADD COLUMN web_enabled        boolean NOT NULL DEFAULT false,
        ADD COLUMN source_scope       jsonb NOT NULL DEFAULT '[]'::jsonb,
        ADD COLUMN pending_interrupt  jsonb,
        ADD COLUMN report             jsonb,
        ADD COLUMN stop_reason        text,
        ADD COLUMN approved_at        timestamptz,
        ADD COLUMN quota_consumed_at  timestamptz,
        ADD COLUMN quota_refunded_at  timestamptz,
        ADD COLUMN resume_after       timestamptz;
    ALTER TABLE research_runs ALTER COLUMN status SET DEFAULT 'drafting';
    ALTER TABLE research_runs
        ADD CONSTRAINT research_runs_status_check
        CHECK (status IN ('drafting', 'awaiting_input', 'running', 'paused', 'completed', 'failed', 'cancelled'));
    CREATE INDEX research_runs_user_quota ON research_runs (user_uuid, quota_consumed_at);

    CREATE TABLE research_events (
        event_id    bigserial PRIMARY KEY,
        run_uuid    uuid NOT NULL REFERENCES research_runs(run_uuid) ON DELETE CASCADE,
        created_at  timestamptz NOT NULL DEFAULT now(),
        kind        text NOT NULL,
        payload     jsonb NOT NULL DEFAULT '{}'::jsonb
    );
    CREATE INDEX research_events_run ON research_events (run_uuid, event_id);

    CREATE TABLE user_model_prefs (
        user_uuid  uuid NOT NULL REFERENCES users(user_uuid) ON DELETE CASCADE,
        set_name   text NOT NULL CHECK (set_name IN ('nvidia', 'gemini')),
        tier       text NOT NULL CHECK (tier IN ('light', 'medium', 'reasoning')),
        model      text NOT NULL,
        PRIMARY KEY (user_uuid, set_name, tier)
    );
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE user_model_prefs;
    DROP TABLE research_events;
    DROP INDEX research_runs_user_quota;

    ALTER TABLE research_runs DROP CONSTRAINT research_runs_status_check;
    UPDATE research_runs SET status = 'cancelled'
        WHERE status NOT IN ('running', 'paused', 'completed', 'failed', 'cancelled');
    ALTER TABLE research_runs
        DROP COLUMN model_set, DROP COLUMN web_enabled, DROP COLUMN source_scope,
        DROP COLUMN pending_interrupt, DROP COLUMN report, DROP COLUMN stop_reason,
        DROP COLUMN approved_at, DROP COLUMN quota_consumed_at, DROP COLUMN quota_refunded_at,
        DROP COLUMN resume_after;
    ALTER TABLE research_runs ALTER COLUMN status SET DEFAULT 'planned';
    ALTER TABLE research_runs
        ADD CONSTRAINT research_runs_status_check
        CHECK (status IN ('planned', 'running', 'paused', 'completed', 'failed', 'cancelled'));
    """)
