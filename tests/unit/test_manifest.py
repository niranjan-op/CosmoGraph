"""Tests for workspace manifest assembly and document description generation (Plan 1 Task 4)."""
from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage

from src.kc.modules.chat.manifest import build_workspace_manifest
from src.kc.modules.ingestion import describe as describe_mod
from tests.unit.fakes import ScriptedChatModel


class _FakeResult:
    def __init__(self, row: dict[str, Any] | None = None):
        self._row = row

    def mappings(self):
        return self

    def first(self):
        return self._row


class _FakeManifestSession:
    def __init__(self, *, project_row: dict[str, Any] | None, profile_row: dict[str, Any] | None):
        self.project_row = project_row
        self.profile_row = profile_row

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        if "FROM projects" in sql:
            return _FakeResult(self.project_row)
        if "FROM user_profiles" in sql:
            return _FakeResult(self.profile_row)
        return _FakeResult(None)


async def test_manifest_lists_only_ticked_files():
    sess = _FakeManifestSession(
        project_row={"name": "CosmoGraph", "description": "Graph-backed workspace."},
        profile_row=None,
    )
    docs_meta = {
        "doc-a": {
            "filename": "arch.pdf",
            "doc_kind": "pdf",
            "page_count": 12,
            "description": "Core architecture specification.",
        },
        "doc-b": {
            "filename": "secret.pdf",
            "doc_kind": "pdf",
            "page_count": 3,
            "description": "Unticked budget sheet.",
        },
    }

    manifest = await build_workspace_manifest(
        sess,  # type: ignore[arg-type]
        project_uuid="p-1",
        user_uuid="u-1",
        docs_meta=docs_meta,
        source_scope=["doc-a"],
    )

    assert "CosmoGraph" in manifest
    assert "Accessible files: 1" in manifest
    assert "arch.pdf" in manifest
    assert "Core architecture specification." in manifest
    assert "secret.pdf" not in manifest
    assert "Unticked budget sheet." not in manifest


async def test_manifest_zero_files():
    sess = _FakeManifestSession(
        project_row={"name": "EmptyProj", "description": None},
        profile_row=None,
    )
    manifest = await build_workspace_manifest(
        sess,  # type: ignore[arg-type]
        project_uuid="p-1",
        user_uuid="u-1",
        docs_meta={
            "doc-a": {"filename": "a.pdf", "doc_kind": "pdf", "page_count": 2, "description": "Desc A"},
        },
        source_scope=[],
    )

    assert "Accessible files: 0" in manifest
    assert "a.pdf" not in manifest
    assert "\n- " not in manifest


async def test_manifest_omits_empty_profile_and_description():
    sess = _FakeManifestSession(
        project_row={"name": "Minimal", "description": None},
        profile_row=None,
    )
    manifest = await build_workspace_manifest(
        sess,  # type: ignore[arg-type]
        project_uuid="p-1",
        user_uuid="u-1",
        docs_meta={},
        source_scope=[],
    )

    assert "Project" in manifest
    assert "Minimal" in manifest
    assert "User profile" not in manifest
    assert "Project description" not in manifest


async def test_manifest_includes_profile_fields():
    sess = _FakeManifestSession(
        project_row={"name": "CosmoGraph", "description": "Knowledge workspace"},
        profile_row={
            "name": "Alex",
            "profession": "Staff Systems Engineer",
            "interests": ["distributed systems", "compilers"],
            "expertise": [{"area": "databases", "level": "expert"}],
        },
    )
    manifest = await build_workspace_manifest(
        sess,  # type: ignore[arg-type]
        project_uuid="p-1",
        user_uuid="u-1",
        docs_meta={},
        source_scope=[],
    )

    assert "User profile" in manifest
    assert "Staff Systems Engineer" in manifest
    assert "databases" in manifest
    assert "expert" in manifest
    assert "not evidence" in manifest.lower()


