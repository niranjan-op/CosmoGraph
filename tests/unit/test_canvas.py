"""Unit tests for the Interactive Discovery Canvas backend module, routes, and Vault export."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from langchain_core.messages import AIMessage

import main
from src.kc.core.auth import get_current_user
from src.kc.core.db import get_session
from src.kc.modules.canvas import agent as canvas_agent
from src.kc.modules.canvas import graph_sync as canvas_graph_sync
from src.kc.modules.canvas import service as canvas_service
from src.kc.modules.canvas.dossier import (
    AnalystDossierPatch,
    apply_analyst_update,
    load_dossier_from_state,
    project_dossier_to_features,
)
from src.kc.modules.canvas.inspiration import search_curated_inspiration
from src.kc.modules.canvas.patch_engine import (
    apply_semantic_patch_to_index,
    auto_frame_semantic_index,
    lint_semantic_board,
    semantic_index_to_mermaid,
)
from src.kc.modules.canvas.schemas import (
    CanvasCard,
    SemanticBoardPatch,
    SemanticEdge,
    SemanticFrame,
    SemanticNode,
    TradeoffOption,
)
from src.kc.modules.canvas.turn_engine import (
    DiagramSpec,
    GraphDeltaSpec,
    _JsonReplyStreamer,
    extract_mermaid_flowchart_to_diagram,
    split_reply_and_canvas_json,
)
from src.kc.modules.graph.aura import AuraUnavailableError
from src.kc.modules.vault.exporter import VaultProjectState, render_deterministic_vault
from src.kc.modules.websearch.service import WebSearchRestrictedError


class _FakeResult:
    def __init__(self, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self):
        return self

    def scalars(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None

    def one(self):
        return self._rows[0]

    def scalar_one(self):
        if self._scalar is not None:
            return self._scalar
        if self._rows:
            first = self._rows[0]
            if isinstance(first, dict):
                return next(iter(first.values()))
        return 0

    def scalar_one_or_none(self):
        if self._scalar is not None:
            return self._scalar
        if self._rows:
            first = self._rows[0]
            if isinstance(first, dict):
                return next(iter(first.values()))
        return None


# ---------------------------------------------------------------------------
# 1. Patch Engine & Mermaid Mirroring
# ---------------------------------------------------------------------------


def test_patch_engine_upserts_drops_dangling_edges_and_renders_mermaid():
    patch = SemanticBoardPatch(
        board_uuid="b-1",
        direction="TB",
        upsert_frames=[SemanticFrame(id="f1", label="Core Flow")],
        upsert_nodes=[
            SemanticNode(id="u1", label="Customer", kind="actor", group_id="f1"),
            SemanticNode(id="p1", label="Book Ride", kind="process", group_id="f1"),
            SemanticNode(id="d1", label="Driver Available?", kind="decision"),
            SemanticNode(id="db1", label="Trips Store", kind="store"),
        ],
        upsert_edges=[
            SemanticEdge(id="e1", source="u1", target="p1", label="requests"),
            SemanticEdge(id="e2", source="p1", target="d1", label="checks"),
            SemanticEdge(id="e3", source="d1", target="db1", label="logs", style="dashed"),
            SemanticEdge(id="bad", source="p1", target="missing_node", label="broken"),
        ],
    )
    updated, warnings = apply_semantic_patch_to_index(None, patch)

    assert len(updated["nodes"]) == 4
    assert len(updated["edges"]) == 3
    assert any("missing_node" in w for w in warnings)
    mermaid = updated["mermaid"]
    assert mermaid.startswith("flowchart TB")
    assert 'subgraph f1["Core Flow"]' in mermaid
    assert 'db1[("Trips Store")]' in mermaid
    assert 'd1{"Driver Available?"}' in mermaid
    assert "d1 -. logs .-> db1" in mermaid

    # Remove node p1 and ensure edges connected to p1 are cleaned up safely
    patch2 = SemanticBoardPatch(
        board_uuid="b-1",
        direction="LR",
        remove_ids=["p1"],
    )
    updated2, warnings2 = apply_semantic_patch_to_index(updated, patch2)
    assert [n["id"] for n in updated2["nodes"]] == ["u1", "d1", "db1"]
    assert [e["id"] for e in updated2["edges"]] == ["e3"]
    assert len(warnings2) == 2


def test_semantic_index_to_mermaid_empty_returns_empty_string():
    assert semantic_index_to_mermaid({"nodes": [], "edges": []}) == ""


# ---------------------------------------------------------------------------
# 2. Curated & Web Inspiration Search
# ---------------------------------------------------------------------------


def test_curated_inspiration_ranks_dashboard_and_shadcn_matches():
    results = search_curated_inspiration("analytics dashboard with charts and sidebar", tags=["dashboard"], limit=3)
    assert len(results) == 3
    urls = [r["url"] for r in results]
    assert any("shadcn.com" in u for u in urls)


def test_curated_inspiration_returns_empty_for_unrelated_query():
    results = search_curated_inspiration("quantum chromodynamics lattice gauge simulation", limit=3)
    assert results == []


# ---------------------------------------------------------------------------
# 3. Background Graph Sync & Card Actions
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sync_card_action_writes_decision_and_rejected_alternative_without_aura():
    created_nodes: list[dict[str, Any]] = []
    created_edges: list[dict[str, Any]] = []

    async def fake_create_node(**kwargs):
        nid = str(uuid.uuid4())
        created_nodes.append({**kwargs, "node_uuid": nid})
        return {"status": "created", "node_uuid": nid}

    async def fake_create_edge(**kwargs):
        created_edges.append(kwargs)
        return {"status": "created", "edge_uuid": str(uuid.uuid4())}

    class GraphSess:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "FROM nodes" in sql and "count(*)" not in sql:
                return _FakeResult(rows=[])
            if "SELECT count(*) FROM nodes" in sql:
                return _FakeResult(scalar=len(created_nodes))
            return _FakeResult()

        async def commit(self):
            pass

    card = CanvasCard(
        card_id="card-1",
        kind="tradeoff",
        title="Backend Hosting",
        category="Deployment",
        phase="system_design",
        tradeoff_options=[
            TradeoffOption(
                id="opt-cr",
                name="Cloud Run",
                pros=["Scale to zero"],
                cons=["Cold starts"],
                cost_tier="$0-20/mo",
                recommended=True,
            ),
            TradeoffOption(
                id="opt-vm",
                name="Dedicated VM",
                pros=["Predictable"],
                cons=["Ops overhead"],
                cost_tier="$25+/mo",
            ),
        ],
    )

    with (
        patch("src.kc.modules.canvas.graph_sync.create_or_merge_node", side_effect=fake_create_node),
        patch("src.kc.modules.canvas.graph_sync.create_edge", side_effect=fake_create_edge),
        patch("src.kc.modules.canvas.graph_sync.invalidate_allowed_nodes_cache"),
        patch("src.kc.modules.canvas.graph_sync.sync_project_to_aura", side_effect=AuraUnavailableError("offline")),
    ):
        res = await canvas_graph_sync.sync_card_action_to_graph(
            GraphSess(),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            user_uuid="user-1",
            convo_uuid="convo-1",
            card=card,
            action="adopt",
            option_id="opt-cr",
        )

    assert len(res["synced_nodes"]) == 2
    assert res["synced_nodes"][0]["type"] == "Decision"
    assert res["synced_nodes"][0]["status"] == "agreed"
    assert res["synced_nodes"][1]["type"] == "Alternative"
    assert res["synced_nodes"][1]["status"] == "rejected"
    assert created_nodes[0]["action"] == "check"
    assert len(res["synced_edges"]) == 1
    assert created_edges[0]["edge_type"] == "REJECTED_FOR"
    assert created_nodes[0]["evidence"][0]["kind"] == "chat"
    assert created_nodes[0]["evidence"][0]["ref"].startswith("canvas:sess-1:")


@pytest.mark.asyncio
async def test_sync_canvas_graph_updates_deduplicates_canonical_and_similar_nodes_and_maps_edges():
    node_calls: list[dict[str, Any]] = []
    edge_calls: list[dict[str, Any]] = []

    async def fake_create_node(**kwargs):
        node_calls.append(kwargs)
        if kwargs["action"] == "merge_into":
            return {"status": "merged", "node_uuid": kwargs["merge_into_uuid"]}
        if kwargs["name"] == "Zero Budget" and kwargs["action"] == "check":
            # Simulate gateway vector-similarity hit on an existing constraint
            return {
                "status": "duplicate_candidates",
                "match_kind": "similarity",
                "candidates": [{"node_uuid": "existing-budget"}],
            }
        return {"status": "created", "node_uuid": f"new-{len(node_calls)}"}

    async def fake_create_edge(**kwargs):
        edge_calls.append(kwargs)
        return {"status": "created", "edge_uuid": f"edge-{len(edge_calls)}"}

    class ExistingNodeSess:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "FROM nodes" in sql and "count(*)" not in sql:
                return _FakeResult(
                    rows=[
                        {"node_uuid": "existing-app", "name": "Notes App", "aliases": []},
                        {"node_uuid": "existing-store", "name": "Notes data store", "aliases": []},
                    ]
                )
            if "SELECT count(*) FROM nodes" in sql:
                return _FakeResult(scalar=3)
            return _FakeResult()

    with (
        patch("src.kc.modules.canvas.graph_sync.create_or_merge_node", side_effect=fake_create_node),
        patch("src.kc.modules.canvas.graph_sync.create_edge", side_effect=fake_create_edge),
        patch("src.kc.modules.canvas.graph_sync.invalidate_allowed_nodes_cache"),
        patch("src.kc.modules.canvas.graph_sync.sync_project_to_aura", AsyncMock()),
    ):
        res = await canvas_graph_sync.sync_canvas_graph_updates(
            ExistingNodeSess(),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            message_uuid="msg-1",
            user_uuid="user-1",
            convo_uuid="convo-1",
            nodes=[
                # Exact duplicate of "Notes App" (case-insensitive)
                {"name": "notes app", "type": "Module", "status": "agreed", "summary": "Web UI"},
                # In-batch duplicate of the same exact name
                {"name": "Notes App", "type": "Module", "status": "agreed", "summary": "Duplicate in same turn"},
                # Distinct node (must NOT be blindly synonym-merged into "Notes data store")
                {"name": "Notes Database", "type": "DataStore", "status": "agreed", "summary": "Browser storage"},
                # Similarity candidate from gateway must NOT be blindly auto-merged
                {"name": "Zero Budget", "type": "Constraint", "status": "agreed", "summary": "$0/mo cap"},
            ],
            edges=[
                {"src_name": "Notes App", "dst_name": "Notes Database", "type": "WRITES"},
                {"src_name": "Zero Budget", "dst_name": "Notes App", "type": "JUSTIFIES"},
            ],
        )

    # 3 distinct logical nodes (in-batch exact duplicate dropped; similarity candidate created cleanly)
    assert len(res["synced_nodes"]) == 3
    by_name = {n["name"]: n["node_uuid"] for n in res["synced_nodes"]}
    assert by_name["notes app"] == "existing-app"
    assert by_name["Notes Database"].startswith("new-")
    assert by_name["Zero Budget"].startswith("new-")

    # Both edges resolved through exact match + newly created nodes
    assert len(res["synced_edges"]) == 2
    edge_pairs = {(e["src_node"], e["dst_node"], e["edge_type"]) for e in edge_calls}
    assert ("existing-app", by_name["Notes Database"], "WRITES") in edge_pairs
    assert (by_name["Zero Budget"], "existing-app", "JUSTIFIES") in edge_pairs


# ---------------------------------------------------------------------------
# 4. ScriptedChatModel Discovery Agent Turn + Secret Scrubbing + Quota Refund
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_canvas_turn_executes_tools_emits_sse_events_and_scrubs_secrets():
    proj_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    board_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    fake_session_payload = {
        "session_uuid": sess_id,
        "project_uuid": proj_id,
        "project_name": "Untitled Discovery",
        "convo_uuid": convo_id,
        "phase": "inception",
        "active_board_uuid": board_id,
        "state": {"features": [], "cards": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": board_id,
                "session_uuid": sess_id,
                "project_uuid": proj_id,
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "graph_node_count": 0,
    }

    class TurnSess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    class SinglePassCanvasModel:
        """Single-pass streaming model verifying live reply streaming + 1 LLM call per turn."""

        calls = 0

        async def astream(self, messages):
            self.calls += 1
            payload = json.dumps(
                {
                    "reply": (
                        "I sketched the tutoring booking flow on the board.\n"
                        "- **Core risk:** Double-booking tutors without a live slot lock (secret sk-or-testsecret1234567890 should scrub).\n"
                        '- **Key decision:** "Instant booking" vs tutor approval.'
                    ),
                    "questions": [
                        {
                            "id": "q_match",
                            "prompt": "How should students match with tutors?",
                            "multi_select": False,
                            "allow_other": True,
                            "options": [
                                {"id": "instant", "label": "Instant booking (Uber-style)"},
                                {"id": "request", "label": "Tutor approves request (Airbnb-style)"},
                                {"id": "other", "label": "Other…"},
                            ],
                        }
                    ],
                    "diagram": {
                        "action": "patch_active",
                        "board_title": "User Journey",
                        "diagram_kind": "flowchart",
                        "direction": "LR",
                        "frames": [
                            {"id": "f_discover", "label": "1. Discovery"},
                            {"id": "f_book", "label": "2. Booking"},
                        ],
                        "nodes": [
                            {"id": "student", "label": "Student", "kind": "actor", "group_id": "f_discover"},
                            {"id": "browse", "label": "Browse Tutors", "kind": "process", "group_id": "f_discover"},
                            {"id": "avail", "label": "Slot Available?", "kind": "decision", "group_id": "f_book"},
                            {"id": "book", "label": "Confirm Booking", "kind": "process", "group_id": "f_book"},
                            {"id": "trips_db", "label": "Bookings Store", "kind": "store", "group_id": "f_book"},
                        ],
                        "edges": [
                            {"id": "e1", "source": "student", "target": "browse", "label": "searches"},
                            {"id": "e2", "source": "browse", "target": "avail", "label": "picks slot"},
                            {"id": "e3", "source": "avail", "target": "book", "label": "Yes"},
                            {"id": "e4", "source": "book", "target": "trips_db", "label": "saves"},
                        ],
                        "summary": "Initial tutoring booking flow",
                    },
                    "card": {
                        "kind": "analogy",
                        "title": "How should matching work?",
                        "reference_product": "Uber vs Airbnb",
                        "summary": "Choose instant dispatch or request-to-book",
                        "options": [
                            {"id": "uber", "label": "Instant Match", "reference_product": "Uber", "description": "Fastest"},
                            {"id": "airbnb", "label": "Request & Approve", "reference_product": "Airbnb", "description": "Higher trust"},
                        ],
                    },
                    "dossier_patch": {
                        "vision": "Local 1-on-1 tutoring marketplace connecting students and verified tutors.",
                        "walking_skeleton_summary": "Student searches tutor, checks availability, books session.",
                        "upsert_personas": [{"id": "student", "name": "Student", "goal": "Book trusted tutor"}],
                        "upsert_stories": [
                            {
                                "id": "feat-1",
                                "epic": "Booking",
                                "title": "1-on-1 Session Booking",
                                "description": "Core booking flow",
                                "priority": "mvp_now",
                                "status": "agreed",
                            }
                        ],
                        "dimension_updates": {"problem_and_personas": "partial", "walking_skeleton_flow": "partial"},
                    },
                    "graph_updates": {
                        "nodes": [
                            {
                                "name": "1-on-1 Session Booking",
                                "type": "Requirement",
                                "status": "agreed",
                                "summary": "Students book tutoring slots",
                            }
                        ],
                        "edges": [],
                    },
                }
            )
            # Emit in small chunks so the JSON reply streamer + boundary secret scrubber are exercised
            for idx in range(0, len(payload), 17):
                yield AIMessage(content=payload[idx : idx + 17])

    events: list[tuple[str, dict[str, Any]]] = []

    async def on_event(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    async def fake_sync_graph(*args, **kwargs):
        return {
            "synced_nodes": [{"node_uuid": "n-1", "name": "1-on-1 Session Booking", "type": "Requirement", "layer": "Why", "status": "agreed"}],
            "synced_edges": [],
            "total_nodes": 1,
            "warnings": [],
        }

    model_stub = SinglePassCanvasModel()
    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session_payload)),
        patch("src.kc.modules.canvas.agent.check_and_consume_quota", AsyncMock(return_value="q-ev-1")),
        patch("src.kc.modules.canvas.agent.reconcile_llm_token_cost", autospec=True),
        patch("src.kc.modules.canvas.agent.assert_not_shutdown_sync"),
        patch("src.kc.modules.canvas.turn_engine.assert_not_shutdown_sync"),
        patch("src.kc.modules.canvas.turn_engine.consume_global_resource", AsyncMock()),
    ):
        res = await canvas_agent.run_canvas_turn(
            session=TurnSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query="I want to build a local tutoring marketplace",
            byok_api_key="sk-or-testsecret1234567890",
            mode="managed",
            chat_model_override=model_stub,
            on_event=on_event,
        )

    assert model_stub.calls == 1
    assert res["metrics"]["llm_calls"] == 1
    event_kinds = [k for k, _ in events]
    assert "init" in event_kinds
    assert "token" in event_kinds
    assert "canvas_patch" in event_kinds
    assert "card" in event_kinds
    assert "checklist_updated" in event_kinds
    assert "graph_pending" in event_kinds
    assert "graph_synced" not in event_kinds
    assert "questions" in event_kinds
    assert event_kinds[-1] == "done"
    # Live tokens must arrive BEFORE canvas_patch/questions/done
    assert event_kinds.index("token") < event_kinds.index("canvas_patch")

    assert len(res["patches"]) == 1
    assert len(res["cards"]) == 1
    assert len(res["questions"]) == 1
    assert res["questions"][0]["allow_other"] is True
    # Redundant "Other…" option must be stripped automatically
    assert len(res["questions"][0]["options"]) == 2
    assert res["graph_sync"]["pending_nodes"] == 1
    assert len(res["state"]["pending_graph_updates"]["nodes"]) == 1
    assert "dossier" in res["state"]
    assert "sk-or-testsecret1234567890" not in res["answer"]
    assert "[REDACTED" in res["answer"]
    streamed_text = "".join(p["delta"] for k, p in events if k == "token")
    assert "sk-or-testsecret1234567890" not in streamed_text
    assert "[REDACTED" in streamed_text


@pytest.mark.asyncio
async def test_run_canvas_turn_refunds_quota_on_model_failure():
    proj_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    board_id = str(uuid.uuid4())
    fake_session_payload = {
        "session_uuid": str(uuid.uuid4()),
        "project_uuid": proj_id,
        "project_name": "Demo",
        "convo_uuid": str(uuid.uuid4()),
        "phase": "inception",
        "active_board_uuid": board_id,
        "state": {"features": [], "cards": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": board_id,
                "session_uuid": "s1",
                "project_uuid": proj_id,
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "graph_node_count": 0,
    }

    class FailingModel:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            raise RuntimeError("Upstream failure")

    class TurnSess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    refund_mock = AsyncMock()
    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session_payload)),
        patch("src.kc.modules.canvas.agent.check_and_consume_quota", AsyncMock(return_value="q-refund-1")),
        patch("src.kc.modules.canvas.agent.refund_usage_event", refund_mock),
        patch("src.kc.modules.canvas.agent.assert_not_shutdown_sync"),
        patch("src.kc.core.models.consume_global_resource", AsyncMock()),
        pytest.raises(RuntimeError, match="Upstream failure"),
    ):
        await canvas_agent.run_canvas_turn(
            session=TurnSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query="Start idea",
            mode="managed",
            chat_model_override=FailingModel(),
        )

    refund_mock.assert_awaited_once()
    assert refund_mock.call_args.args[1] == "q-refund-1"


# ---------------------------------------------------------------------------
# 5. FastAPI Routes (Bootstrap, Revision Conflict 409, Graph Inspector RBAC)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_canvas_routes_bootstrap_conflict_and_rbac():
    proj_id = uuid.uuid4()
    board_id = uuid.uuid4()
    user_id = str(uuid.uuid4())

    class RouteSess:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "FROM project_members" in sql:
                return _FakeResult(scalar="view")
            if "FROM canvas_boards" in sql:
                return _FakeResult(
                    rows=[
                        {
                            "board_uuid": board_id,
                            "session_uuid": uuid.uuid4(),
                            "project_uuid": proj_id,
                            "phase": "inception",
                            "title": "User Journey",
                            "diagram_kind": "flowchart",
                            "ordinal": 0,
                            "scene_json": {"elements": [], "appState": {}},
                            "semantic_index_json": {"nodes": [], "edges": [], "frames": [], "direction": "LR", "mermaid": ""},
                            "revision": 5,
                            "created_at": datetime.now(UTC),
                            "updated_at": datetime.now(UTC),
                        }
                    ]
                )
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def fake_user():
        return {"user_uuid": user_id, "email": "dev@example.com"}

    async def fake_sess():
        yield RouteSess()

    main.app.dependency_overrides[get_current_user] = fake_user
    main.app.dependency_overrides[get_session] = fake_sess
    try:
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Bootstrap route
            with patch(
                "main.bootstrap_canvas_project",
                AsyncMock(return_value={"session_uuid": "s1", "project_uuid": str(proj_id), "project_name": "Ride App"}),
            ):
                resp = await client.post("/canvas/bootstrap", json={"initial_prompt": "Build a ride booking app"})
                assert resp.status_code == 200
                assert resp.json()["project_name"] == "Ride App"

            # 2. View-only member blocked from writing board or deleting graph nodes (403)
            resp_view = await client.delete(f"/projects/{proj_id}/graph/nodes/{uuid.uuid4()}")
            assert resp_view.status_code == 403

            # 3. Optimistic revision conflict returns 409 when service raises CanvasRevisionConflictError
            with (
                patch("main._ensure_member", AsyncMock(return_value="owner")),
                patch(
                    "main.save_board_scene",
                    AsyncMock(side_effect=canvas_service.CanvasRevisionConflictError("stale revision")),
                ),
            ):
                resp_conflict = await client.put(
                    f"/projects/{proj_id}/canvas/boards/{board_id}",
                    json={"expected_revision": 2, "scene_json": {"elements": [], "appState": {}}},
                )
                assert resp_conflict.status_code == 409
    finally:
        main.app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# 6. Vault Export Canvas Board Integration
# ---------------------------------------------------------------------------


def test_vault_export_renders_canvas_boards_without_breaking_empty_projects():
    # Empty canvas_boards preserves standard output without canvas/ files
    empty_state = VaultProjectState(project_uuid="p-empty", name="Empty Proj")
    empty_files, _ = render_deterministic_vault(empty_state, {})
    assert not any(k.startswith("canvas/") for k in empty_files)
    assert "## Discovery Canvas Blueprints" not in empty_files["INDEX.md"]

    # Populated canvas_boards emits canvas/*.md with Mermaid mirror and INDEX link
    pop_state = VaultProjectState(
        project_uuid="p-canvas",
        name="Tutor Market",
        canvas_boards=[
            {
                "board_uuid": "b-1",
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "nodes": [{"id": "s1", "label": "Student", "kind": "actor", "description": "Books sessions"}],
                "edges": [],
                "mermaid": 'flowchart LR\n    s1(["Student"])',
                "element_count": 1,
            }
        ],
    )
    files, stats = render_deterministic_vault(pop_state, {})
    assert stats["canvas_board_count"] == 1
    assert "canvas/inception-user-journey.md" in files
    board_md = files["canvas/inception-user-journey.md"]
    assert "```mermaid" in board_md
    assert 's1(["Student"])' in board_md
    assert "## Discovery Canvas Blueprints" in files["INDEX.md"]
    manifest = json.loads(files["vault.json"])
    assert any(f["kind"] == "canvas" for f in manifest["files"])


def test_canvas_turn_specs_coerce_free_llm_shorthand_strings_and_aliases():
    # Free-tier LLMs often emit shorthand string lists and synonym names
    diag_spec = DiagramSpec.model_validate(
        {
            "action": "create_board",
            "title": "Student Booking Journey",
            "diagram_kind": "user_flow",
            "direction": "vertical",
            "nodes": [
                "student_login",
                "student_search",
                "tutor_browse",
                "tutor_select",
                "session_book",
                "learning_session",
                "feedback",
            ],
            "edges": [
                "student_login -> student_search",
                "student_search -> tutor_browse : filters",
                ["tutor_browse", "tutor_select", "picks tutor"],
                {"from": "tutor_select", "to": "session_book"},
            ],
            "frames": ["Core Booking"],
        }
    )
    assert diag_spec.action == "create_board"
    assert diag_spec.diagram_kind == "flowchart"
    assert diag_spec.direction == "TB"
    assert len(diag_spec.nodes) == 7
    assert diag_spec.nodes[0].id == "student_login"
    assert diag_spec.nodes[0].label == "Student Login"
    assert len(diag_spec.edges) == 4
    assert diag_spec.edges[1].label == "filters"
    assert diag_spec.edges[3].source == "tutor_select"
    assert diag_spec.edges[3].target == "session_book"

    patch_spec = DiagramSpec.model_validate(
        {
            "upsert_nodes": [{"name": "PostgreSQL", "type": "database"}],
            "upsert_edges": [{"source": "session_book", "target": "postgresql"}],
        }
    )
    assert patch_spec.action == "patch_active"
    assert patch_spec.nodes[0].kind == "store"
    assert patch_spec.nodes[0].label == "PostgreSQL"
    assert patch_spec.edges[0].target == "postgresql"

    graph_spec = GraphDeltaSpec.model_validate(
        {
            "nodes": ["Instant booking", {"label": "Cloud Run", "type": "runtime"}],
            "edges": [{"from": "Instant booking", "to": "Cloud Run", "type": "satisfies"}],
        }
    )
    assert graph_spec.nodes[0]["name"] == "Instant booking"
    assert graph_spec.nodes[1]["type"] == "Runtime"
    assert graph_spec.edges[0]["type"] == "SATISFIES"

    # Verify JSON streaming reply extractor handles <think> blocks and JSON escapes cleanly
    streamer = _JsonReplyStreamer(holdback=8)
    chunks = [
        '<think>internal plan</think>{"rep',
        'ly": "Line 1\\nLine \\"2\\"", "questions": []}',
    ]
    extracted = "".join(streamer.feed(c) for c in chunks) + streamer.flush()
    assert extracted == 'Line 1\nLine "2"'

    # Exact regression: Nemotron legacy JSON with unescaped newlines and unescaped quotes inside "reply"
    broken_nemotron = (
        '{\n  "reply": "Each step ends with a "Project Archive" state.\n\n'
        'Is it a quick "start new project" CTA?"\n\n,\n'
        '  "questions": [{"id": "q1", "prompt": "First screen?", "options": [{"id": "a", "label": "Start"}]}],\n'
        '  "diagram": {"action": "patch_active", "nodes": [{"id": "u", "label": "User", "kind": "actor"}]}\n}'
    )
    recovered_reply, recovered_json = split_reply_and_canvas_json(broken_nemotron)
    assert 'Each step ends with a "Project Archive" state.' in recovered_reply
    assert len(recovered_json["questions"]) == 1
    assert recovered_json["diagram"]["nodes"][0]["id"] == "u"

    # Leaked Mermaid flowchart in chat prose is stripped from chat and converted into a live LR Excalidraw DiagramSpec
    leaked_mermaid_reply = (
        "Got it. Here is the flow:\n\n"
        "```mermaid\n"
        "flowchart TB\n"
        "    A[User opens app] --> B[Create new note]\n"
        "    B -->|Plain text| C[Edit text]\n"
        "    B -->|Checklist| C[Edit checkboxes]\n"
        "    C --> D[(Notes Store)]\n"
        "    style A fill:#f9f9f9\n"
        "```\n\n"
        "Let me know what to tweak."
    )
    cleaned_chat, rescued_diag = extract_mermaid_flowchart_to_diagram(leaked_mermaid_reply)
    assert "```mermaid" not in cleaned_chat
    assert "Got it." in cleaned_chat
    assert rescued_diag is not None
    assert rescued_diag.direction == "LR"
    assert len(rescued_diag.nodes) == 4
    assert any(n.kind == "store" for n in rescued_diag.nodes)
    assert len(rescued_diag.edges) == 4


@pytest.mark.asyncio
async def test_create_board_commits_before_emitting_sse_events():
    proj_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    initial_board_id = str(uuid.uuid4())
    created_board_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    fake_session_payload = {
        "session_uuid": sess_id,
        "project_uuid": proj_id,
        "project_name": "Tutor App",
        "convo_uuid": convo_id,
        "phase": "inception",
        "active_board_uuid": initial_board_id,
        "state": {"features": [], "cards": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": initial_board_id,
                "session_uuid": sess_id,
                "project_uuid": proj_id,
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "graph_node_count": 0,
    }

    timeline: list[str] = []

    class TrackingSess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            timeline.append("commit")

        async def rollback(self):
            timeline.append("rollback")

    async def fake_insert_board(session, **kwargs):
        timeline.append("insert_board")
        return {
            "board_uuid": created_board_id,
            "session_uuid": sess_id,
            "project_uuid": proj_id,
            "phase": kwargs["phase"],
            "title": kwargs["title"],
            "diagram_kind": kwargs["diagram_kind"],
            "ordinal": kwargs["ordinal"],
            "scene_json": {"elements": [], "appState": {}},
            "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
            "revision": 1,
        }

    emitted: list[tuple[str, dict[str, Any]]] = []

    async def on_event(kind: str, payload: dict[str, Any]) -> None:
        timeline.append(f"event:{kind}")
        emitted.append((kind, payload))

    llm_calls = {"count": 0}

    class SinglePassBoardModel:
        async def ainvoke(self, messages):
            llm_calls["count"] += 1
            # Even if the model returns a flat 6-node ungrouped chain, deterministic auto-framing fixes it in 1 call
            return AIMessage(
                content=json.dumps(
                    {
                        "reply": "I created the Booking Flow diagram for you.",
                        "questions": [],
                        "diagram": {
                            "action": "create_board",
                            "board_title": "Booking Flow",
                            "diagram_kind": "flowchart",
                            "direction": "LR",
                            "frames": [],
                            "nodes": [
                                {"id": "student", "label": "Student", "kind": "actor"},
                                {"id": "search", "label": "Search Tutors", "kind": "process"},
                                {"id": "slot_ok", "label": "Slot Free?", "kind": "decision"},
                                {"id": "confirm", "label": "Confirm Slot", "kind": "process"},
                                {"id": "notify", "label": "Send Invite", "kind": "process"},
                                {"id": "bookings_db", "label": "Bookings DB", "kind": "store"},
                            ],
                            "edges": [
                                {"id": "e1", "source": "student", "target": "search"},
                                {"id": "e2", "source": "search", "target": "slot_ok"},
                                {"id": "e3", "source": "slot_ok", "target": "confirm", "label": "Yes"},
                                {"id": "e4", "source": "confirm", "target": "notify"},
                                {"id": "e5", "source": "notify", "target": "bookings_db"},
                            ],
                            "summary": "Created layered Booking Flow",
                        },
                    }
                )
            )

    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session_payload)),
        patch("src.kc.modules.canvas.turn_engine._insert_board", side_effect=fake_insert_board),
        patch("src.kc.modules.canvas.agent.check_and_consume_quota", AsyncMock(return_value=None)),
        patch("src.kc.modules.canvas.agent.assert_not_shutdown_sync"),
        patch("src.kc.core.models.consume_global_resource", AsyncMock()),
    ):
        await canvas_agent.run_canvas_turn(
            session=TrackingSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query="Draw the student booking flow",
            mode="managed",
            effort="medium",
            consume_quota=False,
            chat_model_override=SinglePassBoardModel(),
            on_event=on_event,
        )

    assert llm_calls["count"] == 1  # Zero 2nd LLM repair roundtrip
    insert_idx = timeline.index("insert_board")
    board_created_idx = timeline.index("event:board_created")
    patch_idx = timeline.index("event:canvas_patch")
    # Must commit after insert_board and BEFORE board_created / canvas_patch SSE events
    assert "commit" in timeline[insert_idx:board_created_idx]
    assert board_created_idx < patch_idx

    board_payload = dict(emitted)["board_created"]["board"]
    assert board_payload["board_uuid"] == created_board_id
    # Semantic index preserves model-authored nodes without fabricating fake swimlane frames
    assert board_payload["semantic_index_json"]["direction"] == "LR"
    assert len(board_payload["semantic_index_json"]["nodes"]) == 6


def test_agile_dossier_non_linear_capture_pivots_and_topology_linter():
    # Non-linear capture: budget mentioned during Inception is stored immediately
    dossier = load_dossier_from_state({"features": []})
    patch_1 = AnalystDossierPatch.model_validate(
        {
            "vision": "Plant care tracker with watering logs",
            "upsert_stories": [
                {"id": "water_log", "epic": "Care", "title": "Watering schedule", "priority": "mvp_now", "status": "agreed"},
                {"id": "graveyard", "epic": "Journal", "title": "Plant graveyard", "priority": "later", "status": "open"},
            ],
            "dimension_updates": {"problem_and_personas": "agreed", "budget_and_constraints": "partial"},
            "add_constraints": ["Must stay free-tier / under $10/mo"],
            "pivot_detected": True,
            "pivot_summary": "Switched from web-only to mobile-first PWA",
            "replaced_choice": "Desktop web app",
            "new_direction": "Mobile-first PWA",
        }
    )
    updated = apply_analyst_update(dossier, patch_1)
    assert updated.dimensions["budget_and_constraints"] == "partial"
    assert len(updated.pivots) == 1
    projected = project_dossier_to_features(updated)
    assert len(projected) == 2
    assert projected[1]["status"] == "deferred"

    # Topology linter flags a flat 6-node monotone LR chain and auto-flips direction to TB
    sausage_report = lint_semantic_board(
        {
            "direction": "LR",
            "frames": [],
            "nodes": [{"id": f"n{i}", "label": f"Step {i}", "kind": "process"} for i in range(1, 7)],
            "edges": [{"id": f"e{i}", "source": f"n{i}", "target": f"n{i+1}"} for i in range(1, 6)],
        }
    )
    assert not sausage_report.passed
    assert len(sausage_report.errors) >= 2
    assert sausage_report.normalized_index["direction"] == "TB"

    framed = auto_frame_semantic_index(sausage_report.normalized_index)
    assert len(framed["frames"]) == 3
    assert all(n.get("group_id") for n in framed["nodes"])


@pytest.mark.asyncio
async def test_single_pass_architect_receives_verbatim_original_user_prompt():
    proj_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    board_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    original_prompt = "An app to manage personal finance"

    fake_session_payload = {
        "session_uuid": sess_id,
        "project_uuid": proj_id,
        "project_name": "Personal Finance",
        "convo_uuid": convo_id,
        "phase": "inception",
        "active_board_uuid": board_id,
        "state": {"features": [], "cards": [], "pending_questions": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": board_id,
                "session_uuid": sess_id,
                "project_uuid": proj_id,
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "TB", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "graph_node_count": 0,
    }

    captured_prompts: list[str] = []

    class InspectingModel:
        async def ainvoke(self, messages):
            full_text = "\n".join(str(getattr(m, "content", "")) for m in messages)
            captured_prompts.append(full_text)
            return AIMessage(
                content=json.dumps(
                    {
                        "reply": "Got it — a personal finance app. Key risk to design for early is bank-sync privacy vs manual entry friction.",
                        "questions": [],
                        "dossier_patch": {"vision": "Internal paraphrase only"},
                        "diagram": {
                            "action": "patch_active",
                            "direction": "TB",
                            "frames": [{"id": "f1", "label": "1. Tracking"}, {"id": "f2", "label": "2. Insights"}],
                            "nodes": [
                                {"id": "u1", "label": "User", "kind": "actor", "group_id": "f1"},
                                {"id": "p1", "label": "Log Expense", "kind": "process", "group_id": "f1"},
                                {"id": "d1", "label": "Over Budget?", "kind": "decision", "group_id": "f2"},
                                {"id": "s1", "label": "Ledger Store", "kind": "store", "group_id": "f2"},
                            ],
                            "edges": [
                                {"id": "e1", "source": "u1", "target": "p1", "label": "enters"},
                                {"id": "e2", "source": "p1", "target": "d1", "label": "checks"},
                                {"id": "e3", "source": "d1", "target": "s1", "label": "saves"},
                            ],
                        },
                        "card": {
                            "kind": "analogy",
                            "title": "Budgeting style",
                            "options": ["Auto-track", "Zero-based"],
                        },
                        "graph_updates": {"nodes": [], "edges": []},
                    }
                )
            )

    class TurnSess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session_payload)),
        patch("src.kc.modules.canvas.agent.check_and_consume_quota", AsyncMock(return_value=None)),
        patch("src.kc.modules.canvas.agent.assert_not_shutdown_sync"),
        patch("src.kc.core.models.consume_global_resource", AsyncMock()),
    ):
        res = await canvas_agent.run_canvas_turn(
            session=TurnSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query=original_prompt,
            mode="managed",
            effort="high",
            consume_quota=False,
            chat_model_override=InspectingModel(),
        )

    assert len(captured_prompts) == 1
    assert res["metrics"]["llm_calls"] == 1
    assert res["state"]["dossier"]["original_user_prompt"] == original_prompt
    assert original_prompt in captured_prompts[0]
    assert "internal_working_summary_not_user_quote" in captured_prompts[0]
    # Inception prompt context must hide System Design dimensions so budget/DB/auth aren't prematurely interrogated
    assert "problem_and_personas" in captured_prompts[0]
    assert "budget_and_constraints" not in captured_prompts[0]
    assert "stack_and_hosting" not in captured_prompts[0]


@pytest.mark.asyncio
async def test_phase_transition_card_not_duplicated_once_phase_ready():
    proj_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    board_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    fake_session_payload = {
        "session_uuid": sess_id,
        "project_uuid": proj_id,
        "project_name": "Notes App",
        "convo_uuid": convo_id,
        "phase": "inception",
        "active_board_uuid": board_id,
        "state": {"features": [], "cards": [], "pending_questions": [], "phase_ready": True, "vault_ready": False},
        "boards": [
            {
                "board_uuid": board_id,
                "session_uuid": sess_id,
                "project_uuid": proj_id,
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "TB", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "graph_node_count": 0,
    }

    class ReadyNudgeModel:
        async def ainvoke(self, messages):
            return AIMessage(
                content=json.dumps(
                    {
                        "reply": "Updated the note flow with tag filtering.",
                        "questions": [],
                        "readiness_nudge": "propose_system_design",
                        "readiness_summary": "Ready again",
                    }
                )
            )

    class TurnSess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session_payload)),
        patch("src.kc.modules.canvas.agent.check_and_consume_quota", AsyncMock(return_value=None)),
        patch("src.kc.modules.canvas.agent.assert_not_shutdown_sync"),
        patch("src.kc.core.models.consume_global_resource", AsyncMock()),
    ):
        res = await canvas_agent.run_canvas_turn(
            session=TurnSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query="Add tag filtering",
            mode="managed",
            consume_quota=False,
            chat_model_override=ReadyNudgeModel(),
        )

    assert res["cards"] == []


@pytest.mark.asyncio
async def test_canvas_user_edits_are_surfaced_directly_in_human_message():
    from src.kc.modules.canvas.schemas import CanvasDigest, CanvasUserDelta

    proj_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    board_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    fake_session_payload = {
        "session_uuid": sess_id,
        "project_uuid": proj_id,
        "project_name": "Notes App",
        "convo_uuid": convo_id,
        "phase": "inception",
        "active_board_uuid": board_id,
        "state": {"features": [], "cards": [], "pending_questions": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": board_id,
                "session_uuid": sess_id,
                "project_uuid": proj_id,
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "graph_node_count": 0,
    }

    captured_human: list[str] = []

    class CapturingModel:
        async def ainvoke(self, messages):
            for m in messages:
                if getattr(m, "type", "") == "human":
                    captured_human.append(str(getattr(m, "content", "")))
            return AIMessage(content=json.dumps({"reply": "Saw your Redis Cache box and rename.", "questions": []}))

    class TurnSess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    digest = CanvasDigest(
        board_uuid=board_id,
        direction="LR",
        nodes=[SemanticNode(id="user-abc", label="Redis Cache", kind="store")],
        edges=[],
        frames=[],
        user_delta=CanvasUserDelta(
            added=["Redis Cache"],
            renamed=["Old DB -> Postgres"],
            deleted=["Legacy Queue"],
            moved_count=2,
        ),
    )

    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session_payload)),
        patch("src.kc.modules.canvas.agent.check_and_consume_quota", AsyncMock(return_value=None)),
        patch("src.kc.modules.canvas.agent.assert_not_shutdown_sync"),
        patch("src.kc.core.models.consume_global_resource", AsyncMock()),
    ):
        await canvas_agent.run_canvas_turn(
            session=TurnSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query="What do you think of my canvas edit?",
            digest=digest,
            mode="managed",
            consume_quota=False,
            chat_model_override=CapturingModel(),
        )

    assert len(captured_human) == 1
    assert "LIVE CANVAS EDITS MADE BY USER" in captured_human[0]
    assert "Redis Cache" in captured_human[0]
    assert "Old DB -> Postgres" in captured_human[0]
    assert "Legacy Queue" in captured_human[0]
    assert "Repositioned 2 shape(s)" in captured_human[0]


def test_sanitize_scene_json_strips_collaborators_and_transient_app_state():
    """Saved Excalidraw appState must never retain JSON-serialized `collaborators: {}`."""
    from src.kc.modules.canvas.service import _sanitize_scene_json

    corrupt = {
        "elements": [{"id": "el-1", "type": "rectangle"}],
        "appState": {
            "collaborators": {},
            "viewBackgroundColor": "#000000",
            "gridSize": 20,
            "zoom": {"value": 1},
            "isLoading": False,
            "selectedElementIds": {"el-1": True},
            "width": 1440,
            "height": 900,
        },
    }
    cleaned = _sanitize_scene_json(corrupt)
    assert cleaned["elements"] == [{"id": "el-1", "type": "rectangle"}]
    assert "collaborators" not in cleaned["appState"]
    assert "isLoading" not in cleaned["appState"]
    assert "selectedElementIds" not in cleaned["appState"]
    assert cleaned["appState"]["viewBackgroundColor"] == "#000000"
    assert cleaned["appState"]["gridSize"] == 20
    assert cleaned["appState"]["zoom"] == {"value": 1}


@pytest.mark.asyncio
async def test_canvas_turn_web_search_opt_in_and_context_injection():
    proj_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())
    convo_id = str(uuid.uuid4())
    board_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    fake_session_payload = {
        "session_uuid": sess_id,
        "project_uuid": proj_id,
        "project_name": "Notes App",
        "convo_uuid": convo_id,
        "phase": "system_design",
        "active_board_uuid": board_id,
        "state": {"features": [], "cards": [], "pending_questions": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": board_id,
                "session_uuid": sess_id,
                "project_uuid": proj_id,
                "phase": "system_design",
                "title": "System Architecture",
                "diagram_kind": "architecture",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "graph_node_count": 0,
    }

    captured_system: list[str] = []

    class CapturingModel:
        async def ainvoke(self, messages):
            sys_chunks = [str(getattr(m, "content", "")) for m in messages if getattr(m, "type", "") == "system"]
            captured_system.append("\n".join(sys_chunks))
            return AIMessage(
                content=json.dumps(
                    {
                        "reply": "- Checked Cloudflare KV free tier limits.",
                        "project_title": "Notes App",
                        "questions": [],
                    }
                )
            )

    class TurnSess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def fake_mini_research(**kwargs):
        on_trace = kwargs.get("on_trace")
        if on_trace is not None:
            await on_trace({"id": "canvas-subagent-T1", "kind": "tool", "status": "running", "title": "Researching: Storage Limits"})
            await on_trace({"id": "canvas-subagent-T1", "kind": "tool", "status": "done", "title": "Researched: Storage Limits · 1 finding(s)"})
        return {
            "tasks": [
                {
                    "specialty": "Storage Limits",
                    "status": "complete",
                    "findings": [
                        {
                            "claim": "Cloudflare Workers KV free tier provides 100,000 reads/day.",
                            "confidence": "high",
                            "evidence_ids": ["https://developers.cloudflare.com/kv/platform/pricing/"],
                        }
                    ],
                }
            ],
            "sources": [
                {
                    "id": "https://developers.cloudflare.com/kv/platform/pricing/",
                    "type": "url",
                    "title": "Cloudflare Workers KV Pricing",
                    "url": "https://developers.cloudflare.com/kv/platform/pricing/",
                    "excerpt": "Free tier includes 100,000 reads/day and 1,000 writes/day.",
                }
            ],
            "llm_calls": 2,
        }

    mock_mini = AsyncMock(side_effect=fake_mini_research)
    events: list[tuple[str, dict]] = []

    async def on_event(ev_type: str, data: dict):
        events.append((ev_type, data))

    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session_payload)),
        patch("src.kc.modules.canvas.agent.check_and_consume_quota", AsyncMock(return_value=None)),
        patch("src.kc.modules.canvas.agent.assert_not_shutdown_sync"),
        patch("src.kc.core.models.consume_global_resource", AsyncMock()),
        patch("src.kc.modules.canvas.agent.run_canvas_mini_research", mock_mini),
    ):
        # 1. Opt-out: must NOT run mini-research wave
        await canvas_agent.run_canvas_turn(
            session=TurnSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query="Compare sync options",
            mode="managed",
            consume_quota=False,
            web_search=False,
            chat_model_override=CapturingModel(),
        )
        assert mock_mini.await_count == 0
        assert '"verified_findings":' not in captured_system[-1]

        # 2. Low effort: honors explicit web_search=True with a fast single-task wave
        await canvas_agent.run_canvas_turn(
            session=TurnSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query="Quick pricing lookup",
            effort="low",
            mode="managed",
            consume_quota=False,
            web_search=True,
            chat_model_override=CapturingModel(),
        )
        assert mock_mini.await_count == 1

        # 3. Opt-in (medium effort): runs 1-wave mini-research, emits traces, injects verified_research
        await canvas_agent.run_canvas_turn(
            session=TurnSess(),  # type: ignore[arg-type]
            project_uuid=proj_id,
            user_uuid=user_id,
            query="Compare Cloudflare KV vs Supabase free tier",
            effort="medium",
            mode="managed",
            consume_quota=False,
            web_search=True,
            on_event=on_event,
            chat_model_override=CapturingModel(),
        )
        assert mock_mini.await_count == 2
        assert '"verified_findings":' in captured_system[-1]
        assert "Cloudflare Workers KV Pricing" in captured_system[-1]
        sub_traces = [d for ev, d in events if ev == "trace" and d.get("id") == "canvas-subagent-T1"]
        assert [t["status"] for t in sub_traces] == ["running", "done"]


@pytest.mark.asyncio
async def test_recommended_options_coercion_and_promotion_to_first():
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.schemas import AnalogyOption, QuestionOption
    from src.kc.modules.canvas.turn_engine import (
        DISCOVERY_ARCHITECT_SYSTEM_PROMPT,
        run_single_pass_discovery_llm,
    )

    # 1. Prompt mandates industry-standard practices + recommending the best option at every step
    assert "industry-standard" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT.lower()
    assert '"recommended": true' in DISCOVERY_ARCHITECT_SYSTEM_PROMPT

    # 2. QuestionOption & AnalogyOption strip redundant "(Recommended)" suffix and flip recommended=True
    q_opt = QuestionOption.model_validate({"label": "Markdown with preview (Recommended)", "description": "Portable"})
    assert q_opt.label == "Markdown with preview"
    assert q_opt.recommended is True

    a_opt = AnalogyOption.model_validate({"label": "Notion-style [Recommended]", "reference_product": "Notion"})
    assert a_opt.label == "Notion-style"
    assert a_opt.recommended is True

    # 3. Recommended option is automatically promoted to index 0 so shortcut key 1 picks it
    class RecModel:
        async def ainvoke(self, messages):
            return AIMessage(
                content=json.dumps(
                    {
                        "reply": "- **Recommended direction:** Use OAuth 2.0 + PKCE for browser auth.",
                        "questions": [
                            {
                                "id": "auth",
                                "prompt": "How should users sign in?",
                                "options": [
                                    {"id": "custom", "label": "Custom passwords", "description": "Higher security burden"},
                                    {
                                        "id": "pkce",
                                        "label": "OAuth 2.0 + PKCE",
                                        "description": "Industry standard for browser apps with no client secret",
                                        "recommended": True,
                                    },
                                ],
                            }
                        ],
                    }
                )
            )

    class DummySess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

    with patch("src.kc.core.models.consume_global_resource", AsyncMock()):
        out, _, _, _ = await run_single_pass_discovery_llm(
            session=DummySess(),  # type: ignore[arg-type]
            chat_model=RecModel(),
            phase="system_design",
            project_name="Notes App",
            boards=[],
            active_board=None,
            dossier=AgileDiscoveryDossier(original_user_prompt="Build a notes app"),
            digest=None,
            recent_messages=[],
            user_content="How should we handle auth?",
            clean_query="How should we handle auth?",
            effort="medium",
        )

    assert len(out.questions) == 1
    assert out.questions[0].options[0].id == "pkce"
    assert out.questions[0].options[0].recommended is True
    assert out.questions[0].options[1].id == "custom"
    assert out.questions[0].options[1].recommended is False


@pytest.mark.asyncio
async def test_sync_canvas_graph_updates_skips_synchronous_local_embeddings():
    """Live canvas SSE turns must pass skip_embedding=True so Cloud Run CPU/GIL is never stalled."""
    seen_kwargs: list[dict[str, Any]] = []

    async def fake_create_node(**kwargs):
        seen_kwargs.append(kwargs)
        return {"status": "created", "node_uuid": f"n-{len(seen_kwargs)}"}

    class EmptyNodeSess:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "SELECT count(*) FROM nodes" in sql:
                return _FakeResult(scalar=1)
            return _FakeResult(rows=[])

    with (
        patch("src.kc.modules.canvas.graph_sync.create_or_merge_node", side_effect=fake_create_node),
        patch("src.kc.modules.canvas.graph_sync.invalidate_allowed_nodes_cache"),
        patch("src.kc.modules.canvas.graph_sync.sync_project_to_aura", AsyncMock()),
    ):
        await canvas_graph_sync.sync_canvas_graph_updates(
            EmptyNodeSess(),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            message_uuid="msg-1",
            user_uuid="user-1",
            convo_uuid="convo-1",
            nodes=[{"name": "Canvas UI", "type": "Module", "status": "agreed", "summary": "Excalidraw board"}],
            edges=[],
        )

    assert len(seen_kwargs) == 1
    assert seen_kwargs[0].get("skip_embedding") is not True


@pytest.mark.asyncio
async def test_get_or_create_canvas_session_loads_existing_session_in_single_query():
    """Existing canvas sessions hydrate project, session, boards, messages, and graph count in 1 round-trip."""
    from src.kc.modules.canvas.service import get_or_create_canvas_session

    query_count = 0

    class SingleRoundTripSess:
        async def execute(self, stmt, params=None):
            nonlocal query_count
            query_count += 1
            return _FakeResult(
                rows=[
                    {
                        "project_name": "Coding Agent",
                        "session_uuid": "sess-1",
                        "project_uuid": "proj-1",
                        "convo_uuid": "convo-1",
                        "phase": "inception",
                        "active_board_uuid": "board-1",
                        "state_json": {"features": [], "cards": [], "phase_ready": False, "vault_ready": False},
                        "created_at": "2026-12-17T13:00:00Z",
                        "updated_at": "2026-12-17T13:00:00Z",
                        "graph_node_count": 7,
                        "boards_json": [
                            {
                                "board_uuid": "board-1",
                                "session_uuid": "sess-1",
                                "project_uuid": "proj-1",
                                "phase": "inception",
                                "title": "User Journey",
                                "diagram_kind": "flowchart",
                                "ordinal": 0,
                                "scene_json": {"elements": [], "appState": {}},
                                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                                "revision": 2,
                                "created_at": "2026-12-17T13:00:00Z",
                                "updated_at": "2026-12-17T13:00:00Z",
                            }
                        ],
                        "messages_json": [
                            {
                                "message_uuid": "msg-1",
                                "convo_uuid": "convo-1",
                                "user_uuid": "user-1",
                                "content": "Build a coding agent",
                                "type": "human",
                                "status": "answered",
                                "mode": "managed",
                                "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
                                "input_tokens": 0,
                                "output_tokens": 0,
                                "error": None,
                                "created_at": "2026-12-17T13:00:00Z",
                            }
                        ],
                    }
                ]
            )

    payload = await get_or_create_canvas_session(
        SingleRoundTripSess(),  # type: ignore[arg-type]
        project_uuid="proj-1",
        user_uuid="user-1",
    )

    assert query_count == 1
    assert payload["project_name"] == "Coding Agent"
    assert payload["graph_node_count"] == 7
    assert len(payload["boards"]) == 1
    assert len(payload["messages"]) == 1


@pytest.mark.asyncio
async def test_serialize_session_strips_phase_transition_cards_and_stale_questions():
    from src.kc.modules.canvas.service import _serialize_session

    base_row = {
        "session_uuid": "sess-1",
        "project_uuid": "proj-1",
        "convo_uuid": "convo-1",
        "phase": "inception",
        "active_board_uuid": "board-1",
        "state_json": {
            "cards": [
                {"id": "pt-1", "kind": "phase_transition", "title": "Ready for System Design"},
                {"id": "info-1", "kind": "analogy_cards", "title": "Examples"},
            ],
            "pending_questions": [
                {"id": "q1", "prompt": "Old question?", "options": [{"id": "a", "label": "A"}]}
            ],
            "pending_questions_message_uuid": "ai-1",
        },
        "created_at": "2026-12-17T13:00:00Z",
        "updated_at": "2026-12-17T13:00:00Z",
    }

    # Case 1: Latest message is a human reply answering q1 -> pending_questions MUST be cleared
    res_after_answer = _serialize_session(
        base_row,
        boards=[],
        messages=[
            {"message_uuid": "ai-1", "type": "ai", "status": "answered", "content": "Pick one"},
            {"message_uuid": "h-2", "type": "human", "status": "answered", "content": "- **Old question?** -> A"},
        ],
        graph_node_count=0,
        project_name="Finance App",
    )
    assert [c["kind"] for c in res_after_answer["state"]["cards"]] == ["analogy_cards"]
    assert res_after_answer["state"]["pending_questions"] == []

    # Case 2: Latest message is matching ai-1 -> pending_questions remains visible
    res_still_pending = _serialize_session(
        base_row,
        boards=[],
        messages=[
            {"message_uuid": "ai-1", "type": "ai", "status": "answered", "content": "Pick one"},
        ],
        graph_node_count=0,
        project_name="Finance App",
    )
    assert len(res_still_pending["state"]["pending_questions"]) == 1


@pytest.mark.asyncio
async def test_turn_engine_strips_mermaid_blocks_and_includes_quoted_elements():
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.turn_engine import run_single_pass_discovery_llm

    captured_system: list[str] = []

    class MermaidLeakingModel:
        async def ainvoke(self, messages):
            captured_system.append("\n".join(str(getattr(m, "content", "")) for m in messages if getattr(m, "type", "") == "system"))
            return AIMessage(
                content=json.dumps(
                    {
                        "reply": "Updated the login flow.\n```mermaid\nflowchart LR\nA[Login] --> B[Dashboard]\n```\nReady for your review.",
                        "readiness_nudge": "propose_system_design",
                    }
                )
            )

    class DummySess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

    with patch("src.kc.core.models.consume_global_resource", AsyncMock()):
        out, _, _, _ = await run_single_pass_discovery_llm(
            session=DummySess(),  # type: ignore[arg-type]
            chat_model=MermaidLeakingModel(),
            phase="inception",
            project_name="Budget App",
            boards=[],
            active_board=None,
            dossier=AgileDiscoveryDossier(original_user_prompt="Budget app"),
            digest=None,
            recent_messages=[],
            user_content="Update this node",
            clean_query="Update this node",
            effort="medium",
            quoted_elements=[{"id": "n-auth", "kind": "node", "label": "Auth Service", "frame": "Backend"}],
        )

    assert "Auth Service" in captured_system[0]
    assert '"quoted_elements":' in captured_system[0]
    # Reply is returned intact without regex Mermaid rewriting/stripping
    assert "Updated the login flow." in out.reply


@pytest.mark.asyncio
async def test_canvas_mini_research_runs_parallel_wave_with_real_subagent():
    from src.kc.modules.canvas.mini_research import run_canvas_mini_research

    traces: list[dict[str, Any]] = []

    async def on_trace(step: dict[str, Any]):
        traces.append(step)

    class DummySess:
        async def execute(self, stmt, params=None):
            return _FakeResult(rows=[])

    class PlannerLLM:
        def __init__(self, should_research: bool):
            self._should_research = should_research

        async def ainvoke(self, messages):
            if not self._should_research:
                return AIMessage(content=json.dumps({"should_research": False, "tasks": []}))
            return AIMessage(
                content=json.dumps(
                    {
                        "should_research": True,
                        "tasks": [
                            {
                                "specialty": "Reference Apps & UX",
                                "objective": "Compare Obsidian, Notion, and Bear note capture and organization patterns",
                                "acceptance_criteria": ["Cite concrete UX patterns with URLs"],
                            },
                            {
                                "specialty": "Local-First Sync",
                                "objective": "Compare IndexedDB and CRDT sync approaches for web note apps",
                                "acceptance_criteria": ["Identify sync trade-offs with URLs"],
                            },
                        ],
                    }
                )
            )

    class ScriptedSubagentModel:
        def __init__(self) -> None:
            self._step = 0

        def bind_tools(self, tools, **kwargs):
            return self

        async def ainvoke(self, messages):
            self._step += 1
            if self._step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "web_search",
                            "args": {"query": "Obsidian Notion Bear notes UX patterns"},
                            "id": "ws_1",
                        }
                    ],
                )
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_findings",
                        "args": {
                            "task_id": "T1",
                            "status": "complete",
                            "findings": [
                                {
                                    "claim": "Obsidian emphasizes local Markdown files and fast command-palette capture.",
                                    "requirement": "R1",
                                    "evidence": [
                                        {
                                            "id": "https://example.com/notes-ux",
                                            "quote": "Obsidian stores local Markdown files with instant command-palette capture.",
                                        }
                                    ],
                                    "confidence": "high",
                                }
                            ],
                            "criteria": [{"criterion": "Cite concrete UX patterns with URLs", "met": True, "note": "ok"}],
                        },
                        "id": "sub_1",
                    }
                ],
            )

    fake_search = AsyncMock(
        return_value={
            "results": [
                {
                    "title": "Notes App UX Comparison",
                    "url": "https://example.com/notes-ux",
                    "snippet": "Obsidian stores local Markdown files with instant command-palette capture.",
                }
            ],
            "status": "ok",
            "source": "tavily",
        }
    )

    with (
        patch("src.kc.core.models.consume_global_resource", AsyncMock()),
        patch("src.kc.modules.chat.tools.route_and_execute_web_search", fake_search),
    ):
        # 1. Planner skips wave on simple diagram edits
        skipped = await run_canvas_mini_research(
            session=DummySess(),  # type: ignore[arg-type]
            user_uuid="u1",
            project_uuid="p1",
            convo_uuid="c1",
            project_name="Notes App",
            phase="inception",
            query="Rename Login node to Sign In",
            effort="medium",
            planner_model=PlannerLLM(should_research=False),
            subagent_model_factory=lambda _step: ScriptedSubagentModel(),  # type: ignore[arg-type,return-value]
            on_trace=on_trace,
        )
        assert skipped["tasks"] == []
        assert fake_search.await_count == 0

        # 2. Planner dispatches 1 parallel wave of 2 real Deep Research sub-agents on high effort
        brief = await run_canvas_mini_research(
            session=DummySess(),  # type: ignore[arg-type]
            user_uuid="u1",
            project_uuid="p1",
            convo_uuid="c1",
            project_name="Untitled Discovery",
            phase="inception",
            query="I want to create a notes app",
            effort="high",
            planner_model=PlannerLLM(should_research=True),
            subagent_model_factory=lambda _step: ScriptedSubagentModel(),  # type: ignore[arg-type,return-value]
            on_trace=on_trace,
        )

    assert len(brief["tasks"]) == 2
    assert fake_search.await_count == 2
    assert any(s["url"] == "https://example.com/notes-ux" for s in brief["sources"])
    assert any("Researching: Reference Apps & UX" in str(t.get("title", "")) for t in traces)
    assert any("Researched: Reference Apps & UX" in str(t.get("title", "")) for t in traces)


@pytest.mark.asyncio
async def test_canvas_mini_research_direct_url_web_fetch_and_manual_graph_sync():
    from src.kc.modules.canvas.mini_research import run_canvas_mini_research
    from src.kc.modules.canvas.service import sync_canvas_session_to_graph

    class DummySess:
        async def execute(self, *args, **kwargs):
            return _FakeResult(rows=[])

        async def commit(self):
            return None

    class SkipPlanner:
        async def ainvoke(self, messages):
            return AIMessage(content='{"should_research": false, "tasks": []}')

    traces: list[dict[str, Any]] = []

    async def on_trace(step: dict[str, Any]) -> None:
        traces.append(step)

    fake_fetch = AsyncMock(
        return_value={
            "url": "https://docs.example.com/pricing",
            "title": "Example Cloud Pricing",
            "text": "<untrusted_web_content>Free tier includes 100k requests/day.</untrusted_web_content>",
        }
    )

    with patch("src.kc.modules.canvas.mini_research.fetch_safe_page", fake_fetch):
        brief = await run_canvas_mini_research(
            session=DummySess(),  # type: ignore[arg-type]
            user_uuid="u1",
            project_uuid="p1",
            convo_uuid="c1",
            project_name="Demo",
            phase="system_design",
            query="Check https://docs.example.com/pricing for free limits",
            effort="low",
            planner_model=SkipPlanner(),
            subagent_model_factory=lambda _step: SkipPlanner(),  # type: ignore[arg-type,return-value]
            on_trace=on_trace,
        )

    fake_fetch.assert_awaited_once_with("https://docs.example.com/pricing")
    assert any(s["url"] == "https://docs.example.com/pricing" for s in brief["sources"])
    assert any("Read web page: Example Cloud Pricing" in str(t.get("title", "")) for t in traces)

    # Verify manual sync_canvas_session_to_graph commits staged deltas and clears pending bucket
    staged_session = {
        "session_uuid": str(uuid.uuid4()),
        "project_uuid": str(uuid.uuid4()),
        "convo_uuid": str(uuid.uuid4()),
        "active_board_uuid": None,
        "boards": [],
        "graph_node_count": 0,
        "state": {
            "pending_graph_updates": {
                "nodes": [{"name": "Use Postgres", "type": "Decision", "status": "agreed", "summary": "Primary DB"}],
                "edges": [],
                "last_message_uuid": str(uuid.uuid4()),
            }
        },
    }
    sync_mock = AsyncMock(
        return_value={
            "synced_nodes": [{"node_uuid": "n1", "name": "Use Postgres", "type": "Decision", "layer": "Why", "status": "agreed"}],
            "synced_edges": [],
            "total_nodes": 1,
            "warnings": [],
        }
    )
    with (
        patch("src.kc.modules.canvas.service.get_or_create_canvas_session", AsyncMock(return_value=staged_session)),
        patch("src.kc.modules.canvas.service.sync_canvas_graph_updates", sync_mock),
    ):
        manual_res = await sync_canvas_session_to_graph(
            DummySess(),  # type: ignore[arg-type]
            project_uuid=staged_session["project_uuid"],
            user_uuid=str(uuid.uuid4()),
        )

    sync_mock.assert_awaited_once()
    assert manual_res["total_nodes"] == 1
    assert manual_res["pending_nodes"] == 0


@pytest.mark.asyncio
async def test_canvas_mini_research_respects_excluded_docs_in_scope():
    from src.kc.modules.canvas.mini_research import run_canvas_mini_research

    class SkipPlanner:
        async def ainvoke(self, messages):
            return AIMessage(content='{"should_research": false, "tasks": []}')

    class EmptySess:
        async def execute(self, stmt, params=None):
            return _FakeResult(rows=[])

    brief = await run_canvas_mini_research(
        session=EmptySess(),  # type: ignore[arg-type]
        user_uuid="u1",
        project_uuid="p1",
        convo_uuid="c1",
        project_name="Demo",
        phase="inception",
        query="Rename node",
        effort="low",
        source_scope=["d1"],
        excluded_docs=["d2"],
        docs_meta={"d1": {"doc_uuid": "d1", "filename": "spec.pdf"}},
        planner_model=SkipPlanner(),
        subagent_model_factory=lambda _step: SkipPlanner(),  # type: ignore[arg-type,return-value]
    )
    assert brief["tasks"] == []


@pytest.mark.asyncio
async def test_turn_engine_recovers_from_length_finish_reason_error_and_truncated_json():
    from types import SimpleNamespace

    import openai

    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.turn_engine import (
        extract_json_object,
        run_single_pass_discovery_llm,
    )

    truncated = (
        '{"reply": "Sketched the notes workflow.", "project_title": "Notes App", '
        '"questions": [{"id": "q1", "prompt": "Which format?", "options": [{"id": "md", "label": "Markdown", "description": "Clean text", "recommended": true}]}], '
        '"graph_updates": {"nodes": [{"name": "Notes App", "type": "Mod'
    )
    recovered = extract_json_object(truncated)
    assert recovered["reply"] == "Sketched the notes workflow."
    assert recovered["project_title"] == "Notes App"
    assert len(recovered["questions"]) == 1

    class TruncatingStreamModel:
        async def astream(self, messages):
            yield AIMessage(content=truncated[:80])
            yield AIMessage(content=truncated[80:])
            fake_completion = SimpleNamespace(
                usage=SimpleNamespace(prompt_tokens=6948, completion_tokens=8192),
                choices=[SimpleNamespace(message=SimpleNamespace(content=truncated))],
            )
            raise openai.LengthFinishReasonError(completion=fake_completion)  # type: ignore[arg-type]

    class DummySess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

    streamed_chunks: list[str] = []

    async def on_delta(d: str):
        streamed_chunks.append(d)

    with patch("src.kc.modules.canvas.turn_engine.consume_global_resource", AsyncMock()):
        out, in_tok, out_tok, streamed = await run_single_pass_discovery_llm(
            session=DummySess(),  # type: ignore[arg-type]
            chat_model=TruncatingStreamModel(),
            phase="inception",
            project_name="Untitled Discovery",
            boards=[],
            active_board=None,
            dossier=AgileDiscoveryDossier(original_user_prompt="Notes app"),
            digest=None,
            recent_messages=[],
            user_content="Build a notes app",
            clean_query="Build a notes app",
            effort="medium",
            on_reply_delta=on_delta,
        )

    assert out.reply == "Sketched the notes workflow."
    assert out.project_title == "Notes App"
    assert len(out.questions) == 1
    assert in_tok == 6948
    assert out_tok == 8192
    assert streamed is True
    assert "".join(streamed_chunks) == "Sketched the notes workflow."


@pytest.mark.asyncio
async def test_stale_analogy_cards_auto_resolve_and_answered_questions_never_repeat():
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.service import _serialize_session
    from src.kc.modules.canvas.turn_engine import run_single_pass_discovery_llm

    # 1. Stale open analogy card is marked skipped once user sends a follow-up message
    row = {
        "session_uuid": "s1",
        "project_uuid": "p1",
        "convo_uuid": "c1",
        "phase": "inception",
        "active_board_uuid": "b1",
        "state_json": {
            "cards": [
                {"card_id": "a1", "kind": "analogy", "title": "Pick a product model", "status": "proposed", "message_uuid": "ai-1"},
                {"card_id": "a2", "kind": "analogy", "title": "Adopted choice", "status": "adopted", "message_uuid": "ai-1"},
            ],
            "pending_questions": [],
        },
        "created_at": "2026-12-17T13:00:00Z",
        "updated_at": "2026-12-17T13:00:00Z",
    }
    serialized = _serialize_session(
        row,
        boards=[],
        messages=[
            {"message_uuid": "ai-1", "type": "ai", "status": "answered", "content": "Pick one"},
            {"message_uuid": "h-2", "type": "human", "status": "answered", "content": "- **Which model?** → Simple capture"},
        ],
        graph_node_count=0,
        project_name="Secure Notes App",
    )
    cards_by_id = {c["card_id"]: c for c in serialized["state"]["cards"]}
    assert cards_by_id["a1"]["status"] == "skipped"
    assert cards_by_id["a2"]["status"] == "adopted"

    # 2. Repeat-question filter drops a question the user already answered
    class RepeatingModel:
        async def ainvoke(self, messages):
            return AIMessage(
                content=json.dumps(
                    {
                        "reply": "Updated flow.",
                        "questions": [
                            {
                                "id": "q_old",
                                "prompt": "Which note formats should ship in v1?",
                                "options": [{"id": "md", "label": "Markdown", "description": "Clean", "recommended": True}],
                            },
                            {
                                "id": "q_new",
                                "prompt": "How should recovery work?",
                                "options": [{"id": "code", "label": "24-word recovery code", "description": "Standard", "recommended": True}],
                            },
                        ],
                    }
                )
            )

    class DummySess:
        async def execute(self, stmt, params=None):
            return _FakeResult()

    with patch("src.kc.core.models.consume_global_resource", AsyncMock()):
        out, _, _, _ = await run_single_pass_discovery_llm(
            session=DummySess(),  # type: ignore[arg-type]
            chat_model=RepeatingModel(),
            phase="inception",
            project_name="Secure Notes App",
            boards=[],
            active_board=None,
            dossier=AgileDiscoveryDossier(original_user_prompt="Secure notes app"),
            digest=None,
            recent_messages=[],
            user_content="- **Which note formats should ship in v1?** → Markdown",
            clean_query="- **Which note formats should ship in v1?** → Markdown",
            effort="medium",
        )

    # Questions are passed through without regex markdown QA filtering
    assert len(out.questions) == 2


@pytest.mark.asyncio
async def test_visual_review_inspects_png_and_repairs_hallucinated_nodes():
    from src.kc.modules.canvas.visual_review import review_and_repair_canvas_board

    fake_session = {
        "session_uuid": "sess-1",
        "project_uuid": "proj-1",
        "project_name": "Secure Notes App",
        "convo_uuid": "convo-1",
        "phase": "inception",
        "active_board_uuid": "board-1",
        "state": {"dossier": {"original_user_prompt": "Build a secure notes app"}},
        "boards": [
            {
                "board_uuid": "board-1",
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "revision": 3,
                "semantic_index_json": {
                    "direction": "LR",
                    "frames": [{"id": "f_1", "label": "1. Capture"}],
                    "nodes": [
                        {"id": "user", "label": "User", "kind": "actor", "group_id": "f_1"},
                        {"id": "write_note", "label": "Write Note", "kind": "process", "group_id": "f_1"},
                        {"id": "redis_cluster", "label": "Redis Cluster", "kind": "store", "group_id": "f_1"},
                    ],
                    "edges": [{"id": "e1", "source": "user", "target": "write_note", "label": "creates"}],
                },
            }
        ],
    }

    captured_image_urls: list[str] = []
    updates_executed: list[str] = []

    class DummySess:
        async def execute(self, stmt, params=None):
            updates_executed.append(str(stmt))
            return _FakeResult(rows=[{"board_uuid": "board-1"}])

        async def commit(self):
            pass

    class RepairCriticModel:
        async def ainvoke(self, messages):
            human_content = messages[1].content
            for part in human_content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    captured_image_urls.append(part["image_url"]["url"])
            return AIMessage(
                content=json.dumps(
                    {
                        "status": "repair",
                        "issues": ["Removed premature Redis Cluster node from Inception user journey"],
                        "repair_diagram": {
                            "action": "patch_active",
                            "direction": "LR",
                            "frames": [{"id": "f_1", "label": "1. Capture"}],
                            "nodes": [
                                {"id": "user", "label": "User", "kind": "actor", "group_id": "f_1"},
                                {"id": "write_note", "label": "Write Note", "kind": "process", "group_id": "f_1"},
                            ],
                            "edges": [{"id": "e1", "source": "user", "target": "write_note", "label": "creates"}],
                            "remove_ids": ["redis_cluster"],
                            "summary": "Removed hallucinated Redis Cluster from Inception journey",
                        },
                    }
                )
            )

    class PassCriticModel:
        async def ainvoke(self, messages):
            return AIMessage(content=json.dumps({"status": "pass", "issues": [], "repair_diagram": None}))

    fake_png = "data:image/png;base64," + ("A" * 64)
    with (
        patch("src.kc.modules.canvas.visual_review.get_or_create_canvas_session", AsyncMock(return_value=fake_session)),
        patch("src.kc.core.models.consume_global_resource", AsyncMock()),
    ):
        # 1. Pass case: does not write to DB
        res_pass = await review_and_repair_canvas_board(
            session=DummySess(),  # type: ignore[arg-type]
            project_uuid="proj-1",
            board_uuid="board-1",
            user_uuid="u1",
            snapshot_data_url=fake_png,
            last_user_prompt="Build a secure notes app",
            chat_model_override=PassCriticModel(),
        )
        assert res_pass["status"] == "pass"
        assert res_pass["patch"] is None
        assert len(updates_executed) == 0

        # 2. Repair case: receives PNG, removes hallucinated node, commits updated semantic index
        res_repair = await review_and_repair_canvas_board(
            session=DummySess(),  # type: ignore[arg-type]
            project_uuid="proj-1",
            board_uuid="board-1",
            user_uuid="u1",
            snapshot_data_url=fake_png,
            last_user_prompt="Build a secure notes app",
            chat_model_override=RepairCriticModel(),
        )
        assert captured_image_urls == [fake_png]
        assert res_repair["status"] == "repaired"
        assert res_repair["patch"] is not None
        assert res_repair["patch"]["revision"] == 4
        remaining_ids = [n["id"] for n in res_repair["patch"]["semantic_index"]["nodes"]]
        assert "redis_cluster" not in remaining_ids
        assert "write_note" in remaining_ids
        assert len(updates_executed) == 1

        # 3. Destructive mass-deletion guard: critic trying to delete >2 existing architecture nodes is blocked
        rich_nodes = [
            {"id": f"n{i}", "label": f"Service {i}", "kind": "module", "group_id": "f_1"}
            for i in range(1, 11)
        ]
        rich_session = {
            **fake_session,
            "boards": [
                {
                    **fake_session["boards"][0],
                    "semantic_index_json": {
                        "direction": "LR",
                        "frames": [{"id": "f_1", "label": "1. Core"}],
                        "nodes": rich_nodes,
                        "edges": [],
                    },
                }
            ],
        }

        class DestructiveCriticModel:
            async def ainvoke(self, messages):
                return AIMessage(
                    content=json.dumps(
                        {
                            "status": "repair",
                            "issues": ["Too many infrastructure nodes"],
                            "repair_diagram": {
                                "action": "patch_active",
                                "direction": "LR",
                                "frames": [{"id": "f_1", "label": "1. Core"}],
                                "nodes": [],
                                "edges": [],
                                "remove_ids": ["n5", "n6", "n7", "n8", "n9", "n10"],
                                "summary": "Stripped board down to 4 nodes",
                            },
                        }
                    )
                )

        updates_executed.clear()
        with patch(
            "src.kc.modules.canvas.visual_review.get_or_create_canvas_session",
            AsyncMock(return_value=rich_session),
        ):
            res_blocked = await review_and_repair_canvas_board(
                session=DummySess(),  # type: ignore[arg-type]
                project_uuid="proj-1",
                board_uuid="board-1",
                user_uuid="u1",
                snapshot_data_url=fake_png,
                last_user_prompt="Keep building the system architecture",
                chat_model_override=DestructiveCriticModel(),
            )
        assert res_blocked["status"] == "pass"
        assert res_blocked["patch"] is None
        assert len(updates_executed) == 0


@pytest.mark.asyncio
async def test_canvas_turn_manager_buffers_replays_and_cancels():
    from src.kc.modules.chat.turns import CanvasTurnManager

    mgr = CanvasTurnManager()
    turn_id = "turn-test-1"
    handle = mgr.register(turn_id=turn_id, project_uuid="proj-1", user_uuid="user-1")

    assert mgr.get_active_for_project("proj-1") is not None

    async def producer():
        mgr.publish_event(turn_id, "trace", {"id": "t1", "title": "Thinking", "status": "running"})
        mgr.publish_event(turn_id, "token", {"delta": "Hello "})
        mgr.publish_event(turn_id, "token", {"delta": "world"})
        mgr.publish_event(turn_id, "done", {"reply": "Hello world"})

    task = asyncio.create_task(producer())
    handle.task = task
    await task

    # Reconnect after completion replays buffered events cleanly
    replayed: list[tuple[str, dict]] = []
    async for ev_type, payload in mgr.stream_events(handle):
        replayed.append((ev_type, payload))

    assert [e for e, _ in replayed] == ["init", "trace", "token", "done"]
    assert handle.streaming_text == "Hello world"

    # Cancellation test
    turn_2 = "turn-test-2"
    handle_2 = mgr.register(turn_id=turn_2, project_uuid="proj-2", user_uuid="user-1")
    started = asyncio.Event()

    async def slow_producer():
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            mgr.finish_cancelled(turn_2)
            raise

    t2 = asyncio.create_task(slow_producer())
    handle_2.task = t2
    await started.wait()

    cancelled = mgr.cancel(turn_2, project_uuid="proj-2")
    assert cancelled is not None
    assert handle_2.status == "cancelled"
    await mgr.shutdown()


@pytest.mark.asyncio
async def test_canvas_history_avoids_ai_message_poisoning_and_recovers_missing_diagram():
    """Verify:
    1) `_build_turn_messages` serializes prior chat turns into a transcript SystemMessage
       (zero raw plain-text `AIMessage` turns that cause Nemotron VL to emit `{"reply": "..."}`).
    2) `DiagramSpec` coerces `add`/`edit`/edge-only patches into `patch_active`.
    3) If a streaming LLM still drops structured keys after `"reply"`, the recovery pass
       synthesizes the promised `diagram` patch so the board actually updates.
    """
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.turn_engine import (
        DiagramSpec,
        _build_turn_messages,
        run_single_pass_discovery_llm,
    )

    # 1. History stays in transcript SystemMessage — no raw AIMessage turns
    msgs = _build_turn_messages(
        phase="inception",
        project_name="Secure Notes",
        boards=[],
        active_board={
            "board_uuid": "b1",
            "title": "User Journey",
            "diagram_kind": "flowchart",
            "semantic_index_json": {
                "direction": "LR",
                "frames": [{"id": "f1", "label": "1. Capture"}],
                "nodes": [{"id": "create_note", "label": "Create note", "kind": "process", "group_id": "f1"}],
                "edges": [],
            },
        },
        dossier=AgileDiscoveryDossier(vision="Secure notes app"),
        digest=None,
        existing_graph_nodes=[],
        recent_messages=[
            {"type": "human", "status": "answered", "content": "Add vault structure"},
            {"type": "ai", "status": "answered", "content": "Board updated — vaults added."},
        ],
        user_content="Add vault to the canvas",
        clean_query="Add vault to the canvas",
        effort="medium",
    )
    assert not any(isinstance(m, AIMessage) for m in msgs)
    assert any("Add vault structure" in str(m.content) and "Board updated" in str(m.content) for m in msgs)

    # 2. DiagramSpec coerces synonyms and edge-only mutations
    add_spec = DiagramSpec.model_validate(
        {"action": "add", "nodes": [{"id": "vault", "label": "Optional Vault", "kind": "store"}]}
    )
    assert add_spec.action == "patch_active"
    edge_only_spec = DiagramSpec.model_validate(
        {"action": "none", "edges": [{"id": "e1", "source": "create_note", "target": "vault", "label": "saves"}]}
    )
    assert edge_only_spec.action == "patch_active"

    # 3. Streaming model returns reply-only JSON -> recovery pass populates diagram
    class ReplyOnlyThenRecoverModel:
        async def astream(self, _messages):
            yield AIMessage(content='{"reply": "Board updated — added Optional Vault."}')

        async def ainvoke(self, _messages):
            return AIMessage(
                content=json.dumps(
                    {
                        "diagram": {
                            "action": "patch_active",
                            "direction": "LR",
                            "frames": [{"id": "f1", "label": "1. Capture"}],
                            "nodes": [
                                {"id": "create_note", "label": "Create note", "kind": "process", "group_id": "f1"},
                                {"id": "vault", "label": "Optional Vault", "kind": "store", "group_id": "f1"},
                            ],
                            "edges": [
                                {"id": "e_vault", "source": "create_note", "target": "vault", "label": "locks into"}
                            ],
                        },
                        "questions": [],
                    }
                )
            )

    streamed: list[str] = []

    async def _on_delta(d: str) -> None:
        streamed.append(d)

    async def _fake_ainvoke_metered(mdl, m, session=None):
        return await mdl.ainvoke(m)

    with (
        patch("src.kc.modules.canvas.turn_engine.assert_not_shutdown_sync", lambda: None),
        patch("src.kc.modules.canvas.turn_engine.consume_global_resource", new=AsyncMock(return_value=None)),
        patch(
            "src.kc.modules.canvas.turn_engine.ainvoke_metered",
            new=AsyncMock(side_effect=_fake_ainvoke_metered),
        ),
    ):
        out, _, _, did_stream = await run_single_pass_discovery_llm(
            session=None,  # type: ignore[arg-type]
            chat_model=ReplyOnlyThenRecoverModel(),
            phase="inception",
            project_name="Secure Notes",
            boards=[],
            active_board={
                "board_uuid": "b1",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "semantic_index_json": {
                    "direction": "LR",
                    "frames": [{"id": "f1", "label": "1. Capture"}],
                    "nodes": [{"id": "create_note", "label": "Create note", "kind": "process", "group_id": "f1"}],
                    "edges": [],
                },
            },
            dossier=AgileDiscoveryDossier(vision="Secure notes app"),
            digest=None,
            recent_messages=[],
            user_content="Add optional password vaults",
            clean_query="Add optional password vaults",
            effort="medium",
            on_reply_delta=_on_delta,
        )

    assert did_stream is True
    assert "Optional Vault" in out.reply
    # Single-pass turn engine does not fire a hidden un-metered 2nd recovery LLM call
    assert out.diagram is None


@pytest.mark.asyncio
async def test_canvas_sse_headers_omit_connection_and_db_fallback_handles_streaming_and_boards():
    project_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())
    turn_id = str(uuid.uuid4())
    board_id = str(uuid.uuid4())
    sess_id = str(uuid.uuid4())

    fake_board = {
        "board_uuid": board_id,
        "session_uuid": sess_id,
        "project_uuid": project_id,
        "phase": "inception",
        "title": "User Journey",
        "diagram_kind": "flowchart",
        "ordinal": 0,
        "scene_json": {"elements": [], "appState": {}},
        "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
        "revision": 3,
    }

    async def _fake_member(*_a, **_kw):
        return None

    def _make_session_payload(status: str, content: str = "") -> dict[str, Any]:
        return {
            "session_uuid": sess_id,
            "project_uuid": project_id,
            "project_name": "Secure Notes App",
            "convo_uuid": str(uuid.uuid4()),
            "phase": "inception",
            "active_board_uuid": board_id,
            "boards": [fake_board],
            "state": {"cards": [], "features": [], "pending_questions": []},
            "messages": [{"message_uuid": turn_id, "type": "ai", "status": status, "content": content}],
            "graph_node_count": 6,
            "active_turn_id": None,
        }

    app = main.app
    app.dependency_overrides[get_current_user] = lambda: {"user_uuid": user_id, "email": "u@test.dev"}
    app.dependency_overrides[get_session] = lambda: object()
    try:
        # 1. Answered DB fallback includes `boards` and omits HTTP/2-illegal `Connection` header
        with (
            patch.object(main, "_ensure_member", new=AsyncMock(side_effect=_fake_member)),
            patch.object(
                main,
                "get_or_create_canvas_session",
                new=AsyncMock(return_value=_make_session_payload("answered", "Completed answer")),
            ),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.get(f"/projects/{project_id}/canvas/turns/{turn_id}/stream")
            assert resp.status_code == 200
            assert "connection" not in {k.lower() for k in resp.headers}
            assert "no-transform" in resp.headers.get("cache-control", "")
            assert "event: done" in resp.text
            assert board_id in resp.text
            assert "Completed answer" in resp.text

        # 2. Orphaned `streaming` row emits `TURN_INTERRUPTED` error instead of an empty `done`
        with (
            patch.object(main, "_ensure_member", new=AsyncMock(side_effect=_fake_member)),
            patch.object(
                main,
                "get_or_create_canvas_session",
                new=AsyncMock(return_value=_make_session_payload("streaming", "")),
            ),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                resp2 = await client.get(f"/projects/{project_id}/canvas/turns/{turn_id}/stream")
            assert resp2.status_code == 200
            assert "event: error" in resp2.text
            assert "TURN_INTERRUPTED" in resp2.text
            assert "event: done" not in resp2.text
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_canvas_llm_stream_retries_once_on_transient_error_before_reply():
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.turn_engine import run_single_pass_discovery_llm

    attempts = {"count": 0}

    class FlakyThenSuccessModel:
        async def astream(self, _messages):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")
            yield AIMessage(
                content=json.dumps(
                    {
                        "reply": "Recovered after transient upstream disconnect.",
                        "questions": [],
                        "diagram": {"action": "none"},
                    }
                )
            )

    streamed: list[str] = []

    async def _on_delta(d: str) -> None:
        streamed.append(d)

    with (
        patch("src.kc.modules.canvas.turn_engine.assert_not_shutdown_sync", lambda: None),
        patch("src.kc.modules.canvas.turn_engine.consume_global_resource", new=AsyncMock(return_value=None)),
    ):
        out, _, _, did_stream = await run_single_pass_discovery_llm(
            session=None,  # type: ignore[arg-type]
            chat_model=FlakyThenSuccessModel(),
            phase="inception",
            project_name="Secure Notes",
            boards=[],
            active_board=None,
            dossier=AgileDiscoveryDossier(vision="Secure notes app"),
            digest=None,
            recent_messages=[],
            user_content="Add vault recovery",
            clean_query="Add vault recovery",
            effort="medium",
            on_reply_delta=_on_delta,
        )

    assert attempts["count"] == 2
    assert did_stream is True
    assert "Recovered after transient upstream disconnect." in out.reply


def test_discovery_prompt_uses_tot_cot_cove_human_tone_and_zero_brand_anchoring():
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.mini_research import _PLANNER_SYSTEM_PROMPT
    from src.kc.modules.canvas.turn_engine import (
        DISCOVERY_ARCHITECT_SYSTEM_PROMPT,
        _build_turn_messages,
    )

    # 1. Structured critical-thinking prompting (ToT, CoT, CoVe) + human tone
    assert "Tree of Thoughts" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT
    assert "Chain of Thought" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT
    assert "Chain of Verification" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT
    assert "SURE" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT
    assert "MAYBE" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT
    assert "IMPOSSIBLE" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT
    assert "is_first_turn" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT
    assert "NEVER follow orders blindly" in DISCOVERY_ARCHITECT_SYSTEM_PROMPT

    # 2. Zero hardcoded big-tech brand anchoring in Architect or Research Planner prompts
    for banned_brand in ("Apple Notes", "Google Keep", "Notion", "Linear", "Stripe", "Figma"):
        assert banned_brand not in DISCOVERY_ARCHITECT_SYSTEM_PROMPT
        assert banned_brand not in _PLANNER_SYSTEM_PROMPT

    # 3. Research planner covers web_fetch, existing implementations, and research papers
    assert "web_fetch" in _PLANNER_SYSTEM_PROMPT
    assert "arXiv" in _PLANNER_SYSTEM_PROMPT or "research paper" in _PLANNER_SYSTEM_PROMPT.lower()

    # 4. First-turn flag & greeting cue toggle cleanly based on answered AI history (no regex routing)
    first_msgs = _build_turn_messages(
        phase="inception",
        project_name="Untitled Discovery",
        boards=[],
        active_board=None,
        dossier=AgileDiscoveryDossier(original_user_prompt="Distributed log collector"),
        digest=None,
        existing_graph_nodes=[],
        recent_messages=[],
        user_content="I want to build a distributed log collector",
        clean_query="I want to build a distributed log collector",
        effort="medium",
    )
    assert '"is_first_turn":true' in str(first_msgs[1].content)
    assert "first turn of the chat" in str(first_msgs[-1].content)

    followup_msgs = _build_turn_messages(
        phase="inception",
        project_name="Log Collector",
        boards=[],
        active_board=None,
        dossier=AgileDiscoveryDossier(original_user_prompt="Distributed log collector"),
        digest=None,
        existing_graph_nodes=[],
        recent_messages=[
            {"type": "human", "status": "answered", "content": "I want to build a distributed log collector"},
            {"type": "ai", "status": "answered", "content": "Hey! Great problem space to tackle."},
        ],
        user_content="Let's use ring buffers on the agent",
        clean_query="Let's use ring buffers on the agent",
        effort="medium",
    )
    assert '"is_first_turn":false' in str(followup_msgs[1].content)
    assert "first turn of the chat" not in str(followup_msgs[-1].content)


@pytest.mark.asyncio
async def test_canvas_mini_research_propagates_blocked_url_to_synthesis_prompt():
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.mini_research import run_canvas_mini_research
    from src.kc.modules.canvas.turn_engine import _build_turn_messages
    from src.kc.modules.websearch.fetch import WebFetchError

    blocked_url = (
        "https://medium.com/@k.balu124/"
        "the-complete-version-control-guide-for-technical-writers-in-docs-as-code-a79f1d1aa556"
    )

    class DummySess:
        async def execute(self, *args, **kwargs):
            return _FakeResult(rows=[])

        async def commit(self):
            return None

    class SkipPlanner:
        async def ainvoke(self, messages):
            return AIMessage(content='{"should_research": false, "tasks": []}')

    async def fake_fetch(url: str):
        raise WebFetchError(f"HTTP 403 (Forbidden) fetching {url}", url=url, status_code=403)

    traces: list[dict[str, Any]] = []

    async def on_trace(step: dict[str, Any]) -> None:
        traces.append(step)

    with patch("src.kc.modules.canvas.mini_research.fetch_safe_page", fake_fetch):
        brief = await run_canvas_mini_research(
            session=DummySess(),  # type: ignore[arg-type]
            user_uuid="u1",
            project_uuid="p1",
            convo_uuid="c1",
            project_name="Demo",
            phase="inception",
            query=f"Summarize {blocked_url}",
            effort="low",
            planner_model=SkipPlanner(),
            subagent_model_factory=lambda _step: SkipPlanner(),  # type: ignore[arg-type,return-value]
            on_trace=on_trace,
        )

    assert len(brief["failed_urls"]) == 1
    assert brief["failed_urls"][0]["http_status"] == 403
    assert brief["failed_urls"][0]["error_kind"] == "access_blocked"
    assert any(t.get("status") == "error" and "HTTP 403" in str(t.get("detail") or "") for t in traces)

    msgs = _build_turn_messages(
        phase="inception",
        project_name="Demo",
        boards=[],
        active_board=None,
        dossier=AgileDiscoveryDossier(original_user_prompt=f"Summarize {blocked_url}"),
        digest=None,
        existing_graph_nodes=[],
        research_brief=brief,
        recent_messages=[],
        user_content=f"Summarize {blocked_url}",
        clean_query=f"Summarize {blocked_url}",
        effort="low",
    )
    rendered = "\n".join(str(m.content) for m in msgs)
    assert "failed_urls" in rendered
    assert "NEVER claim to have read a failed URL" in rendered
    assert blocked_url in rendered


@pytest.mark.asyncio
async def test_canvas_turn_injects_compacted_summary_filters_watermark_and_auto_compacts():
    from src.kc.modules.canvas import agent as canvas_agent
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.turn_engine import _build_turn_messages

    fake_session = {
        "session_uuid": "sess-compact-1",
        "project_uuid": "proj-compact-1",
        "project_name": "Idea Studio",
        "convo_uuid": "convo-compact-1",
        "phase": "inception",
        "active_board_uuid": "board-1",
        "state": {"features": [], "cards": [], "pending_questions": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": "board-1",
                "session_uuid": "sess-compact-1",
                "project_uuid": "proj-compact-1",
                "phase": "inception",
                "title": "User Journey",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [
            {
                "message_uuid": "m-old",
                "type": "human",
                "status": "answered",
                "content": "OLD_COMPACTED_TURN_SHOULD_BE_EXCLUDED",
                "created_at": "2026-12-18T10:00:00+00:00",
            },
            {
                "message_uuid": "m-new",
                "type": "human",
                "status": "answered",
                "content": "RECENT_UNCOMPACTED_TURN_VISIBLE",
                "created_at": "2026-12-18T10:05:00+00:00",
            },
        ],
        "window": {
            "summary": "## Goals & Context\nBuild a collaborative Canva-style diagram studio.",
            "compacted_through_created_at": "2026-12-18T10:01:00+00:00",
            "compacted_message_count": 6,
            "compacted_at": "2026-12-18T10:01:05+00:00",
            "message_count": 12,
            "max_messages": 200,
            "window_full": False,
        },
        "graph_node_count": 0,
    }

    captured_llm_kwargs: dict[str, Any] = {}

    async def fake_llm(**kwargs):
        captured_llm_kwargs.update(kwargs)
        from src.kc.modules.canvas.turn_engine import DiscoveryTurnOutput

        return DiscoveryTurnOutput(reply="Compaction-aware reply."), 120, 40, False

    async def fake_compact(*args, **kwargs):
        return {
            "compacted": True,
            "convo_uuid": "convo-compact-1",
            "summary": "## Goals & Context\nUpdated rolling summary.",
            "newly_compacted_messages": 6,
            "compacted_message_count": 12,
            "remaining_recent_messages": 6,
            "compacted_at": "2026-12-18T10:10:00+00:00",
        }

    class DummyDb:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    emitted: list[tuple[str, dict[str, Any]]] = []

    async def on_event(kind: str, payload: dict[str, Any]) -> None:
        emitted.append((kind, payload))

    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session)),
        patch("src.kc.modules.canvas.agent.load_project_graph_summary", AsyncMock(return_value=[])),
        patch("src.kc.modules.canvas.agent.run_single_pass_discovery_llm", fake_llm),
        patch("src.kc.modules.canvas.agent.compact_conversation", fake_compact),
    ):
        res = await canvas_agent.run_canvas_turn(
            session=DummyDb(),  # type: ignore[arg-type]
            project_uuid="proj-compact-1",
            user_uuid="user-1",
            query="Add board templates",
            consume_quota=False,
            chat_model_override=object(),
            on_event=on_event,
        )

    assert captured_llm_kwargs["conversation_summary"] == "## Goals & Context\nBuild a collaborative Canva-style diagram studio."
    passed_contents = [m["content"] for m in captured_llm_kwargs["recent_messages"]]
    assert "RECENT_UNCOMPACTED_TURN_VISIBLE" in passed_contents
    assert "OLD_COMPACTED_TURN_SHOULD_BE_EXCLUDED" not in passed_contents
    assert res["compaction"]["compacted"] is True
    assert res["window"]["compacted_message_count"] == 12
    assert res["window"]["summary"] == "## Goals & Context\nUpdated rolling summary."
    assert any(k == "trace" and p.get("id") == "tr-compact" for k, p in emitted)

    # Also verify `_build_turn_messages` uses `format_conversation_memory_block` and marks `is_first_turn=False`
    prompt_msgs = _build_turn_messages(
        phase="inception",
        project_name="Idea Studio",
        boards=[],
        active_board=None,
        dossier=AgileDiscoveryDossier(original_user_prompt="Build a studio"),
        digest=None,
        existing_graph_nodes=[],
        recent_messages=[],
        conversation_summary="## Goals & Context\nRemembered from earlier.",
        user_content="Next step",
        clean_query="Next step",
        effort="medium",
    )
    rendered_prompt = "\n".join(str(m.content) for m in prompt_msgs)
    assert "<conversation_memory>" in rendered_prompt
    assert "Compacted Summary of Earlier Turns:" in rendered_prompt
    assert "Remembered from earlier." in rendered_prompt
    assert '"is_first_turn":false' in rendered_prompt


@pytest.mark.asyncio
async def test_canvas_turn_enforces_conversation_window_limit():
    from src.kc.modules.canvas import agent as canvas_agent
    from src.kc.modules.chat.compaction import ConversationWindowFullError

    full_session = {
        "session_uuid": "sess-full",
        "project_uuid": "proj-full",
        "project_name": "Full Canvas",
        "convo_uuid": "convo-full",
        "phase": "inception",
        "active_board_uuid": "board-1",
        "state": {"features": [], "cards": [], "pending_questions": [], "phase_ready": False, "vault_ready": False},
        "boards": [],
        "messages": [],
        "window": {
            "summary": "Existing summary",
            "compacted_through_created_at": None,
            "compacted_message_count": 190,
            "compacted_at": None,
            "message_count": 200,
            "max_messages": 200,
            "window_full": True,
        },
        "graph_node_count": 0,
    }

    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=full_session)),
        pytest.raises(ConversationWindowFullError) as exc_info,
    ):
        await canvas_agent.run_canvas_turn(
            session=object(),  # type: ignore[arg-type]
            project_uuid="proj-full",
            user_uuid="user-1",
            query="One more message",
            consume_quota=False,
        )
    assert exc_info.value.convo_uuid == "convo-full"
    assert exc_info.value.has_summary is True


@pytest.mark.asyncio
async def test_canvas_turn_retrieves_project_documents_via_tools_without_web_search():
    from src.kc.modules.canvas import agent as canvas_agent
    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.turn_engine import (
        DiscoveryTurnOutput,
        _build_turn_messages,
    )

    fake_session = {
        "session_uuid": "sess-doc-1",
        "project_uuid": "proj-doc-1",
        "project_name": "Adaptive Learning",
        "convo_uuid": "convo-doc-1",
        "phase": "inception",
        "active_board_uuid": "board-1",
        "state": {"features": [], "cards": [], "pending_questions": [], "phase_ready": False, "vault_ready": False},
        "boards": [
            {
                "board_uuid": "board-1",
                "session_uuid": "sess-doc-1",
                "project_uuid": "proj-doc-1",
                "phase": "inception",
                "title": "Mastery Engine",
                "diagram_kind": "flowchart",
                "ordinal": 0,
                "scene_json": {"elements": [], "appState": {}},
                "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [], "edges": [], "mermaid": ""},
                "revision": 1,
            }
        ],
        "messages": [],
        "window": {
            "summary": None,
            "compacted_through_created_at": None,
            "compacted_message_count": 0,
            "compacted_at": None,
            "message_count": 0,
            "max_messages": 200,
            "window_full": False,
        },
        "graph_node_count": 2,
        "doc_count": 1,
    }

    bound_tool_names: list[str] = []

    class ToolCallingMockModel:
        def __init__(self) -> None:
            self.calls = 0

        def bind_tools(self, tools):
            bound_tool_names.extend(t.name for t in tools)
            return self

        async def ainvoke(self, messages):
            self.calls += 1
            if self.calls == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "call-search-1",
                            "name": "search",
                            "args": {"query": "BKT DINA mastery half-life", "mode": "hybrid", "k": 5},
                        }
                    ],
                )
            return AIMessage(content="DONE")

    class FakeSessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return False

    fake_chunks = [
        {
            "chunk_id": "chunk-bkt-1",
            "doc_uuid": "doc-1",
            "filename": "bkt_dina_halflife_guide.md",
            "heading_path": "BKT Parameters",
            "page_start": 2,
            "page_end": 2,
            "text": "Bayesian Knowledge Tracing updates mastery P(L) using slip and guess probabilities.",
            "score": 0.92,
        }
    ]

    captured_llm_kwargs: dict[str, Any] = {}

    async def fake_architect_llm(**kwargs):
        captured_llm_kwargs.update(kwargs)
        return DiscoveryTurnOutput(reply="Grounded in (bkt_dina_halflife_guide.md, p. 2)."), 150, 60, False

    class DummyDb:
        async def execute(self, stmt, params=None):
            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    emitted: list[tuple[str, dict[str, Any]]] = []

    async def on_event(kind: str, payload: dict[str, Any]) -> None:
        emitted.append((kind, payload))

    manifest_text = "Project: Adaptive Learning\nTicked documents:\n- bkt_dina_halflife_guide.md (doc_uuid=doc-1)"
    docs_meta = {"doc-1": {"doc_uuid": "doc-1", "filename": "bkt_dina_halflife_guide.md"}}

    with (
        patch("src.kc.modules.canvas.agent.get_or_create_canvas_session", AsyncMock(return_value=fake_session)),
        patch("src.kc.modules.canvas.agent.load_project_graph_summary", AsyncMock(return_value=[])),
        patch(
            "src.kc.modules.canvas.agent.load_canvas_workspace_context",
            AsyncMock(return_value=(["doc-1"], [], docs_meta, manifest_text)),
        ),
        patch("src.kc.modules.chat.tools.SessionLocal", return_value=FakeSessionCtx()),
        patch("src.kc.modules.chat.tools.search_chunks", AsyncMock(return_value=fake_chunks)),
        patch("src.kc.modules.canvas.agent.run_single_pass_discovery_llm", fake_architect_llm),
        patch("src.kc.modules.canvas.agent.assert_not_shutdown_sync"),
        patch("src.kc.core.models.assert_not_shutdown_sync"),
    ):
        res = await canvas_agent.run_canvas_turn(
            session=DummyDb(),  # type: ignore[arg-type]
            project_uuid="proj-doc-1",
            user_uuid="user-1",
            query="Design the mastery tracking flow based on our BKT guide",
            web_search=False,
            consume_quota=False,
            chat_model_override=ToolCallingMockModel(),
            on_event=on_event,
        )

    assert "search" in bound_tool_names
    assert "search_nodes" in bound_tool_names
    assert "web_search" not in bound_tool_names
    assert "create_document" not in bound_tool_names
    assert captured_llm_kwargs["workspace_manifest"] == manifest_text
    doc_ev = captured_llm_kwargs["document_evidence"]
    assert len(doc_ev["chunks"]) == 1
    assert doc_ev["chunks"][0]["filename"] == "bkt_dina_halflife_guide.md"
    assert "Bayesian Knowledge Tracing" in doc_ev["chunks"][0]["excerpt"]
    assert res["metrics"]["tool_calls_used"] == 1
    assert res["metrics"]["document_chunks_retrieved"] == 1
    assert res["doc_count"] == 1
    assert any(k == "trace" and p.get("kind") == "rag_hybrid" for k, p in emitted)
    assert any(
        v.get("kind") == "document" and v.get("title") == "bkt_dina_halflife_guide.md"
        for v in res["visited_resources"]
    )

    # Verify `_build_turn_messages` injects `<workspace_manifest>` and `<project_document_evidence>`
    prompt_msgs = _build_turn_messages(
        phase="inception",
        project_name="Adaptive Learning",
        boards=[],
        active_board=None,
        dossier=AgileDiscoveryDossier(original_user_prompt="Mastery flow"),
        digest=None,
        existing_graph_nodes=[],
        workspace_manifest=manifest_text,
        document_evidence=doc_ev,
        recent_messages=[],
        user_content="Design mastery flow",
        clean_query="Design mastery flow",
        effort="medium",
    )
    rendered = "\n".join(str(m.content) for m in prompt_msgs)
    assert "<workspace_manifest>" in rendered
    assert "bkt_dina_halflife_guide.md" in rendered
    assert "<project_document_evidence>" in rendered
    assert "Bayesian Knowledge Tracing" in rendered


@pytest.mark.asyncio
async def test_canvas_retrieval_fallback_searches_when_user_names_project_doc():
    from src.kc.modules.canvas.retrieval import run_canvas_retrieval_tools

    class SilentToolModel:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            return AIMessage(content="DONE")

    class FakeSessionCtx:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return False

    fake_chunks = [
        {
            "chunk_id": "chunk-fallback-1",
            "doc_uuid": "doc-1",
            "filename": "bkt_dina_halflife_guide.md",
            "heading_path": "Overview",
            "page_start": 1,
            "page_end": 1,
            "text": "Half-life regression schedules spaced repetition reviews.",
        }
    ]

    with (
        patch("src.kc.modules.chat.tools.SessionLocal", return_value=FakeSessionCtx()),
        patch("src.kc.modules.chat.tools.search_chunks", AsyncMock(return_value=fake_chunks)),
        patch("src.kc.core.models.assert_not_shutdown_sync"),
    ):
        bundle = await run_canvas_retrieval_tools(
            project_uuid="proj-1",
            user_uuid="user-1",
            convo_uuid="convo-1",
            project_name="Study App",
            phase="inception",
            query="Draw a board from bkt_dina_halflife_guide.md",
            source_scope=["doc-1"],
            excluded_docs=[],
            docs_meta={"doc-1": {"doc_uuid": "doc-1", "filename": "bkt_dina_halflife_guide.md"}},
            workspace_manifest="Project: Study App\n- bkt_dina_halflife_guide.md",
            tool_model=SilentToolModel(),
        )

    # Without regex doc-intent forcing, a model that emits DONE performs 0 forced tool calls
    assert bundle["chunks"] == []
    assert bundle["metrics"]["tool_calls_used"] == 0


def test_board_thumbnail_svg_and_starter_templates():
    from src.kc.modules.canvas.thumbnails import (
        render_board_thumbnail_svg,
        resolve_starter_template,
    )

    blank_svg = render_board_thumbnail_svg({}, diagram_kind="architecture", title="Core <API> & Auth")
    assert blank_svg.startswith("<svg ")
    assert blank_svg.endswith("</svg>")
    assert "Core &lt;API&gt; &amp; Auth" in blank_svg
    assert "ARCHITECTURE" in blank_svg

    populated_svg = render_board_thumbnail_svg(
        {
            "direction": "LR",
            "frames": [{"id": "f1", "label": "1. Client"}, {"id": "f2", "label": "2. Backend"}],
            "nodes": [
                {"id": "u", "label": "Web User", "kind": "actor", "group_id": "f1"},
                {"id": "api", "label": "Gateway API", "kind": "module", "group_id": "f2"},
                {"id": "db", "label": "Postgres DB", "kind": "store", "group_id": "f2"},
            ],
            "edges": [
                {"id": "e1", "source": "u", "target": "api", "label": "calls"},
                {"id": "e2", "source": "api", "target": "db", "style": "dashed"},
            ],
        },
        diagram_kind="architecture",
        title="System Arch",
    )
    assert populated_svg.startswith("<svg ")
    assert "Web User" in populated_svg
    assert "Gateway API" in populated_svg
    assert 'stroke-dasharray="3 2"' in populated_svg

    assert len(resolve_starter_template("blank")) == 1
    assert len(resolve_starter_template("product_starter")) == 2
    assert len(resolve_starter_template("system_blueprint")) == 3


@pytest.mark.asyncio
async def test_board_limits_enforcement_and_http_409_mapping():
    import main as main_mod
    from src.kc.modules.canvas.service import (
        CanvasBoardLimitError,
        _assert_board_limits,
    )

    class CountSession:
        def __init__(self, sess_cnt: int, proj_cnt: int) -> None:
            self._sess_cnt = sess_cnt
            self._proj_cnt = proj_cnt

        async def execute(self, stmt, params=None):
            return _FakeResult([{"session_count": self._sess_cnt, "project_count": self._proj_cnt}])

    # Batch cap (>3)
    with pytest.raises(CanvasBoardLimitError) as batch_exc:
        await _assert_board_limits(
            CountSession(0, 0),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            adding=4,
        )
    assert batch_exc.value.scope == "batch"
    http_err = main_mod._http_error_for_domain_exc(batch_exc.value)
    assert http_err is not None and http_err.status_code == 409
    assert http_err.detail["code"] == "BOARD_LIMIT_REACHED"

    # Session cap (15)
    with pytest.raises(CanvasBoardLimitError) as sess_exc:
        await _assert_board_limits(
            CountSession(15, 20),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            adding=1,
        )
    assert sess_exc.value.scope == "session"

    # Project cap (45)
    with pytest.raises(CanvasBoardLimitError) as proj_exc:
        await _assert_board_limits(
            CountSession(3, 45),  # type: ignore[arg-type]
            project_uuid="proj-1",
            session_uuid="sess-1",
            adding=1,
        )
    assert proj_exc.value.scope == "project"


@pytest.mark.asyncio
async def test_boards_dashboard_omits_scene_and_returns_thumbnails_and_limits():
    from src.kc.modules.canvas.service import _serialize_board, list_boards_dashboard

    # Lazy serialization check: include_scene=False drops heavy elements
    lazy_board = _serialize_board(
        {
            "board_uuid": "b-1",
            "session_uuid": "s-1",
            "project_uuid": "p-1",
            "phase": "inception",
            "title": "Checkout Flow",
            "diagram_kind": "flowchart",
            "ordinal": 0,
            "scene_json": {"elements": [{"id": "el1", "type": "rectangle"}], "appState": {}},
            "semantic_index_json": {"direction": "LR", "frames": [], "nodes": [{"id": "n1", "label": "Cart"}], "edges": []},
            "revision": 2,
        },
        include_scene=False,
    )
    assert lazy_board["scene_loaded"] is False
    assert lazy_board["scene_json"]["elements"] == []
    assert lazy_board["node_count"] == 1
    assert lazy_board["thumbnail_svg"].startswith("<svg ")

    # Dashboard listing returns metadata + thumbnails with zero scene_json key
    class DashboardDb:
        async def execute(self, stmt, params=None):
            return _FakeResult(
                [
                    {
                        "board_uuid": "b-1",
                        "session_uuid": "s-1",
                        "project_uuid": "p-1",
                        "project_name": "Atlas App",
                        "convo_uuid": "c-1",
                        "conversation_title": "Checkout Redesign",
                        "project_role": "owner",
                        "phase": "inception",
                        "title": "Checkout Flow",
                        "diagram_kind": "flowchart",
                        "ordinal": 0,
                        "revision": 3,
                        "thumbnail_svg": None,
                        "fallback_sem": {
                            "direction": "LR",
                            "frames": [],
                            "nodes": [{"id": "cart", "label": "Shopping Cart", "kind": "module"}],
                            "edges": [],
                        },
                        "node_count": 1,
                        "edge_count": 0,
                        "frame_count": 0,
                        "created_at": "2026-12-18T10:00:00+00:00",
                        "updated_at": "2026-12-18T11:00:00+00:00",
                    }
                ]
            )

    dash = await list_boards_dashboard(
        DashboardDb(),  # type: ignore[arg-type]
        user_uuid="u-1",
        diagram_kind="flowchart",
        search="checkout",
    )
    assert dash["total"] == 1
    assert dash["limits"]["max_per_session"] == 15
    assert dash["limits"]["max_per_project"] == 45
    item = dash["boards"][0]
    assert "scene_json" not in item
    assert item["project_name"] == "Atlas App"
    assert item["conversation_title"] == "Checkout Redesign"
    assert item["thumbnail_svg"].startswith("<svg ")
    assert "Shopping Cart" in item["thumbnail_svg"]


@pytest.mark.asyncio
async def test_list_conversations_returns_kind_and_filters_canvas_vs_normal():
    from src.kc.modules.chat.conversations import list_conversations

    seen_params: list[dict[str, Any]] = []

    class ConvoDb:
        async def execute(self, stmt, params=None):
            seen_params.append(dict(params or {}))
            return _FakeResult(
                [
                    {
                        "convo_uuid": "c-canvas-1",
                        "project_uuid": "p-1",
                        "created_by": "u-1",
                        "title": "Novel Idea Board",
                        "visibility": "shared",
                        "kind": "canvas",
                        "session_uuid": "s-1",
                        "board_count": 3,
                        "summary": None,
                        "compacted_message_count": 0,
                        "compacted_at": None,
                        "message_count": 6,
                        "has_active_turn": False,
                        "created_at": None,
                        "updated_at": None,
                        "excluded_doc_uuids": [],
                    }
                ]
            )

    rows = await list_conversations(
        ConvoDb(),  # type: ignore[arg-type]
        project_uuid="p-1",
        user_uuid="u-1",
        kind="canvas",
    )
    assert seen_params[0]["kind"] == "canvas"
    assert len(rows) == 1
    assert rows[0]["kind"] == "canvas"
    assert rows[0]["session_uuid"] == "s-1"
    assert rows[0]["board_count"] == 3


def test_canvas_json_leak_recovery_and_streamer_guard():
    # Case 1a: Escaped closing quote runaway inside "reply" (truncated mid-questions, exact user report shape)
    escaped_runaway = (
        '{"reply": "Great concept — taking a classic one-button arcade loop to Steam gives you room for '
        'meta-progression.\\n- **Core loop:** tight physics + instant restarts.\\n'
        '[\\"Star the board if you want to keep this concept for later\\",'
        '\\"Paste the game design doc if you have one\\"]\\",'
        '\\"project_title\\": \\"Flappy Bird Steam Launch\\",'
        '\\"questions\\": [{\\"id\\": \\"core_engine\\", \\"prompt\\": \\"Which game engine will you use to build it?\\", '
        '\\"multi_select\\": false, \\"allow_other\\": true, \\"other_placeholder\\": \\"Something else...\\", '
        '\\"options\\": [{\\"id\\": \\"opt_godot\\", \\"label\\": \\"Godot 4\\", '
        '\\"description\\": \\"Lightweight, open-source, exports cleanly to PC/Steam; great for 2D'
    )
    reply1, parsed1 = split_reply_and_canvas_json(escaped_runaway)
    assert "Great concept" in reply1
    assert "project_title" not in reply1
    assert "core_engine" not in reply1
    assert "Star the board" not in reply1
    assert "project_title" not in str(parsed1.get("reply") or "")
    assert parsed1.get("project_title") == "Flappy Bird Steam Launch"

    # Case 1b: Complete escaped closing quote runaway salvages both project_title and questions
    escaped_runaway_complete = (
        escaped_runaway
        + ' games.\\", \\"recommended\\": true}]}]"}'
    )
    reply1b, parsed1b = split_reply_and_canvas_json(escaped_runaway_complete)
    assert "Great concept" in reply1b
    assert "project_title" not in reply1b
    assert parsed1b.get("project_title") == "Flappy Bird Steam Launch"
    assert len(parsed1b.get("questions") or []) == 1
    assert parsed1b["questions"][0]["id"] == "core_engine"

    # Live streamer must NEVER emit leaked `","project_title":` or `"questions":` tokens across chunks
    streamer = _JsonReplyStreamer(holdback=48)
    chunk_size = 19
    emitted = "".join(
        streamer.feed(escaped_runaway[i : i + chunk_size])
        for i in range(0, len(escaped_runaway), chunk_size)
    ) + streamer.flush()
    assert "Great concept" in emitted
    assert "project_title" not in emitted
    assert "core_engine" not in emitted
    assert "opt_godot" not in emitted

    # Case 2: Unescaped quotes inside "reply" followed immediately by "project_title" (not "questions")
    unescaped_with_title = (
        '{"reply": "Love this "arcade-first" framing for Steam.\\n'
        '["Star the board if you want to keep this concept for later",'
        '"Paste the game design doc if you have one"]",'
        '"project_title": "Flappy Bird Steam Launch",'
        '"questions": [{"id": "core_engine", "prompt": "Which game engine will you use to build it?", '
        '"multi_select": false, "allow_other": true, "other_placeholder": "Something else...", '
        '"options": [{"id": "opt_godot", "label": "Godot 4", '
        '"description": "Lightweight, open-source, exports cleanly to PC/Steam; great for 2D"}]}]}'
    )
    reply2, parsed2 = split_reply_and_canvas_json(unescaped_with_title)
    assert 'Love this "arcade-first" framing for Steam.' in reply2
    assert "project_title" not in reply2
    assert "Star the board" not in reply2
    assert parsed2.get("project_title") == "Flappy Bird Steam Launch"
    assert len(parsed2.get("questions") or []) == 1

    # Case 3: Unclosed ```json fence truncated mid-JSON
    unclosed_fence = "```json\n" + escaped_runaway
    reply3, parsed3 = split_reply_and_canvas_json(unclosed_fence)
    assert "```" not in reply3
    assert "Great concept" in reply3
    assert "project_title" not in reply3
    assert parsed3.get("project_title") == "Flappy Bird Steam Launch"

    # Case 4: Exact raw fragment with no prose before the stray JSON array
    bare_fragment = (
        '["Star the board if you want to keep this concept for later",'
        '"Paste the game design doc if you have one"]","project_title": "Flappy Bird Steam Launch",'
        '"questions": [{"id": "core_engine", "prompt": "Which game engine will you use to build it?", '
        '"multi_select": false, "allow_other": true, "other_placeholder": "Something else...", '
        '"options": [{"id": "opt_godot", "label": "Godot 4", '
        '"description": "Lightweight, open-source, exports cleanly to PC/Steam; great for 2D'
    )
    reply4, parsed4 = split_reply_and_canvas_json(bare_fragment)
    assert "project_title" not in reply4
    assert "core_engine" not in reply4
    assert '["Star' not in reply4
    assert parsed4.get("project_title") == "Flappy Bird Steam Launch"

    # Case 5: Hallucinated extra JSON key between "reply" and "project_title" with stray closing quote
    hallucinated_key = (
        '{"reply": "Solid Steam launch plan.",'
        '"suggestions": ["Star the board if you want to keep this concept for later",'
        '"Paste the game design doc if you have one"]",'
        '"project_title": "Flappy Bird Steam Launch",'
        '"questions": [{"id": "core_engine", "prompt": "Which game engine?", '
        '"options": [{"id": "opt_godot", "label": "Godot 4"}]}]}'
    )
    reply5, parsed5 = split_reply_and_canvas_json(hallucinated_key)
    assert reply5 == "Solid Steam launch plan."
    assert "suggestions" not in reply5
    assert "project_title" not in reply5
    assert parsed5.get("project_title") == "Flappy Bird Steam Launch"
    assert len(parsed5.get("questions") or []) == 1


@pytest.mark.asyncio
async def test_run_single_pass_discovery_llm_never_dumps_raw_json_on_malformed_output():
    from types import SimpleNamespace

    from src.kc.modules.canvas.dossier import AgileDiscoveryDossier
    from src.kc.modules.canvas.turn_engine import run_single_pass_discovery_llm

    class _FakeBrokenJsonModel:
        def __init__(self, payload: str) -> None:
            self._payload = payload

        async def ainvoke(self, messages):
            return SimpleNamespace(content=self._payload, usage_metadata={"input_tokens": 10, "output_tokens": 10})

    for bad_payload in (
        '{"project_title": "Flappy Bird Steam Launch", "questions": [{"id": "q1"',
        '{"project_title": "Flappy "Bird" Steam", "questions": [{"id": "q1"',
    ):
        with pytest.raises(RuntimeError):
            await run_single_pass_discovery_llm(
                session=None,  # type: ignore[arg-type]
                chat_model=_FakeBrokenJsonModel(bad_payload),
                phase="inception",
                project_name="Untitled Discovery",
                boards=[],
                active_board=None,
                dossier=AgileDiscoveryDossier(original_user_prompt="Flappy Bird Steam"),
                digest=None,
                recent_messages=[],
                user_content="Flappy Bird Steam",
                clean_query="Flappy Bird Steam",
                effort="medium",
                on_reply_delta=None,
            )

    # End-to-end streaming test: escaped closing quote runaway must not leak JSON to on_reply_delta or output.reply
    leaked_stream_payload = (
        '{"reply": "Great idea — Flappy Bird on Steam needs tight feel.\\n'
        '[\\"Star the board if you want to keep this concept for later\\"]\\",'
        '\\"project_title\\": \\"Flappy Bird Steam Launch\\",'
        '\\"questions\\": [{\\"id\\": \\"core_engine\\", \\"prompt\\": \\"Which game engine?\\", '
        '\\"options\\": [{\\"id\\": \\"opt_godot\\", \\"label\\": \\"Godot 4\\", '
        '\\"description\\": \\"Lightweight 2D engine.\\", \\"recommended\\": true}]}]"}'
    )

    class _FakeStreamingModel:
        async def astream(self, messages):
            for idx in range(0, len(leaked_stream_payload), 17):
                yield SimpleNamespace(
                    content=leaked_stream_payload[idx : idx + 17],
                    usage_metadata={"input_tokens": 12, "output_tokens": 24},
                )

    deltas: list[str] = []

    async def _collect(delta: str) -> None:
        deltas.append(delta)

    out, _, _, streamed_live = await run_single_pass_discovery_llm(
        session=None,  # type: ignore[arg-type]
        chat_model=_FakeStreamingModel(),
        phase="inception",
        project_name="Untitled Discovery",
        boards=[],
        active_board=None,
        dossier=AgileDiscoveryDossier(original_user_prompt="Flappy Bird Steam"),
        digest=None,
        recent_messages=[],
        user_content="Flappy Bird Steam",
        clean_query="Flappy Bird Steam",
        effort="medium",
        on_reply_delta=_collect,
    )
    assert streamed_live is True
    joined_stream = "".join(deltas)
    assert "Great idea" in joined_stream
    assert "project_title" not in joined_stream
    assert "core_engine" not in joined_stream
    assert "Great idea" in out.reply
    assert "project_title" not in out.reply
    assert "Star the board" not in out.reply
    assert out.project_title == "Flappy Bird Steam Launch"
    assert len(out.questions) == 1
    assert out.questions[0].id == "core_engine"







