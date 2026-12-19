"""Unit tests for persisted LLM project summary generation and background refresh."""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.kc.modules.chat import project_summary
from src.kc.worker.runner import HANDLERS


class _FakeResult:
    def __init__(self, *, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self):
        rows = self._rows

        class _Map:
            def first(self):
                return rows[0] if rows else None

            def all(self):
                return list(rows)

        return _Map()

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._scalar


def test_worker_registers_project_summary_handler():
    assert "project_summary" in HANDLERS
    assert HANDLERS["project_summary"] is project_summary.run_project_summary_job


def test_build_summary_prompt_includes_sources_nodes_and_artifacts():
    prompt = project_summary._build_summary_prompt(
        {
            "name": "CosmoGraph",
            "description": "Cited team knowledge base.",
            "total_ready_docs": 2,
            "docs": [
                {
                    "filename": "architecture.pdf",
                    "doc_kind": "document",
                    "description": "Outlines Postgres + pgvector storage design.",
                    "page_count": 12,
                    "lead_excerpt": "",
                },
                {
                    "filename": "notes.md",
                    "doc_kind": "document",
                    "description": None,
                    "page_count": None,
                    "lead_excerpt": "Team agreed to use FastAPI.",
                },
            ],
            "nodes": [
                {"name": "Use Postgres pgvector", "type": "Decision", "summary": "Single DB for vectors and metadata"},
                {"name": "Graph sync latency", "type": "Question", "summary": "How fast should Aura sync run?"},
            ],
            "artifacts": [{"title": "System ADR", "type": "adr"}],
        }
    )
    assert "Project name: CosmoGraph" in prompt
    assert "architecture.pdf (document, 12p)" in prompt
    assert "Team agreed to use FastAPI." in prompt
    assert "[Decision] Use Postgres pgvector" in prompt
    assert "[Question] Graph sync latency" in prompt
    assert "System ADR (adr)" in prompt


def test_build_summary_prompt_includes_shared_conversations_and_canvas_separately_from_docs():
    prompt = project_summary._build_summary_prompt(
        {
            "name": "Adaptive Tutor",
            "description": "Programming practice platform.",
            "total_ready_docs": 2,
            "conversations": [
                {
                    "title": "Architecture & BKT discussion",
                    "summary": "User and agent designed a BKT mastery tracker for Python exercises.",
                    "turns": [
                        {"type": "human", "content": "We are building an adaptive Python tutor using BKT."},
                        {"type": "ai", "content": "Agreed—let's store per-skill mastery states in Postgres."},
                    ],
                }
            ],
            "canvas_context": {
                "phase": "architect",
                "summary": "Problem: personalize coding practice; Target: CS undergrads.",
            },
            "docs": [
                {
                    "filename": "bkt_guide.md",
                    "doc_kind": "document",
                    "description": "Explains Bayesian Knowledge Tracing half-life updates.",
                    "page_count": 3,
                    "lead_excerpt": "",
                },
                {
                    "filename": "dataset.xlsx",
                    "doc_kind": "table",
                    "description": None,
                    "page_count": 1,
                    "lead_excerpt": "CodeNet problem statistics across 4000 problems.",
                },
            ],
            "nodes": [],
            "artifacts": [],
        }
    )
    assert "User-agent project discussions" in prompt
    assert "Architecture & BKT discussion" in prompt
    assert "adaptive Python tutor using BKT" in prompt
    assert "Discovery Canvas context" in prompt
    assert "Uploaded documents (2 total" in prompt
    assert "bkt_guide.md" in prompt
    assert "dataset.xlsx" in prompt
    # System prompt must explicitly enforce the required sections
    assert "### Project summary" in project_summary.PROJECT_SUMMARY_SYSTEM_PROMPT
    assert "### Key themes & decisions" in project_summary.PROJECT_SUMMARY_SYSTEM_PROMPT
    assert "### Documents uploaded" in project_summary.PROJECT_SUMMARY_SYSTEM_PROMPT


