"""Manual evaluation runner for simple-agent retrieval decision accuracy (D029 §6.3).

Usage:
    .venv/Scripts/python tests/eval/run_retrieval_decision.py --model nvidia/nemotron-3.5-lightning:free
    .venv/Scripts/python tests/eval/run_retrieval_decision.py --model gemini-3.1-flash-lite --limit 10
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.kc.core.models import chat_model_for_request
from src.kc.modules.chat.prompts import SIMPLE_AGENT_SYSTEM_PROMPT
from src.kc.modules.chat.simple_agent import run_simple_agent
from src.kc.modules.chat.tools import TurnToolContext

DATASET_PATH = Path(__file__).with_name("retrieval_decision.jsonl")

FIXTURE_MANIFEST = """\
Project: Atlas Billing
Project description: Modular-monolith billing and invoicing platform on Cloud Run and PostgreSQL 17.
Accessible files: 5
- architecture.md (markdown, 14 pages): High-level modular monolith architecture, webhook data flows, ledger isolation, and latency targets.
- adr-004-postgres-queue.md (markdown, 6 pages): Decision record adopting a PostgreSQL SKIP LOCKED job queue instead of Celery or RabbitMQ, with retry backoff and retention rules.
- api-spec.yaml (other, 18 pages): OpenAPI specification for v1 billing endpoints, auth scopes, idempotency status codes, rate limits, and payload caps.
- q3-cost-model.csv (csv, 2 pages): Q3 compute, storage, and database spend projections with active-user assumptions and monthly budget cap.
- auth-migration-notes.md (markdown, 9 pages): Cutover plan, security risks, open questions, and rollback checklist for session token rotation and auth provider evaluation."""

RETRIEVAL_TOOL_NAMES = frozenset(
    {
        "search",
        "search_nodes",
        "get_node_neighbours",
        "get_why_decision",
        "get_path_between",
        "analyze_impact",
        "audit_architecture_drift",
        "analyze_graph_structure",
        "trace_multi_hop_context",
        "get_superseded_by",
        "get_open_questions",
    }
)


class _StubSearchArgs(BaseModel):
    query: str = Field(description="Search query")
    mode: str = Field(default="hybrid")
    files: list[str] | None = Field(default=None)
    k: int = Field(default=12)


class _StubGraphQueryArgs(BaseModel):
    query: str = Field(default="", description="Concept or entity")
    node_uuid: str = Field(default="", description="Node UUID")


def _build_stub_tools(called_tools: list[str], ctx: TurnToolContext) -> list[StructuredTool]:
    async def _stub_search(query: str, mode: str = "hybrid", files: list[str] | None = None, k: int = 12) -> str:
        called_tools.append("search")
        chunk = {
            "chunk_id": "stub-chunk-1",
            "doc_uuid": "doc-arch",
            "filename": "architecture.md",
            "page_start": 1,
            "ordinal": 0,
            "cite_as": "(architecture.md, p. 1, ¶ 1)",
            "text": f"Stub project passage relevant to: {query}",
        }
        ctx.shown_chunks["stub-chunk-1"] = chunk
        return json.dumps([chunk])

    async def _stub_graph_tool(tool_name: str, query: str = "", node_uuid: str = "") -> str:
        called_tools.append(tool_name)
        node = {
            "node_uuid": "stub-node-1",
            "type": "Decision",
            "name": "ADR-004 Postgres Queue",
            "summary": f"Stub graph result for {tool_name} ({query or node_uuid})",
        }
        ctx.shown_nodes["stub-node-1"] = node
        return json.dumps({"nodes": [node], "relationships": []})

    tools: list[StructuredTool] = [
        StructuredTool.from_function(
            coroutine=_stub_search,
            name="search",
            description="Search the project's ticked documents for relevant passages.",
            args_schema=_StubSearchArgs,
        )
    ]
    for g_name in ("search_nodes", "analyze_impact", "audit_architecture_drift", "get_open_questions"):
        async def _runner(_name: str = g_name, query: str = "", node_uuid: str = "") -> str:
            return await _stub_graph_tool(_name, query=query, node_uuid=node_uuid)

        tools.append(
            StructuredTool.from_function(
                coroutine=_runner,
                name=g_name,
                description=f"Knowledge graph tool {g_name}.",
                args_schema=_StubGraphQueryArgs,
            )
        )
    return tools


async def _evaluate(model_id: str, limit: int | None = None) -> None:
    rows = [json.loads(line) for line in DATASET_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    if limit is not None:
        rows = rows[:limit]

    chat_model, resolved = chat_model_for_request(mode="managed", model=model_id, tier="light")
    system_prompt = f"{SIMPLE_AGENT_SYSTEM_PROMPT}\n\n<workspace_manifest>\n{FIXTURE_MANIFEST}\n</workspace_manifest>"

    tp = fp = tn = fn = errors = 0
    misclassified: list[dict[str, Any]] = []

    for idx, row in enumerate(rows, start=1):
        query = str(row["query"])
        expected = bool(row["should_retrieve"])
        called_tools: list[str] = []
        ctx = TurnToolContext(
            project_uuid="eval-atlas",
            user_uuid="eval-user",
            convo_uuid=None,
            session=None,
            source_scope=["doc-arch", "doc-adr4", "doc-api", "doc-cost", "doc-auth"],
            excluded_docs=[],
            search_mode="hybrid",
            allow_web=False,
            serp_api_key=None,
            search_limits_override=None,
            mode="managed",
            byok_api_key=None,
            base_url=None,
            model=resolved,
            max_tool_calls=4,
        )
        stub_tools = _build_stub_tools(called_tools, ctx)
        try:
            await run_simple_agent(
                model=chat_model,
                ctx=ctx,
                system_prompt=system_prompt,
                history=[],
                query=query,
                on_trace=None,
                session=None,
                extra_tools=stub_tools,
            )
            retrieved = any(t in RETRIEVAL_TOOL_NAMES for t in called_tools)
        except Exception as exc:  # noqa: BLE001
            errors += 1
            misclassified.append(
                {"idx": idx, "query": query, "expected": expected, "got": f"ERROR: {exc}", "note": row.get("note")}
            )
            continue

        if expected and retrieved:
            tp += 1
        elif not expected and not retrieved:
            tn += 1
        elif not expected and retrieved:
            fp += 1
            misclassified.append(
                {"idx": idx, "query": query, "expected": False, "got": True, "tools": called_tools, "note": row.get("note")}
            )
        else:
            fn += 1
            misclassified.append(
                {"idx": idx, "query": query, "expected": True, "got": False, "tools": called_tools, "note": row.get("note")}
            )

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    accuracy = (tp + tn) / max(1, tp + tn + fp + fn)

    print(f"Model: {resolved}")
    print(f"Total: {len(rows)} | TP={tp} FP={fp} TN={tn} FN={fn} Errors={errors}")
    print(f"Precision: {precision:.3f} | Recall: {recall:.3f} | Accuracy: {accuracy:.3f}")
    if misclassified:
        print("\nMisclassified:")
        for item in misclassified:
            print(f"  [{item['idx']}] expected={item['expected']} got={item['got']} ({item.get('note')}): {item['query']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate simple agent retrieval decisions.")
    parser.add_argument("--model", required=True, help="Catalog model ID to evaluate")
    parser.add_argument("--limit", type=int, default=None, help="Optional max queries to run")
    args = parser.parse_args()
    asyncio.run(_evaluate(args.model, limit=args.limit))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
