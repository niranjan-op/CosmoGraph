"""Live Postgres checkpointer integration test (Plan 2 Task 9; skips when Postgres is unreachable)."""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg_pool import AsyncConnectionPool

from src.kc.modules.research import events as events_mod
from src.kc.modules.research import graph as graph_mod
from src.kc.modules.research.checkpoint import (
    checkpoint_conninfo,
    close_checkpointer,
    setup_checkpointer,
)
from src.kc.modules.research.graph import (
    AnalyseOutput,
    PlanOutput,
    PlanQAOutput,
    ReportDraftOutput,
    ReportSection,
    ReportSentence,
    ReportVerificationOutput,
    RequirementsOutput,
    build_research_graph,
)
from src.kc.modules.research.schema import (
    CriterionResult,
    EvidenceItem,
    EvidenceRef,
    Finding,
    FindingsV1,
    Requirement,
    ResearchTask,
    TaskBudget,
)
from src.kc.modules.research.state import ResearchContext
from src.kc.modules.research.subagent import SubagentOutcome
from tests.unit.fakes import ScriptedChatModel


def test_postgres_checkpointer_resume_and_no_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real AsyncPostgresSaver: interrupt on instance 1, resume on fresh graph instance 2, verify zero secrets in DB."""
    byok_secret = "sk-or-LIVE-CHECKPOINT-SECRET-999"
    serp_secret = "serp-LIVE-CHECKPOINT-SECRET-999"
    thread_id = str(uuid.uuid4())

    async def fake_emit(run_uuid: str, kind: str, payload: dict[str, Any]) -> None:
        pass

    async def fake_subagent(task: ResearchTask, **kwargs: Any) -> SubagentOutcome:
        return SubagentOutcome(
            task_id=task.task_id,
            result=FindingsV1(
                task_id=task.task_id,
                status="complete",
                findings=[
                    Finding(
                        claim="Postgres checkpointer works.",
                        requirement="R1",
                        evidence=[EvidenceRef(id="ev-live-1", quote="Postgres checkpointer works.")],
                        confidence="high",
                        verified=True,
                    )
                ],
                criteria=[CriterionResult(criterion="Verify R1", met=True)],
            ),
            evidence=[
                EvidenceItem(
                    id="ev-live-1",
                    type="chunk",
                    doc_uuid="doc-1",
                    page=1,
                    title="arch.pdf",
                    text="Postgres checkpointer works.",
                )
            ],
            llm_calls=1,
            escalated=False,
        )

    models = {
        "analyse": ScriptedChatModel(responses=[AnalyseOutput(questions=["Target environment?"])]),
        "requirements": ScriptedChatModel(
            responses=[RequirementsOutput(requirements=[Requirement(id="R1", text="Check PG", source="question")])]
        ),
        "plan": ScriptedChatModel(
            responses=[
                PlanOutput(
                    tasks=[
                        ResearchTask(
                            task_id="T1",
                            objective="Check PG",
                            owns=["R1"],
                            specialty="DB engineer",
                            tools=["search"],
                            budget=TaskBudget(max_tool_calls=2, max_output_tokens=1000),
                            acceptance_criteria=["Verify R1"],
                        )
                    ]
                )
            ]
        ),
        "plan_qa": ScriptedChatModel(responses=[PlanQAOutput(violations=[])]),
        "report": ScriptedChatModel(
            responses=[
                ReportDraftOutput(
                    title="PG Report",
                    executive_summary="Summary.",
                    sections=[
                        ReportSection(
                            requirement_id="R1",
                            heading="PG",
                            sentences=[ReportSentence(text="Postgres checkpointer works.", evidence_ids=["ev-live-1"])],
                        )
                    ],
                )
            ]
        ),
        "verify": ScriptedChatModel(responses=[ReportVerificationOutput(verdicts=[])]),
    }

    monkeypatch.setattr(events_mod, "emit", fake_emit)
    monkeypatch.setattr(graph_mod, "model_for_step", lambda step, **kw: models[step])
    monkeypatch.setattr(graph_mod, "run_subagent", fake_subagent)

    ctx = ResearchContext(
        run_uuid=thread_id,
        project_uuid="proj-live",
        user_uuid="user-live",
        convo_uuid="convo-live",
        mode="byok",
        model_set="nvidia",
        tier_map={"light": "L", "medium": "M", "reasoning": "R"},
        byok_model="custom/model",
        byok_api_key=byok_secret,
        base_url=None,
        serp_api_key=serp_secret,
        web_enabled=True,
        source_scope=["doc-1"],
        excluded_docs=[],
        docs_meta={"doc-1": {"filename": "arch.pdf", "doc_kind": "pdf", "page_count": 2}},
    )
    cfg = {"configurable": {"thread_id": thread_id}}

    async def _run_live() -> None:
        conninfo = checkpoint_conninfo()
        pool1 = AsyncConnectionPool(
            conninfo=conninfo,
            min_size=1,
            max_size=2,
            kwargs={"autocommit": True, "prepare_threshold": 0},
            open=False,
            timeout=5.0,
        )
        try:
            await pool1.open(wait=True, timeout=5.0)
        except Exception as exc:  # noqa: BLE001
            await pool1.close()
            pytest.skip(f"Local Postgres unreachable for live checkpointer test: {exc}")

        try:
            saver1 = AsyncPostgresSaver(pool1)
            await saver1.setup()
            graph1 = build_research_graph(saver1)
            p1 = await graph1.ainvoke({"question": "Audit PG checkpointer"}, config=cfg, context=ctx)
            assert p1["__interrupt__"][0].value["type"] == "clarify"
        finally:
            await pool1.close()

        # Simulate a fresh process: brand-new connection pool, brand-new AsyncPostgresSaver, brand-new compiled graph.
        pool2 = AsyncConnectionPool(
            conninfo=conninfo,
            min_size=1,
            max_size=2,
            kwargs={"autocommit": True, "prepare_threshold": 0},
            open=False,
            timeout=5.0,
        )
        await pool2.open(wait=True, timeout=5.0)
        try:
            saver2 = AsyncPostgresSaver(pool2)
            graph2 = build_research_graph(saver2)
            p2 = await graph2.ainvoke(Command(resume={"answers": ["Prod"]}), config=cfg, context=ctx)
            assert p2["__interrupt__"][0].value["type"] == "approve_plan"

            final = await graph2.ainvoke(Command(resume={"action": "approve"}), config=cfg, context=ctx)
            assert final["stop_reason"] == "satisfied"
            assert final["report"] is not None

            # Inspect persisted Postgres checkpoint rows directly for zero secret leakage.
            async with pool2.connection() as conn, conn.cursor() as cur:
                    await cur.execute("SELECT checkpoint, metadata FROM checkpoints WHERE thread_id = %s", (thread_id,))
                    cp_rows = await cur.fetchall()
                    assert len(cp_rows) >= 3
                    await cur.execute("SELECT blob FROM checkpoint_blobs WHERE thread_id = %s", (thread_id,))
                    blob_rows = await cur.fetchall()
                    await cur.execute("SELECT blob FROM checkpoint_writes WHERE thread_id = %s", (thread_id,))
                    write_rows = await cur.fetchall()

                    raw_text = json.dumps(cp_rows, default=str) + repr(blob_rows) + repr(write_rows)
                    assert byok_secret not in raw_text
                    assert serp_secret not in raw_text

                    # Clean up test thread rows from checkpoint tables.
                    await cur.execute("DELETE FROM checkpoint_writes WHERE thread_id = %s", (thread_id,))
                    await cur.execute("DELETE FROM checkpoint_blobs WHERE thread_id = %s", (thread_id,))
                    await cur.execute("DELETE FROM checkpoints WHERE thread_id = %s", (thread_id,))
        finally:
            await pool2.close()

    asyncio.run(_run_live(), loop_factory=asyncio.SelectorEventLoop)


def test_setup_checkpointer_works_on_default_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    """`setup_checkpointer()` must work on Windows' default ProactorEventLoop (e.g. `uvicorn main:app`)."""
    thread_id = str(uuid.uuid4())

    async def fake_emit(run_uuid: str, kind: str, payload: dict[str, Any]) -> None:
        pass

    monkeypatch.setattr(events_mod, "emit", fake_emit)
    monkeypatch.setattr(
        graph_mod,
        "model_for_step",
        lambda step, **kw: ScriptedChatModel(responses=[AnalyseOutput(questions=["Scope?"])]),
    )

    ctx = ResearchContext(
        run_uuid=thread_id,
        project_uuid="proj-proactor",
        user_uuid="user-proactor",
        convo_uuid="convo-proactor",
        mode="managed",
        model_set="nvidia",
        tier_map={"light": "L", "medium": "M", "reasoning": "R"},
        byok_model=None,
        byok_api_key=None,
        base_url=None,
        serp_api_key=None,
        web_enabled=False,
        source_scope=["doc-1"],
        excluded_docs=[],
        docs_meta={"doc-1": {"filename": "arch.pdf", "doc_kind": "pdf", "page_count": 1}},
    )
    cfg: RunnableConfig = {"configurable": {"thread_id": thread_id}}

    async def _run_default_loop() -> None:
        try:
            saver = await setup_checkpointer()
        except Exception as exc:  # noqa: BLE001
            await close_checkpointer()
            pytest.skip(f"Local Postgres unreachable for default-loop checkpointer test: {exc}")

        try:
            graph = build_research_graph(saver)
            out = await graph.ainvoke({"question": "Verify default loop checkpointer"}, config=cfg, context=ctx)
            assert out["__interrupt__"][0].value["type"] == "clarify"
            persisted = await saver.aget_tuple(cfg)
            assert persisted is not None
            await saver.adelete_thread(thread_id)
            assert await saver.aget_tuple(cfg) is None
        finally:
            await close_checkpointer()

    asyncio.run(_run_default_loop())
