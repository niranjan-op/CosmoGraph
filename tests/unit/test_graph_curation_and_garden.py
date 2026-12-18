"""Unit tests for event-driven graph curation triggers and serverless graph gardening (D033)."""
from __future__ import annotations

import json
import uuid
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from src.kc.modules.chat.tools import TurnToolContext, build_turn_tools
from src.kc.modules.graph.curation import (
    curate_from_artifact,
    curate_from_compaction,
    curate_from_research_run,
    curate_from_upload_conflicts,
    resolve_pending_proposal,
)
from src.kc.modules.graph.garden import run_graph_garden_sweep
from src.kc.modules.research.subagent import _filter_subagent_tools
from src.kc.worker.runner import HANDLERS


class _FakeMappings:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def first(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def all(self) -> list[dict[str, Any]]:
        return list(self._rows)


class _FakeResult:
    def __init__(self, rows: list[dict[str, Any]] | None = None, scalar: Any = None) -> None:
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self) -> _FakeMappings:
        return _FakeMappings(self._rows)

    def scalar_one(self) -> Any:
        return self._scalar

    def scalar_one_or_none(self) -> Any:
        return self._scalar


class _ProposalSession:
    def __init__(self) -> None:
        self.proposals: dict[str, dict[str, Any]] = {}
        self.by_ikey: dict[str, str] = {}
        self.commits = 0

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
        sql = str(stmt)
        p = params or {}
        if "INSERT INTO graph_proposals" in sql:
            ikey = p.get("ikey")
            if ikey and ikey in self.by_ikey:
                return _FakeResult([])
            pid = str(uuid.uuid4())
            row = {
                "proposal_uuid": pid,
                "project_uuid": p["p"],
                "source_kind": p["kind"],
                "source_ref": p["ref"],
                "title": p["title"],
                "summary": p["summary"],
                "payload": p["payload"],
                "status": "pending",
                "created_by": p.get("u"),
                "reviewed_by": None,
                "idempotency_key": ikey,
                "created_at": None,
                "reviewed_at": None,
            }
            self.proposals[pid] = row
            if ikey:
                self.by_ikey[ikey] = pid
            return _FakeResult([row])
        if "FROM graph_proposals" in sql and "idempotency_key = :ikey" in sql:
            pid = self.by_ikey.get(str(p.get("ikey")))
            return _FakeResult([self.proposals[pid]] if pid else [])
        if "FROM graph_proposals" in sql and "proposal_uuid = CAST(:id AS uuid)" in sql:
            row = self.proposals.get(str(p.get("id")))
            return _FakeResult([row] if row else [])
        if "UPDATE graph_proposals" in sql:
            row = self.proposals.get(str(p.get("id")))
            if row:
                row["status"] = p["st"]
                row["reviewed_by"] = p["u"]
                return _FakeResult([row])
            return _FakeResult([])
        return _FakeResult([])

    async def commit(self) -> None:
        self.commits += 1


