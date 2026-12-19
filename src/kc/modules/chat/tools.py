"""Per-turn server-scoped, capped, deduplicated LangChain tools for the simple agent (D029 §6.2)."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlsplit, urlunsplit

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.core.llm import scrub_secrets
from src.kc.modules.chat.citations import format_page_paragraph_label
from src.kc.modules.search import graph_rag
from src.kc.modules.search.hybrid import search_chunks
from src.kc.modules.usage.budget import AppShutdownError
from src.kc.modules.websearch.fetch import (
    SSRFBlockedError,
    build_web_fetch_failure_payload,
    fetch_safe_page,
)
from src.kc.modules.websearch.service import route_and_execute_web_search

logger = logging.getLogger(__name__)


@dataclass
class TurnToolContext:
    project_uuid: str
    user_uuid: str
    convo_uuid: str | None
    session: AsyncSession | None
    source_scope: list[str]
    excluded_docs: list[str]
    search_mode: Literal["hybrid", "vector", "keyword"]
    allow_web: bool
    serp_api_key: str | None
    search_limits_override: dict[str, int] | None
    mode: Literal["managed", "byok"]
    byok_api_key: str | None
    base_url: str | None
    model: str | None
    use_graph: bool = True
    docs_meta: dict[str, dict[str, Any]] = field(default_factory=dict)
    max_tool_calls: int | None = None
    tool_limits_override: dict[str, int] | None = None
    enforce_empty_scope: bool = True
    # Mutable outputs populated during the turn
    shown_chunks: dict[str, dict[str, Any]] = field(default_factory=dict)
    shown_nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    shown_urls: dict[str, dict[str, Any]] = field(default_factory=dict)
    failed_urls: dict[str, dict[str, Any]] = field(default_factory=dict)
    relationships: list[dict[str, Any]] = field(default_factory=list)
    tool_outputs: list[dict[str, Any]] = field(default_factory=list)
    created_artifacts: list[dict[str, Any]] = field(default_factory=list)
    web_items: list[dict[str, Any]] = field(default_factory=list)
    calls_by_tool: Counter[str] = field(default_factory=Counter)
    embed_queries: int = 0
    seen: set[tuple[str, str]] = field(default_factory=set)
    _seen_results: dict[tuple[str, str], str] = field(default_factory=dict)

    @property
    def total_calls(self) -> int:
        return sum(self.calls_by_tool.values())


def _index_tool_shown_objects(
    result: Any,
    shown_chunks: dict[str, dict[str, Any]],
    shown_nodes: dict[str, dict[str, Any]],
    relationships: list[dict[str, Any]] | None = None,
) -> None:
    if isinstance(result, dict):
        if result.get("chunk_id"):
            shown_chunks[str(result["chunk_id"])] = result
        if result.get("node_uuid"):
            shown_nodes[str(result["node_uuid"])] = result
        if relationships is not None and isinstance(result.get("relationships"), list):
            for rel in result["relationships"]:
                if isinstance(rel, dict) and rel not in relationships:
                    relationships.append(rel)
        for val in result.values():
            _index_tool_shown_objects(val, shown_chunks, shown_nodes, relationships)
    elif isinstance(result, list):
        for item in result:
            _index_tool_shown_objects(item, shown_chunks, shown_nodes, relationships)


def _tool_trace_meta(t_name: str, t_args: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return `(kind, running_title, done_title, arg_hint)` for live tool trace updates."""
    hint = str(
        t_args.get("query")
        or t_args.get("problem")
        or t_args.get("title")
        or t_args.get("url")
        or t_args.get("seed_node_name")
        or t_args.get("src_node_name")
        or ""
    ).strip()
    if t_name in ("web_search", "web_fetch", "fetch_web_page"):
        running = "Reading web page" if t_name in ("web_fetch", "fetch_web_page") else "Searching the web"
        return "web_search", running, f"Executed web lookup ({t_name})", hint[:120]
    if t_name in ("search", "search_chunks"):
        return "rag_hybrid", "Searching document passages", "Examined source passages", hint[:120]
    if t_name in ("create_document", "create_artifact"):
        return "reasoning", "Creating project document", "Created project document", hint[:120]
    if t_name == "propose_graph_update":
        return "reasoning", "Drafting Knowledge Graph proposal", "Queued Knowledge Graph proposal", hint[:120]
    if t_name == "analyze_impact":
        return "reasoning", "Running multi-hop blast-radius analysis", "Ran multi-hop impact analysis", hint[:120]
    if t_name == "audit_architecture_drift":
        return "reasoning", "Auditing architecture for contradictions & drift", "Audited architecture drift", hint[:120]
    if t_name == "analyze_graph_structure":
        return "reasoning", "Analyzing graph clusters & structural hubs", "Analyzed graph structure and clusters", hint[:120]
    if t_name == "trace_multi_hop_context":
        return "reasoning", "Tracing multi-hop knowledge graph context", "Traced multi-hop graph reasoning", hint[:120]
    if t_name == "get_path_between":
        return "reasoning", "Finding multi-hop path in knowledge graph", "Found multi-hop graph path", hint[:120]
    if t_name in ("search_nodes", "get_node_neighbours", "get_node_neighborhood"):
        running = "Searching knowledge graph nodes" if t_name == "search_nodes" else "Inspecting graph node connections"
        return "reasoning", running, "Examined knowledge graph entities", hint[:120]
    return "reasoning", f"Running tool {t_name}", f"Completed {t_name}", (hint or json.dumps(t_args, default=str))[:120]