async def test_manifest_truncates_long_descriptions():
    sess = _FakeManifestSession(
        project_row={"name": "BigRepo", "description": None},
        profile_row=None,
    )
    long_desc = "X" * 1000
    docs_meta = {
        f"doc-{i}": {
            "filename": f"file_{i}.md",
            "doc_kind": "markdown",
            "page_count": 1,
            "description": long_desc if i == 0 else f"Short description {i}",
        }
        for i in range(40)
    }
    scope = [f"doc-{i}" for i in range(40)]

    manifest = await build_workspace_manifest(
        sess,  # type: ignore[arg-type]
        project_uuid="p-1",
        user_uuid="u-1",
        docs_meta=docs_meta,
        source_scope=scope,
    )

    assert "Accessible files: 40" in manifest
    for i in range(40):
        assert f"file_{i}.md" in manifest
    # Long description is truncated to at most 200 chars
    assert ("X" * 201) not in manifest
    assert ("X" * 180) in manifest


async def test_describe_document_uses_model_and_falls_back(monkeypatch):
    scripted = ScriptedChatModel(
        responses=[AIMessage(content="  Design doc for the ingestion queue.\nExtra ignored line.")]
    )
    monkeypatch.setattr(describe_mod, "build_chat_model", lambda spec, **kw: scripted)

    async def _no_reserve(session=None):
        return 0

    monkeypatch.setattr(describe_mod, "reserve_managed_llm_call", _no_reserve)

    chunks = [{"text": "The ingestion queue uses Postgres SKIP LOCKED for durable job claiming."}]
    out = await describe_mod.describe_document("queue.md", chunks, fallback="Text document queue.md (1 chunks)")

    assert out == "Design doc for the ingestion queue."
    assert "\n" not in out
    assert len(out) <= 300

    failing = ScriptedChatModel(responses=[RuntimeError("provider down")])
    monkeypatch.setattr(describe_mod, "build_chat_model", lambda spec, **kw: failing)

    out_fb = await describe_mod.describe_document("queue.md", chunks, fallback="Text document queue.md (1 chunks)")
    assert out_fb == "Text document queue.md (1 chunks)"


async def test_describe_document_reserves_global_llm_budget(monkeypatch):
    from langchain_core.messages import AIMessage

    from src.kc.modules.ingestion import describe as describe_mod
    from tests.unit.fakes import ScriptedChatModel

    reserved: list[object] = []

    async def fake_reserve(session=None):
        reserved.append(session)
        return 0

    monkeypatch.setattr(describe_mod, "reserve_managed_llm_call", fake_reserve)
    monkeypatch.setattr(
        describe_mod, "build_chat_model", lambda spec, **kw: ScriptedChatModel(responses=[AIMessage(content="A doc.")])
    )
    await describe_mod.describe_document("a.md", [{"text": "hello world"}], fallback="fb")
    assert reserved == [None]


async def test_managed_title_reserves_global_llm_budget_but_byok_does_not(monkeypatch):
    from langchain_core.messages import AIMessage

    from src.kc.modules.chat import titles as titles_mod
    from tests.unit.fakes import ScriptedChatModel

    reserved: list[object] = []

    async def fake_reserve(session=None):
        reserved.append(session)
        return 0

    monkeypatch.setattr(titles_mod, "reserve_managed_llm_call", fake_reserve)
    monkeypatch.setattr(
        titles_mod, "build_chat_model", lambda spec, **kw: ScriptedChatModel(responses=[AIMessage(content="Queue Design")])
    )
    await titles_mod.generate_conversation_title(user_query="how does the queue work?")
    assert reserved == [None]

    monkeypatch.setattr(
        titles_mod,
        "chat_model_for_request",
        lambda **kw: (ScriptedChatModel(responses=[AIMessage(content="Queue Design")]), "m"),
    )
    await titles_mod.generate_conversation_title(user_query="how does the queue work?", mode="byok", byok_api_key="k")
    assert reserved == [None]


def test_profile_and_project_inputs_are_length_capped():
    import pytest
    from pydantic import ValidationError

    import main

    with pytest.raises(ValidationError):
        main.UserProfileIn(interests=["x" * 81])
    with pytest.raises(ValidationError):
        main.UserProfileIn(interests=["ok"] * 21)
    with pytest.raises(ValidationError):
        main.UpdateProjectRequest(description="d" * 2001)
    assert main.UserProfileIn(interests=["databases"]).interests == ["databases"]
