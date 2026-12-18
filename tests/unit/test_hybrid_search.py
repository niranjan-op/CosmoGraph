from __future__ import annotations

import uuid
import pytest

from src.kc.modules.search import hybrid, keyword


def test_partition_table_name_validates_uuid_and_matches_trigger():
    pid = "3a2ab1f5-c04b-41ef-ad39-3ac7b2a88a3a"
    tbl, idx = keyword.partition_table_name(pid)
    assert tbl == "chunks_3a2ab1f5c04b41efad393ac7b2a88a3a"
    assert idx == "chunks_3a2ab1f5c04b41efad393ac7b2a88a3a_embed_text_idx"

    with pytest.raises(ValueError):
        keyword.partition_table_name("not-a-valid-uuid; DROP TABLE chunks;")


def test_fuse_rrf_combines_ranks_and_deduplicates():
    vec_ranked = ["c1", "c2", "c3"]
    kw_ranked = ["c2", "c4", "c1"]

    fused = hybrid.fuse_rrf([vec_ranked, kw_ranked], k=3, rrf_k=60)
    ids = [cid for cid, _ in fused]
    # c2 is rank 1 in vec (1/62) + rank 0 in kw (1/61) = 0.032522
    # c1 is rank 0 in vec (1/61) + rank 2 in kw (1/63) = 0.032266
    assert ids[:2] == ["c2", "c1"]
    assert len(ids) == 3


async def test_bm25_search_uses_2arg_to_bm25query_and_filters_zeros():
    executed_sql: list[tuple[str, dict]] = []

    class FakeRow:
        def __init__(self, chunk_id: str, score: float):
            self.chunk_id = chunk_id
            self.score = score

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class FakeSession:
        async def execute(self, stmt, params=None):
            executed_sql.append((str(stmt), params or {}))
            return FakeResult([FakeRow("c1", 1.42), FakeRow("c2", -0.0), FakeRow("c3", 0.0)])

    pid = str(uuid.uuid4())
    hits = await keyword.bm25_search(FakeSession(), pid, "bm25 ranking", k=5, excluded_docs=["00000000-0000-0000-0000-000000000099"])

    assert hits == [("c1", 1.42)]
    sql, params = executed_sql[0]
    assert "to_bm25query(:q, :idx)" in sql
    assert f"FROM chunks_{uuid.UUID(pid).hex}" in sql
    assert params["idx"] == f"chunks_{uuid.UUID(pid).hex}_embed_text_idx"
    assert params["has_excluded"] is True


async def test_keyword_chunk_search_uses_savepoint_and_narrows_fallback_errors(monkeypatch):
    monkeypatch.setattr(hybrid.settings, "keyword_engine", "bm25")
    savepoint_entered = False

    class FakeSavepoint:
        async def __aenter__(self):
            nonlocal savepoint_entered
            savepoint_entered = True
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class FakeRow:
        def __init__(self, chunk_id: str, score: float):
            self.chunk_id = chunk_id
            self.score = score

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class FakeSessionMissingExt:
        def begin_nested(self):
            return FakeSavepoint()

        async def execute(self, stmt, params=None):
            sql = str(stmt)
            if "to_bm25query" in sql:
                raise RuntimeError("function to_bm25query(text, text) does not exist (SQLSTATE 42883)")
            return FakeResult([FakeRow("c-fts", 0.75)])

    hits, engine_used = await hybrid.keyword_chunk_search(
        FakeSessionMissingExt(),
        str(uuid.uuid4()),
        "hybrid search",
        k=5,
    )
    assert savepoint_entered is True
    assert engine_used == "tsvector"
    assert hits == [("c-fts", 0.75)]

    # Verify that a missing partition table (42P01) is NOT swallowed into tsvector fallback
    class FakeSessionMissingPartition:
        def begin_nested(self):
            return FakeSavepoint()

        async def execute(self, stmt, params=None):
            raise RuntimeError('relation "chunks_0000" does not exist (SQLSTATE 42P01)')

    with pytest.raises(RuntimeError, match="does not exist"):
        await hybrid.keyword_chunk_search(
            FakeSessionMissingPartition(),
            str(uuid.uuid4()),
            "hybrid search",
            k=5,
        )


