from __future__ import annotations

from unittest.mock import patch

import pytest

from src.kc.core import storage
from src.kc.modules.graph.gateway import (
    ALLOWED_EDGE_TYPES,
    ALLOWED_NODE_TYPES,
    ALLOWED_STATUSES,
)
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


def test_vault_export_routes_prompt_enqueue_status_download_and_secret_hygiene(monkeypatch):
    import uuid

    from fastapi.testclient import TestClient

    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session
    from src.kc.modules.usage import budget

    project_id = str(uuid.uuid4())
    job_id = str(uuid.uuid4())
    captured_payloads: list[dict] = []

    class _FakeRowMappings:
        def __init__(self, row):
            self._row = row

        def first(self):
            return self._row

    class _FakeResult:
        def __init__(self, row):
            self._row = row

        def mappings(self):
            return _FakeRowMappings(self._row)

    state: dict = {
        "role": "view",
        "job_row": {
            "job_id": job_id,
            "project_uuid": project_id,
            "type": "vault_export",
            "status": "succeeded",
            "stage": "ready",
            "error": None,
            "payload": {
                "include_ai_synthesis": True,
                "result": {
                    "filename": "orbit-vault-20261217.zip",
                    "storage_path": f"exports/{project_id}/{job_id}/orbit-vault-20261217.zip",
                    "size_bytes": 1234,
                    "file_count": 6,
                    "ai_synthesized": {"implementation_brief": True, "custom_agents_md": True, "model": "test"},
                    "stats": {"node_count": 2},
                    "warnings": [],
                },
            },
            "created_at": None,
            "started_at": None,
            "finished_at": None,
        },
    }

    class _FakeSession:
        async def execute(self, stmt, params=None):
            if params and str(params.get("p")) != project_id:
                return _FakeResult(None)
            return _FakeResult(state["job_row"])

        async def commit(self):
            return None

        async def rollback(self):
            return None

    async def fake_member(_session, *, project_uuid, user_uuid, require_write=False):
        if require_write and state["role"] == "view":
            raise main.HTTPException(403, "Write permission required")
        return state["role"]

    async def fake_enqueue(_session, *, project_uuid, user_uuid, job_type, payload, **_kw):
        captured_payloads.append(dict(payload))
        return job_id

    async def fake_download(path: str) -> bytes:
        assert path == f"exports/{project_id}/{job_id}/orbit-vault-20261217.zip"
        return b"PK\x03\x04fakezip"

    async def fake_consume(*_args, **_kwargs):
        return None

    async def override_user():
        return {"user_uuid": str(uuid.uuid4())}

    async def override_session():
        yield _FakeSession()

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "enqueue_job", fake_enqueue)
    monkeypatch.setattr(main, "launch_detached_vault_export_job", lambda **_kw: None)
    monkeypatch.setattr(main, "download_file", fake_download)
    monkeypatch.setattr(budget, "consume_global_resource", fake_consume)
    monkeypatch.setattr(main, "consume_global_resource", fake_consume)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_session
    try:
        client = TestClient(main.app)

        # 1. Preset generator prompt
        prompt_res = client.get("/vault/generator-prompt")
        assert prompt_res.status_code == 200
        body = prompt_res.json()
        assert body["schema"] == "kc.vault.v1"
        assert "AGENTS.md" in body["prompt"]

        # 2a. Viewer is blocked from AI-synthesized Vault export (403), allowed on deterministic export (202)
        viewer_ai_res = client.post(
            f"/projects/{project_id}/exports/vault",
            json={"include_ai_synthesis": True, "mode": "byok"},
            headers={"X-LLM-Api-Key": "sk-or-super-secret-byok-key-999"},
        )
        assert viewer_ai_res.status_code == 403

        viewer_det_res = client.post(
            f"/projects/{project_id}/exports/vault",
            json={"include_ai_synthesis": False},
        )
        assert viewer_det_res.status_code == 202
        captured_payloads.clear()

        # 2b. Editor can enqueue AI-synthesized export with BYOK key (secret NEVER in jobs.payload)
        state["role"] = "edit"
        start_res = client.post(
            f"/projects/{project_id}/exports/vault",
            json={"include_ai_synthesis": True, "mode": "byok"},
            headers={"X-LLM-Api-Key": "sk-or-super-secret-byok-key-999"},
        )
        assert start_res.status_code == 202
        assert start_res.json()["job_id"] == job_id
        assert len(captured_payloads) == 1
        assert "sk-or-super-secret-byok-key-999" not in str(captured_payloads[0])
        state["role"] = "view"

        # 3. Status endpoint hides storage_path
        st_res = client.get(f"/projects/{project_id}/exports/vault/{job_id}")
        assert st_res.status_code == 200
        st_json = st_res.json()
        assert st_json["progress"] == 100
        assert st_json["result"]["filename"] == "orbit-vault-20261217.zip"
        assert "storage_path" not in st_json["result"]

        # 4. Download returns zip; wrong project returns 404
        dl_res = client.get(f"/projects/{project_id}/exports/vault/{job_id}/download")
        assert dl_res.status_code == 200
        assert dl_res.headers["content-type"] == "application/zip"
        assert 'filename="orbit-vault-20261217.zip"' in dl_res.headers["content-disposition"]
        assert dl_res.content == b"PK\x03\x04fakezip"

        other_proj = str(uuid.uuid4())
        assert client.get(f"/projects/{other_proj}/exports/vault/{job_id}/download").status_code == 404
    finally:
        main.app.dependency_overrides.clear()