def _summarize_tool_result(
    t_name: str,
    t_args: dict[str, Any],
    t_result: Any,
    elapsed_ms: int,
) -> tuple[str, str | None]:
    """Return `(short_description, output_preview)` for a completed tool call."""
    if isinstance(t_result, list):
        desc = f"{len(t_result)} passages · {elapsed_ms} ms"
        preview = f"Args: {json.dumps(t_args, default=str)[:220]}\nResult: {len(t_result)} passages" if t_args else None
        return desc, preview
    if not isinstance(t_result, dict):
        arg_txt = json.dumps(t_args, default=str)[:100]
        return (f"{arg_txt} · {elapsed_ms} ms" if arg_txt else f"{elapsed_ms} ms"), None

    parts: list[str] = []
    if isinstance(t_result.get("chunks"), list):
        parts.append(f"{len(t_result['chunks'])} passages")
    if isinstance(t_result.get("nodes"), list):
        parts.append(f"{len(t_result['nodes'])} nodes")
    if isinstance(t_result.get("edges"), list):
        parts.append(f"{len(t_result['edges'])} edges")
    if isinstance(t_result.get("relationships"), list):
        parts.append(f"{len(t_result['relationships'])} links")
    if isinstance(t_result.get("results"), list):
        parts.append(f"{len(t_result['results'])} results")
    if t_result.get("title") and t_name in ("create_document", "create_artifact"):
        fmt = t_result.get("format") or t_result.get("preferred_format")
        fmt_badge = f" (.{fmt})" if fmt else ""
        parts.append(f"{str(t_result['title'])[:60]}{fmt_badge}")

    desc = ", ".join(parts) if parts else json.dumps(t_args, default=str)[:90]
    desc = f"{desc} · {elapsed_ms} ms"

    preview_lines: list[str] = []
    if t_args:
        preview_lines.append(f"Args: {json.dumps(t_args, default=str)[:220]}")
    if parts:
        preview_lines.append(f"Result: {', '.join(parts)}")
    node_names = [
        str(n.get("name"))
        for n in (t_result.get("nodes") or [])[:6]
        if isinstance(n, dict) and n.get("name")
    ]
    if node_names:
        preview_lines.append(f"Nodes: {', '.join(node_names)}")
    preview = "\n".join(preview_lines)[:600] if preview_lines else None
    return desc, preview


# ---- Pydantic schemas for tool arguments ----


class _SearchArgs(BaseModel):
    query: str = Field(description="Search query over the ticked project documents")
    mode: Literal["hybrid", "keyword", "semantic"] = Field(
        default="hybrid",
        description="Retrieval mode: 'hybrid' (strongly preferred default for summaries & questions), 'semantic' (conceptual), or 'keyword' (exact error codes/identifiers only)",
    )
    files: list[str] | None = Field(
        default=None,
        description="Optional list of ticked filenames or document UUIDs to restrict search to; omit to search all ticked files",
    )
    k: int = Field(default=8, description="Number of passages to retrieve (1-15)")

    @field_validator("files", mode="before")
    @classmethod
    def _lenient_files(cls, value: Any) -> Any:
        # Free models often send "None"/"null"/""/[] for an omitted list, JSON array strings, or one id as a bare string.
        if value is None or (isinstance(value, str) and value.strip().lower() in ("", "none", "null", "[]")):
            return None
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                try:
                    loaded = json.loads(stripped)
                    if isinstance(loaded, list):
                        cleaned = [str(part).strip() for part in loaded if str(part).strip()]
                        return cleaned or None
                except ValueError:
                    pass
            return [part.strip() for part in stripped.split(",") if part.strip()] or None
        if isinstance(value, list):
            cleaned = [str(part).strip() for part in value if str(part).strip()]
            return cleaned or None
        return value


class _SearchNodesArgs(BaseModel):
    query: str = Field(description="Concept, decision, constraint, or module to search in graph nodes")
    k: int = Field(default=5, description="Number of seed nodes to retrieve (1-10)")


class _NodeUuidArgs(BaseModel):
    node_uuid: str = Field(description="UUID of the graph node")


class _PathBetweenArgs(BaseModel):
    start_node_uuid: str = Field(description="Start node UUID")
    end_node_uuid: str = Field(description="End node UUID")


class _AnalyzeImpactArgs(BaseModel):
    node_uuid: str = Field(description="Root node_uuid to analyze blast radius from")
    direction: Literal["both", "incoming", "outgoing"] = Field(
        default="both",
        description="Traversal direction: 'both', 'incoming', or 'outgoing'",
    )
    max_hops: int = Field(default=4, description="Maximum traversal depth (1-5)")


