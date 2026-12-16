"""Unit tests for GET /projects/{project_uuid}/graph enrichment, filtering, and bounds."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx

import main
from src.kc.core.auth import get_current_user
from src.kc.core.db import get_session


class _FakeResult:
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


def _make_route_session(
    *,
    nodes: list[dict],
    edges: list[dict],
    evidence: list[dict] | None = None,
    recorded_sql: list[tuple[str, dict]] | None = None,
):
    ev_rows = evidence or []

    class RouteSession:
        async def execute(self, stmt, params=None):
            sql = " ".join(str(stmt).split())
            p = dict(params or {})
            if recorded_sql is not None:
                recorded_sql.append((sql, p))

            if "FROM project_members" in sql:
                return _FakeResult(scalar="view")

            if "FROM nodes n" in sql:
                # Simulate deterministic ORDER BY n.created_at DESC, n.node_uuid ASC
                ordered = sorted(
                    nodes,
                    key=lambda r: (
                        -(r["created_at"].timestamp() if isinstance(r.get("created_at"), datetime) else 0.0),
                        str(r["node_uuid"]),
                    ),
                )
                return _FakeResult(rows=ordered)

            if "FROM node_evidence ne" in sql:
                req_ids = {str(x) for x in (p.get("nids") or [])}
                filtered = [
                    ev
                    for ev in ev_rows
                    if str(ev["node_uuid"]) in req_ids
                    and (ev.get("doc_uuid") is None or not ev.get("doc_deleted", False))
                ]
                return _FakeResult(rows=filtered)

            if "FROM edges" in sql:
                return _FakeResult(rows=edges)

            return _FakeResult()

        async def commit(self):
            pass

        async def rollback(self):
            pass

    return RouteSession


async def _override_user():
    return {
        "user_uuid": str(uuid.uuid4()),
        "email": "dev@example.com",
        "display_name": "Dev",
    }


async def test_project_graph_enrichment_filtering_and_bounds():
    proj_id = str(uuid.uuid4())
    n_doc = str(uuid.uuid4())
    n_chat = str(uuid.uuid4())
    n_unlinked = str(uuid.uuid4())
    n_deleted_only = str(uuid.uuid4())

    doc_b = str(uuid.uuid4())
    doc_a = str(uuid.uuid4())
    doc_deleted = str(uuid.uuid4())

    t1 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
    t3 = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
    t4 = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)

    nodes = [
        {
            "node_uuid": n_doc,
            "type": "Decision",
            "role": "Decision",
            "layer": "Why",
            "name": "Use Postgres",
            "summary": "Primary store",
            "text": "Full rationale",
            "aliases": ["PG"],
            "status": "agreed",
            "created_at": t4,
            "updated_at": t4,
            "doc_uuids": [doc_b, doc_a, doc_deleted],
            "active_doc_uuids": [doc_b, doc_a],
        },
        {
            "node_uuid": n_chat,
            "type": "Module",
            "role": "Structure",
            "layer": "What",
            "name": "Chat Router",
            "summary": "From chat",
            "text": None,
            "aliases": [],
            "status": "proposed",
            "created_at": t3,
            "updated_at": None,
            "doc_uuids": [],
            "active_doc_uuids": [],
        },
        {
            "node_uuid": n_unlinked,
            "type": "Concept",
            "role": "Concept",
            "layer": "What",
            "name": "Unlinked Concept",
            "summary": None,
            "text": None,
            "aliases": None,
            "status": None,
            "created_at": t2,
            "updated_at": t2,
            "doc_uuids": [],
            "active_doc_uuids": [],
        },
        {
            "node_uuid": n_deleted_only,
            "type": "Module",
            "role": "Structure",
            "layer": "What",
            "name": "Deleted Module",
            "summary": "Only from deleted doc",
            "text": "Should be excluded",
            "aliases": [],
            "status": "agreed",
            "created_at": t1,
            "updated_at": t1,
            "doc_uuids": [doc_deleted],
            "active_doc_uuids": [],
        },
    ]

    # 10 active evidence items for n_doc (duplicate doc_b and doc_a) + 1 soft-deleted doc evidence + 1 chat evidence for n_chat
    evidence = [
        {
            "node_uuid": n_doc,
            "kind": "chunk",
            "ref": f"chunk-{i}",
            "doc_uuid": doc_b if i % 2 == 0 else doc_a,
            "filename": "zebra.pdf" if i % 2 == 0 else "alpha.md",
            "excerpt": f"Excerpt {i}",
            "doc_deleted": False,
        }
        for i in range(10)
    ] + [
        {
            "node_uuid": n_doc,
            "kind": "chunk",
            "ref": "chunk-deleted",
            "doc_uuid": doc_deleted,
            "filename": "deleted.pdf",
            "excerpt": "Should not appear",
            "doc_deleted": True,
        },
        {
            "node_uuid": n_chat,
            "kind": "chat",
            "ref": "msg-123",
            "doc_uuid": None,
            "filename": None,
            "excerpt": "Discussed in chat",
            "doc_deleted": False,
        },
    ]

    edges = [
        {
            "edge_uuid": str(uuid.uuid4()),
            "src_node": n_chat,
            "dst_node": n_doc,
            "type": "RELIES_ON",
            "kind": "explicit",
            "scope": "full",
            "aspects": ["storage"],
            "status": "agreed",
        },
        {
            "edge_uuid": str(uuid.uuid4()),
            "src_node": n_deleted_only,
            "dst_node": n_doc,
            "type": "RELIES_ON",
            "kind": None,
            "scope": None,
            "aspects": [],
            "status": None,
        },
        {
            "edge_uuid": str(uuid.uuid4()),
            "src_node": n_doc,
            "dst_node": n_doc,
            "type": "SUPERSEDES",
            "kind": None,
            "scope": None,
            "aspects": [],
            "status": None,
        },
    ]

    recorded_sql: list[tuple[str, dict]] = []
    sess_cls = _make_route_session(
        nodes=nodes,
        edges=edges,
        evidence=evidence,
        recorded_sql=recorded_sql,
    )

    async def override_sess():
        yield sess_cls()

    main.app.dependency_overrides[get_current_user] = _override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as ac:
            resp = await ac.get(f"/projects/{proj_id}/graph")
        assert resp.status_code == 200
        body = resp.json()

        assert body["total_nodes"] == 3
        assert body["total_edges"] == 1
        assert body["truncated"] is False

        returned_ids = [n["node_uuid"] for n in body["nodes"]]
        assert returned_ids == [n_doc, n_chat, n_unlinked]
        assert n_deleted_only not in returned_ids

        doc_node = body["nodes"][0]
        assert doc_node["created_at"] == t4.isoformat()
        assert doc_node["updated_at"] == t4.isoformat()
        assert doc_node["aliases"] == ["PG"]
        # Deduplicated and sorted deterministically by (filename, doc_uuid)
        assert doc_node["source_docs"] == [
            {"doc_uuid": doc_a, "filename": "alpha.md"},
            {"doc_uuid": doc_b, "filename": "zebra.pdf"},
        ]
        # Capped at 8 items, no soft-deleted doc evidence
        assert len(doc_node["evidence"]) == 8
        assert all(ev["doc_uuid"] != doc_deleted for ev in doc_node["evidence"])
        assert doc_node["evidence"][0] == {
            "kind": "chunk",
            "ref": "chunk-0",
            "doc_uuid": doc_b,
            "filename": "zebra.pdf",
            "excerpt": "Excerpt 0",
        }

        chat_node = body["nodes"][1]
        assert chat_node["created_at"] == t3.isoformat()
        assert chat_node["updated_at"] is None
        assert chat_node["source_docs"] == []
        assert chat_node["evidence"] == [
            {
                "kind": "chat",
                "ref": "msg-123",
                "doc_uuid": None,
                "filename": None,
                "excerpt": "Discussed in chat",
            }
        ]

        unlinked_node = body["nodes"][2]
        assert unlinked_node["source_docs"] == []
        assert unlinked_node["evidence"] == []
        assert unlinked_node["aliases"] == []

        # Only the valid edge between visible nodes remains (dangling + self-loop excluded)
        assert len(body["edges"]) == 1
        assert body["edges"][0]["src_node"] == n_chat
        assert body["edges"][0]["dst_node"] == n_doc

        # Verify SQL includes soft-delete join and does not keep old LIMIT 200 / LIMIT 400
        node_sql = next(sql for sql, _ in recorded_sql if "FROM nodes n" in sql)
        assert "LEFT JOIN node_evidence" in node_sql
        assert "LEFT JOIN documents" in node_sql
        assert "deleted_at IS NULL" in node_sql
        assert "LIMIT 200" not in node_sql
        edge_sql = next(sql for sql, _ in recorded_sql if "FROM edges" in sql)
        assert "LIMIT 400" not in edge_sql
    finally:
        main.app.dependency_overrides.clear()


async def test_project_graph_truncation_at_500_nodes():
    proj_id = str(uuid.uuid4())
    base_ts = 1700000000
    # 505 nodes with strictly decreasing created_at so index 0..499 are returned and 500..504 are truncated
    nodes = [
        {
            "node_uuid": f"00000000-0000-0000-0000-{i:012d}",
            "type": "Concept",
            "role": "Concept",
            "layer": "What",
            "name": f"Node {i}",
            "summary": None,
            "text": None,
            "aliases": [],
            "status": "agreed",
            "created_at": datetime.fromtimestamp(base_ts + (1000 - i), tz=UTC),
            "updated_at": datetime.fromtimestamp(base_ts + (1000 - i), tz=UTC),
            "doc_uuids": [],
            "active_doc_uuids": [],
        }
        for i in range(505)
    ]

    kept_a = nodes[0]["node_uuid"]
    kept_b = nodes[499]["node_uuid"]
    dropped = nodes[500]["node_uuid"]

    edges = [
        {
            "edge_uuid": str(uuid.uuid4()),
            "src_node": kept_a,
            "dst_node": kept_b,
            "type": "RELATES_TO",
            "kind": None,
            "scope": None,
            "aspects": [],
            "status": None,
        },
        {
            "edge_uuid": str(uuid.uuid4()),
            "src_node": kept_a,
            "dst_node": dropped,
            "type": "RELATES_TO",
            "kind": None,
            "scope": None,
            "aspects": [],
            "status": None,
        },
    ]

    sess_cls = _make_route_session(nodes=nodes, edges=edges)

    async def override_sess():
        yield sess_cls()

    main.app.dependency_overrides[get_current_user] = _override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as ac:
            resp = await ac.get(f"/projects/{proj_id}/graph")
        assert resp.status_code == 200
        body = resp.json()

        assert len(body["nodes"]) == 500
        assert body["total_nodes"] == 505
        assert body["total_edges"] == 1
        assert body["truncated"] is True
        assert len(body["edges"]) == 1
        assert body["edges"][0]["dst_node"] == kept_b
    finally:
        main.app.dependency_overrides.clear()


async def test_project_graph_truncation_at_2000_edges():
    proj_id = str(uuid.uuid4())
    n1 = str(uuid.uuid4())
    n2 = str(uuid.uuid4())
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    nodes = [
        {
            "node_uuid": n1,
            "type": "Concept",
            "role": "Concept",
            "layer": "What",
            "name": "Alpha",
            "summary": None,
            "text": None,
            "aliases": [],
            "status": "agreed",
            "created_at": now,
            "updated_at": now,
            "doc_uuids": [],
            "active_doc_uuids": [],
        },
        {
            "node_uuid": n2,
            "type": "Concept",
            "role": "Concept",
            "layer": "What",
            "name": "Beta",
            "summary": None,
            "text": None,
            "aliases": [],
            "status": "agreed",
            "created_at": now,
            "updated_at": now,
            "doc_uuids": [],
            "active_doc_uuids": [],
        },
    ]
    edges = [
        {
            "edge_uuid": f"10000000-0000-0000-0000-{i:012d}",
            "src_node": n1,
            "dst_node": n2,
            "type": "RELATES_TO",
            "kind": None,
            "scope": None,
            "aspects": [],
            "status": None,
        }
        for i in range(2005)
    ]

    sess_cls = _make_route_session(nodes=nodes, edges=edges)

    async def override_sess():
        yield sess_cls()

    main.app.dependency_overrides[get_current_user] = _override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as ac:
            resp = await ac.get(f"/projects/{proj_id}/graph")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_nodes"] == 2
        assert body["total_edges"] == 2005
        assert len(body["edges"]) == 2000
        assert body["truncated"] is True
    finally:
        main.app.dependency_overrides.clear()


async def test_project_graph_empty_project():
    proj_id = str(uuid.uuid4())
    sess_cls = _make_route_session(nodes=[], edges=[])

    async def override_sess():
        yield sess_cls()

    main.app.dependency_overrides[get_current_user] = _override_user
    main.app.dependency_overrides[get_session] = override_sess
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as ac:
            resp = await ac.get(f"/projects/{proj_id}/graph")
        assert resp.status_code == 200
        assert resp.json() == {
            "nodes": [],
            "edges": [],
            "total_nodes": 0,
            "total_edges": 0,
            "truncated": False,
        }
    finally:
        main.app.dependency_overrides.clear()
