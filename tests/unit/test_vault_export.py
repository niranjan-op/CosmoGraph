from __future__ import annotations

from unittest.mock import patch

import pytest

from src.kc.core import storage
from src.kc.modules.graph.gateway import ALLOWED_EDGE_TYPES, ALLOWED_NODE_TYPES, ALLOWED_STATUSES
from src.kc.modules.vault.schema import (
    EXPORT_STAGES,
    IMPORT_STAGES,
    NODE_TYPE_SPECS,
    VAULT_GENERATOR_PROMPT,
    VAULT_SCHEMA_VERSION,
    VaultManifestV1,
    slugify,
    stage_progress,
)


def test_schema_covers_all_gateway_node_types_and_prompt_mentions_contract():
    assert VAULT_SCHEMA_VERSION == "kc.vault.v1"
    assert set(NODE_TYPE_SPECS.keys()) == ALLOWED_NODE_TYPES
    for ntype in ALLOWED_NODE_TYPES:
        assert ntype in VAULT_GENERATOR_PROMPT
    for etype in ALLOWED_EDGE_TYPES:
        assert etype in VAULT_GENERATOR_PROMPT
    for status in ALLOWED_STATUSES:
        assert status in VAULT_GENERATOR_PROMPT
    assert "kc.vault.v1" in VAULT_GENERATOR_PROMPT
    assert "AGENTS.md" in VAULT_GENERATOR_PROMPT
    assert "vault.json" in VAULT_GENERATOR_PROMPT


def test_stage_progress_maps_export_and_import_stages():
    assert stage_progress("vault_export", "collecting_state", "running") == (15, "Collecting project state")
    assert stage_progress("vault_export", "synthesizing_agents_md", "running") == (85, "Generating custom AGENTS.md")
    assert stage_progress("vault_export", "anything", "succeeded") == (100, "Vault ready to download")
    assert stage_progress("vault_import", "merging_graph", "running") == (80, "Merging knowledge graph & artifacts")
    assert stage_progress("vault_import", "anything", "succeeded") == (100, "Vault imported")
    assert set(EXPORT_STAGES.keys()) >= {"queued", "collecting_state", "rendering_vault", "packaging_zip", "ready"}
    assert set(IMPORT_STAGES.keys()) >= {
        "queued",
        "validating_archive",
        "parsing_vault",
        "ingesting_documents",
        "merging_graph",
        "ready",
    }


def test_vault_manifest_validation_rejects_unknown_node_type():
    with pytest.raises(ValueError):
        VaultManifestV1.model_validate(
            {
                "schema": "kc.vault.v1",
                "exported_at": "2026-12-17T06:00:00Z",
                "project": {"project_uuid": "p1", "name": "Demo", "description": ""},
                "nodes": [
                    {
                        "short_id": "X-01",
                        "type": "BogusType",
                        "layer": "Why",
                        "name": "Bad",
                        "status": "agreed",
                    }
                ],
                "edges": [],
            }
        )


def test_slugify_produces_clean_ascii_filenames():
    assert slugify("API Gateway & Auth (v2.1)!") == "api-gateway-auth-v2-1"
    assert slugify("   ") == "item"


@pytest.mark.asyncio
async def test_upload_bytes_delegates_to_upload_sync():
    captured: dict[str, object] = {}

    def fake_upload_sync(file_obj, content_type, path):
        captured["bytes"] = file_obj.read()
        captured["content_type"] = content_type
        captured["path"] = path

    with patch.object(storage, "_upload_sync", side_effect=fake_upload_sync):
        await storage.upload_bytes(b"PK\x03\x04demo", "application/zip", "exports/p1/j1/demo.zip")

    assert captured == {
        "bytes": b"PK\x03\x04demo",
        "content_type": "application/zip",
        "path": "exports/p1/j1/demo.zip",
    }