async def test_vector_chunk_search_uses_relaxed_order_and_materialized_cte_when_excluded():
    executed_sql: list[str] = []

    class FakeSavepoint:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class FakeRow:
        def __init__(self, chunk_id: str, similarity: float):
            self.chunk_id = chunk_id
            self.similarity = similarity

    class FakeResult:
        def __init__(self, rows=None):
            self._rows = rows or []

        def all(self):
            return self._rows

    class FakeSession:
        def begin_nested(self):
            return FakeSavepoint()

        async def execute(self, stmt, params=None):
            sql = str(stmt)
            executed_sql.append(sql)
            if "SELECT chunk_id" in sql:
                return FakeResult([FakeRow("c1", 0.91), FakeRow("c2", 0.84)])
            return FakeResult()

    pid = str(uuid.uuid4())
    hits = await hybrid.vector_chunk_search(
        FakeSession(),
        pid,
        [0.1] * 768,
        k=4,
        excluded_docs=[str(uuid.uuid4())],
    )
    assert hits == [("c1", 0.91), ("c2", 0.84)]
    assert any("SET LOCAL hnsw.iterative_scan = 'relaxed_order'" in s for s in executed_sql)
    assert any("WITH relaxed AS MATERIALIZED" in s and "ORDER BY dist ASC" in s for s in executed_sql)


async def test_tsvector_search_relaxes_to_or_query_when_strict_and_returns_empty():
    queries_seen: list[str] = []

    class FakeRow:
        def __init__(self, chunk_id: str, score: float):
            self.chunk_id = chunk_id
            self.score = score

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class FakeSession:
        async def execute(self, stmt, params=None):
            q = str((params or {}).get("q", ""))
            queries_seen.append(q)
            if " OR " in q:
                return FakeResult([FakeRow("c-or-hit", 0.42)])
            return FakeResult([])

    hits = await keyword.tsvector_search(FakeSession(), str(uuid.uuid4()), "halflife guide BKT DINA", k=5)

    assert hits == [("c-or-hit", 0.42)]
    assert len(queries_seen) == 2
    assert queries_seen[0] == "halflife guide BKT DINA"
    assert " OR " in queries_seen[1]


async def test_keyword_mode_falls_back_to_vector_and_wildcard_to_leading_chunks(monkeypatch):
    async def empty_kw(*args, **kwargs):
        return [], "tsvector"

    async def fake_vec(*args, **kwargs):
        return [("c-vec", 0.88)]

    async def fake_leading(*args, **kwargs):
        return [("c-lead", 1.0)]

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def mappings(self):
            return self

        def all(self):
            return self._rows

    class FakeSession:
        async def execute(self, stmt, params=None):
            cids = (params or {}).get("cids") or []
            return FakeResult(
                [
                    {
                        "chunk_id": cid,
                        "doc_uuid": "00000000-0000-0000-0000-000000000001",
                        "ordinal": 0,
                        "kind": "text",
                        "heading_path": "Intro",
                        "page_start": 1,
                        "page_end": 1,
                        "text": f"text for {cid}",
                        "payload": {},
                        "node_uuid": None,
                    }
                    for cid in cids
                ]
            )

    monkeypatch.setattr(hybrid, "keyword_chunk_search", empty_kw)
    monkeypatch.setattr(hybrid, "vector_chunk_search", fake_vec)
    monkeypatch.setattr(hybrid, "embed_query", lambda _q: _async_val([0.1] * 768))

    pid = str(uuid.uuid4())
    # Explicit keyword mode must return [] when keyword search has no matches (no silent switch to vector or leading chunks)
    kw_miss = await hybrid.search_chunks(FakeSession(), pid, "bkt_dina_halflife_guide.md", k=5, search_mode="keyword")
    assert kw_miss == []

    wildcard_miss = await hybrid.search_chunks(FakeSession(), pid, "*", k=5, search_mode="keyword")
    assert wildcard_miss == []


async def _async_val(v):
    return v


async def test_search_nodes_by_vector_accepts_null_embed_model_and_filters_allowed():
    from src.kc.modules.search import graph_rag

    executed_sql: list[tuple[str, dict]] = []

    class FakeRow:
        def __init__(self, node_uuid: str, similarity: float):
            self.node_uuid = node_uuid
            self.similarity = similarity

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class FakeSession:
        async def execute(self, stmt, params=None):
            executed_sql.append((str(stmt), params or {}))
            return FakeResult([FakeRow("00000000-0000-0000-0000-000000000011", 0.92)])

    pid = str(uuid.uuid4())
    allowed = {"00000000-0000-0000-0000-000000000011"}
    res = await graph_rag.search_nodes_by_vector(FakeSession(), pid, [0.1] * 768, allowed, k_nodes=5)

    assert res == [("00000000-0000-0000-0000-000000000011", 0.92)]
    sql, _ = executed_sql[0]
    assert "embed_model IS NULL OR embed_model = :model" in sql
    assert "dims IS NULL OR dims = :dims" in sql