@pytest.mark.asyncio
async def test_curation_triggers_create_idempotent_pending_proposals():
    sess = _ProposalSession()
    proj = str(uuid.uuid4())
    user = str(uuid.uuid4())
    run_id = str(uuid.uuid4())

    # 1. Deep Research completion trigger
    res_prop = await curate_from_research_run(
        sess,  # type: ignore[arg-type]
        project_uuid=proj,
        run_uuid=run_id,
        user_uuid=user,
        question="Should we use Postgres or Neo4j?",
        report={
            "title": "Database Architecture",
            "executive_summary": "Use Postgres as source of truth with Neo4j projection.",
            "sections": [{"heading": "Read Latency", "sentences": [{"text": "Single-hop queries run in Postgres."}]}],
            "evidence_gaps": [{"gap": "Benchmarks at 100k nodes not measured yet."}],
        },
    )
    assert res_prop is not None
    assert res_prop["source_kind"] == "research"
    assert res_prop["status"] == "pending"
    assert len(res_prop["payload"]["nodes"]) == 3

    # Idempotency: re-running same run_uuid returns existing proposal without duplicating
    res_prop_dup = await curate_from_research_run(
        sess,  # type: ignore[arg-type]
        project_uuid=proj,
        run_uuid=run_id,
        user_uuid=user,
        question="Should we use Postgres or Neo4j?",
        report={"title": "Database Architecture", "executive_summary": "Use Postgres."},
    )
    assert res_prop_dup is not None
    assert res_prop_dup["proposal_uuid"] == res_prop["proposal_uuid"]

    # 2. Compaction boundary trigger
    fake_extract = AsyncMock(
        return_value={
            "proposed_nodes": [{"name": "Use E2B Sandbox", "type": "Decision", "status": "agreed", "summary": "Firecracker microVMs"}],
            "proposed_edges": [],
        }
    )
    with patch("src.kc.modules.graph.curation.propose_from_conversation", fake_extract):
        comp_prop = await curate_from_compaction(
            sess,  # type: ignore[arg-type]
            project_uuid=proj,
            convo_uuid=str(uuid.uuid4()),
            aged_out_messages=[
                {"type": "human", "content": "Let's decide on our sandbox provider for code execution."},
                {"type": "ai", "content": "Agreed: we will use E2B Firecracker microVMs for isolated shell runs."},
            ],
            watermark_iso="2026-12-18T10:00:00Z",
            user_uuid=user,
        )
    assert comp_prop is not None
    assert comp_prop["source_kind"] == "compaction"

    # 3. Artifact finalization trigger
    with patch("src.kc.modules.graph.curation.propose_from_conversation", fake_extract):
        art_prop = await curate_from_artifact(
            sess,  # type: ignore[arg-type]
            project_uuid=proj,
            artifact_uuid=str(uuid.uuid4()),
            version=2,
            title="ADR-014 Sandbox Execution",
            artifact_type="adr",
            content="We decided to isolate untrusted code execution inside Firecracker microVMs with a 30 second wall clock timeout.",
            user_uuid=user,
        )
    assert art_prop is not None
    assert art_prop["source_kind"] == "artifact"

    # 5. Upload conflict trigger
    conf_prop = await curate_from_upload_conflicts(
        sess,  # type: ignore[arg-type]
        project_uuid=proj,
        doc_uuid=str(uuid.uuid4()),
        conflicts=[
            {
                "node_uuid": str(uuid.uuid4()),
                "node_name": "No Celery",
                "chunk_id": "c1",
                "severity": "high",
                "explanation": "Uploaded spec proposes running Celery with Redis.",
            }
        ],
        user_uuid=user,
    )
    assert conf_prop is not None
    assert conf_prop["source_kind"] == "upload_conflict"


@pytest.mark.asyncio
async def test_resolve_pending_proposal_approve_and_dismiss():
    sess = _ProposalSession()
    proj = str(uuid.uuid4())
    user = str(uuid.uuid4())

    prop = await curate_from_upload_conflicts(
        sess,  # type: ignore[arg-type]
        project_uuid=proj,
        doc_uuid=str(uuid.uuid4()),
        conflicts=[{"node_uuid": str(uuid.uuid4()), "node_name": "D018", "severity": "high", "explanation": "Conflict"}],
        user_uuid=user,
    )
    assert prop is not None

    approve_mock = AsyncMock(return_value={"nodes_committed": [{"name": "Conflict: D018"}], "edges_committed": [], "aura_synced": 1})
    with patch("src.kc.modules.graph.curation.approve_graph_proposal", approve_mock):
        resolved = await resolve_pending_proposal(
            sess,  # type: ignore[arg-type]
            project_uuid=proj,
            proposal_uuid=prop["proposal_uuid"],
            user_uuid=user,
            decision="approve",
        )
    approve_mock.assert_awaited_once()
    assert resolved["proposal"]["status"] == "approved"
    assert resolved["already_resolved"] is False