def test_deterministic_vault_renders_expected_files_links_and_scrubs_secrets():
    import io
    import zipfile

    from src.kc.core.llm import register_secret_for_redaction
    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        package_vault_zip,
        render_deterministic_vault,
    )

    register_secret_for_redaction("sk-or-v1-secret-leak-token-1234567890")
    state = VaultProjectState(
        project_uuid="11111111-1111-1111-1111-111111111111",
        name="Orbit Engine",
        description="Event-driven indexing service with sk-or-v1-secret-leak-token-1234567890",
        nodes=[
            {
                "node_uuid": "n1",
                "type": "Decision",
                "layer": "Why",
                "role": "Decision",
                "name": "Use PostgreSQL",
                "status": "agreed",
                "summary": "Store canonical graph and chunks in Postgres.",
                "text": "Provides transactional guarantees across nodes and chunks.",
                "aliases": ["PG"],
                "evidence": [{"kind": "chunk", "ref": "p.2", "filename": "arch.pdf", "excerpt": "Postgres is authoritative."}],
            },
            {
                "node_uuid": "n2",
                "type": "Decision",
                "layer": "Why",
                "role": "Decision",
                "name": "Use SQLite",
                "status": "superseded",
                "summary": "Early prototype storage.",
                "text": "Replaced before multi-user rollout.",
                "aliases": [],
                "evidence": [],
            },
            {
                "node_uuid": "n3",
                "type": "Module",
                "layer": "What",
                "role": "Structure",
                "name": "Indexer Worker",
                "status": "agreed",
                "summary": "Parses and embeds uploaded documents.",
                "text": "Runs asynchronously from the Postgres jobs queue.",
                "aliases": [],
                "evidence": [],
            },
            {
                "node_uuid": "n4",
                "type": "DataStore",
                "layer": "What",
                "role": "Structure",
                "name": "Chunks Table",
                "status": "agreed",
                "summary": "Partitioned vector + BM25 store.",
                "text": "",
                "aliases": [],
                "evidence": [],
            },
        ],
        edges=[
            {"edge_uuid": "e1", "src_node": "n1", "dst_node": "n2", "type": "SUPERSEDES", "kind": None, "scope": "full", "aspects": []},
            {"edge_uuid": "e2", "src_node": "n3", "dst_node": "n4", "type": "WRITES", "kind": None, "scope": None, "aspects": []},
        ],
        documents=[
            {"doc_uuid": "d1", "filename": "arch.pdf", "doc_kind": "architecture", "page_count": 12, "description": "Core system architecture."},
        ],
        diagrams=[
            {"filename": "arch.pdf", "page_start": 3, "description": "Pipeline diagram", "mermaid": "flowchart LR\nA-->B"},
        ],
        artifacts=[
            {"artifact_uuid": "a1", "type": "adr", "title": "ADR-001 Storage", "status": "final", "version": 2, "content": "# ADR-001\nUse Postgres."},
        ],
        research_reports=[
            {"run_uuid": "r1", "title": "Vector Index Benchmarks", "markdown": "# Vector Index Benchmarks\nHNSW beats IVFFlat."},
        ],
        shared_conversations=[
            {"convo_uuid": "c1", "title": "Architecture Q&A", "summary": "Team agreed on Postgres + HNSW.", "recent_turns": []},
        ],
    )
    analytics = {
        "lint": {"total_findings": 1, "findings": [{"rule": "unjustified_decision", "severity": "medium", "summary": "Use PostgreSQL lacks JUSTIFIES edge."}]},
        "structure": {"top_hubs": [{"node_uuid": "n3", "name": "Indexer Worker", "pagerank": 0.42}], "clusters": []},
    }
    files, meta = render_deterministic_vault(
        state, analytics, include_ai_synthesis=False, include_research=True, include_conversations=True
    )

    assert "AGENTS.md" in files
    assert "INDEX.md" in files
    assert "vault.json" in files
    assert "graph/summary.md" in files
    assert "graph/lint.md" in files
    assert "graph/why/decisions.md" in files
    assert "graph/what/modules.md" in files
    assert "graph/what/data-stores.md" in files
    assert "sources/manifest.md" in files
    assert "sources/diagrams.md" in files
    assert "artifacts/adr-001-storage.md" in files
    assert "research/vector-index-benchmarks.md" in files
    assert "conversations/architecture-q-a.md" in files
    assert "graph/what/runtimes.md" not in files
    assert "graph/why/assumptions.md" not in files

    decisions_md = files["graph/why/decisions.md"]
    assert "## Active" in decisions_md
    assert "## Historical (Superseded / Rejected)" in decisions_md
    assert decisions_md.index("### DEC-01") < decisions_md.index("## Historical") < decisions_md.index("### DEC-02")
    assert "SUPERSEDES" in decisions_md

    for content in files.values():
        assert "sk-or-v1-secret-leak-token-1234567890" not in content

    manifest = VaultManifestV1.model_validate_json(files["vault.json"])
    assert len(manifest.nodes) == 4
    assert len(manifest.edges) == 2
    assert meta["file_count"] == len(files)

    raw_zip = package_vault_zip("orbit-engine-vault", files)
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        names = set(zf.namelist())
        assert "orbit-engine-vault/AGENTS.md" in names
        assert "orbit-engine-vault/vault.json" in names