def test_render_vault_consumes_real_analytics_issues_detail_and_top_nodes_keys():
    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        render_deterministic_vault,
    )

    state = VaultProjectState(
        project_uuid="p1",
        name="Orbit",
        nodes=[
            {
                "node_uuid": "n3",
                "type": "Module",
                "layer": "What",
                "role": "Structure",
                "name": "Indexer Worker",
                "status": "agreed",
                "summary": "Indexes docs.",
                "text": "",
                "aliases": [],
                "evidence": [],
            }
        ],
    )
    real_analytics = {
        "lint": {
            "issues": [
                {
                    "rule": "unjustified_decision",
                    "severity": "high",
                    "detail": "Decision lacks JUSTIFIES edge.",
                }
            ],
            "summary": {"total": 1, "total_issues": 1},
        },
        "structure": {
            "top_nodes": [
                {
                    "node_uuid": "n3",
                    "pagerank": 0.612,
                    "node": {"name": "Indexer Worker"},
                }
            ],
            "clusters": [],
        },
    }
    files, meta = render_deterministic_vault(state, real_analytics)
    assert meta["lint_issue_count"] == 1
    assert "Decision lacks JUSTIFIES edge." in files["graph/lint.md"]
    assert "MOD-01 Indexer Worker" in files["graph/summary.md"]
    assert "0.612" in files["graph/summary.md"]


@pytest.mark.asyncio
async def test_collect_project_vault_state_restricts_research_runs_to_shared_conversations():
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
                return _FakeExec([{"project_uuid": "p1", "name": "Demo", "description": ""}])
            return _FakeExec([])

    await collect_project_vault_state(_FakeSession(), "p1", include_research=True, include_conversations=False)  # type: ignore[arg-type]
    rr_queries = [s for s in executed_sql if "FROM research_runs" in s]
    assert len(rr_queries) == 1
    assert "JOIN conversations" in rr_queries[0]
    assert "visibility = 'shared'" in rr_queries[0]


@pytest.mark.asyncio
async def test_detached_vault_export_failure_marks_job_failed_terminally_not_queued():
    from unittest.mock import AsyncMock

    from src.kc.modules.vault import jobs as vault_jobs

    with (
        patch.object(vault_jobs, "_execute_vault_export", side_effect=RuntimeError("boom")),
        patch.object(vault_jobs, "mark_failed_terminal", new=AsyncMock()) as term_fail,
    ):
        task = vault_jobs.launch_detached_vault_export_job(
            job_id="j-fail-1",
            project_uuid="p1",
            user_uuid="u1",
            mode="byok",
            byok_api_key="sk-or-test",
        )
        await task
        term_fail.assert_awaited_once()


