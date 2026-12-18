"""Unit tests for dual-backend (Neo4j + Postgres) multi-hop graph reasoning,
architectural drift linting, structural importance/clustering, security hardening,
agent two-stage pipeline, and FastAPI routes."""
from __future__ import annotations

import uuid
from types import SimpleNamespace

import httpx
import pytest

import main
from src.kc.core.auth import get_current_user
from src.kc.core.db import get_session
from src.kc.modules.chat import agent, byok, prompts
from src.kc.modules.graph import analytics, neo4j_reads, read_tools, sync
from src.kc.modules.graph.aura import AuraUnavailableError
from src.kc.modules.search import graph_rag


class FakePgResult:
    def __init__(self, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self):
        return self._scalar

    def scalar_one(self):
        return self._scalar


def _build_graph_pg_session(
    *,
    nodes: list[dict],
    edges: list[dict],
    evidence: list[dict] | None = None,
    sync_state: tuple[int, int] = (5, 5),
):
    ev_rows = evidence or []
    nodes_by_id = {str(n["node_uuid"]): n for n in nodes}

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def commit(self):
            pass

        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            p = params or {}

            if "AS max_change_id" in sql and "last_applied_change_id" in sql:
                return FakePgResult(rows=[{"max_change_id": sync_state[0], "last_id": sync_state[1]}])
            if "AS max_change_id" in sql:
                return FakePgResult(
                    rows=[{"max_change_id": 5, "active_doc_count": 2, "max_deleted_at": "none", "ev_count": len(ev_rows)}]
                )
            if "DELETE FROM graph_sync_state" in sql:
                return FakePgResult()
            if "FROM nodes n" in sql and "ANY" in sql:
                req_ids = [str(x) for x in (p.get("nids") or [])]
                return FakePgResult(rows=[nodes_by_id[nid] for nid in req_ids if nid in nodes_by_id])
            if "FROM nodes n" in sql:
                return FakePgResult(rows=nodes)
            if "SELECT node_uuid, type, layer, status FROM nodes" in sql:
                return FakePgResult(rows=nodes)
            if "FROM edges" in sql:
                return FakePgResult(rows=edges)
            if "FROM node_evidence ne" in sql:
                req_ids = {str(x) for x in (p.get("nids") or [])}
                return FakePgResult(rows=[ev for ev in ev_rows if str(ev["node_uuid"]) in req_ids])
            return FakePgResult()

    return FakeSession


def _make_neo_driver(recorder: list[tuple[str, dict]], responder):
    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def data(self):
            return self._rows

    class FakeNeoSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def run(self, query, **params):
            q = " ".join(str(query).split())
            recorder.append((q, dict(params)))
            return FakeResult(responder(q, params))

    class FakeDriver:
        def session(self, **kwargs):
            return FakeNeoSession()

    return FakeDriver()


# ---------------------------------------------------------------------------
# 1. Postgres Backend Parity Across All 4 Features + Source Exclusion Masking
# ---------------------------------------------------------------------------


