"""Project document & Knowledge Graph retrieval tools for the Discovery Canvas agent.

Reuses the exact workspace-chat retrieval stack (`compute_source_scope`,
`build_workspace_manifest`, `TurnToolContext`, `build_turn_tools`, and
`execute_tool_calls`) so Discovery Canvas chats have first-class access to
uploaded project documents and the project Knowledge Graph — even when live
web search is turned off.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.llm import scrub_secrets
from src.kc.core.models import (
    ainvoke_metered,
    extract_message_usage_tokens,
)
from src.kc.modules.chat.citations import format_page_paragraph_label
from src.kc.modules.chat.conversations import compute_source_scope
from src.kc.modules.chat.manifest import build_workspace_manifest
from src.kc.modules.chat.tools import (
    TurnToolContext,
    build_turn_tools,
    execute_tool_calls,
    extract_all_tool_calls,
)
from src.kc.modules.usage.budget import AppShutdownError

logger = logging.getLogger(__name__)

# Exclude meta/write tools handled separately by Discovery Canvas itself.
_EXCLUDED_CANVAS_TOOLS = frozenset(
    {
        "web_search",
        "web_fetch",
        "create_document",
        "propose_graph_update",
    }
)

_CANVAS_RETRIEVAL_SYSTEM_PROMPT = """\
You are the Project Knowledge & Document Retrieval tool-caller for an interactive Discovery Canvas architect.
Before the architect replies or updates the whiteboard diagram, decide whether retrieving passages from the
project's uploaded documents or inspecting entities in the project Knowledge Graph will ground the answer.

Available tools:
- `search(query, mode='hybrid', files=None, k=10)`: hybrid semantic + keyword search across uploaded project documents.
  Use `mode='hybrid'` by default (use `files=[filename_or_uuid]` only when targeting specific files from `<workspace_manifest>`).
- Knowledge Graph tools (`search_nodes`, `get_node_neighbours`, `get_why_decision`, `get_path_between`,
  `trace_multi_hop_context`, `analyze_impact`, `audit_architecture_drift`, `analyze_graph_structure`, `get_open_questions`).

Rules:
- ALWAYS call `search` (and relevant graph tools) when the user asks about uploaded documents, references a file or
  topic listed in `<workspace_manifest>`, asks to design/diagram/refine features based on project files/specs,
  or when project documents contain requirements, architectures, domain concepts, or constraints relevant to the turn.
- If the user's message is ONLY a casual greeting (e.g. "hi") or a purely cosmetic board edit (e.g. "rename box A to B",
  "move X left") unrelated to project documents or the graph, respond briefly with NO tool calls.