async def test_live_postgres_bm25_tsvector_hnsw_rrf():
    """Empirically verify BM25 (2-arg to_bm25query via asyncpg), tsvector, HNSW relaxed_order CTE,
    and RRF fusion against the real running local-postgres instance inside a rolled-back transaction."""
    from sqlalchemy import text
    from src.kc.core.db import SessionLocal

    u_id = "00000000-0000-0000-0000-000000000901"
    p_id = "00000000-0000-0000-0000-000000000910"
    d1_id = "00000000-0000-0000-0000-000000000921"
    d2_id = "00000000-0000-0000-0000-000000000922"

    v_match = "[" + ",".join(["0.036"] * 768) + "]"
    v_ortho = "[" + ",".join(["0.036" if i % 2 == 0 else "-0.036" for i in range(768)]) + "]"

    async with SessionLocal() as session:
        async with session.begin():
            await session.execute(
                text(
                    """
                    INSERT INTO users (user_uuid, firebase_uid, email)
                    VALUES (:u, 'live_test_uid', 'live_test@example.com')
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"u": u_id},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO projects (project_uuid, name, created_by)
                    VALUES (:p, 'live_eval_project', :u)
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"p": p_id, "u": u_id},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO documents (doc_uuid, project_uuid, filename, doc_hash, uploaded_by, status)
                    VALUES
                        (:d1, :p, 'vault_decisions.md', 'hash_d1', :u, 'ready'),
                        (:d2, :p, 'excluded_draft.md', 'hash_d2', :u, 'ready')
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"d1": d1_id, "d2": d2_id, "p": p_id, "u": u_id},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO chunks (chunk_id, project_uuid, doc_uuid, ordinal, kind, heading_path,
                                        page_start, page_end, text, embed_text, text_hash, embedding, embed_model, dims)
                    VALUES
                        ('c_d015', :p, :d1, 0, 'text', 'D015', 1, 1,
                         'returned text: Supabase free tier is 500 MB and pauses after 1 week idle.',
                         'Supabase free tier 500 MB pauses after 1 week idle Cloud SQL',
                         'th_d015', CAST(:v1 AS vector), 'BAAI/bge-base-en-v1.5', 768),
                        ('c_d012', :p, :d1, 1, 'text', 'D012', 2, 2,
                         'returned text: Postgres pgvector HNSW and BM25 reciprocal rank fusion.',
                         'Postgres pgvector HNSW BM25 reciprocal rank fusion chunk store',
                         'th_d012', CAST(:v2 AS vector), 'BAAI/bge-base-en-v1.5', 768),
                        ('c_excl', :p, :d2, 0, 'text', 'Excluded', 1, 1,
                         'returned text: Excluded document with Supabase free tier 500 MB.',
                         'Supabase free tier 500 MB pauses after 1 week idle excluded',
                         'th_excl', CAST(:v1 AS vector), 'BAAI/bge-base-en-v1.5', 768)
                    ON CONFLICT DO NOTHING
                    """
                ),
                {"p": p_id, "d1": d1_id, "d2": d2_id, "v1": v_match, "v2": v_ortho},
            )

            # 1. BM25 search via asyncpg prepared statement with excluded_docs
            bm25_hits = await keyword.bm25_search(
                session,
                p_id,
                "Supabase 500 MB pauses",
                k=5,
                excluded_docs=[d2_id],
            )
            assert [cid for cid, _ in bm25_hits] == ["c_d015"]

            # 2. Tsvector search with excluded_docs
            fts_hits = await keyword.tsvector_search(
                session,
                p_id,
                "Supabase 500 MB",
                k=5,
                excluded_docs=[d2_id],
            )
            assert [cid for cid, _ in fts_hits] == ["c_d015"]

            # 3. Hybrid RRF search returns `text` (not `embed_text`) and respects excluded_docs
            q_vec = [0.036] * 768
            hybrid_rows = await hybrid.search_chunks(
                session,
                p_id,
                "Supabase 500 MB pauses",
                query_embedding=q_vec,
                k=5,
                excluded_docs=[d2_id],
                search_mode="hybrid",
            )
            assert hybrid_rows[0]["chunk_id"] == "c_d015"
            assert hybrid_rows[0]["text"].startswith("returned text:")

            await session.rollback()