async def test_postgres_impact_analysis_multi_hop_and_direction(monkeypatch):
    read_tools.invalidate_allowed_nodes_cache()
    n1, n2, n3, n_blocked = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    nodes = [
        {"node_uuid": n1, "type": "Decision", "role": "Decision", "layer": "Why", "name": "Use Postgres", "summary": "ACID + pgvector", "text": "Primary DB", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n2, "type": "Module", "role": "Structure", "layer": "What", "name": "Search Service", "summary": "Runs hybrid retrieval", "text": "Queries chunks", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n3, "type": "Module", "role": "Structure", "layer": "What", "name": "Chat Agent", "summary": "Calls Search Service", "text": "Synthesizes answer", "status": "agreed", "doc_uuids": ["d1", "d2"], "active_doc_uuids": ["d1", "d2"]},
        {"node_uuid": n_blocked, "type": "Module", "role": "Structure", "layer": "What", "name": "Secret Module", "summary": "From excluded doc", "text": "Hidden", "status": "agreed", "doc_uuids": ["d2"], "active_doc_uuids": ["d2"]},
    ]
    edges = [
        {"edge_uuid": "e1", "src_node": n2, "dst_node": n1, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
        {"edge_uuid": "e2", "src_node": n3, "dst_node": n2, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
        {"edge_uuid": "e3", "src_node": n_blocked, "dst_node": n1, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
    ]
    sess_cls = _build_graph_pg_session(nodes=nodes, edges=edges)
    monkeypatch.setattr(read_tools, "SessionLocal", sess_cls)
    monkeypatch.setattr(analytics, "SessionLocal", sess_cls)

    res = await analytics.impact_analysis(
        "p1",
        n1,
        excluded_docs=["d2"],
        direction="incoming",
        max_hops=3,
        backend="postgres",
    )
    assert res["graph_source"] == "postgres"
    assert res["fallback_reason"] is None
    impacted_map = {item["node_uuid"]: item for item in res["impacted"]}
    assert impacted_map[n2]["hop_distance"] == 1
    assert impacted_map[n3]["hop_distance"] == 2
    assert n_blocked not in impacted_map
    # n3 has mixed evidence (d1 active, d2 excluded) -> summary/text masked!
    assert impacted_map[n3]["node"]["summary"] is None
    assert impacted_map[n3]["node"]["text"] is None


async def test_postgres_architecture_lint_detects_all_5_rules_and_dedups_cycles(monkeypatch):
    read_tools.invalidate_allowed_nodes_cache()
    n_sup, n_act, n_req, n_unjust, n_q, n_c1, n_c2, n_c3 = [str(uuid.uuid4()) for _ in range(8)]
    nodes = [
        {"node_uuid": n_sup, "type": "Decision", "role": "Decision", "layer": "Why", "name": "Old Firestore", "summary": "Legacy", "text": "", "status": "superseded", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_act, "type": "Module", "role": "Structure", "layer": "What", "name": "Sync Worker", "summary": "Writes", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_req, "type": "Requirement", "role": "Requirement", "layer": "Why", "name": "Zero Downtime", "summary": "SLA", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_unjust, "type": "Decision", "role": "Decision", "layer": "Why", "name": "Orphan Decision", "summary": "Isolated", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_q, "type": "Question", "role": "Question", "layer": "Why", "name": "Which region?", "summary": "Open Q", "text": "", "status": "open", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_c1, "type": "Module", "role": "Structure", "layer": "What", "name": "Mod A", "summary": "A", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_c2, "type": "Module", "role": "Structure", "layer": "What", "name": "Mod B", "summary": "B", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_c3, "type": "Module", "role": "Structure", "layer": "What", "name": "Mod C", "summary": "C", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
    ]
    edges = [
        {"edge_uuid": "e1", "src_node": n_act, "dst_node": n_sup, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
        {"edge_uuid": "e2", "src_node": n_q, "dst_node": n_act, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
        {"edge_uuid": "e3", "src_node": n_c1, "dst_node": n_c2, "type": "FLOWS_TO", "kind": None, "scope": None, "aspects": []},
        {"edge_uuid": "e4", "src_node": n_c2, "dst_node": n_c3, "type": "FLOWS_TO", "kind": None, "scope": None, "aspects": []},
        {"edge_uuid": "e5", "src_node": n_c3, "dst_node": n_c1, "type": "FLOWS_TO", "kind": None, "scope": None, "aspects": []},
    ]
    sess_cls = _build_graph_pg_session(nodes=nodes, edges=edges)
    monkeypatch.setattr(read_tools, "SessionLocal", sess_cls)
    monkeypatch.setattr(analytics, "SessionLocal", sess_cls)

    res = await analytics.architecture_lint("p1", backend="postgres")
    assert res["graph_source"] == "postgres"
    rules = res["summary"]["by_rule"]
    assert rules["superseded_still_relied_on"] == 1
    assert rules["unmet_requirements"] == 1
    assert rules["unjustified_decisions"] == 1
    assert rules["blocking_open_questions"] == 1
    assert rules["dependency_cycles"] == 1


async def test_postgres_structural_importance_ranks_hub_and_clusters(monkeypatch):
    read_tools.invalidate_allowed_nodes_cache()
    n_hub, n_a, n_b, n_iso = [str(uuid.uuid4()) for _ in range(4)]
    nodes = [
        {"node_uuid": n_hub, "type": "Decision", "role": "Decision", "layer": "Why", "name": "Core Hub", "summary": "Hub", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_a, "type": "Module", "role": "Structure", "layer": "What", "name": "Mod A", "summary": "A", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_b, "type": "Module", "role": "Structure", "layer": "What", "name": "Mod B", "summary": "B", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n_iso, "type": "Constraint", "role": "Requirement", "layer": "Why", "name": "Separate", "summary": "Iso", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
    ]
    edges = [
        {"edge_uuid": "e1", "src_node": n_a, "dst_node": n_hub, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
        {"edge_uuid": "e2", "src_node": n_b, "dst_node": n_hub, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
    ]
    sess_cls = _build_graph_pg_session(nodes=nodes, edges=edges)
    monkeypatch.setattr(read_tools, "SessionLocal", sess_cls)
    monkeypatch.setattr(analytics, "SessionLocal", sess_cls)

    res = await analytics.structural_importance("p1", top_k=4, backend="postgres")
    assert res["graph_source"] == "postgres"
    assert res["top_nodes"][0]["node_uuid"] == n_hub
    assert len(res["clusters"]) == 2
    assert res["clusters"][0]["size"] == 3
    assert res["clusters"][0]["hub_node_uuid"] == n_hub


async def test_postgres_multi_hop_reasoning_filters_by_target_type(monkeypatch):
    read_tools.invalidate_allowed_nodes_cache()
    n1, n2, n3 = [str(uuid.uuid4()) for _ in range(3)]
    nodes = [
        {"node_uuid": n1, "type": "Module", "role": "Structure", "layer": "What", "name": "API", "summary": "API", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n2, "type": "Module", "role": "Structure", "layer": "What", "name": "Auth", "summary": "Auth", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n3, "type": "Decision", "role": "Decision", "layer": "Why", "name": "Firebase Auth", "summary": "Auth dec", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
    ]
    edges = [
        {"edge_uuid": "e1", "src_node": n1, "dst_node": n2, "type": "FLOWS_TO", "kind": None, "scope": None, "aspects": []},
        {"edge_uuid": "e2", "src_node": n2, "dst_node": n3, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []},
    ]
    sess_cls = _build_graph_pg_session(nodes=nodes, edges=edges)
    monkeypatch.setattr(read_tools, "SessionLocal", sess_cls)
    monkeypatch.setattr(analytics, "SessionLocal", sess_cls)

    res = await analytics.multi_hop_reasoning(
        "p1", [n1], max_hops=3, target_types=["Decision"], backend="postgres"
    )
    assert res["graph_source"] == "postgres"
    assert len(res["paths"]) == 1
    assert res["paths"][0]["target_uuid"] == n3
    assert res["paths"][0]["hop_distance"] == 2


# ---------------------------------------------------------------------------
# 2. Neo4j Backend Scoped Queries, Post-Filtering & Automatic Fallback
# ---------------------------------------------------------------------------


async def test_neo4j_backend_enforces_project_scope_allowed_ids_and_post_filter(monkeypatch):
    read_tools.invalidate_allowed_nodes_cache()
    n1, n2, n_rogue = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    nodes = [
        {"node_uuid": n1, "type": "Decision", "role": "Decision", "layer": "Why", "name": "PG 17", "summary": "PG", "text": "PG details", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n2, "type": "Module", "role": "Structure", "layer": "What", "name": "Worker", "summary": "Job runner", "text": "Runs Docling", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
    ]
    sess_cls = _build_graph_pg_session(
        nodes=nodes,
        edges=[{"edge_uuid": "e1", "src_node": n2, "dst_node": n1, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []}],
    )
    monkeypatch.setattr(read_tools, "SessionLocal", sess_cls)
    monkeypatch.setattr(analytics, "SessionLocal", sess_cls)
    monkeypatch.setattr(sync, "SessionLocal", sess_cls)

    recorded: list[tuple[str, dict]] = []

    def responder(cypher: str, params: dict):
        if "AS impacted_uuid" in cypher:
            # Simulate Neo4j returning a rogue out-of-scope node as well as allowed n2
            return [
                {
                    "impacted_uuid": n2,
                    "hop_distance": 1,
                    "path_nodes": [n1, n2],
                    "path_edges": [{"edge_uuid": "e1", "src_node": n2, "dst_node": n1, "edge_type": "RELIES_ON", "kind": None, "scope": None, "aspects": []}],
                },
                {
                    "impacted_uuid": n_rogue,
                    "hop_distance": 1,
                    "path_nodes": [n1, n_rogue],
                    "path_edges": [],
                },
            ]
        if "AS edges" in cypher:
            return [
                {
                    "node_uuids": [n1, n2],
                    "edges": [{"edge_uuid": "e1", "type": "RELIES_ON", "kind": None, "src_node": n2, "dst_node": n1}],
                }
            ]
        return []

    fake_driver = _make_neo_driver(recorded, responder)
    monkeypatch.setattr(neo4j_reads, "get_driver", lambda: fake_driver)

    impact = await analytics.impact_analysis("p1", n1, backend="neo4j")
    assert impact["graph_source"] == "neo4j"
    assert [i["node_uuid"] for i in impact["impacted"]] == [n2]
    assert impact["impacted"][0]["node"]["text"] == "Runs Docling"
    assert recorded
    for q, params in recorded:
        assert "project_uuid: $project_uuid" in q
        assert "$allowed_ids" in q
        assert params["project_uuid"] == "p1"
        assert n_rogue not in params["allowed_ids"]

    # path_between also hits Neo4j first
    path = await read_tools.path_between("p1", n1, n2, backend="neo4j")
    assert len(path) == 2
    assert path[0]["node"]["node_uuid"] == n1
    assert path[1]["node"]["node_uuid"] == n2
    assert path[1]["edge"]["type"] == "RELIES_ON"


async def test_auto_backend_falls_back_to_postgres_and_strict_neo4j_raises(monkeypatch):
    read_tools.invalidate_allowed_nodes_cache()
    n1, n2 = str(uuid.uuid4()), str(uuid.uuid4())
    nodes = [
        {"node_uuid": n1, "type": "Decision", "role": "Decision", "layer": "Why", "name": "D1", "summary": "S1", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n2, "type": "Module", "role": "Structure", "layer": "What", "name": "M1", "summary": "S2", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
    ]
    edges = [{"edge_uuid": "e1", "src_node": n2, "dst_node": n1, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []}]
    sess_cls = _build_graph_pg_session(nodes=nodes, edges=edges)
    monkeypatch.setattr(analytics.settings, "neo4j_enabled", True)
    monkeypatch.setattr(read_tools, "SessionLocal", sess_cls)
    monkeypatch.setattr(analytics, "SessionLocal", sess_cls)
    monkeypatch.setattr(sync, "SessionLocal", sess_cls)

    def broken_driver():
        raise AuraUnavailableError("AuraDB instance is paused")

    monkeypatch.setattr(neo4j_reads, "get_driver", broken_driver)

    auto_res = await analytics.impact_analysis("p1", n1, backend="auto")
    assert auto_res["graph_source"] == "postgres"
    assert "paused" in (auto_res["fallback_reason"] or "")
    assert [i["node_uuid"] for i in auto_res["impacted"]] == [n2]

    with pytest.raises(AuraUnavailableError):
        await analytics.impact_analysis("p1", n1, backend="neo4j")

    # path_between auto falls back cleanly to Postgres
    auto_path = await read_tools.path_between("p1", n1, n2, backend="auto")
    assert len(auto_path) == 2


# ---------------------------------------------------------------------------
# 3. Neo4j Sync Hardening & Project Purge
# ---------------------------------------------------------------------------


async def test_sync_upsert_scopes_project_uuid_and_purge_deletes_project(monkeypatch):
    assert "{project_uuid: $project_uuid, node_uuid: $node_uuid}" in sync.UPSERT_NODE_CYPHER
    assert "DETACH DELETE n" in sync.DELETE_PROJECT_CYPHER

    recorded: list[tuple[str, dict]] = []
    sess_cls = _build_graph_pg_session(nodes=[], edges=[])
    monkeypatch.setattr(sync.settings, "neo4j_enabled", True)
    monkeypatch.setattr(sync, "SessionLocal", sess_cls)
    monkeypatch.setattr(sync, "get_driver", lambda: _make_neo_driver(recorded, lambda _q, _p: []))

    res = await sync.purge_project_from_aura("p-purge")
    assert res == {"purged": True, "project_uuid": "p-purge"}
    assert len(recorded) == 1
    assert "DETACH DELETE n" in recorded[0][0]
    assert recorded[0][1]["project_uuid"] == "p-purge"


# ---------------------------------------------------------------------------
# 4. Agent Two-Stage Pipeline & REST Endpoints
# ---------------------------------------------------------------------------


async def test_agent_two_stage_pipeline_invokes_multi_hop_tool_despite_3_plus_chunks(monkeypatch):
    n1, n2 = str(uuid.uuid4()), str(uuid.uuid4())
    chunks = [
        {"chunk_id": f"c{i}", "doc_uuid": "d1", "heading_path": "Arch", "page_start": 1, "page_end": 1, "text": f"Passage {i}", "score": 0.9}
        for i in range(4)
    ]

    async def fake_retrieve_context(**kwargs):
        return {
            "chunks": chunks,
            "graph": {
                "nodes": [{"node_uuid": n1, "type": "Decision", "layer": "Why", "name": "D003", "status": "agreed", "summary": "Aura + Postgres"}],
                "relationships": [],
                "evidence_by_node": {},
                "graph_source": "postgres",
            },
            "embed_queries": 1,
        }

    async def fake_allowed_nodes(project_uuid, excluded_docs=None, convo_uuid=None):
        return {n1, n2}

    async def fake_impact_analysis(project_uuid, node_uuid, **kwargs):
        return {
            "root_node_uuid": node_uuid,
            "impacted": [{"node_uuid": n2, "hop_distance": 2, "sample_path": [n1, n2], "node": {"node_uuid": n2, "name": "Worker"}}],
            "nodes": [
                {"node_uuid": n1, "type": "Decision", "layer": "Why", "name": "D003", "summary": "S1"},
                {"node_uuid": n2, "type": "Module", "layer": "What", "name": "Worker", "summary": "S2"},
            ],
            "relationships": [],
            "evidence_by_node": {},
            "graph_source": "neo4j",
            "fallback_reason": None,
        }

    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    monkeypatch.setattr(read_tools, "get_allowed_node_ids", fake_allowed_nodes)
    monkeypatch.setattr(analytics, "impact_analysis", fake_impact_analysis)

    scripted_impact = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "analyze_impact", "args": {"node_uuid": n1, "max_hops": 4}, "id": "imp-1"}],
                usage_metadata={"input_tokens": 50, "output_tokens": 20, "total_tokens": 70},
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_answer",
                        "args": {
                            "answer": "Changing D003 impacts the Worker module via 2 hops.",
                            "cited_chunk_ids": [],
                            "cited_node_uuids": [n2],
                            "cited_urls": [],
                            "uses_project_facts": True,
                        },
                        "id": "sub-1",
                    }
                ],
                usage_metadata={"input_tokens": 80, "output_tokens": 30, "total_tokens": 110},
            ),
        ]
    )
    monkeypatch.setattr(agent, "chat_model_for_request", lambda **kw: (scripted_impact, "nvidia/nemotron-3.5-lightning:free"))

    res = await agent.run_agentic_turn(
        project_uuid="p1",
        user_uuid="u1",
        query="What breaks across the system if we change Decision D003?",
        mode="managed",
        use_tools=True,
    )
    assert res["metrics"]["tool_calls_used"] == 1
    assert n2 in res["citations"]["node_uuids"]
    titles = [step["title"] for step in res["trace_steps"]]
    assert any("impact analysis" in t.lower() for t in titles)
    assert all("neo4j" not in t.lower() and "postgres" not in t.lower() for t in titles)
    assert all(step.get("kind") != "graph_query" for step in res["trace_steps"])

    # Model-decided greeting/direct reply invokes zero tools
    scripted_direct = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_answer",
                        "args": {
                            "answer": "PostgreSQL 17 is used.",
                            "cited_chunk_ids": [],
                            "cited_node_uuids": [],
                            "cited_urls": [],
                            "uses_project_facts": False,
                        },
                        "id": "sub-2",
                    }
                ],
            )
        ]
    )
    monkeypatch.setattr(agent, "chat_model_for_request", lambda **kw: (scripted_direct, "nvidia/nemotron-3.5-lightning:free"))
    lookup_res = await agent.run_agentic_turn(
        project_uuid="p1",
        user_uuid="u1",
        query="Hello!",
        mode="managed",
        use_tools=True,
    )
    assert lookup_res["metrics"]["tool_calls_used"] == 0