class _EmptyArgs(BaseModel):
    pass


class _GraphStructureArgs(BaseModel):
    top_k: int = Field(default=8, description="Number of top ranked hub nodes to return (1-20)")


class _TraceMultiHopArgs(BaseModel):
    seed_node_uuids: list[str] = Field(description="Starting node_uuids from the current graph context")
    max_hops: int = Field(default=3, description="Maximum traversal depth (1-5)")
    edge_types: list[str] | None = Field(
        default=None,
        description="Optional edge type allowlist (e.g. RELIES_ON, JUSTIFIES, SUPERSEDES, FLOWS_TO)",
    )
    target_types: list[str] | None = Field(
        default=None,
        description="Optional target node type filter (e.g. Decision, Module, Requirement, Constraint)",
    )


class _WebSearchArgs(BaseModel):
    query: str = Field(description="Public web search query")


class _WebFetchArgs(BaseModel):
    url: str = Field(description="Public HTTP(S) URL previously returned by web_search in this turn")


class _CreateDocumentArgs(BaseModel):
    title: str = Field(default="", description="Concise, descriptive title for the document")
    prompt: str = Field(description="What the document should cover, including required sections and details")
    format: Literal["txt", "md", "pdf", "docx"] = Field(
        default="md",
        description="Desired downloadable output format: txt, md, pdf, or docx",
    )
    content: str | None = Field(
        default=None,
        description="Optional complete Markdown/text body if already composed; omit to synthesize from project sources",
    )


class _ProposeGraphUpdateArgs(BaseModel):
    title: str = Field(description="Concise 3-8 word title summarizing the proposed graph update")
    summary: str = Field(default="", description="1-sentence rationale for this graph update")
    nodes: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "Candidate nodes to propose (each with name, type in Decision/Requirement/Constraint/Assumption/"
            "Question/Alternative/Module/DataStore/DataObject/Runtime/ExternalEntity, status, summary, quote)"
        ),
    )
    edges: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Optional candidate edges (src_name, dst_name, type, quote)",
    )


_GRAPH_TOOL_SCHEMAS: dict[str, type[BaseModel]] = {
    "search_nodes": _SearchNodesArgs,
    "get_node_neighbours": _NodeUuidArgs,
    "get_why_decision": _NodeUuidArgs,
    "get_path_between": _PathBetweenArgs,
    "analyze_impact": _AnalyzeImpactArgs,
    "audit_architecture_drift": _EmptyArgs,
    "analyze_graph_structure": _GraphStructureArgs,
    "trace_multi_hop_context": _TraceMultiHopArgs,
    "get_superseded_by": _NodeUuidArgs,
    "get_open_questions": _EmptyArgs,
}


def _check_caps(ctx: TurnToolContext, *, tool_name: str, bucket: str) -> str | None:
    turn_cap = int(
        ctx.max_tool_calls if ctx.max_tool_calls is not None else settings.agent_max_tool_calls_per_turn
    )
    if ctx.total_calls >= turn_cap:
        return f"LIMIT_REACHED: {tool_name} may be called at most {turn_cap} total tool calls this turn"
    if ctx.tool_limits_override is not None:
        bucket_cap = int(ctx.tool_limits_override.get(bucket, turn_cap))
    else:
        bucket_cap = int(settings.agent_tool_limits.get(bucket, turn_cap))
    if ctx.calls_by_tool[bucket] >= bucket_cap:
        return f"LIMIT_REACHED: {tool_name} may be called at most {bucket_cap} times this turn"
    return None


def _call_key(tool_name: str, args: dict[str, Any]) -> tuple[str, str]:
    return (tool_name, json.dumps(args, sort_keys=True, default=str))


def _enrich_chunk_for_model(chunk: dict[str, Any], docs_meta: dict[str, dict[str, Any]]) -> dict[str, Any]:
    doc_id = str(chunk.get("doc_uuid") or "")
    doc_info = docs_meta.get(doc_id) or {}
    filename = str(chunk.get("filename") or doc_info.get("filename") or "source document")
    page_label = format_page_paragraph_label(chunk)[0]
    enriched = dict(chunk)
    enriched.setdefault("filename", filename)
    enriched["cite_as"] = f"({filename}, {page_label})"
    return enriched


def _compact_chunk_for_llm(chunk: dict[str, Any]) -> dict[str, Any]:
    """Strip internal ranking/payload metadata from search JSON sent to the LLM to cut per-round tokens."""
    out: dict[str, Any] = {
        "chunk_id": chunk.get("chunk_id"),
        "doc_uuid": chunk.get("doc_uuid"),
        "filename": chunk.get("filename"),
        "cite_as": chunk.get("cite_as"),
        "text": chunk.get("text"),
    }
    if chunk.get("heading_path"):
        out["heading_path"] = chunk["heading_path"]
    if chunk.get("page_start") is not None:
        out["page_start"] = chunk["page_start"]
    if chunk.get("page_end") is not None and chunk.get("page_end") != chunk.get("page_start"):
        out["page_end"] = chunk["page_end"]
    if chunk.get("node_uuid"):
        out["node_uuid"] = chunk["node_uuid"]
    return out