def test_empty_project_exports_valid_minimal_vault_without_empty_stubs():
    import io
    import zipfile

    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        package_vault_zip,
        render_deterministic_vault,
    )

    empty = VaultProjectState(
        project_uuid="22222222-2222-2222-2222-222222222222",
        name="Empty Project",
        description="",
        nodes=[],
        edges=[],
        documents=[],
        diagrams=[],
        artifacts=[],
        research_reports=[],
        shared_conversations=[],
    )
    files, meta = render_deterministic_vault(empty, {"lint": {"total_findings": 0, "findings": []}, "structure": {}})
    assert set(files.keys()) == {"AGENTS.md", "INDEX.md", "vault.json", "graph/summary.md", "graph/lint.md", "sources/manifest.md"}
    manifest = VaultManifestV1.model_validate_json(files["vault.json"])
    assert manifest.nodes == []
    assert meta["node_count"] == 0
    raw_zip = package_vault_zip("empty-project-vault", files)
    assert zipfile.is_zipfile(io.BytesIO(raw_zip))


def test_what_layer_mermaid_renders_edges():
    from src.kc.modules.vault.exporter import build_what_layer_mermaid

    mmd = build_what_layer_mermaid(
        nodes=[
            {"short_id": "MOD-01", "layer": "What", "type": "Module", "name": "API Gateway"},
            {"short_id": "DS-01", "layer": "What", "type": "DataStore", "name": "Postgres"},
        ],
        edges=[{"src_short_id": "MOD-01", "dst_short_id": "DS-01", "type": "WRITES"}],
    )
    assert "flowchart LR" in mmd
    assert "MOD_01" in mmd
    assert "WRITES" in mmd


@pytest.mark.asyncio
async def test_collect_project_vault_state_queries_shared_conversations_only():
    from src.kc.modules.vault.exporter import collect_project_vault_state

    executed_sql: list[str] = []

    class _FakeMappings:
        def __init__(self, rows):
            self._rows = rows

        def first(self):
            return self._rows[0] if self._rows else None

        def all(self):
            return self._rows

    class _FakeExec:
        def __init__(self, rows):
            self._rows = rows

        def mappings(self):
            return _FakeMappings(self._rows)

    class _FakeSession:
        async def execute(self, stmt, params=None):
            sql = str(stmt)
            executed_sql.append(sql)
            if "FROM projects" in sql:
                return _FakeExec([{"project_uuid": "p1", "name": "Demo", "description": "Desc"}])
            return _FakeExec([])

    state = await collect_project_vault_state(
        _FakeSession(),  # type: ignore[arg-type]
        "p1",
        include_research=True,
        include_conversations=True,
    )
    assert state.name == "Demo"
    convo_queries = [s for s in executed_sql if "FROM conversations" in s]
    assert len(convo_queries) == 1
    assert "visibility = 'shared'" in convo_queries[0]
    assert "deleted_at IS NULL" in convo_queries[0]