async def test_graph_intelligence_routes_and_sync_rbac(monkeypatch):
    proj_id = str(uuid.uuid4())
    node_id = str(uuid.uuid4())
    role_state = {"role": "view"}

    class RouteSession:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "FROM project_members" in sql:
                return FakePgResult(scalar=role_state["role"])
            return FakePgResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def override_user():
        return {"user_uuid": str(uuid.uuid4()), "email": "dev@example.com", "display_name": "Dev"}

    async def override_sess():
        yield RouteSession()

    monkeypatch.setattr(main.graph_analytics, "impact_analysis", lambda *a, **kw: _async_val({"root_node_uuid": node_id, "impacted": [], "graph_source": "neo4j"}))
    monkeypatch.setattr(main.graph_analytics, "architecture_lint", lambda *a, **kw: _async_val({"summary": {"total_issues": 0}, "issues": [], "graph_source": "neo4j"}))
    monkeypatch.setattr(main.graph_analytics, "structural_importance", lambda *a, **kw: _async_val({"total_nodes": 0, "top_nodes": [], "clusters": [], "graph_source": "postgres"}))
    monkeypatch.setattr(main.graph_analytics, "multi_hop_reasoning", lambda *a, **kw: _async_val({"seed_node_uuids": [node_id], "nodes": [], "paths": [], "graph_source": "neo4j"}))

    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            # View-only member cannot trigger graph sync
            r_sync_forbidden = await ac.post(f"/projects/{proj_id}/graph/sync")
            assert r_sync_forbidden.status_code == 403

            r_impact = await ac.get(f"/projects/{proj_id}/graph/impact/{node_id}?direction=incoming&max_hops=3&backend=neo4j")
            assert r_impact.status_code == 200
            assert r_impact.json()["graph_source"] == "neo4j"

            r_lint = await ac.get(f"/projects/{proj_id}/graph/lint")
            assert r_lint.status_code == 200
            assert r_lint.json()["summary"]["total_issues"] == 0

            r_struct = await ac.get(f"/projects/{proj_id}/graph/structure?top_k=5")
            assert r_struct.status_code == 200
            assert r_struct.json()["graph_source"] == "postgres"

            r_mh = await ac.post(f"/projects/{proj_id}/graph/multi-hop", json={"seed_node_uuids": [node_id], "max_hops": 3})
            assert r_mh.status_code == 200
            assert r_mh.json()["seed_node_uuids"] == [node_id]
    finally:
        main.app.dependency_overrides.clear()


