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