def test_serialize_job_row_strips_internal_storage_path():
    from src.kc.modules.ingestion.parsers.parse import _serialize_job_row

    row = {
        "job_id": "j1",
        "project_uuid": "p1",
        "doc_uuid": None,
        "type": "vault_import",
        "status": "succeeded",
        "stage": "ready",
        "cancel_requested": False,
        "attempts": 1,
        "max_attempts": 3,
        "error": None,
        "payload": {
            "storage_path": "imports/p1/u1/upload.zip",
            "filename": "vault.zip",
            "result": {
                "storage_path": "exports/p1/j1/out.zip",
                "files_ingested": 3,
            },
        },
        "created_at": None,
        "started_at": None,
        "finished_at": None,
    }
    serialized = _serialize_job_row(row)
    assert serialized["payload"] is not None
    assert "storage_path" not in serialized["payload"]
    assert "storage_path" not in serialized["payload"]["result"]
    assert serialized["payload"]["result"]["files_ingested"] == 3


@pytest.mark.asyncio
async def test_ai_synthesis_times_out_stalled_llm_and_falls_back_cleanly(monkeypatch):
    import asyncio

    from src.kc.modules.vault import exporter as vault_exporter
    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        render_deterministic_vault,
        synthesize_ai_vault_files,
    )
    from tests.unit.fakes import ScriptedChatModel

    monkeypatch.setattr(vault_exporter, "VAULT_LLM_CALL_TIMEOUT_SECONDS", 0.05)

    class HangingModel(ScriptedChatModel):
        async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
            await asyncio.sleep(5)
            raise AssertionError("Should have timed out")

    state = VaultProjectState(project_uuid="p1", name="Orbit", description="Desc")
    analytics = {"lint": {"issues": []}, "structure": {}}
    base_files, _ = render_deterministic_vault(state, analytics, include_ai_synthesis=True)
    deterministic_agents = base_files["AGENTS.md"]

    updated_files, ai_meta, warnings = await synthesize_ai_vault_files(
        base_files,
        state,
        analytics,
        session=None,
        user_uuid="u1",
        mode="byok",
        model=HangingModel(responses=[]),
    )

    assert ai_meta["implementation_brief"] is False
    assert ai_meta["custom_agents_md"] is False
    assert updated_files["AGENTS.md"] == deterministic_agents
    assert len(warnings) == 2
    assert any("timed out" in w.lower() for w in warnings)


@pytest.mark.asyncio
async def test_ai_synthesis_continues_truncated_length_response_and_strips_wrappers():
    import json

    from langchain_core.messages import AIMessage

    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        render_deterministic_vault,
        synthesize_ai_vault_files,
    )
    from tests.unit.fakes import ScriptedChatModel

    state = VaultProjectState(
        project_uuid="11111111-1111-1111-1111-111111111111",
        name="Habit Tracker",
        description="Team habit & reading tracker.",
    )
    analytics = {"lint": {"issues": []}, "structure": {}}
    base_files, _ = render_deterministic_vault(state, analytics, include_ai_synthesis=True)

    scripted = ScriptedChatModel(
        responses=[
            AIMessage(
                content=(
                    "# Implementation Brief — Habit Tracker\n\n"
                    "## Phased Implementation Checklist\n"
                    "- [ ] **T3-5.** Implement **Streak Board** (MOD-30):"
                ),
                response_metadata={"finish_reason": "length"},
            ),
            AIMessage(
                content=(
                    " display weekly team streaks.\n\n"
                    "### Phase 4: Verification\n"
                    "- [ ] Verify end-to-end streak resets."
                ),
                response_metadata={"finish_reason": "stop"},
            ),
            AIMessage(
                content=(
                    "```markdown\n"
                    "---\nschema: kc.vault.v1\n---\n\n"
                    "# AGENTS.md — Habit Tracker\n\n"
                    "Read `IMPLEMENTATION_BRIEF.md` first.\n"
                    "```"
                ),
                response_metadata={"finish_reason": "stop"},
            ),
        ]
    )

    updated_files, ai_meta, warnings = await synthesize_ai_vault_files(
        base_files,
        state,
        analytics,
        session=None,
        user_uuid="u1",
        mode="byok",
        model=scripted,
    )

    assert warnings == []
    assert ai_meta["implementation_brief"] is True
    assert ai_meta["custom_agents_md"] is True
    brief = updated_files["IMPLEMENTATION_BRIEF.md"]
    assert "Implement **Streak Board** (MOD-30): display weekly team streaks." in brief
    assert "### Phase 4: Verification" in brief
    assert "Verify end-to-end streak resets." in brief

    agents = updated_files["AGENTS.md"]
    assert agents.count("\n---\n") == 1
    assert "```markdown" not in agents
    assert "# AGENTS.md — Habit Tracker" in agents

    manifest = json.loads(updated_files["vault.json"])
    index_entry = next(f for f in manifest["files"] if f["path"] == "INDEX.md")
    assert index_entry["bytes"] == len(updated_files["INDEX.md"].encode("utf-8"))