async def test_proactive_blast_radius_routing_and_data_first_xml_prompts(monkeypatch):
    from langchain_core.messages import AIMessage
    from tests.unit.fakes import ScriptedChatModel

    # 1. Verify simple agent system prompt carries model-decided blast-radius guidance (no regex routing)
    assert "analyze_impact" in prompts.SIMPLE_AGENT_SYSTEM_PROMPT
    assert "submit_answer" in prompts.SIMPLE_AGENT_SYSTEM_PROMPT
    assert "Breaking Down Every Point in Detail" not in prompts.SIMPLE_AGENT_SYSTEM_PROMPT
    assert "## Blast-Radius & Architectural Impact" not in prompts.SIMPLE_AGENT_SYSTEM_PROMPT
    assert "proactive_blast_radius" not in prompts.SIMPLE_AGENT_SYSTEM_PROMPT
    assert not hasattr(agent, "_needs_proactive_blast_radius")
    assert not hasattr(agent, "_needs_tool_planning_loop")
    assert not hasattr(agent, "_is_conversational_fast_path")

    # 2. End-to-end turn on a feature suggestion verifies model-invoked analyze_impact & citation binding
    n_jobs, n_worker = str(uuid.uuid4()), str(uuid.uuid4())

    async def fake_impact(project_uuid, node_uuid, **kwargs):
        return {
            "root_node_uuid": node_uuid,
            "impacted": [{"node_uuid": n_worker, "hop_distance": 1, "sample_path": [n_jobs, n_worker], "node": {"node_uuid": n_worker, "name": "Cloud Run Worker"}}],
            "nodes": [
                {"node_uuid": n_jobs, "type": "Decision", "layer": "Why", "name": "Postgres Jobs Table", "summary": "D018"},
                {"node_uuid": n_worker, "type": "Module", "layer": "What", "name": "Cloud Run Worker", "summary": "Drains queue"},
            ],
            "relationships": [],
            "evidence_by_node": {},
            "graph_source": "neo4j",
            "fallback_reason": None,
        }

    monkeypatch.setattr(analytics, "impact_analysis", fake_impact)
    monkeypatch.setattr(read_tools, "get_allowed_node_ids", lambda *a, **kw: _async_val({n_jobs, n_worker}))

    scripted = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "analyze_impact", "args": {"node_uuid": n_jobs, "max_hops": 4}, "id": "imp-1"}],
                usage_metadata={"input_tokens": 60, "output_tokens": 20, "total_tokens": 80},
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_answer",
                        "args": {
                            "answer": (
                                "Adding Redis overlaps with the Postgres job queue.\n\n"
                                "## Blast-Radius & Architectural Impact\n"
                                "- Cloud Run Worker would need dual broker support."
                            ),
                            "cited_chunk_ids": [],
                            "cited_node_uuids": [n_worker],
                            "cited_urls": [],
                            "uses_project_facts": True,
                        },
                        "id": "sub-1",
                    }
                ],
                usage_metadata={"input_tokens": 90, "output_tokens": 45, "total_tokens": 135},
            ),
        ]
    )
    monkeypatch.setattr(agent, "chat_model_for_request", lambda **kw: (scripted, "nvidia/nemotron-3.5-lightning:free"))

    res = await agent.run_agentic_turn(
        project_uuid="p1",
        user_uuid="u1",
        query="Let's add Redis for background jobs",
        mode="managed",
        use_tools=True,
    )
    assert res["metrics"]["tool_calls_used"] == 1
    assert n_worker in res["citations"]["node_uuids"]
    sys_prompt = str(scripted.calls[0][0].content)
    assert "<workspace_manifest>" in sys_prompt
    assert "analyze_impact" in sys_prompt