- Keep queries sharp and keyword-rich (3-10 words). Do not repeat identical tool calls.
- Once you have gathered enough grounded passages/entities, stop calling tools and reply concisely with "DONE".
"""


async def load_canvas_workspace_context(
    session: AsyncSession | None,
    *,
    project_uuid: str,
    convo_uuid: str | None,
    user_uuid: str,
) -> tuple[list[str], list[str], dict[str, dict[str, Any]], str]:
    """Load `(source_scope, excluded_docs, docs_meta, workspace_manifest)` for a Canvas turn.

    Gracefully returns empty context on mock/non-SQLAlchemy sessions in unit tests.
    """
    if session is None or not isinstance(session, AsyncSession):
        return [], [], {}, ""

    try:
        source_scope, excluded_docs, docs_meta = await compute_source_scope(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=str(convo_uuid) if convo_uuid else None,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Canvas source scope lookup failed: %s", scrub_secrets(str(exc)))
        if hasattr(session, "rollback"):
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001, S110
                pass
        return [], [], {}, ""

    if not source_scope and not docs_meta:
        return [], list(excluded_docs), {}, ""

    manifest = ""
    try:
        manifest = await build_workspace_manifest(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user_uuid),
            docs_meta=docs_meta,
            source_scope=source_scope,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Canvas workspace manifest lookup failed: %s", scrub_secrets(str(exc)))
        if hasattr(session, "rollback"):
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001, S110
                pass

    return list(source_scope), list(excluded_docs), dict(docs_meta), manifest


def _build_retrieval_bundle(
    tool_ctx: TurnToolContext,
    *,
    docs_meta: dict[str, dict[str, Any]],
    llm_calls: int,
    input_tokens: int,
    output_tokens: int,
) -> dict[str, Any]:
    chunks_out: list[dict[str, Any]] = []
    visited_resources: list[dict[str, Any]] = []
    seen_visit: set[tuple[str, str]] = set()

    for cid, chunk in list(tool_ctx.shown_chunks.items())[:12]:
        c_id = str(chunk.get("chunk_id") or cid)
        doc_uuid = str(chunk.get("doc_uuid") or "")
        meta = docs_meta.get(doc_uuid) or {}
        filename = str(meta.get("filename") or chunk.get("filename") or "Project Document")
        page_label, p_start, p_end, para_start, para_end = format_page_paragraph_label(chunk)
        heading_path = str(chunk.get("heading_path") or "Section").strip() or "Section"
        excerpt_full = scrub_secrets(" ".join(str(chunk.get("text") or "").split()))
        chunks_out.append(
            {
                "chunk_id": c_id,
                "doc_uuid": doc_uuid or None,
                "filename": filename,
                "heading_path": heading_path,
                "page_label": page_label,
                "cite_as": f"({filename}, {page_label})",
                "excerpt": excerpt_full[:900],
            }
        )
        if c_id and ("document", c_id) not in seen_visit:
            seen_visit.add(("document", c_id))
            visited_resources.append(
                {
                    "id": c_id,
                    "kind": "document",
                    "doc_uuid": doc_uuid or None,
                    "title": filename[:180],
                    "subtitle": f"{heading_path} · {page_label}",
                    "page_label": page_label,
                    "page_start": p_start,
                    "page_end": p_end,
                    "para_start": para_start,
                    "para_end": para_end,
                    "excerpt": excerpt_full[:360],
                    "status": "examined",
                }
            )

    nodes_out: list[dict[str, Any]] = []
    for nid, node in list(tool_ctx.shown_nodes.items())[:14]:
        n_id = str(node.get("node_uuid") or nid)
        n_name = str(node.get("name") or n_id)
        n_type = str(node.get("type") or "Entity")
        n_layer = str(node.get("layer") or "What")
        n_summary = scrub_secrets(" ".join(str(node.get("summary") or node.get("text") or "").split()))
        nodes_out.append(
            {
                "node_uuid": n_id,
                "name": n_name,
                "type": n_type,
                "layer": n_layer,
                "summary": n_summary[:400],
            }
        )
        if n_id and ("graph", n_id) not in seen_visit:
            seen_visit.add(("graph", n_id))
            visited_resources.append(
                {
                    "id": n_id,
                    "kind": "graph",
                    "title": n_name[:180],
                    "subtitle": f"{n_type} · {n_layer}",
                    "excerpt": n_summary[:360],
                    "status": "examined",
                }
            )

    rels_out: list[dict[str, Any]] = []
    for rel in tool_ctx.relationships[:20]:
        if isinstance(rel, dict):
            rels_out.append(
                {
                    "src": str(rel.get("src_name") or rel.get("src_uuid") or ""),
                    "type": str(rel.get("type") or ""),
                    "dst": str(rel.get("dst_name") or rel.get("dst_uuid") or ""),
                }
            )

    return {
        "chunks": chunks_out,
        "graph_nodes": nodes_out,
        "relationships": rels_out,
        "visited_resources": visited_resources,
        "metrics": {
            "llm_calls": llm_calls,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "tool_calls_used": tool_ctx.total_calls,
            "embed_queries": tool_ctx.embed_queries,
        },
    }


async def run_canvas_retrieval_tools(
    *,
    project_uuid: str,
    user_uuid: str,
    convo_uuid: str | None,
    project_name: str,
    phase: str,
    query: str,
    vision: str = "",
    source_scope: list[str],
    excluded_docs: list[str],
    docs_meta: dict[str, dict[str, Any]],
    workspace_manifest: str,
    has_graph_nodes: bool = False,
    recent_messages: list[dict[str, Any]] | None = None,
    conversation_summary: str | None = None,
    quoted_elements: list[dict[str, Any]] | None = None,
    effort: Literal["low", "medium", "high"] = "medium",
    mode: Literal["managed", "byok"] = "managed",
    model_name: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
    tool_model: Any | None = None,
    meter_standalone: bool = False,
    on_trace: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
) -> dict[str, Any]:
    """Run a bounded model-decided document & Knowledge Graph retrieval tool loop for Canvas."""
    empty_bundle: dict[str, Any] = {
        "chunks": [],
        "graph_nodes": [],
        "relationships": [],
        "visited_resources": [],
        "metrics": {
            "llm_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "tool_calls_used": 0,
            "embed_queries": 0,
        },
    }

    if not source_scope and not has_graph_nodes:
        return empty_bundle

    async def _emit(step: dict[str, Any]) -> None:
        if on_trace is None:
            return
        res = on_trace(dict(step))
        if inspect.isawaitable(res):
            await res

    max_tool_calls = 3 if effort == "low" else (7 if effort == "high" else 5)
    max_rounds = 2 if effort == "low" else (4 if effort == "high" else 3)

    tool_ctx = TurnToolContext(
        project_uuid=str(project_uuid),
        user_uuid=str(user_uuid),
        convo_uuid=str(convo_uuid) if convo_uuid else None,
        session=None,  # Tools open their own short-lived SessionLocal() safely
        source_scope=list(source_scope),
        excluded_docs=list(excluded_docs),
        search_mode="hybrid",
        allow_web=False,
        serp_api_key=None,
        search_limits_override=None,
        mode=mode,
        byok_api_key=byok_api_key,
        base_url=base_url,
        model=model_name,
        use_graph=bool(source_scope or has_graph_nodes),
        docs_meta=dict(docs_meta),
        max_tool_calls=max_tool_calls,
        tool_limits_override={"search": 3 if effort != "high" else 4, "graph": 3 if effort != "high" else 4},
        enforce_empty_scope=True,
    )

    all_built = build_turn_tools(tool_ctx)
    retrieval_tools: list[BaseTool] = [
        t for t in all_built if t.name not in _EXCLUDED_CANVAS_TOOLS and (bool(source_scope) or t.name != "search")
    ]
    if not retrieval_tools:
        return empty_bundle
    tools_by_name = {t.name: t for t in retrieval_tools}

    llm_calls = 0
    in_tokens = 0
    out_tokens = 0
    step_num = 0

    def _next_step() -> int:
        nonlocal step_num
        step_num += 1
        return step_num

    if tool_model is not None and hasattr(tool_model, "bind_tools"):
        try:
            bound = tool_model.bind_tools(retrieval_tools)
        except Exception as bind_exc:  # noqa: BLE001
            logger.debug("Canvas retrieval bind_tools failed: %s", bind_exc)
            bound = None

        if bound is not None:
            context_parts: list[str] = [f"Project: {project_name}\nPhase: {phase}"]
            if vision:
                context_parts.append(f"Current vision: {vision[:280]}")
            if workspace_manifest:
                context_parts.append(f"<workspace_manifest>\n{workspace_manifest}\n</workspace_manifest>")
            if conversation_summary and conversation_summary.strip():
                context_parts.append(
                    f"<conversation_memory>\n{conversation_summary.strip()[:1200]}\n</conversation_memory>"
                )
            recent_tail = [
                f"{'User' if m.get('type') == 'human' else 'Architect'}: {' '.join(str(m.get('content') or '').split())[:220]}"
                for m in (recent_messages or [])[-4:]
                if str(m.get("content") or "").strip()
            ]
            if recent_tail:
                context_parts.append("Recent turns:\n" + "\n".join(recent_tail))
            if quoted_elements:
                q_labels = [
                    str(q.get("label") or "").strip()
                    for q in quoted_elements[:6]
                    if isinstance(q, dict) and str(q.get("label") or "").strip()
                ]
                if q_labels:
                    context_parts.append("Quoted diagram elements: " + ", ".join(q_labels))

            messages: list[BaseMessage] = [
                SystemMessage(content=_CANVAS_RETRIEVAL_SYSTEM_PROMPT),
                SystemMessage(content="\n\n".join(context_parts)),
                HumanMessage(content=query.strip()[:1500]),
            ]

            for _round in range(max_rounds):
                if tool_ctx.total_calls >= max_tool_calls:
                    break
                try:
                    ai_msg = await asyncio.wait_for(
                        ainvoke_metered(
                            bound,
                            messages,
                            session=None,
                            meter_standalone=meter_standalone,
                        ),
                        timeout=25.0,
                    )
                except AppShutdownError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Canvas retrieval tool-selection round failed (non-fatal): %s", scrub_secrets(str(exc)))
                    break

                llm_calls += 1
                ri, ro = extract_message_usage_tokens(ai_msg)
                in_tokens += ri
                out_tokens += ro

                calls = extract_all_tool_calls(ai_msg)
                if not calls:
                    break

                messages.append(ai_msg)
                tool_messages, _ = await execute_tool_calls(
                    calls,
                    tools_by_name=tools_by_name,
                    emit_trace=_emit,
                    step_counter=_next_step,
                    terminal_tools=set(),
                )
                messages.extend(tool_messages)

    return _build_retrieval_bundle(
        tool_ctx,
        docs_meta=docs_meta,
        llm_calls=llm_calls,
        input_tokens=in_tokens,
        output_tokens=out_tokens,
    )


__all__ = [
    "load_canvas_workspace_context",
    "run_canvas_retrieval_tools",
]