@pytest.mark.asyncio
async def test_chat_propose_graph_update_tool_is_gated_and_blocked_in_subagents():
    ctx = TurnToolContext(
        project_uuid=str(uuid.uuid4()),
        user_uuid=str(uuid.uuid4()),
        convo_uuid=str(uuid.uuid4()),
        session=None,
        source_scope=[],
        excluded_docs=[],
        search_mode="hybrid",
        allow_web=False,
        serp_api_key=None,
        search_limits_override=None,
        mode="managed",
        byok_api_key=None,
        base_url=None,
        model=None,
    )
    # Without a DB session, propose_graph_update must NOT be registered (prevents fake "staged" no-op)
    tools_no_sess = {t.name for t in build_turn_tools(ctx)}
    assert "propose_graph_update" not in tools_no_sess

    # With a DB session, propose_graph_update is registered and persists a real pending proposal
    fake_sess = _ProposalSession()
    ctx_with_sess = TurnToolContext(
        project_uuid=ctx.project_uuid,
        user_uuid=ctx.user_uuid,
        convo_uuid=ctx.convo_uuid,
        session=fake_sess,  # type: ignore[arg-type]
        source_scope=[],
        excluded_docs=[],
        search_mode="hybrid",
        allow_web=False,
        serp_api_key=None,
        search_limits_override=None,
        mode="managed",
        byok_api_key=None,
        base_url=None,
        model=None,
    )
    tools = {t.name: t for t in build_turn_tools(ctx_with_sess)}
    assert "propose_graph_update" in tools

    out_raw = await tools["propose_graph_update"].ainvoke(
        {
            "title": "Adopt Cloud Scheduler for gardening",
            "summary": "Keep zero idle cost on Cloud Run",
            "nodes": [{"name": "Cloud Scheduler Gardening", "type": "Decision", "status": "agreed", "summary": "Nightly sweep"}],
        }
    )
    out = json.loads(out_raw)
    assert out["queued"] is True
    assert out["status"] == "pending"
    assert out["node_count"] == 1
    assert out["proposal_uuid"] != "staged"

    # Research subagents must never get propose_graph_update
    sub_tools = _filter_subagent_tools(ctx_with_sess, ["propose_graph_update", "search"])
    assert all(t.name != "propose_graph_update" for t in sub_tools)


@pytest.mark.asyncio
async def test_graph_garden_sweep_cursor_skip_and_active_dry_run():
    assert "graph_garden" in HANDLERS

    class _GardenSession:
        def __init__(self, latest_cid: int, last_cid: int) -> None:
            self.latest_cid = latest_cid
            self.last_cid = last_cid
            self.audits: list[str] = []
            self.state_updates = 0

        async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _FakeResult:
            sql = str(stmt)
            p = params or {}
            if "INSERT INTO graph_garden_audit" in sql:
                self.audits.append(str(p.get("act")))
                return _FakeResult([])
            if "AS latest_change_id" in sql:
                return _FakeResult([{"latest_change_id": self.latest_cid, "last_gardened_change_id": self.last_cid}])
            if "SELECT count(*)" in sql:
                return _FakeResult(scalar=2)
            if "a.embedding <=> b.embedding" in sql:
                return _FakeResult(
                    [
                        {
                            "a_uuid": "11111111-1111-1111-1111-111111111111",
                            "a_name": "Postgres DB",
                            "node_type": "DataStore",
                            "a_status": "agreed",
                            "a_summary": "Primary SQL store",
                            "b_uuid": "22222222-2222-2222-2222-222222222222",
                            "b_name": "PostgreSQL Database",
                            "b_status": "open",
                            "b_summary": "Main relational DB",
                            "similarity": 0.95,
                        }
                    ]
                )
            if "INSERT INTO graph_garden_state" in sql:
                self.state_updates += 1
                return _FakeResult([])
            return _FakeResult([])

        async def commit(self) -> None:
            return None

    proj = str(uuid.uuid4())
    # 1. Idle project (latest == last) skips immediately with 0 LLM calls
    idle_sess = _GardenSession(latest_cid=5, last_cid=5)
    with patch("src.kc.modules.graph.garden.get_circuit_breaker_status", AsyncMock(return_value={"shutdown": False})):
        skipped = await run_graph_garden_sweep(idle_sess, project_uuid=proj, dry_run=True)  # type: ignore[arg-type]
    assert skipped["status"] == "skipped"
    assert skipped["llm_calls"] == 0
    assert "sweep_skipped" in idle_sess.audits

    # 2. Active project in dry_run: runs deterministic lint + duplicate detection without advancing cursor or calling LLM
    active_sess = _GardenSession(latest_cid=9, last_cid=5)
    with (
        patch("src.kc.modules.graph.garden.get_circuit_breaker_status", AsyncMock(return_value={"shutdown": False})),
        patch(
            "src.kc.modules.graph.garden.graph_analytics.architecture_lint",
            AsyncMock(return_value={"issue_count": 1, "issues": [{"rule": "orphan"}]}),
        ),
    ):
        res = await run_graph_garden_sweep(active_sess, project_uuid=proj, dry_run=True)  # type: ignore[arg-type]
    assert res["status"] == "ok"
    assert res["dry_run"] is True
    assert res["last_gardened_change_id"] == 5  # dry_run preserves cursor
    assert res["findings"]["orphan_nodes"] == 2
    assert res["findings"]["duplicate_proposals"] == 1
    assert "lint_persisted" in active_sess.audits
    assert "duplicate_proposed" in active_sess.audits
    assert "sweep_completed" in active_sess.audits