async def test_disabled_neo4j_uses_postgres_directly_and_sync_route_updates_postgres(monkeypatch):
    read_tools.invalidate_allowed_nodes_cache()
    n1, n2 = str(uuid.uuid4()), str(uuid.uuid4())
    nodes = [
        {"node_uuid": n1, "type": "Decision", "role": "Decision", "layer": "Why", "name": "D1", "summary": "S1", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
        {"node_uuid": n2, "type": "Module", "role": "Structure", "layer": "What", "name": "M1", "summary": "S2", "text": "", "status": "agreed", "doc_uuids": ["d1"], "active_doc_uuids": ["d1"]},
    ]
    edges = [{"edge_uuid": "e1", "src_node": n2, "dst_node": n1, "type": "RELIES_ON", "kind": None, "scope": None, "aspects": []}]
    sess_cls = _build_graph_pg_session(nodes=nodes, edges=edges)
    monkeypatch.setattr(analytics.settings, "neo4j_enabled", False)
    monkeypatch.setattr(read_tools, "SessionLocal", sess_cls)
    monkeypatch.setattr(analytics, "SessionLocal", sess_cls)

    def fail_if_neo4j_called():
        raise AssertionError("Neo4j driver must not be called when neo4j_enabled=False")

    monkeypatch.setattr(neo4j_reads, "get_driver", fail_if_neo4j_called)

    impact_res = await analytics.impact_analysis("p1", n1, backend="auto")
    assert impact_res["graph_source"] == "postgres"
    assert impact_res["fallback_reason"] is None
    assert [i["node_uuid"] for i in impact_res["impacted"]] == [n2]

    path_res = await read_tools.path_between("p1", n1, n2, backend="auto")
    assert len(path_res) == 2

    # POST /projects/{project_uuid}/graph/sync updates PostgreSQL cleanly instead of calling AuraDB
    proj_id = str(uuid.uuid4())

    class WriteRouteSession:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            if "FROM project_members" in sql:
                return FakePgResult(scalar="edit")
            if "FROM canvas_sessions" in sql:
                return FakePgResult(rows=[])
            if "AS total_nodes" in sql:
                return FakePgResult(rows=[{"total_nodes": 4, "total_edges": 3}])
            return FakePgResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    async def override_user():
        return {"user_uuid": str(uuid.uuid4()), "email": "dev@example.com", "display_name": "Dev"}

    async def override_sess():
        yield WriteRouteSession()

    main.app.dependency_overrides[get_current_user] = override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as ac:
            r_sync = await ac.post(f"/projects/{proj_id}/graph/sync")
            assert r_sync.status_code == 200
            body = r_sync.json()
            assert body["backend"] == "postgres"
            assert body["neo4j_enabled"] is False
            assert body["total_nodes"] == 4
            assert body["total_edges"] == 3
    finally:
        main.app.dependency_overrides.clear()


async def _async_val(val):
    return val
