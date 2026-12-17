"""interactive discovery canvas sessions and boards

Revision ID: c1a000000014
Revises: c1a000000013
"""
from collections.abc import Sequence

from alembic import op

revision: str = "c1a000000014"
down_revision: str | Sequence[str] | None = "c1a000000013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE IF NOT EXISTS canvas_sessions (
        session_uuid      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        project_uuid      uuid NOT NULL UNIQUE REFERENCES projects(project_uuid) ON DELETE CASCADE,
        convo_uuid        uuid NOT NULL REFERENCES conversations(convo_uuid) ON DELETE CASCADE,
        phase             text NOT NULL DEFAULT 'inception'
                          CHECK (phase IN ('inception', 'system_design')),
        active_board_uuid uuid,
        state_json        jsonb NOT NULL DEFAULT '{}'::jsonb,
        created_by        uuid REFERENCES users(user_uuid) ON DELETE SET NULL,
        created_at        timestamptz NOT NULL DEFAULT now(),
        updated_at        timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX IF NOT EXISTS canvas_sessions_project_idx
        ON canvas_sessions (project_uuid);

    CREATE TABLE IF NOT EXISTS canvas_boards (
        board_uuid          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        session_uuid        uuid NOT NULL REFERENCES canvas_sessions(session_uuid) ON DELETE CASCADE,
        project_uuid        uuid NOT NULL REFERENCES projects(project_uuid) ON DELETE CASCADE,
        phase               text NOT NULL DEFAULT 'inception'
                            CHECK (phase IN ('inception', 'system_design')),
        title               text NOT NULL,
        diagram_kind        text NOT NULL DEFAULT 'flowchart'
                            CHECK (diagram_kind IN ('flowchart', 'dfd', 'uml', 'architecture', 'deployment', 'freeform')),
        ordinal             int NOT NULL DEFAULT 0,
        scene_json          jsonb NOT NULL DEFAULT '{"elements":[],"appState":{}}'::jsonb,
        semantic_index_json jsonb NOT NULL DEFAULT '{"nodes":[],"edges":[],"frames":[],"direction":"LR","mermaid":""}'::jsonb,
        revision            int NOT NULL DEFAULT 1,
        created_at          timestamptz NOT NULL DEFAULT now(),
        updated_at          timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX IF NOT EXISTS canvas_boards_session_phase_idx
        ON canvas_boards (session_uuid, phase, ordinal, created_at);
    CREATE INDEX IF NOT EXISTS canvas_boards_project_idx
        ON canvas_boards (project_uuid);
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE IF EXISTS canvas_boards;
    DROP TABLE IF EXISTS canvas_sessions;
    """)