@pytest.mark.asyncio
async def test_collect_project_context_queries_shared_conversations_only():
    executed_sql: list[str] = []

    class _FakeSession:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            executed_sql.append(sql)
            if "FROM projects" in sql:
                return _FakeResult(rows=[{"project_uuid": "p1", "name": "Tutor", "description": ""}])
            if "SELECT count(*) FROM documents" in sql:
                return _FakeResult(scalar=0)
            if "FROM conversations" in sql:
                return _FakeResult(
                    rows=[
                        {
                            "convo_uuid": "c1",
                            "title": "Kickoff",
                            "summary": "Discussed project scope.",
                        }
                    ]
                )
            if "FROM messages" in sql:
                return _FakeResult(
                    rows=[
                        {"convo_uuid": "c1", "type": "human", "content": "Let's build a study coach."},
                        {"convo_uuid": "c1", "type": "ai", "content": "Starting with quiz generation."},
                    ]
                )
            return _FakeResult(rows=[])

    ctx = await project_summary._collect_project_context(_FakeSession(), "p1")  # type: ignore[arg-type]
    assert ctx is not None
    assert len(ctx["conversations"]) == 1
    assert ctx["conversations"][0]["title"] == "Kickoff"
    assert len(ctx["conversations"][0]["turns"]) == 2
    convo_queries = [s for s in executed_sql if "FROM conversations" in s]
    assert convo_queries and "visibility = 'shared'" in convo_queries[0]


@pytest.mark.asyncio
async def test_generate_project_summary_runs_when_only_conversations_exist(monkeypatch):
    project_id = str(uuid.uuid4())
    persisted: dict[str, object] = {}

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def execute(self, stmt, params=None):
            sql = str(stmt)
            if "UPDATE projects" in sql and "summary_md = :md" in sql:
                persisted.update(params or {})
                return _FakeResult()
            if "SELECT project_uuid, summary_md" in sql:
                return _FakeResult(
                    rows=[
                        {
                            "project_uuid": project_id,
                            "summary_md": persisted.get("md"),
                            "summary_updated_at": None,
                            "summary_status": "ready",
                            "summary_error": None,
                            "summary_source_count": persisted.get("cnt", 0),
                        }
                    ]
                )
            return _FakeResult()

        async def commit(self):
            return None

    monkeypatch.setattr(project_summary, "SessionLocal", lambda: _FakeSession())
    monkeypatch.setattr(
        project_summary,
        "_collect_project_context",
        AsyncMock(
            return_value={
                "name": "Tutor",
                "description": "",
                "total_ready_docs": 0,
                "docs": [],
                "nodes": [],
                "artifacts": [],
                "conversations": [
                    {"title": "Design", "summary": "User wants a spaced-repetition app.", "turns": []}
                ],
                "canvas_context": None,
            }
        ),
    )
    monkeypatch.setattr(project_summary, "active_managed_set", lambda: "nvidia")
    monkeypatch.setattr(project_summary, "resolve_model", lambda **kw: SimpleNamespace(model_id="test-model"))
    monkeypatch.setattr(project_summary, "build_chat_model", lambda *a, **kw: object())
    monkeypatch.setattr(project_summary, "reserve_managed_llm_call", AsyncMock())
    monkeypatch.setattr(
        project_summary,
        "ainvoke_metered",
        AsyncMock(
            return_value=SimpleNamespace(
                content="### Project summary\nBuilding a spaced-repetition app.\n\n### Key themes & decisions\n- Uses FSRS scheduling."
            )
        ),
    )

    out = await project_summary.generate_project_summary(project_uuid=project_id)
    assert out is not None
    assert out["summary_status"] == "ready"
    assert "### Project summary" in (out["summary_md"] or "")


@pytest.mark.asyncio
async def test_enqueue_project_summary_refresh_deduplicates_active_jobs(monkeypatch):
    project_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    existing_job_id = str(uuid.uuid4())

    class _FakeSession:
        def __init__(self):
            self.calls = 0
            self.committed = False

        async def execute(self, stmt, params=None):
            self.calls += 1
            sql = str(stmt)
            if "FROM jobs" in sql:
                return _FakeResult(rows=[{"job_id": existing_job_id, "status": "queued"}])
            if "FROM projects" in sql:
                return _FakeResult(
                    rows=[
                        {
                            "project_uuid": project_id,
                            "summary_md": "Existing summary.",
                            "summary_updated_at": None,
                            "summary_status": "queued",
                            "summary_error": None,
                            "summary_source_count": 3,
                        }
                    ]
                )
            return _FakeResult()

        async def commit(self):
            self.committed = True

    enqueue_spy = AsyncMock()
    trigger_spy = AsyncMock()
    monkeypatch.setattr(project_summary, "enqueue_job", enqueue_spy)
    monkeypatch.setattr(project_summary, "trigger_worker", trigger_spy)

    sess = _FakeSession()
    result = await project_summary.enqueue_project_summary_refresh(
        sess,
        project_uuid=project_id,
        user_uuid=user_id,
        trigger="ingest",
        use_queue_worker=True,
    )

    assert result["already_queued"] is True
    assert result["job_id"] == existing_job_id
    assert result["summary_md"] == "Existing summary."
    assert sess.committed is True
    enqueue_spy.assert_not_awaited()
    trigger_spy.assert_not_awaited()


