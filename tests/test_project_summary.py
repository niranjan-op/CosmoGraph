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