@pytest.mark.asyncio
async def test_ai_synthesis_warns_when_output_remains_truncated_after_continuations():
    from langchain_core.messages import AIMessage

    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        render_deterministic_vault,
        synthesize_ai_vault_files,
    )
    from tests.unit.fakes import ScriptedChatModel

    state = VaultProjectState(project_uuid="p1", name="Orbit", description="Desc")
    analytics = {"lint": {"issues": []}, "structure": {}}
    base_files, _ = render_deterministic_vault(state, analytics, include_ai_synthesis=True)

    scripted = ScriptedChatModel(
        responses=[
            AIMessage(content="# Brief Part 1", response_metadata={"finish_reason": "length"}),
            AIMessage(content=" Part 2", response_metadata={"finish_reason": "length"}),
            AIMessage(content=" Part 3", response_metadata={"finish_reason": "length"}),
            AIMessage(content="# AGENTS.md — Orbit\nComplete.", response_metadata={"finish_reason": "stop"}),
        ]
    )

    updated_files, ai_meta, warnings = await synthesize_ai_vault_files(
        base_files,
        state,
        analytics,
        session=None,
        user_uuid="u1",
        mode="byok",
        model=scripted,
    )

    assert ai_meta["implementation_brief"] is True
    assert "Part 3" in updated_files["IMPLEMENTATION_BRIEF.md"]
    assert any("token limit" in w.lower() or "truncated" in w.lower() for w in warnings)


def test_brief_synthesis_context_does_not_starve_canvas_or_external_entities():
    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        _build_brief_synthesis_context,
    )

    state = VaultProjectState(project_uuid="p1", name="Habit Tracker", description="Desc")
    huge_modules = "# Modules\n\n" + ("\n".join(f"### MOD-{i:02d} — Module {i}\n" + ("x" * 600) for i in range(1, 45)))
    files = {
        "INDEX.md": "# Index\n",
        "PROJECT_SUMMARY.md": "# Project Summary\nKey product goal: weekly accountability.",
        "canvas/discovery-dossier.md": "# Discovery Dossier\nBudget constraint: $0 free tiers.",
        "graph/summary.md": "# Summary\n",
        "graph/lint.md": "# Lint\n",
        "graph/what/modules.md": huge_modules,
        "graph/what/external-entities.md": "# External Entities\n### EXT-01 — Resend Email API\n",
        "canvas/inception-architecture.md": "# Architecture\nNext.js + Supabase + Yjs CRDT",
        "artifacts/prd.md": "# PRD\nCore MVP scope.",
    }

    ctx = _build_brief_synthesis_context(files, state)
    assert "Key product goal: weekly accountability." in ctx
    assert "Budget constraint: $0 free tiers." in ctx
    assert "EXT-01 — Resend Email API" in ctx
    assert "Next.js + Supabase + Yjs CRDT" in ctx
    assert "Core MVP scope." in ctx