@pytest.mark.asyncio
async def test_enqueue_project_summary_refresh_calls_enqueue_job_with_valid_signature(monkeypatch):
    import inspect

    from src.kc.modules.ingestion.parsers.parse import enqueue_job as real_enqueue_job

    project_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    new_job_id = str(uuid.uuid4())
    bound_kwargs: dict[str, object] = {}

    class _FakeSession:
        async def execute(self, stmt, params=None):
            sql = str(stmt)
            if "FROM jobs" in sql:
                return _FakeResult(rows=[])
            if "FROM projects" in sql:
                return _FakeResult(
                    rows=[
                        {
                            "project_uuid": project_id,
                            "summary_md": None,
                            "summary_updated_at": None,
                            "summary_status": "queued",
                            "summary_error": None,
                            "summary_source_count": 1,
                        }
                    ]
                )
            return _FakeResult()

        async def commit(self):
            return None

    async def _checked_enqueue_job(*args, **kwargs):
        inspect.signature(real_enqueue_job).bind(*args, **kwargs)
        bound_kwargs.update(kwargs)
        return new_job_id

    trigger_spy = AsyncMock()
    monkeypatch.setattr(project_summary, "enqueue_job", _checked_enqueue_job)
    monkeypatch.setattr(project_summary, "trigger_worker", trigger_spy)

    res = await project_summary.enqueue_project_summary_refresh(
        _FakeSession(),
        project_uuid=project_id,
        user_uuid=user_id,
        trigger="manual",
        use_queue_worker=True,
    )

    assert res["already_queued"] is False
    assert res["job_id"] == new_job_id
    assert bound_kwargs["initial_status"] == "queued"
    trigger_spy.assert_awaited_once()


@pytest.mark.asyncio
async def test_generate_project_summary_persists_markdown(monkeypatch):
    project_id = str(uuid.uuid4())
    persisted: dict[str, object] = {}

    class _FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def execute(self, stmt, params=None):
            sql = str(stmt)
            if "UPDATE projects" in sql and "summary_md = :md" in sql:
                persisted.update(params or {})
                return _FakeResult()
            if "SELECT project_uuid, summary_md" in sql:
                return _FakeResult(
                    rows=[
                        {
                            "project_uuid": project_id,
                            "summary_md": persisted.get("md"),
                            "summary_updated_at": None,
                            "summary_status": "ready",
                            "summary_error": None,
                            "summary_source_count": persisted.get("cnt", 0),
                        }
                    ]
                )
            return _FakeResult()

        async def commit(self):
            return None

    monkeypatch.setattr(project_summary, "SessionLocal", lambda: _FakeSession())
    monkeypatch.setattr(
        project_summary,
        "_collect_project_context",
        AsyncMock(
            return_value={
                "name": "Alpha",
                "description": "Search workspace",
                "total_ready_docs": 2,
                "docs": [{"filename": "spec.md", "doc_kind": "document", "description": "API spec", "page_count": 4}],
                "nodes": [],
                "artifacts": [],
            }
        ),
    )
    monkeypatch.setattr(project_summary, "active_managed_set", lambda: "nvidia")
    monkeypatch.setattr(project_summary, "resolve_model", lambda **kw: SimpleNamespace(model_id="test-model"))
    monkeypatch.setattr(project_summary, "build_chat_model", lambda *a, **kw: object())
    monkeypatch.setattr(project_summary, "reserve_managed_llm_call", AsyncMock())
    monkeypatch.setattr(
        project_summary,
        "ainvoke_metered",
        AsyncMock(return_value=SimpleNamespace(content="Alpha is a search workspace.\n\n### Key themes & decisions\n- Uses API spec.")),
    )

    out = await project_summary.generate_project_summary(project_uuid=project_id)
    assert out is not None
    assert out["summary_status"] == "ready"
    assert out["summary_source_count"] == 2
    assert "Alpha is a search workspace." in (out["summary_md"] or "")