def build_turn_tools(ctx: TurnToolContext) -> list[BaseTool]:
    """Construct the request-scoped, capped, deduplicated LangChain tool list for one turn."""
    tools: list[BaseTool] = []

    async def _run_search(
        query: str,
        mode: Literal["hybrid", "keyword", "semantic"] = "hybrid",
        files: list[str] | None = None,
        k: int = 8,
    ) -> str:
        clean_q = (query or "").strip()
        clamped_k = max(1, min(int(k or 8), 15))
        norm_args: dict[str, Any] = {
            "query": clean_q,
            "mode": mode,
            "files": sorted({str(f).strip() for f in files if str(f).strip()}) if files else None,
            "k": clamped_k,
        }
        key = _call_key("search", norm_args)
        if key in ctx.seen:
            return ctx._seen_results[key]

        limit_msg = _check_caps(ctx, tool_name="search", bucket="search")
        if limit_msg is not None:
            return limit_msg

        ctx.calls_by_tool["search"] += 1

        if not clean_q or (ctx.enforce_empty_scope and not ctx.source_scope):
            out_str = "[]"
            ctx.seen.add(key)
            ctx._seen_results[key] = out_str
            ctx.tool_outputs.append({"tool": "search", "args": norm_args, "result": []})
            return out_str

        scope_set = {str(d) for d in ctx.source_scope}
        effective_excluded = list(ctx.excluded_docs)
        if files:
            filename_to_ids: dict[str, list[str]] = {}
            for doc_id in scope_set:
                fname = str((ctx.docs_meta.get(doc_id) or {}).get("filename") or "").strip().lower()
                if fname:
                    filename_to_ids.setdefault(fname, []).append(doc_id)
            allowed_subset: set[str] = set()
            for raw_f in files:
                token = str(raw_f).strip()
                if not token:
                    continue
                if token in scope_set:
                    allowed_subset.add(token)
                elif token.lower() in filename_to_ids:
                    allowed_subset.update(filename_to_ids[token.lower()])
                elif "," in token:
                    # Support comma-separated file strings without breaking filenames that contain commas.
                    for part in (p.strip() for p in token.split(",") if p.strip()):
                        if part in scope_set:
                            allowed_subset.add(part)
                        elif part.lower() in filename_to_ids:
                            allowed_subset.update(filename_to_ids[part.lower()])
            if not allowed_subset and len(files) > 1:
                rejoined = ", ".join(str(f).strip() for f in files if str(f).strip()).lower()
                if rejoined in filename_to_ids:
                    allowed_subset.update(filename_to_ids[rejoined])
            if not allowed_subset:
                out_str = "[]"
                ctx.tool_outputs.append({"tool": "search", "args": norm_args, "result": []})
                return out_str
            extra_excluded = [d for d in ctx.source_scope if str(d) not in allowed_subset]
            effective_excluded = list(dict.fromkeys([*effective_excluded, *extra_excluded]))

        mapped_mode: Literal["hybrid", "vector", "keyword"] = (
            "vector" if mode == "semantic" else ("keyword" if mode == "keyword" else "hybrid")
        )
        # Honor caller's search_mode override when mode left as default hybrid & ctx restricted
        if mode == "hybrid" and ctx.search_mode in ("vector", "keyword"):
            mapped_mode = ctx.search_mode

        async with SessionLocal() as search_session:
            rows = await search_chunks(
                search_session,
                ctx.project_uuid,
                clean_q,
                k=clamped_k,
                excluded_docs=effective_excluded or None,
                search_mode=mapped_mode,
            )

        if mapped_mode in ("hybrid", "vector"):
            ctx.embed_queries += 1

        enriched_rows = [_enrich_chunk_for_model(r, ctx.docs_meta) for r in rows]
        _index_tool_shown_objects(enriched_rows, ctx.shown_chunks, ctx.shown_nodes, ctx.relationships)
        ctx.tool_outputs.append({"tool": "search", "args": norm_args, "result": enriched_rows})
        llm_rows = [_compact_chunk_for_llm(r) for r in enriched_rows]
        out_str = json.dumps(llm_rows, ensure_ascii=False, separators=(",", ":"), default=str)
        ctx.seen.add(key)
        ctx._seen_results[key] = out_str
        return out_str

    tools.append(
        StructuredTool.from_function(
            coroutine=_run_search,
            name="search",
            description=(
                "Search the project's ticked documents for relevant passages. "
                "Supports mode='hybrid' (default), 'keyword', or 'semantic'. "
                "Optionally pass `files=[doc_uuid, ...]` to narrow search to specific ticked documents."
            ),
            args_schema=_SearchArgs,
        )
    )

    if ctx.use_graph:
        for decl in graph_rag.TOOL_DECLARATIONS:
            g_name = str(decl["name"])
            if g_name == "search_chunks":
                continue
            schema = _GRAPH_TOOL_SCHEMAS.get(g_name)
            if schema is None:
                continue

            def _make_graph_runner(tool_name: str):
                async def _runner(**kwargs: Any) -> str:
                    clean_args = {k: v for k, v in kwargs.items() if v is not None}
                    key = _call_key(tool_name, clean_args)
                    if key in ctx.seen:
                        return ctx._seen_results[key]

                    limit_msg = _check_caps(ctx, tool_name=tool_name, bucket="graph")
                    if limit_msg is not None:
                        return limit_msg

                    ctx.calls_by_tool["graph"] += 1
                    t_result, extra_embeds = await graph_rag._execute_bound_tool(
                        tool_name,
                        clean_args,
                        project_uuid=ctx.project_uuid,
                        excluded_docs=ctx.excluded_docs or None,
                        convo_uuid=ctx.convo_uuid,
                        search_mode=ctx.search_mode,
                    )
                    ctx.embed_queries += extra_embeds
                    _index_tool_shown_objects(t_result, ctx.shown_chunks, ctx.shown_nodes, ctx.relationships)
                    ctx.tool_outputs.append({"tool": tool_name, "args": clean_args, "result": t_result})
                    out_str = json.dumps(t_result, default=str)
                    ctx.seen.add(key)
                    ctx._seen_results[key] = out_str
                    return out_str

                return _runner

            tools.append(
                StructuredTool.from_function(
                    coroutine=_make_graph_runner(g_name),
                    name=g_name,
                    description=str(decl.get("description") or g_name),
                    args_schema=schema,
                )
            )

    if ctx.allow_web:

        async def _run_web_search(query: str) -> str:
            clean_q = (query or "").strip()
            norm_args = {"query": clean_q}
            key = _call_key("web_search", norm_args)
            if key in ctx.seen:
                return ctx._seen_results[key]

            limit_msg = _check_caps(ctx, tool_name="web_search", bucket="web_search")
            if limit_msg is not None:
                return limit_msg

            ctx.calls_by_tool["web_search"] += 1
            if not clean_q:
                out_str = json.dumps({"results": []})
                ctx.seen.add(key)
                ctx._seen_results[key] = out_str
                return out_str

            try:
                # On live AsyncSession instances, open a short-lived SessionLocal() so parallel
                # tool calls never share one asyncpg connection across asyncio.gather.
                if ctx.session is not None and not isinstance(ctx.session, AsyncSession):
                    t_result = await route_and_execute_web_search(
                        ctx.session,
                        user_uuid=ctx.user_uuid,
                        project_uuid=ctx.project_uuid,
                        query=clean_q,
                        mode=ctx.mode,
                        serp_api_key=ctx.serp_api_key,
                        byok_api_key=ctx.byok_api_key,
                        base_url=ctx.base_url,
                        search_limits_override=ctx.search_limits_override,
                    )
                else:
                    async with SessionLocal() as web_sess:
                        t_result = await route_and_execute_web_search(
                            web_sess,
                            user_uuid=ctx.user_uuid,
                            project_uuid=ctx.project_uuid,
                            query=clean_q,
                            mode=ctx.mode,
                            serp_api_key=ctx.serp_api_key,
                            byok_api_key=ctx.byok_api_key,
                            base_url=ctx.base_url,
                            search_limits_override=ctx.search_limits_override,
                        )
                        await web_sess.commit()
                for item in t_result.get("results") or []:
                    u = str(item.get("url") or "").strip()
                    if u:
                        ctx.shown_urls[u] = {**item, "source": t_result.get("source", "web")}
                    ctx.web_items.append(item)
            except AppShutdownError:
                raise
            except Exception as exc:  # noqa: BLE001
                err_msg = scrub_secrets(str(exc))
                logger.warning("Tool web_search failed: %s", err_msg)
                t_result = {"error": err_msg}

            ctx.tool_outputs.append({"tool": "web_search", "args": norm_args, "result": t_result})
            out_str = json.dumps(t_result, default=str)
            if "error" not in t_result:
                ctx.seen.add(key)
                ctx._seen_results[key] = out_str
            return out_str

        def _norm_allow_url(u: str) -> str:
            clean_u = (u or "").strip()
            if not clean_u:
                return ""
            parts = urlsplit(clean_u)
            return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), (parts.path or "").rstrip("/"), parts.query, ""))

        async def _run_web_fetch(url: str) -> str:
            target_url = (url or "").strip()
            norm_args = {"url": target_url}
            key = _call_key("web_fetch", norm_args)
            if key in ctx.seen:
                return ctx._seen_results[key]

            limit_msg = _check_caps(ctx, tool_name="web_fetch", bucket="web_fetch")
            if limit_msg is not None:
                return limit_msg

            allowed_urls = {
                str(item.get("url") or "").strip()
                for item in ctx.web_items
                if item.get("url")
            } | set(ctx.shown_urls.keys())
            allowed_norm = {_norm_allow_url(u) for u in allowed_urls if u}
            if not target_url or (target_url not in allowed_urls and _norm_allow_url(target_url) not in allowed_norm):
                return (
                    f"ERROR: URL {target_url!r} was not returned by web_search or provided by the user this turn. "
                    "Only fetch URLs returned by web_search or explicitly pasted in the user prompt."
                )

            ctx.calls_by_tool["web_fetch"] += 1
            try:
                t_result = await fetch_safe_page(target_url)
                fetched_url = str(t_result.get("url") or target_url)
                fetched_title = str(t_result.get("title") or target_url).strip() or target_url
                content = str(t_result.get("content") or "")
                ctx.shown_urls[fetched_url] = {
                    "title": fetched_title,
                    "url": fetched_url,
                    "snippet": content[:280],
                    "source": "fetch",
                }
                ctx.web_items.append({"title": fetched_title, "url": fetched_url, "content": content})
            except (SSRFBlockedError, ValueError, httpx.HTTPError, TimeoutError, OSError) as exc:
                failure = build_web_fetch_failure_payload(target_url, exc)
                failure["error"] = scrub_secrets(str(failure["error"]))
                logger.warning("Tool web_fetch failed for %s: %s", target_url[:120], failure["error"])
                ctx.failed_urls[target_url] = failure
                t_result = failure

            ctx.tool_outputs.append({"tool": "web_fetch", "args": norm_args, "result": t_result})
            out_str = json.dumps(t_result, default=str)
            ctx.seen.add(key)
            ctx._seen_results[key] = out_str
            return out_str

        tools.append(
            StructuredTool.from_function(
                coroutine=_run_web_search,
                name="web_search",
                description=(
                    "Search the public web for external facts, reference apps, or documentation not covered in project files. "
                    "Pass concise 3-8 word keyword search queries (never copy-paste the user's raw conversational prompt)."
                ),
                args_schema=_WebSearchArgs,
            )
        )
        tools.append(
            StructuredTool.from_function(
                coroutine=_run_web_fetch,
                name="web_fetch",
                description=(
                    "Fetch and extract text from a public HTTP(S) URL returned by web_search or pasted by the user. "
                    "If it returns accessible=false (e.g. HTTP 403/401/404 or timeout), do NOT retry the same URL—follow "
                    "`next_step` and pivot to web_search (`suggested_search_query`) or another source."
                ),
                args_schema=_WebFetchArgs,
            )
        )

    if ctx.session is not None:

        async def _run_create_document(
            title: str = "",
            prompt: str = "",
            format: Literal["txt", "md", "pdf", "docx"] = "md",
            content: str | None = None,
        ) -> str:
            norm_args: dict[str, Any] = {
                "title": (title or "").strip(),
                "prompt": (prompt or "").strip(),
                "format": format,
            }
            if content and content.strip():
                norm_args["content"] = content.strip()
            key = _call_key("create_document", norm_args)
            if key in ctx.seen:
                return ctx._seen_results[key]

            limit_msg = _check_caps(ctx, tool_name="create_document", bucket="create_document")
            if limit_msg is not None:
                return limit_msg

            ctx.calls_by_tool["create_document"] += 1
            from src.kc.modules.artifacts.service import generate_project_artifact

            assert ctx.session is not None
            try:
                art_res = await generate_project_artifact(
                    ctx.session,
                    project_uuid=ctx.project_uuid,
                    user_uuid=ctx.user_uuid,
                    artifact_type="document",
                    title=norm_args["title"] or None,
                    instructions=norm_args["prompt"],
                    preferred_format=format,
                    prewritten_content=norm_args.get("content"),
                    convo_uuid=ctx.convo_uuid,
                    mode=ctx.mode,
                    byok_api_key=ctx.byok_api_key,
                    base_url=ctx.base_url,
                    model=ctx.model,
                    consume_quota=False,
                    excluded_docs=list(ctx.excluded_docs),
                )
                ctx.created_artifacts.append(art_res)
                t_result: dict[str, Any] = {
                    "artifact_uuid": art_res["artifact_uuid"],
                    "title": art_res["title"],
                    "format": art_res.get("preferred_format", format),
                    "preferred_format": art_res.get("preferred_format", format),
                    "type": art_res["type"],
                    "version": art_res["version"],
                    "download_formats": ["txt", "md", "pdf", "docx"],
                    "status": "created",
                }
            except AppShutdownError:
                raise
            except Exception as exc:  # noqa: BLE001
                t_result = {"error": scrub_secrets(str(exc))}

            ctx.tool_outputs.append({"tool": "create_document", "args": norm_args, "result": t_result})
            out_str = json.dumps(t_result, default=str)
            if "error" not in t_result:
                ctx.seen.add(key)
                ctx._seen_results[key] = out_str
            return out_str

        tools.append(
            StructuredTool.from_function(
                coroutine=_run_create_document,
                name="create_document",
                description=(
                    "Create and save a downloadable Project Artifact document grounded in the project's sources "
                    "(exportable as .txt, .md, .pdf, or .docx). Invoke this when the user asks to create, "
                    "generate, draft, export, or save a downloadable document, report, spec, or guide."
                ),
                args_schema=_CreateDocumentArgs,
            )
        )

    if ctx.session is not None and hasattr(ctx.session, "execute"):
        async def _run_propose_graph_update(
            title: str,
            summary: str = "",
            nodes: list[dict[str, Any]] | None = None,
            edges: list[dict[str, Any]] | None = None,
        ) -> str:
            from src.kc.modules.graph.curation import (
                create_pending_proposal,
                normalize_chat_tool_proposal_items,
            )

            clean_nodes, clean_edges = normalize_chat_tool_proposal_items(nodes or [], edges or [])
            if not clean_nodes and not clean_edges:
                return json.dumps({"queued": False, "error": "Provide at least one valid node or edge."})
            norm_args: dict[str, Any] = {
                "title": (title or "Proposed Graph Update").strip()[:160],
                "summary": (summary or "").strip()[:400],
                "nodes": clean_nodes,
                "edges": clean_edges,
            }
            key = _call_key("propose_graph_update", norm_args)
            if key in ctx.seen:
                return ctx._seen_results[key]
            limit_msg = _check_caps(ctx, tool_name="propose_graph_update", bucket="propose_graph_update")
            if limit_msg is not None:
                return limit_msg
            ctx.calls_by_tool["propose_graph_update"] += 1

            assert ctx.session is not None
            try:
                proposal_res = await create_pending_proposal(
                    ctx.session,
                    project_uuid=ctx.project_uuid,
                    source_kind="chat_tool",
                    source_ref=f"convo:{ctx.convo_uuid or 'chat'}",
                    title=norm_args["title"],
                    summary=norm_args["summary"] or f"{len(clean_nodes)} node(s), {len(clean_edges)} edge(s)",
                    payload={
                        "convo_uuid": ctx.convo_uuid,
                        "nodes": clean_nodes,
                        "edges": clean_edges,
                    },
                    created_by=ctx.user_uuid,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("propose_graph_update failed: %s", scrub_secrets(str(exc)))
                return json.dumps({"queued": False, "error": scrub_secrets(str(exc))[:200]})

            t_result = {
                "queued": True,
                "proposal_uuid": (proposal_res or {}).get("proposal_uuid"),
                "status": "pending",
                "title": norm_args["title"],
                "node_count": len(clean_nodes),
                "edge_count": len(clean_edges),
                "note": "Queued as a pending Knowledge Graph proposal for explicit user approval (no direct graph write).",
            }
            ctx.tool_outputs.append({"tool": "propose_graph_update", "args": norm_args, "result": t_result})
            out_str = json.dumps(t_result, default=str)
            ctx.seen.add(key)
            ctx._seen_results[key] = out_str
            return out_str

        tools.append(
            StructuredTool.from_function(
                coroutine=_run_propose_graph_update,
                name="propose_graph_update",
                description=(
                    "Queue a pending Knowledge Graph proposal (never mutates the graph directly) ONLY when the user "
                    "explicitly states a firm architectural decision, constraint, requirement, or pivot to record."
                ),
                args_schema=_ProposeGraphUpdateArgs,
            )
        )

    return tools


def extract_all_tool_calls(msg: AIMessage) -> list[dict[str, Any]]:
    """Collect both parsed `tool_calls` and recoverable `invalid_tool_calls` (e.g. JSON string args)."""
    calls: list[dict[str, Any]] = []
    for idx, tc in enumerate(getattr(msg, "tool_calls", None) or []):
        calls.append(
            {
                "id": str(tc.get("id") or f"call-{idx}"),
                "name": str(tc.get("name") or ""),
                "args": tc.get("args"),
            }
        )
    for idx, itc in enumerate(getattr(msg, "invalid_tool_calls", None) or []):
        calls.append(
            {
                "id": str(itc.get("id") or f"invalid-call-{idx}"),
                "name": str(itc.get("name") or ""),
                "args": itc.get("args"),
                "parse_error": itc.get("error"),
            }
        )
    return calls


def coerce_tool_args(raw_args: Any) -> tuple[dict[str, Any] | None, str | None]:
    if raw_args is None:
        return {}, None
    if isinstance(raw_args, dict):
        return raw_args, None
    if isinstance(raw_args, str):
        text_in = raw_args.strip()
        if not text_in:
            return {}, None
        try:
            parsed = json.loads(text_in)
        except json.JSONDecodeError as exc:
            return None, f"invalid JSON tool arguments: {exc}"
        if not isinstance(parsed, dict):
            return None, "tool arguments JSON must be an object"
        return parsed, None
    return None, f"unsupported tool arguments type: {type(raw_args).__name__}"


_SEQUENTIAL_TOOLS = frozenset({"create_document", "propose_graph_update"})


async def execute_tool_calls(
    calls: list[dict[str, Any]],
    *,
    tools_by_name: dict[str, BaseTool],
    emit_trace: Callable[[dict], Awaitable[None]] | None,
    step_counter: Callable[[], int],
    terminal_tools: set[str],
) -> tuple[list[ToolMessage], list[tuple[str, str, dict[str, Any]]]]:
    """Run tool calls, returning ToolMessages (errors as `TOOL_ERROR`) plus `(call_id, name, coerced_args)` for terminal calls.

    Independent read-only tool calls in the same turn run concurrently via `asyncio.gather` while
    preserving original call order for the returned `ToolMessage` list.
    Terminal tools are never executed and get no ToolMessage on success: the caller validates their
    args and answers every terminal call id. Calls with uncoercible args get a `TOOL_ERROR` message
    and no entry in the returned terminal list.
    """

    async def trace(step: dict[str, Any]) -> None:
        if emit_trace is not None:
            await emit_trace(step)

    terminal_calls: list[tuple[str, str, dict[str, Any]]] = []
    # Ordered slots matching non-terminal calls; filled either immediately (errors) or by tool execution.
    result_slots: list[ToolMessage | None] = []
    pending_exec: list[tuple[int, str, str, dict[str, Any], BaseTool]] = []

    for call in calls:
        call_id = call["id"]
        t_name = call["name"]
        coerced_args, coerce_err = coerce_tool_args(call.get("args"))

        if coerce_err is not None or coerced_args is None:
            result_slots.append(
                ToolMessage(
                    content=f"TOOL_ERROR: {coerce_err}",
                    tool_call_id=call_id,
                    name=t_name or "unknown",
                    status="error",
                )
            )
            continue

        if t_name in terminal_tools:
            terminal_calls.append((call_id, t_name, coerced_args))
            continue

        tool_obj = tools_by_name.get(t_name)
        if tool_obj is None:
            result_slots.append(
                ToolMessage(
                    content=f"TOOL_ERROR: unknown tool {t_name!r}",
                    tool_call_id=call_id,
                    name=t_name or "unknown",
                    status="error",
                )
            )
            continue

        slot_idx = len(result_slots)
        result_slots.append(None)
        pending_exec.append((slot_idx, call_id, t_name, coerced_args, tool_obj))

    async def _run_one_tool(
        slot_idx: int,
        call_id: str,
        t_name: str,
        coerced_args: dict[str, Any],
        tool_obj: BaseTool,
        step_id: str,
    ) -> None:
        trace_kind, running_title, done_title, arg_hint = _tool_trace_meta(t_name, coerced_args)
        await trace(
            {
                "id": step_id,
                "kind": trace_kind,
                "status": "running",
                "title": running_title,
                "description": arg_hint or None,
            }
        )

        t0 = time.monotonic()
        tool_error: str | None = None
        output_text: str = ""
        parsed_result: Any = None
        try:
            raw_out = await tool_obj.ainvoke(coerced_args)
            output_text = raw_out if isinstance(raw_out, str) else json.dumps(raw_out, default=str)
            try:
                parsed_result = json.loads(output_text)
            except (ValueError, TypeError):
                parsed_result = output_text
        except AppShutdownError:
            raise
        except (ValidationError, ValueError, TypeError) as exc:
            tool_error = scrub_secrets(str(exc))
            output_text = f"TOOL_ERROR: {tool_error}"
        except Exception as exc:  # noqa: BLE001
            tool_error = scrub_secrets(str(exc))
            output_text = f"TOOL_ERROR: {tool_error}"
            logger.warning("Tool %s failed: %s", t_name, tool_error)

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        soft_error = (
            str(parsed_result["error"]).strip()
            if tool_error is None
            and isinstance(parsed_result, dict)
            and isinstance(parsed_result.get("error"), str)
            and parsed_result["error"].strip()
            else None
        )
        effective_error = tool_error or soft_error
        res_desc, res_preview = _summarize_tool_result(t_name, coerced_args, parsed_result, elapsed_ms)
        done_step: dict[str, Any] = {
            "id": step_id,
            "kind": trace_kind,
            "status": "error" if effective_error else "done",
            "title": f"{done_title} failed" if effective_error else done_title,
            "description": effective_error[:180] if effective_error else res_desc,
        }
        if effective_error:
            done_step["output"] = effective_error
        elif res_preview:
            done_step["output"] = res_preview
        await trace(done_step)

        result_slots[slot_idx] = ToolMessage(
            content=output_text,
            tool_call_id=call_id,
            name=t_name,
            status="error" if effective_error else "success",
        )

    can_parallelize = (
        len(pending_exec) > 1
        and all(t_name not in _SEQUENTIAL_TOOLS for _, _, t_name, _, _ in pending_exec)
        and len({(t_name, json.dumps(c_args, sort_keys=True, default=str)) for _, _, t_name, c_args, _ in pending_exec})
        == len(pending_exec)
    )

    if can_parallelize:
        step_ids = [f"tr-tool-{step_counter()}" for _ in pending_exec]
        await asyncio.gather(
            *(
                _run_one_tool(slot_idx, call_id, t_name, coerced_args, tool_obj, step_id)
                for (slot_idx, call_id, t_name, coerced_args, tool_obj), step_id in zip(
                    pending_exec, step_ids, strict=True
                )
            )
        )
    else:
        for slot_idx, call_id, t_name, coerced_args, tool_obj in pending_exec:
            await _run_one_tool(
                slot_idx, call_id, t_name, coerced_args, tool_obj, f"tr-tool-{step_counter()}"
            )

    tool_messages = [m for m in result_slots if m is not None]
    return tool_messages, terminal_calls
