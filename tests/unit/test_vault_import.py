from __future__ import annotations

import hashlib
import io
import zipfile
from collections.abc import Mapping
from unittest.mock import AsyncMock, patch

import pytest

from src.kc.modules.vault.exporter import (
    VaultProjectState,
    package_vault_zip,
    render_deterministic_vault,
)
from src.kc.modules.vault.importer import (
    VaultArchiveError,
    import_project_vault,
    parse_structured_graph_markdown,
    validate_and_read_vault_zip,
)
from src.kc.modules.vault.schema import MAX_VAULT_MD_FILES, MAX_VAULT_UNCOMPRESSED_BYTES


def _make_zip(entries: Mapping[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, body in entries.items():
            zf.writestr(name, body.encode("utf-8") if isinstance(body, str) else body)
    return buf.getvalue()


def test_validate_rejects_non_zip_zip_slip_and_too_many_files():
    with pytest.raises(VaultArchiveError, match="valid ZIP"):
        validate_and_read_vault_zip(b"not a zip at all")

    with pytest.raises(VaultArchiveError, match="Unsafe path"):
        validate_and_read_vault_zip(_make_zip({"../escape.md": "# bad"}))

    with pytest.raises(VaultArchiveError, match="Unsafe path"):
        validate_and_read_vault_zip(_make_zip({"/etc/passwd.md": "# bad"}))

    many = {f"vault/doc-{i}.md": f"# Doc {i}" for i in range(MAX_VAULT_MD_FILES + 1)}
    with pytest.raises(VaultArchiveError, match="maximum"):
        validate_and_read_vault_zip(_make_zip(many))


def test_validate_rejects_zip_bomb_over_uncompressed_limit():
    huge = _make_zip({"vault/big.md": "A" * (MAX_VAULT_UNCOMPRESSED_BYTES + 1024)})
    with pytest.raises(VaultArchiveError, match="uncompressed"):
        validate_and_read_vault_zip(huge)


def test_validate_strips_common_wrapper_and_detects_kc_vault_v1():
    state = VaultProjectState(
        project_uuid="p1",
        name="Alpha",
        description="Test project",
        nodes=[
            {
                "node_uuid": "n1",
                "type": "Decision",
                "layer": "Why",
                "role": "Decision",
                "name": "Use FastAPI",
                "status": "agreed",
                "summary": "Fast API.",
                "text": "",
                "aliases": [],
                "evidence": [],
            },
        ],
        edges=[],
        documents=[],
        diagrams=[],
        artifacts=[
            {"artifact_uuid": "a1", "type": "adr", "title": "ADR-1", "status": "final", "version": 1, "content": "# ADR-1\nFastAPI."},
        ],
        research_reports=[],
        shared_conversations=[],
    )
    files, _ = render_deterministic_vault(state, {"lint": {"total_findings": 0, "findings": []}, "structure": {}})
    raw = package_vault_zip("alpha-vault", files)
    parsed = validate_and_read_vault_zip(raw)
    assert parsed.vault_kind == "kc_vault_v1"
    assert parsed.manifest is not None
    assert "AGENTS.md" in parsed.markdown_files
    assert "artifacts/adr-1.md" in parsed.markdown_files


def test_validate_detects_external_markdown_vault_and_parses_structured_nodes():
    raw = _make_zip(
        {
            "claude-vault/AGENTS.md": "# AGENTS\nRead architecture first.",
            "claude-vault/graph/why/decisions.md": (
                "# Decisions\n\n## Active\n\n### DEC-01 — Adopt Redis Cache\n"
                "- **Status:** `agreed`\n- **Summary:** Cache hot queries in Redis.\n\nReduces p99 latency.\n"
            ),
            "claude-vault/__MACOSX/._AGENTS.md": b"\x00\xff",
        }
    )
    parsed = validate_and_read_vault_zip(raw)
    assert parsed.vault_kind == "markdown_vault"
    assert parsed.manifest is None
    assert set(parsed.markdown_files.keys()) == {"AGENTS.md", "graph/why/decisions.md"}

    nodes = parse_structured_graph_markdown("graph/why/decisions.md", parsed.markdown_files["graph/why/decisions.md"])
    assert len(nodes) == 1
    assert nodes[0].name == "Adopt Redis Cache"
    assert nodes[0].type == "Decision"
    assert nodes[0].status == "agreed"
    assert "Cache hot queries" in nodes[0].summary


@pytest.mark.asyncio
async def test_kc_vault_roundtrip_import_is_idempotent_on_reimport():
    state = VaultProjectState(
        project_uuid="p-src",
        name="Alpha",
        description="Desc",
        nodes=[
            {"node_uuid": "n1", "type": "Decision", "layer": "Why", "role": "Decision", "name": "Use FastAPI", "status": "agreed", "summary": "Fast.", "text": "", "aliases": [], "evidence": []},
            {"node_uuid": "n2", "type": "Module", "layer": "What", "role": "Structure", "name": "API Server", "status": "agreed", "summary": "Serves HTTP.", "text": "", "aliases": [], "evidence": []},
        ],
        edges=[
            {"edge_uuid": "e1", "src_node": "n2", "dst_node": "n1", "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
        ],
        documents=[],
        diagrams=[],
        artifacts=[
            {"artifact_uuid": "a1", "type": "adr", "title": "ADR-1", "status": "final", "version": 1, "content": "# ADR-1\nFastAPI."},
        ],
        research_reports=[],
        shared_conversations=[],
    )
    files, _ = render_deterministic_vault(state, {"lint": {"total_findings": 0, "findings": []}, "structure": {}})
    raw_zip = package_vault_zip("alpha-vault", files)

    seen_hashes: set[str] = set()
    seen_artifacts: set[tuple[str, str]] = set()
    merged_nodes: list[str] = []
    merged_edges: list[tuple[str, str, str]] = []

    async def fake_ingest_doc(_session, *, project_uuid, user_uuid, rel_path, content):
        h = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if h in seen_hashes:
            return None, [], True
        seen_hashes.add(h)
        return f"doc-{len(seen_hashes)}", [{"chunk_id": f"c-{len(seen_hashes)}", "text": content[:200]}], False

    async def fake_restore_artifact(_session, *, project_uuid, user_uuid, title, artifact_type, status, content):
        key = (title, content)
        if key in seen_artifacts:
            return False
        seen_artifacts.add(key)
        return True

    async def fake_merge_node(**kwargs):
        merged_nodes.append(kwargs["name"])
        return {"node_uuid": f"u-{kwargs['name']}", "action": "created"}

    async def fake_create_edge(**kwargs):
        merged_edges.append((kwargs["src_node"], kwargs["dst_node"], kwargs["edge_type"]))
        return {"edge_uuid": "e-new"}

    with (
        patch("src.kc.modules.vault.importer._ingest_vault_markdown_doc", side_effect=fake_ingest_doc),
        patch("src.kc.modules.vault.importer._restore_vault_artifact", side_effect=fake_restore_artifact),
        patch("src.kc.modules.vault.importer.create_or_merge_node", side_effect=fake_merge_node),
        patch("src.kc.modules.vault.importer.create_edge", side_effect=fake_create_edge),
        patch("src.kc.modules.vault.importer.sync_project_to_aura", new_callable=AsyncMock),
        patch("src.kc.modules.vault.importer.invalidate_allowed_nodes_cache"),
    ):
        first = await import_project_vault(None, project_uuid="p-dst", user_uuid="u1", zip_bytes=raw_zip)  # type: ignore[arg-type]
        second = await import_project_vault(None, project_uuid="p-dst", user_uuid="u1", zip_bytes=raw_zip)  # type: ignore[arg-type]

    assert first["vault_kind"] == "kc_vault_v1"
    assert first["files_ingested"] > 0
    assert first["files_skipped"] == 0
    assert first["nodes_merged"] == 2
    assert first["edges_merged"] == 1
    assert first["artifacts_restored"] == 1

    assert second["files_ingested"] == 0
    assert second["files_skipped"] == first["files_ingested"]
    assert second["artifacts_restored"] == 0


def test_vault_import_routes_enforce_write_rbac_zip_validation_and_status(monkeypatch):
    import uuid

    from fastapi.testclient import TestClient

    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session
    from src.kc.modules.usage import budget

    project_id = str(uuid.uuid4())
    job_id = str(uuid.uuid4())
    state: dict = {"role": "view", "uploaded_paths": []}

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

    class _FakeSession:
        async def execute(self, stmt, params=None):
            return _FakeResult(
                {
                    "job_id": job_id,
                    "project_uuid": project_id,
                    "type": "vault_import",
                    "status": "succeeded",
                    "stage": "ready",
                    "error": None,
                    "payload": {
                        "storage_path": f"imports/{project_id}/u1/upload.zip",
                        "result": {
                            "vault_kind": "kc_vault_v1",
                            "files_ingested": 5,
                            "files_skipped": 0,
                            "nodes_merged": 4,
                            "edges_merged": 3,
                            "artifacts_restored": 1,
                            "warnings": [],
                        },
                    },
                    "created_at": None,
                    "started_at": None,
                    "finished_at": None,
                }
            )

        async def commit(self):
            return None

        async def rollback(self):
            return None

    async def fake_member(_session, *, project_uuid, user_uuid, require_write=False):
        if require_write and state["role"] == "view":
            raise main.HTTPException(403, "Write permission required")
        return state["role"]

    async def fake_upload_bytes(data: bytes, content_type: str, path: str) -> None:
        state["uploaded_paths"].append(path)

    async def fake_enqueue(_session, *, project_uuid, user_uuid, job_type, payload, **_kw):
        assert job_type == "vault_import"
        return job_id

    async def fake_consume(*_args, **_kwargs):
        return None

    async def override_user():
        return {"user_uuid": str(uuid.uuid4())}

    async def override_session():
        yield _FakeSession()

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "upload_bytes", fake_upload_bytes)
    monkeypatch.setattr(main, "enqueue_job", fake_enqueue)
    monkeypatch.setattr(main, "launch_detached_vault_import_job", lambda **_kw: None)
    monkeypatch.setattr(budget, "consume_global_resource", fake_consume)
    monkeypatch.setattr(main, "consume_global_resource", fake_consume)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_session
    try:
        client = TestClient(main.app)
        valid_zip = _make_zip({"vault/AGENTS.md": "# Guide"})

        # Viewer gets 403
        r_view = client.post(
            f"/projects/{project_id}/imports/vault",
            files={"file": ("vault.zip", valid_zip, "application/zip")},
        )
        assert r_view.status_code == 403

        # Editor uploading non-zip gets 400
        state["role"] = "edit"
        r_bad = client.post(
            f"/projects/{project_id}/imports/vault",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        assert r_bad.status_code == 400

        # Editor uploading valid zip gets 202
        r_ok = client.post(
            f"/projects/{project_id}/imports/vault",
            files={"file": ("vault.zip", valid_zip, "application/zip")},
        )
        assert r_ok.status_code == 202
        assert r_ok.json()["job_id"] == job_id
        assert len(state["uploaded_paths"]) == 1

        # Status endpoint returns counts and hides storage_path
        st = client.get(f"/projects/{project_id}/imports/vault/{job_id}")
        assert st.status_code == 200
        st_json = st.json()
        assert st_json["progress"] == 100
        assert st_json["result"]["nodes_merged"] == 4
        assert "storage_path" not in st_json["result"]
    finally:
        main.app.dependency_overrides.clear()


def test_validate_zip_bomb_with_forged_zero_file_size_headers(monkeypatch):
    from src.kc.modules.vault import importer as vault_importer

    monkeypatch.setattr(vault_importer, "MAX_VAULT_UNCOMPRESSED_BYTES", 1024)
    raw = _make_zip({"vault/a.md": "A" * 700, "vault/b.md": "B" * 700})

    orig_infolist = zipfile.ZipFile.infolist

    def forged_infolist(self):
        infos = orig_infolist(self)
        for info in infos:
            info.file_size = 0  # Forged header claiming 0 bytes!
        return infos

    def fake_open(self, info, mode="r"):
        return io.BytesIO(b"A" * 700)

    monkeypatch.setattr(zipfile.ZipFile, "infolist", forged_infolist)
    monkeypatch.setattr(zipfile.ZipFile, "open", fake_open)
    with pytest.raises(VaultArchiveError, match="uncompressed"):
        validate_and_read_vault_zip(raw)


def test_question_status_and_supersedes_scope_defaults():
    from src.kc.modules.vault.schema import VaultEdgeRecord, VaultNodeRecord

    q_node = VaultNodeRecord(short_id="Q-01", type="Question", name="Which queue?", status="agreed")
    assert q_node.status == "open"

    sup_edge = VaultEdgeRecord(src_short_id="DEC-01", dst_short_id="DEC-02", type="SUPERSEDES", scope=None)
    assert sup_edge.scope == "full"


@pytest.mark.asyncio
async def test_import_calls_real_gateway_signature_and_handles_external_counts_and_byok():
    import inspect

    from src.kc.modules.graph.gateway import create_edge, create_or_merge_node

    # 1. Verify Mode A binds cleanly against the real create_or_merge_node & create_edge signatures
    state = VaultProjectState(
        project_uuid="p-src",
        name="Alpha",
        nodes=[
            {"node_uuid": "n1", "type": "Question", "layer": "Why", "role": "Question", "name": "Which DB?", "status": "open", "summary": "Pick DB.", "text": "", "aliases": [], "evidence": []},
            {"node_uuid": "n2", "type": "Decision", "layer": "Why", "role": "Decision", "name": "Use PG", "status": "agreed", "summary": "PG.", "text": "", "aliases": [], "evidence": []},
        ],
        edges=[
            {"edge_uuid": "e1", "src_node": "n2", "dst_node": "n1", "type": "RESOLVES", "kind": None, "scope": None, "aspects": []},
        ],
    )
    files, _ = render_deterministic_vault(state, {"lint": {"issues": []}, "structure": {}})
    kc_zip = package_vault_zip("alpha-vault", files)

    node_sig = inspect.signature(create_or_merge_node)
    edge_sig = inspect.signature(create_edge)

    async def strict_merge_node(*args, **kwargs):
        node_sig.bind(*args, **kwargs)
        return {"status": "duplicate_candidates", "candidates": [{"node_uuid": f"u-{kwargs['name']}"}]}

    async def strict_create_edge(*args, **kwargs):
        edge_sig.bind(*args, **kwargs)
        return {"edge_uuid": "e-1"}

    async def fake_ingest_doc(_session, *, project_uuid, user_uuid, rel_path, content):
        return "doc-1", [{"chunk_id": "c-1", "text": content[:200]}], False

    with (
        patch("src.kc.modules.vault.importer._ingest_vault_markdown_doc", side_effect=fake_ingest_doc),
        patch("src.kc.modules.vault.importer.create_or_merge_node", side_effect=strict_merge_node),
        patch("src.kc.modules.vault.importer.create_edge", side_effect=strict_create_edge),
        patch("src.kc.modules.vault.importer.sync_project_to_aura", new_callable=AsyncMock),
        patch("src.kc.modules.vault.importer.invalidate_allowed_nodes_cache"),
    ):
        res = await import_project_vault(None, project_uuid="p-dst", user_uuid="u1", zip_bytes=kc_zip)  # type: ignore[arg-type]
    assert res["nodes_merged"] == 2
    assert res["edges_merged"] == 1

    # 2. Verify Mode B reads nodes_processed/edges_processed and forwards BYOK llm
    ext_zip = _make_zip({"vault/AGENTS.md": "# Guide\nWe use FastAPI and Postgres."})
    captured_llm: list[object] = []

    async def fake_extract(**kwargs):
        captured_llm.append((kwargs.get("model"), kwargs.get("meter_managed")))
        return {"nodes_processed": 3, "edges_processed": 2}

    fake_model = object()
    with (
        patch("src.kc.modules.vault.importer._ingest_vault_markdown_doc", side_effect=fake_ingest_doc),
        patch("src.kc.modules.vault.importer.extract_and_sync_document_graph", side_effect=fake_extract),
        patch("src.kc.modules.vault.importer.chat_model_for_request", return_value=(fake_model, "byok-model")),
        patch("src.kc.modules.vault.importer.sync_project_to_aura", new_callable=AsyncMock),
        patch("src.kc.modules.vault.importer.invalidate_allowed_nodes_cache"),
    ):
        ext_res = await import_project_vault(
            None,  # type: ignore[arg-type]
            project_uuid="p-dst",
            user_uuid="u1",
            zip_bytes=ext_zip,
            mode="byok",
            byok_api_key="sk-or-test",
            model="byok-model",
        )
    assert ext_res["nodes_merged"] == 3
    assert ext_res["edges_merged"] == 2
    assert captured_llm == [(fake_model, False)]


def test_import_route_rejects_zip_slip_synchronously_with_zero_storage_or_db_writes(monkeypatch):
    import uuid

    from fastapi.testclient import TestClient

    import main
    from src.kc.core.auth import get_current_user
    from src.kc.core.db import get_session

    uploads: list[str] = []
    enqueues: list[str] = []

    async def fake_member(_session, *, project_uuid, user_uuid, require_write=False):
        return "owner"

    async def fake_upload_bytes(data, ct, path):
        uploads.append(path)

    async def fake_enqueue(*_args, **_kwargs):
        enqueues.append("called")
        return str(uuid.uuid4())

    class _FakeSession:
        async def commit(self):
            return None

        async def rollback(self):
            return None

    async def override_user():
        return {"user_uuid": str(uuid.uuid4())}

    async def override_session():
        yield _FakeSession()

    monkeypatch.setattr(main, "_ensure_member", fake_member)
    monkeypatch.setattr(main, "upload_bytes", fake_upload_bytes)
    monkeypatch.setattr(main, "enqueue_job", fake_enqueue)
    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_session
    try:
        client = TestClient(main.app)
        evil_zip = _make_zip({"../escape.md": "# evil"})
        res = client.post(
            f"/projects/{uuid.uuid4()}/imports/vault",
            files={"file": ("evil.zip", evil_zip, "application/zip")},
        )
        assert res.status_code == 400
        assert uploads == []
        assert enqueues == []
    finally:
        main.app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_ingest_vault_markdown_doc_uses_upsert_to_revive_soft_deleted_docs():
    from src.kc.modules.vault.importer import _ingest_vault_markdown_doc

    sqls: list[str] = []

    class _FakeExec:
        def first(self):
            return None

        def scalar_one(self):
            return "doc-revived-1"

    class _FakeSession:
        async def execute(self, stmt, params=None):
            sqls.append(str(stmt))
            return _FakeExec()

    with patch("src.kc.modules.vault.importer.embed_documents", new=AsyncMock(return_value=[[0.1] * 768])):
        doc_id, chunks, skipped = await _ingest_vault_markdown_doc(
            _FakeSession(),  # type: ignore[arg-type]
            project_uuid="p1",
            user_uuid="u1",
            rel_path="AGENTS.md",
            content="# Guide\nHello world.",
        )
    assert skipped is False
    assert doc_id == "doc-revived-1"
    assert len(chunks) == 1
    insert_docs = [s for s in sqls if "INSERT INTO documents" in s]
    assert len(insert_docs) == 1
    assert "ON CONFLICT (project_uuid, doc_hash) DO UPDATE" in insert_docs[0]