@pytest.mark.asyncio
async def test_ai_synthesis_generates_implementation_brief_and_custom_agents_md():
    from langchain_core.messages import AIMessage

    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        render_deterministic_vault,
        synthesize_ai_vault_files,
    )
    from tests.unit.fakes import ScriptedChatModel

    state = VaultProjectState(
        project_uuid="11111111-1111-1111-1111-111111111111",
        name="Orbit Engine",
        description="Event-driven indexing service.",
        nodes=[
            {
                "node_uuid": "n1",
                "type": "Decision",
                "layer": "Why",
                "role": "Decision",
                "name": "Use PostgreSQL",
                "status": "agreed",
                "summary": "Store canonical graph and chunks in Postgres.",
                "text": "Transactional guarantees.",
                "aliases": [],
                "evidence": [],
            },
            {
                "node_uuid": "n3",
                "type": "Module",
                "layer": "What",
                "role": "Structure",
                "name": "Indexer Worker",
                "status": "agreed",
                "summary": "Parses and embeds uploaded documents.",
                "text": "",
                "aliases": [],
                "evidence": [],
            },
        ],
        edges=[],
        documents=[{"doc_uuid": "d1", "filename": "arch.pdf", "doc_kind": "architecture", "page_count": 4, "description": "System design."}],
        diagrams=[],
        artifacts=[],
        research_reports=[],
        shared_conversations=[],
    )
    analytics = {"lint": {"total_findings": 0, "findings": []}, "structure": {}}
    base_files, _ = render_deterministic_vault(state, analytics, include_ai_synthesis=True)
    stages: list[str] = []

    scripted = ScriptedChatModel(
        responses=[
            AIMessage(content="# Implementation Brief\n\nBuild Orbit Engine on Postgres (`DEC-01`).\n\n## Phased Checklist\n- [ ] Stand up `MOD-01`"),
            AIMessage(content="# AGENTS.md — Orbit Engine\n\nRead `IMPLEMENTATION_BRIEF.md` first, then `graph/why/decisions.md`."),
        ]
    )

    async def on_stage(st: str) -> None:
        stages.append(st)

    updated_files, ai_meta, warnings = await synthesize_ai_vault_files(
        base_files,
        state,
        analytics,
        session=None,
        user_uuid="u1",
        mode="byok",
        model=scripted,
        on_stage=on_stage,
    )

    assert stages == ["synthesizing_brief", "synthesizing_agents_md"]
    assert warnings == []
    assert ai_meta["implementation_brief"] is True
    assert ai_meta["custom_agents_md"] is True
    assert "IMPLEMENTATION_BRIEF.md" in updated_files
    assert "Build Orbit Engine on Postgres" in updated_files["IMPLEMENTATION_BRIEF.md"]
    assert "# AGENTS.md — Orbit Engine" in updated_files["AGENTS.md"]
    assert "IMPLEMENTATION_BRIEF.md" in updated_files["INDEX.md"]
    manifest = VaultManifestV1.model_validate_json(updated_files["vault.json"])
    assert manifest.ai_synthesized["custom_agents_md"] is True
    assert manifest.ai_synthesized["implementation_brief"] is True


@pytest.mark.asyncio
async def test_ai_synthesis_falls_back_gracefully_with_warnings_on_llm_error():
    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        render_deterministic_vault,
        synthesize_ai_vault_files,
    )
    from tests.unit.fakes import ScriptedChatModel

    state = VaultProjectState(
        project_uuid="11111111-1111-1111-1111-111111111111",
        name="Orbit Engine",
        description="Event-driven indexing service.",
        nodes=[],
        edges=[],
        documents=[],
        diagrams=[],
        artifacts=[],
        research_reports=[],
        shared_conversations=[],
    )
    analytics = {"lint": {"total_findings": 0, "findings": []}, "structure": {}}
    base_files, _ = render_deterministic_vault(state, analytics, include_ai_synthesis=True)
    deterministic_agents = base_files["AGENTS.md"]

    broken = ScriptedChatModel(
        responses=[
            RuntimeError("Upstream 503 overloaded"),
            RuntimeError("Upstream 503 overloaded"),
        ]
    )

    updated_files, ai_meta, warnings = await synthesize_ai_vault_files(
        base_files,
        state,
        analytics,
        session=None,
        user_uuid="u1",
        mode="byok",
        model=broken,
    )

    assert ai_meta["implementation_brief"] is False
    assert ai_meta["custom_agents_md"] is False
    assert updated_files["AGENTS.md"] == deterministic_agents
    assert "IMPLEMENTATION_BRIEF.md" not in updated_files
    assert len(warnings) == 2


@pytest.mark.asyncio
async def test_ai_synthesis_refunds_managed_quota_when_cancelled():
    from unittest.mock import AsyncMock

    from src.kc.modules.ingestion.parsers.parse import JobCancelledError
    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        render_deterministic_vault,
        synthesize_ai_vault_files,
    )
    from tests.unit.fakes import ScriptedChatModel

    state = VaultProjectState(
        project_uuid="11111111-1111-1111-1111-111111111111",
        name="Orbit Engine",
        description="",
    )
    analytics = {"lint": {"total_findings": 0, "findings": []}, "structure": {}}
    base_files, _ = render_deterministic_vault(state, analytics, include_ai_synthesis=True)

    async def cancel_immediately() -> None:
        raise JobCancelledError("Cancelled by user")

    class _DummySession:
        async def commit(self):
            return None

    with (
        patch("src.kc.modules.vault.exporter.check_and_consume_quota", new=AsyncMock(return_value="quota-ev-1")),
        patch("src.kc.modules.vault.exporter.refund_usage_event", new=AsyncMock()) as refund_mock,
    ):
        with pytest.raises(JobCancelledError):
            await synthesize_ai_vault_files(
                base_files,
                state,
                analytics,
                session=_DummySession(),  # type: ignore[arg-type]
                user_uuid="u1",
                mode="managed",
                model=ScriptedChatModel(responses=[]),
                check_cancel=cancel_immediately,
            )
        assert refund_mock.await_count == 2
