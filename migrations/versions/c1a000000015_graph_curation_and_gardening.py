"""event-driven graph curation proposals and serverless graph gardening state

Revision ID: c1a000000015
Revises: c1a000000014
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000015"
down_revision: str | Sequence[str] | None = "c1a000000014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE IF NOT EXISTS graph_proposals (
        proposal_uuid   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        project_uuid    uuid NOT NULL REFERENCES projects(project_uuid) ON DELETE CASCADE,
        source_kind     text NOT NULL
                        CHECK (source_kind IN (
                            'research',
                            'compaction',
                            'artifact',
                            'chat_tool',
                            'upload_conflict',
                            'garden_duplicate',
                            'garden_contradiction',
                            'canvas'
                        )),
        source_ref      text NOT NULL DEFAULT '',
        title           text NOT NULL,
        summary         text NOT NULL DEFAULT '',
        payload         jsonb NOT NULL DEFAULT '{}'::jsonb,
        status          text NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'approved', 'dismissed')),
        created_by      uuid REFERENCES users(user_uuid) ON DELETE SET NULL,
        reviewed_by     uuid REFERENCES users(user_uuid) ON DELETE SET NULL,
        idempotency_key text UNIQUE,
        created_at      timestamptz NOT NULL DEFAULT now(),
        reviewed_at     timestamptz
    );
    CREATE INDEX IF NOT EXISTS graph_proposals_project_status_idx
        ON graph_proposals (project_uuid, status, created_at DESC);

    CREATE TABLE IF NOT EXISTS graph_garden_state (
        project_uuid            uuid PRIMARY KEY REFERENCES projects(project_uuid) ON DELETE CASCADE,
        last_gardened_change_id bigint NOT NULL DEFAULT 0,
        last_gardened_at        timestamptz,
        last_status             text NOT NULL DEFAULT 'idle'
                                CHECK (last_status IN ('idle', 'running', 'ok', 'skipped', 'failed')),
        last_findings           jsonb NOT NULL DEFAULT '{}'::jsonb,
        last_error              text,
        updated_at              timestamptz NOT NULL DEFAULT now()
    );

    CREATE TABLE IF NOT EXISTS graph_garden_audit (
        audit_id     bigserial PRIMARY KEY,
        project_uuid uuid NOT NULL REFERENCES projects(project_uuid) ON DELETE CASCADE,
        action       text NOT NULL,
        dry_run      boolean NOT NULL DEFAULT false,
        details      jsonb NOT NULL DEFAULT '{}'::jsonb,
        created_at   timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX IF NOT EXISTS graph_garden_audit_project_idx
        ON graph_garden_audit (project_uuid, created_at DESC);
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE IF EXISTS graph_garden_audit;
    DROP TABLE IF EXISTS graph_garden_state;
    DROP TABLE IF EXISTS graph_proposals;
    """)