def test_render_vault_includes_dossier_project_summary_swimlanes_and_full_agent_turns():
    from src.kc.modules.vault.exporter import (
        VaultProjectState,
        render_deterministic_vault,
    )

    long_assistant_reply = (
        "Here is the complete architecture breakdown.\n\n"
        + ("Detailed explanation paragraph about Bayesian Knowledge Tracing and mastery updates. " * 45)
        + "FINAL_SENTENCE_MUST_NOT_BE_CUT_OFF."
    )
    assert len(long_assistant_reply) > 3500

    state = VaultProjectState(
        project_uuid="p1",
        name="Habit Tracker",
        description="Team habit tracker.",
        summary_md="Persisted executive summary of the Habit Tracker project.",
        canvas_session={
            "session_uuid": "s1",
            "phase": "inception",
            "state": {
                "dossier": {
                    "original_user_prompt": "Build a team habit and reading tracker",
                    "vision": "Weekly accountability streaks for small squads.",
                    "walking_skeleton_summary": "Join via code -> daily check-in -> weekly reset.",
                    "personas": [{"id": "member", "name": "Squad Member", "goal": "Stay consistent", "pain_point": "Losing motivation"}],
                    "stories": [
                        {
                            "id": "s_join",
                            "epic": "Onboarding",
                            "title": "Join team via invite code",
                            "description": "Enter an invite code to join a squad.",
                            "priority": "mvp_now",
                            "status": "agreed",
                            "acceptance_criteria": ["Valid code adds member to squad"],
                        }
                    ],
                    "constraints_notes": ["$0 monthly budget — free tiers only"],
                    "open_gaps": [{"id": "g1", "dimension": "stack_and_hosting", "question_intent": "FCM vs OneSignal?", "priority": "high"}],
                    "dimensions": {"problem_and_personas": "agreed", "stack_and_hosting": "partial"},
                    "pivots": [],
                },
                "features": [{"id": "s_join", "title": "Join team via invite code", "status": "agreed", "description": "Invite onboarding."}],
                "cards": [
                    {
                        "kind": "tradeoff",
                        "title": "Hosting & Database Platform",
                        "status": "adopted",
                        "summary": "Platform choice for v1.",
                        "chosen_option_id": "vercel_supabase",
                        "tradeoff_options": [
                            {"id": "vercel_supabase", "name": "Vercel + Supabase", "cost_tier": "$0-50/mo", "recommended": True, "pros": ["Zero-ops"], "cons": ["Lock-in"]},
                        ],
                    }
                ],
            },
        },
        canvas_boards=[
            {
                "board_uuid": "b1",
                "phase": "inception",
                "title": "Architecture",
                "diagram_kind": "flowchart",
                "frames": [{"id": "f_client", "label": "1. Client & Auth"}],
                "nodes": [{"id": "web_app", "label": "Web App", "kind": "module", "group_id": "f_client", "description": "Next.js frontend"}],
                "edges": [],
                "mermaid": "",
                "element_count": 1,
            }
        ],
        shared_conversations=[
            {
                "convo_uuid": "c1",
                "title": "Architecture Discussion",
                "summary": "",
                "recent_turns": [
                    {"type": "human", "content": "Explain the full architecture."},
                    {"type": "ai", "content": long_assistant_reply},
                ],
            }
        ],
    )
    files, meta = render_deterministic_vault(
        state,
        {"lint": {"issues": []}, "structure": {}},
        include_conversations=True,
    )

    assert "PROJECT_SUMMARY.md" in files
    assert "Persisted executive summary of the Habit Tracker project." in files["PROJECT_SUMMARY.md"]

    assert "canvas/discovery-dossier.md" in files
    dossier_md = files["canvas/discovery-dossier.md"]
    assert "Weekly accountability streaks for small squads." in dossier_md
    assert "Squad Member" in dossier_md
    assert "Join team via invite code" in dossier_md
    assert "Valid code adds member to squad" in dossier_md
    assert "$0 monthly budget — free tiers only" in dossier_md
    assert "FCM vs OneSignal?" in dossier_md
    assert "Hosting & Database Platform" in dossier_md
    assert "Vercel + Supabase" in dossier_md

    board_md = files["canvas/inception-architecture.md"]
    assert "1. Client & Auth" in board_md
    assert "```mermaid" in board_md

    convo_md = files["conversations/architecture-discussion.md"]
    assert "FINAL_SENTENCE_MUST_NOT_BE_CUT_OFF." in convo_md
    assert meta["canvas_board_count"] == 1


@pytest.mark.asyncio
async def test_collect_project_vault_state_collects_summary_and_canvas_session():
    from src.kc.modules.vault.exporter import collect_project_vault_state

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
            if "FROM projects" in sql:
                return _FakeExec([{"project_uuid": "p1", "name": "Demo", "description": "Desc", "summary_md": "Summary text"}])
            if "FROM canvas_sessions" in sql:
                return _FakeExec([{"session_uuid": "s1", "phase": "inception", "state_json": {"dossier": {"vision": "Great app"}}}])
            return _FakeExec([])

    state = await collect_project_vault_state(_FakeSession(), "p1")  # type: ignore[arg-type]
    assert state.summary_md == "Summary text"
    assert state.canvas_session is not None
    assert state.canvas_session["state"]["dossier"]["vision"] == "Great app"
