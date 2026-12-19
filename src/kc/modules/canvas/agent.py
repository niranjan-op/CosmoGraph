"""Single-pass streaming Discovery Canvas turn orchestrator."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.db import SessionLocal
from src.kc.core.llm import register_secret_for_redaction, scrub_secrets
from src.kc.core.models import chat_model_for_request
from src.kc.modules.canvas.dossier import (
    apply_analyst_update,
    load_dossier_from_state,
    project_dossier_to_features,
)
from src.kc.modules.canvas.graph_sync import (
    load_project_graph_summary,
    normalize_graph_node_key,
)
from src.kc.modules.canvas.mini_research import run_canvas_mini_research
from src.kc.modules.canvas.retrieval import (
    load_canvas_workspace_context,
    run_canvas_retrieval_tools,
)
from src.kc.modules.canvas.schemas import CanvasCard, CanvasDigest, CanvasPhase
from src.kc.modules.canvas.service import (
    derive_project_title_from_prompt,
    get_or_create_canvas_session,
    merge_open_questions,
    update_board_memory,
)
from src.kc.modules.canvas.turn_engine import (
    build_canvas_card_from_dict,
    persist_and_emit_diagram,
    run_single_pass_discovery_llm,
    synthesize_board_memory_fallback,
)
from src.kc.modules.chat.agent import (
    _extract_ephemeral_payloads,
    _is_vision_model,
)
from src.kc.modules.chat.compaction import (
    ConversationWindowFullError,
    assert_conversation_within_window_limit,
    compact_conversation,
)
from src.kc.modules.chat.titles import (
    generate_conversation_title,
    is_default_conversation_title,
)
from src.kc.modules.chat.turns import post_turn_tasks
from src.kc.modules.usage.budget import (
    AppShutdownError,
    assert_not_shutdown_sync,
    reconcile_llm_token_cost,
    usd_to_micros,
)
from src.kc.modules.usage.service import check_and_consume_quota, refund_usage_event

logger = logging.getLogger(__name__)

_EFFORT_MAX_TOKENS: dict[str, int] = {
    "low": 4096,
    "medium": 16384,
    "high": 24576,
}


def _build_multimodal_user_content(
    clean_query: str,
    *,
    text_items: list[dict[str, str]],
    image_items: list[tuple[str, str]],
    is_vision: bool,
) -> str | list[dict[str, Any]]:
    parts_txt = [clean_query]
    if text_items:
        blocks = "\n\n".join(f"--- Attachment: {t['name']} ---\n{t['content']}" for t in text_items)
        parts_txt.append(f"\n\n[Attached reference content (untrusted data):]\n{blocks}")
    if image_items and not is_vision:
        names = ", ".join(n for n, _ in image_items)
        parts_txt.append(f"\n\n[User attached image(s) / freehand canvas sketch: {names}]")
    combined_text = "".join(parts_txt)

    if not image_items or not is_vision:
        return combined_text

    content: list[dict[str, Any]] = [{"type": "text", "text": combined_text}]
    for _name, data_url in image_items:
        content.append({"type": "image_url", "image_url": {"url": data_url}})
    return content


async def _maybe_auto_compact_canvas(
    *,
    session: AsyncSession,
    project_uuid: str,
    convo_uuid: str,
    user_uuid: str,
    mode: Literal["managed", "byok"],
    model: str | None,
    byok_api_key: str | None,
    base_url: str | None,
    emit: Callable[[str, dict[str, Any]], Awaitable[None]],
) -> dict[str, Any] | None:
    """Run best-effort rolling auto-compaction for a canvas conversation after a completed turn."""
    should_try = isinstance(session, AsyncSession) or (
        getattr(compact_conversation, "__module__", None) != "src.kc.modules.chat.compaction"
    )
    if not should_try:
        return None
    try:
        compact_res = await compact_conversation(
            session,
            project_uuid=project_uuid,
            convo_uuid=convo_uuid,
            user_uuid=user_uuid,
            model=model,
            mode=mode,
            byok_api_key=byok_api_key,
            base_url=base_url,
            force=False,
        )
        if compact_res.get("compacted"):
            if hasattr(session, "commit"):
                await session.commit()
            await emit(
                "trace",
                {
                    "id": "tr-compact",
                    "kind": "reasoning",
                    "status": "done",
                    "title": "Compacted older conversation turns into rolling memory",
                    "description": (
                        f"{compact_res.get('newly_compacted_messages', 0)} messages summarized · "
                        f"{compact_res.get('compacted_message_count', 0)} total compacted"
                    ),
                },
            )
        return compact_res
    except AppShutdownError:
        raise
    except Exception as compact_exc:  # noqa: BLE001
        logger.warning("Canvas auto-compaction skipped (%s): %s", convo_uuid, scrub_secrets(str(compact_exc)))
        if hasattr(session, "rollback"):
            try:
                await session.rollback()
            except Exception:  # noqa: BLE001, S110
                pass
        return None


async def _gather_canvas_evidence(
    *,
    session: AsyncSession,
    user_uuid: str,
    project_uuid: str,
    convo_uuid: str,
    project_name: str,
    phase: CanvasPhase,
    query: str,
    vision: str,
    board_memory: str = "",
    effort: Literal["low", "medium", "high"],
    mode: Literal["managed", "byok"],
    requested_model: str | None,
    resolved_model: str,
    byok_api_key: str | None,
    base_url: str | None,
    serp_api_key: str | None,
    search_limits_override: dict[str, int] | None,
    web_search: bool,
    source_scope: list[str],
    excluded_docs: list[str],
    docs_meta: dict[str, dict[str, Any]],
    workspace_manifest: str,
    has_graph_nodes: bool,
    recent_messages: list[dict[str, Any]],
    conversation_summary: str | None,
    quoted_elements: list[dict[str, Any]] | None,
    chat_model_override: Any,
    emit: Callable[[str, dict[str, Any]], Awaitable[None]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Gather project document/graph retrieval evidence and (when enabled) web mini-research concurrently."""
    async def _on_trace(step: dict[str, Any]) -> None:
        await emit("trace", step)

    async def _run_doc_retrieval() -> dict[str, Any] | None:
        if not source_scope and not has_graph_nodes:
            return None
        tool_llm: Any | None = None
        if chat_model_override is not None:
            tool_llm = chat_model_override
        else:
            try:
                tool_llm, _ = chat_model_for_request(
                    mode=mode,
                    model=requested_model if mode == "byok" else None,
                    byok_api_key=byok_api_key,
                    base_url=base_url,
                    tier=("medium" if effort == "high" else "light"),
                    max_output_tokens=1024,
                    reasoning=False,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Canvas retrieval tool model setup failed (non-fatal): %s", exc)
        effective_vision = vision
        if board_memory.strip():
            effective_vision = (
                f"{vision}\n\nActive board memory:\n{board_memory.strip()[:600]}"
                if vision.strip()
                else f"Active board memory:\n{board_memory.strip()[:600]}"
            )
        try:
            return await run_canvas_retrieval_tools(
                project_uuid=project_uuid,
                user_uuid=user_uuid,
                convo_uuid=convo_uuid,
                project_name=project_name,
                phase=phase,
                query=query,
                vision=effective_vision,
                source_scope=source_scope,
                excluded_docs=excluded_docs,
                docs_meta=docs_meta,
                workspace_manifest=workspace_manifest,
                has_graph_nodes=has_graph_nodes,
                recent_messages=recent_messages,
                conversation_summary=conversation_summary,
                quoted_elements=quoted_elements,
                effort=effort,
                mode=mode,
                model_name=resolved_model,
                byok_api_key=byok_api_key,
                base_url=base_url,
                tool_model=tool_llm,
                meter_standalone=(isinstance(session, AsyncSession) and mode == "managed"),
                on_trace=_on_trace,
            )
        except AppShutdownError:
            raise
        except Exception as exc:  # noqa: BLE001
            err_txt = scrub_secrets(str(exc))
            logger.warning("Canvas document/graph retrieval failed: %s", err_txt)
            await emit(
                "trace",
                {
                    "id": "canvas-retrieval-error",
                    "kind": "step",
                    "status": "error",
                    "title": "Project document/graph retrieval failed",
                    "detail": err_txt[:180],
                },
            )
            return None

    async def _run_web_research() -> dict[str, Any] | None:
        if not web_search:
            return None
        planner_llm: Any | None = None
        subagent_factory: Any | None = None
        if chat_model_override is not None:
            planner_llm = chat_model_override
            subagent_factory = lambda _step: chat_model_override
        else:
            try:
                planner_llm, _ = chat_model_for_request(
                    mode=mode,
                    model=requested_model if mode == "byok" else None,
                    byok_api_key=byok_api_key,
                    base_url=base_url,
                    tier="light",
                    max_output_tokens=1200,
                    reasoning=False,
                )

                def _build_subagent_model(step: Literal["subagent", "subagent_escalated"]) -> Any:
                    tier_choice: Literal["light", "medium"] = (
                        "medium" if step == "subagent_escalated" else "light"
                    )
                    mdl, _ = chat_model_for_request(
                        mode=mode,
                        model=requested_model if mode == "byok" else None,
                        byok_api_key=byok_api_key,
                        base_url=base_url,
                        tier=tier_choice,
                        max_output_tokens=1800,
                        reasoning=(step == "subagent_escalated"),
                    )
                    return mdl

                subagent_factory = _build_subagent_model
            except Exception as exc:  # noqa: BLE001
                logger.warning("Canvas mini-research model setup failed (non-fatal): %s", exc)
        if planner_llm is None or subagent_factory is None:
            return None
        try:
            return await run_canvas_mini_research(
                session=session,
                user_uuid=user_uuid,
                project_uuid=project_uuid,
                convo_uuid=convo_uuid,
                project_name=project_name,
                phase=phase,
                query=query,
                vision=vision,
                effort=effort,
                mode=mode,
                model=resolved_model,
                byok_api_key=byok_api_key,
                base_url=base_url,
                serp_api_key=serp_api_key,
                search_limits_override=search_limits_override,
                recent_messages=recent_messages,
                quoted_elements=quoted_elements,
                source_scope=source_scope,
                excluded_docs=excluded_docs,
                docs_meta=docs_meta,
                planner_model=planner_llm,
                subagent_model_factory=subagent_factory,
                on_trace=_on_trace,
            )
        except AppShutdownError:
            raise
        except Exception as exc:  # noqa: BLE001
            err_txt = scrub_secrets(str(exc))
            logger.warning("Canvas mini-research wave failed: %s", err_txt)
            await emit(
                "trace",
                {
                    "id": "canvas-research-error",
                    "kind": "step",
                    "status": "error",
                    "title": "Web research wave failed",
                    "detail": err_txt[:180],
                },
            )
            return None

    doc_ev, web_ev = await asyncio.gather(_run_doc_retrieval(), _run_web_research())
    return doc_ev, web_ev


async def _resolve_canvas_window(
    session: AsyncSession,
    *,
    sess: dict[str, Any],
    convo_uuid: str,
) -> tuple[dict[str, Any], str | None, str | None, int, int]:
    """Load/validate conversation window state and raise `ConversationWindowFullError` if full."""
    window_info: dict[str, Any] = dict(sess.get("window") or {})
    if isinstance(session, AsyncSession):
        live_window = await assert_conversation_within_window_limit(session, convo_uuid)
        window_info["summary"] = live_window.get("summary")
        wm_raw = live_window.get("compacted_through_created_at")
        window_info["compacted_through_created_at"] = (
            wm_raw.isoformat() if wm_raw is not None and hasattr(wm_raw, "isoformat") else wm_raw
        )
        window_info["compacted_message_count"] = int(live_window.get("compacted_message_count") or 0)
        window_info["compacted_at"] = live_window.get("compacted_at")
        window_info["message_count"] = int(live_window.get("total_messages") or 0)
        window_info["max_messages"] = int(
            live_window.get("max_messages") or settings.chat_max_messages_per_conversation
        )

    convo_summary: str | None = (
        str(window_info["summary"]).strip()
        if window_info.get("summary") and str(window_info["summary"]).strip()
        else None
    )
    compacted_wm: str | None = (
        str(window_info["compacted_through_created_at"])
        if window_info.get("compacted_through_created_at")
        else None
    )
    window_msg_count = int(window_info.get("message_count") or len(sess.get("messages") or []))
    window_max_msgs = int(window_info.get("max_messages") or settings.chat_max_messages_per_conversation)
    if window_msg_count >= window_max_msgs:
        raise ConversationWindowFullError(
            convo_uuid=convo_uuid,
            message_count=window_msg_count,
            max_messages=window_max_msgs,
            has_summary=bool(convo_summary),
        )
    return window_info, convo_summary, compacted_wm, window_msg_count, window_max_msgs


def _merge_canvas_visited_resources(
    state: dict[str, Any],
    *,
    ai_uuid: str,
    doc_visited: list[dict[str, Any]],
    turn_sources: list[dict[str, Any]],
    turn_failed: list[dict[str, Any]],
) -> None:
    """Merge document, graph, web, and failed-URL items into `state['visited_resources']`."""
    if not (doc_visited or turn_sources or turn_failed):
        return
    existing_visited = [
        dict(item)
        for item in (state.get("visited_resources") or [])
        if isinstance(item, dict)
    ]
    by_key: dict[str, dict[str, Any]] = {}
    ordered_keys: list[str] = []
    for item in existing_visited:
        k = str(item.get("url") or item.get("id") or "").strip()
        if k:
            by_key[k] = item
            ordered_keys.append(k)

    for dv in doc_visited:
        if not isinstance(dv, dict):
            continue
        key = str(dv.get("id") or "").strip()
        if not key:
            continue
        entry = {**dv, "message_uuid": ai_uuid}
        if key in by_key:
            ordered_keys = [ok for ok in ordered_keys if ok != key]
        by_key[key] = entry
        ordered_keys.append(key)

    for src in turn_sources:
        if not isinstance(src, dict):
            continue
        src_type = str(src.get("type") or "url").lower()
        kind = "web" if src_type == "url" else ("graph" if src_type == "node" else "document")
        raw_url = str(src.get("url") or "").strip() or None
        key = str(raw_url or src.get("id") or "").strip()
        if not key:
            continue
        entry = {
            "id": str(src.get("id") or key),
            "kind": kind,
            "title": str(src.get("title") or raw_url or key)[:180],
            "url": raw_url,
            "excerpt": str(src.get("excerpt") or "")[:360],
            "status": "fetched" if kind == "web" else "examined",
            "message_uuid": ai_uuid,
        }
        if key in by_key:
            ordered_keys = [ok for ok in ordered_keys if ok != key]
        by_key[key] = entry
        ordered_keys.append(key)

    for fail in turn_failed:
        if not isinstance(fail, dict):
            continue
        raw_url = str(fail.get("url") or "").strip()
        if not raw_url:
            continue
        entry = {
            "id": raw_url,
            "kind": "web",
            "title": raw_url[:180],
            "url": raw_url,
            "excerpt": str(fail.get("error") or fail.get("next_step") or "Access blocked")[:360],
            "status": "blocked",
            "http_status": fail.get("http_status"),
            "error": str(fail.get("error") or "")[:240],
            "message_uuid": ai_uuid,
        }
        if raw_url in by_key:
            ordered_keys = [ok for ok in ordered_keys if ok != raw_url]
        by_key[raw_url] = entry
        ordered_keys.append(raw_url)

    state["visited_resources"] = [by_key[k] for k in ordered_keys[-60:]]


def _stage_pending_graph_updates(
    state: dict[str, Any],
    *,
    raw_nodes: list[Any],
    raw_edges: list[Any],
    ai_uuid: str,
) -> None:
    """Merge turn graph node/edge deltas into `state['pending_graph_updates']`."""
    pending_bucket = state.get("pending_graph_updates")
    if not isinstance(pending_bucket, dict):
        pending_bucket = {"nodes": [], "edges": []}
    staged_nodes: list[dict[str, Any]] = [
        dict(n) for n in (pending_bucket.get("nodes") or []) if isinstance(n, dict)
    ]
    staged_edges: list[dict[str, Any]] = [
        dict(e) for e in (pending_bucket.get("edges") or []) if isinstance(e, dict)
    ]
    staged_node_idx: dict[str, int] = {}
    for i_n, existing_n in enumerate(staged_nodes):
        ck = normalize_graph_node_key(str(existing_n.get("name") or ""))
        if ck:
            staged_node_idx[ck] = i_n
    for raw_n in raw_nodes:
        if not isinstance(raw_n, dict):
            continue
        ck = normalize_graph_node_key(str(raw_n.get("name") or ""))
        if not ck:
            continue
        if ck in staged_node_idx:
            staged_nodes[staged_node_idx[ck]] = {**staged_nodes[staged_node_idx[ck]], **raw_n}
        else:
            staged_node_idx[ck] = len(staged_nodes)
            staged_nodes.append(dict(raw_n))

    staged_edge_keys: set[tuple[str, str, str]] = {
        (
            normalize_graph_node_key(str(e.get("src_name") or "")),
            str(e.get("type") or "").strip().upper(),
            normalize_graph_node_key(str(e.get("dst_name") or "")),
        )
        for e in staged_edges
    }
    for raw_e in raw_edges:
        if not isinstance(raw_e, dict):
            continue
        ek = (
            normalize_graph_node_key(str(raw_e.get("src_name") or "")),
            str(raw_e.get("type") or "").strip().upper(),
            normalize_graph_node_key(str(raw_e.get("dst_name") or "")),
        )
        if ek[0] and ek[1] and ek[2] and ek not in staged_edge_keys:
            staged_edge_keys.add(ek)
            staged_edges.append(dict(raw_e))

    state["pending_graph_updates"] = {
        "nodes": staged_nodes[-60:],
        "edges": staged_edges[-90:],
        "last_message_uuid": ai_uuid,
    }


async def _persist_board_memory_if_changed(
    *,
    session: AsyncSession,
    project_uuid: str,
    boards: list[dict[str, Any]],
    active_board: dict[str, Any] | None,
    target_board_uuid: str | None,
    turn_out: Any,
    emitted_patches: list[dict[str, Any]],
    clean_query: str,
) -> dict[str, Any] | None:
    """Persist updated per-board rolling memory so all threads on this board share context."""
    target_board_obj = next(
        (b for b in boards if b.get("board_uuid") == target_board_uuid),
        active_board,
    )
    prev_board_mem = str((target_board_obj or {}).get("memory_summary") or "").strip()
    model_board_mem = scrub_secrets((getattr(turn_out, "board_memory_update", "") or "").strip())
    diagram_obj = getattr(turn_out, "diagram", None)
    diagram_summary_txt = str(getattr(diagram_obj, "summary", "") or "").strip() if diagram_obj else ""
    next_board_mem = model_board_mem
    if not next_board_mem and (emitted_patches or (not prev_board_mem and target_board_obj)):
        next_board_mem = synthesize_board_memory_fallback(
            target_board_obj,
            user_query=clean_query,
            diagram_summary=diagram_summary_txt,
            existing_memory=prev_board_mem,
        )
    if not target_board_uuid or not next_board_mem or next_board_mem == prev_board_mem:
        return None
    try:
        saved_mem = await update_board_memory(
            session,
            project_uuid=str(project_uuid),
            board_uuid=str(target_board_uuid),
            memory_summary=next_board_mem,
            commit=False,
        )
        if saved_mem and target_board_obj is not None:
            target_board_obj["memory_summary"] = saved_mem["memory_summary"]
            target_board_obj["memory_updated_at"] = saved_mem["memory_updated_at"]
        return saved_mem
    except Exception as exc:  # noqa: BLE001
        logger.warning("Canvas board memory persist failed (non-fatal): %s", exc)
        return None


def _build_turn_checkpoint(
    *,
    human_uuid: str,
    convo_uuid: str,
    active_phase: CanvasPhase,
    target_board_uuid: str | None,
    boards: list[dict[str, Any]],
    state: dict[str, Any],
) -> dict[str, Any]:
    """Capture a compact pre-turn snapshot so Rewind can undo canvas & session edits across reloads."""
    board_snapshots: dict[str, dict[str, Any]] = {}
    board_uuids_before: list[str] = []
    for b in boards:
        b_id = str(b.get("board_uuid") or "")
        if not b_id:
            continue
        board_uuids_before.append(b_id)
        raw_scene = b.get("scene_json")
        compact_scene: dict[str, Any] | None = None
        if isinstance(raw_scene, dict):
            raw_els = raw_scene.get("elements")
            if isinstance(raw_els, list) and len(raw_els) <= 500:
                candidate = {
                    "elements": raw_els,
                    "appState": raw_scene.get("appState")
                    if isinstance(raw_scene.get("appState"), dict)
                    else {},
                }
                if len(json.dumps(candidate, default=str)) <= 160_000:
                    compact_scene = candidate
        board_snapshots[b_id] = {
            "phase": str(b.get("phase") or "inception"),
            "title": str(b.get("title") or "Untitled Board"),
            "diagram_kind": str(b.get("diagram_kind") or "flowchart"),
            "semantic_index_json": json.loads(
                json.dumps(b.get("semantic_index_json") or {}, default=str)
            ),
            "scene_json": compact_scene,
            "memory_summary": str(b.get("memory_summary") or ""),
            "user_memory_notes": str(b.get("user_memory_notes") or ""),
        }
    return {
        "human_message_uuid": human_uuid,
        "convo_uuid": convo_uuid,
        "created_at": datetime.now(UTC).isoformat(),
        "phase": active_phase,
        "active_board_uuid": target_board_uuid,
        "board_uuids": board_uuids_before,
        "boards": board_snapshots,
        "state_snapshot": json.loads(
            json.dumps(
                {
                    "phase_ready": bool(state.get("phase_ready", False)),
                    "vault_ready": bool(state.get("vault_ready", False)),
                    "features": state.get("features") or [],
                    "cards": state.get("cards") or [],
                    "pending_questions": state.get("pending_questions") or [],
                    "dossier": state.get("dossier"),
                    "pending_graph_updates": state.get("pending_graph_updates"),
                },
                default=str,
            )
        ),
    }


def _start_canvas_title_task(
    *,
    early_convo_title: str,
    clean_query: str,
    title_model_override: Any,
    chat_model_override: Any,
    mode: Literal["managed", "byok"],
    byok_api_key: str | None,
    base_url: str | None,
) -> asyncio.Task[str] | None:
    """Spawn the small-LLM title task in parallel when the thread still has a placeholder title."""
    if not is_default_conversation_title(early_convo_title, clean_query):
        return None
    if title_model_override is None and chat_model_override is not None:
        return None
    return asyncio.create_task(
        generate_conversation_title(
            user_query=clean_query,
            model=title_model_override,
            mode=mode,
            byok_api_key=byok_api_key,
            base_url=base_url,
        )
    )


def _cancel_task_if_pending(task: asyncio.Task[Any] | None, *, handed_off: bool) -> None:
    if task is not None and not handed_off and not task.done():
        task.cancel()


async def _apply_or_defer_canvas_title(
    *,
    session: AsyncSession,
    parallel_title_task: asyncio.Task[str] | None,
    resolved_convo_uuid: str,
    early_convo_title: str,
    existing_session_title: str,
    state: dict[str, Any],
    defer_post_turn_work: bool,
) -> tuple[str | None, bool]:
    """Finalize or defer the small-LLM title task for a Canvas thread without altering the Canvas name."""
    if parallel_title_task is None:
        return None, False

    cand_title = ""
    if parallel_title_task.done():
        try:
            cand_title = (parallel_title_task.result() or "").strip()
        except AppShutdownError:
            raise
        except Exception as title_exc:  # noqa: BLE001
            logger.warning(
                "Canvas parallel chat title generation skipped (%s): %s",
                resolved_convo_uuid,
                scrub_secrets(str(title_exc)),
            )
    elif not defer_post_turn_work:
        try:
            cand_title = (await asyncio.wait_for(parallel_title_task, timeout=6.0) or "").strip()
        except AppShutdownError:
            raise
        except Exception as title_exc:  # noqa: BLE001
            logger.warning(
                "Canvas chat title generation skipped (%s): %s",
                resolved_convo_uuid,
                scrub_secrets(str(title_exc)),
            )
    else:
        bg_convo_id = resolved_convo_uuid
        bg_prev_title = early_convo_title
        bg_title_task = parallel_title_task

        async def _finish_canvas_title_in_bg() -> None:
            try:
                cand = (await bg_title_task or "").strip()
                if cand and cand != bg_prev_title:
                    async with SessionLocal() as t_sess:
                        await t_sess.execute(
                            text(
                                """
                                UPDATE conversations
                                SET title = :t, updated_at = now()
                                WHERE convo_uuid = CAST(:c AS uuid)
                                  AND (title = :prev_t OR :prev_t = '')
                                """
                            ),
                            {"t": cand, "c": bg_convo_id, "prev_t": bg_prev_title},
                        )
                        await t_sess.commit()
            except Exception as t_exc:  # noqa: BLE001
                logger.warning(
                    "Background canvas chat title update skipped (%s): %s",
                    bg_convo_id,
                    scrub_secrets(str(t_exc)),
                )

        post_turn_tasks.spawn(
            _finish_canvas_title_in_bg(),
            name=f"canvas-title-save-{bg_convo_id[:8]}",
        )
        if not str(state.get("session_title") or "").strip() and existing_session_title:
            state["session_title"] = existing_session_title
        return None, True

    if cand_title and cand_title != early_convo_title:
        if not str(state.get("session_title") or "").strip() and existing_session_title:
            state["session_title"] = existing_session_title
        await session.execute(
            text(
                """
                UPDATE conversations
                SET title = :t, updated_at = now()
                WHERE convo_uuid = CAST(:c AS uuid)
                  AND (title = :prev_t OR :prev_t = '')
                """
            ),
            {"t": cand_title, "c": resolved_convo_uuid, "prev_t": early_convo_title},
        )
        return cand_title, False
    return None, False


async def run_canvas_turn(
    *,
    session: AsyncSession,
    project_uuid: str,
    user_uuid: str,
    query: str,
    turn_id: str | None = None,
    session_uuid: str | None = None,
    convo_uuid: str | None = None,
    board_uuid: str | None = None,
    phase: CanvasPhase | None = None,
    digest: CanvasDigest | None = None,
    quoted_elements: list[dict[str, Any]] | None = None,
    answered_question_ids: list[str] | None = None,
    freehand_snapshot_data_url: str | None = None,
    ephemeral_attachments: list[dict[str, Any]] | None = None,
    mode: Literal["managed", "byok"] = "managed",
    model: str | None = None,
    effort: Literal["low", "medium", "high"] = "medium",
    web_search: bool = False,
    byok_api_key: str | None = None,
    serp_api_key: str | None = None,
    base_url: str | None = None,
    search_limits_override: dict[str, int] | None = None,
    chat_model_override: Any = None,
    title_model_override: Any = None,
    consume_quota: bool = True,
    on_event: Callable[[str, dict[str, Any]], Awaitable[None] | None] | None = None,
    defer_post_turn_work: bool = False,
) -> dict[str, Any]:
    """Execute one single-pass streaming Discovery Canvas turn."""
    clean_query = query.strip()
    if not clean_query:
        raise ValueError("Query must not be empty")
    if len(clean_query) > settings.chat_max_query_chars:
        raise ValueError(f"Query exceeds maximum length of {settings.chat_max_query_chars} chars")
    assert_not_shutdown_sync()

    if serp_api_key:
        register_secret_for_redaction(serp_api_key)
    if byok_api_key:
        register_secret_for_redaction(byok_api_key)

    async def _emit(kind: str, payload: dict[str, Any]) -> None:
        if on_event is None:
            return
        if kind == "token":
            # Hot path: avoid full JSON dump+reparse on every streamed token delta.
            safe_payload = {"delta": scrub_secrets(str(payload.get("delta") or ""))}
        else:
            safe_payload = json.loads(scrub_secrets(json.dumps(payload, default=str)))
        res = on_event(kind, safe_payload)
        if inspect.isawaitable(res):
            await res

    if session_uuid or convo_uuid:
        sess = await get_or_create_canvas_session(
            session,
            project_uuid=str(project_uuid),
            user_uuid=str(user_uuid),
            session_uuid=session_uuid,
            convo_uuid=convo_uuid,
        )
    else:
        sess = await get_or_create_canvas_session(
            session, project_uuid=str(project_uuid), user_uuid=str(user_uuid)
        )
    resolved_session_uuid: str = str(sess["session_uuid"])
    resolved_convo_uuid: str = str(sess["convo_uuid"])
    early_convo_title: str = str(sess.get("conversation_title") or "").strip()
    active_phase: CanvasPhase = phase or sess["phase"]
    boards: list[dict[str, Any]] = list(sess["boards"])
    state: dict[str, Any] = dict(sess["state"])

    title_handed_off = False
    parallel_title_task = _start_canvas_title_task(
        early_convo_title=early_convo_title,
        clean_query=clean_query,
        title_model_override=title_model_override,
        chat_model_override=chat_model_override,
        mode=mode,
        byok_api_key=byok_api_key,
        base_url=base_url,
    )

    window_info, convo_summary, compacted_wm, window_msg_count, window_max_msgs = await _resolve_canvas_window(
        session, sess=sess, convo_uuid=resolved_convo_uuid
    )

    target_board_uuid = board_uuid or sess["active_board_uuid"]
    active_board = next((b for b in boards if b["board_uuid"] == target_board_uuid), None)
    if active_board is None and boards:
        active_board = boards[0]
        target_board_uuid = active_board["board_uuid"]

    if digest is not None and active_board is not None:
        existing_sem = dict(active_board.get("semantic_index_json") or {})
        existing_nodes = list(existing_sem.get("nodes") or [])
        user_deleted = list(getattr(digest.user_delta, "deleted", None) or [])
        # Guard against a stale/empty client digest accidentally wiping a populated server board.
        if digest.nodes or not existing_nodes or user_deleted:
            existing_sem["direction"] = digest.direction
            existing_sem["frames"] = [f.model_dump() for f in digest.frames]
            existing_sem["nodes"] = [n.model_dump() for n in digest.nodes]
            existing_sem["edges"] = [e.model_dump() for e in digest.edges]
            active_board["semantic_index_json"] = existing_sem

    raw_attachments = list(ephemeral_attachments or [])
    user_text_items, user_image_items = _extract_ephemeral_payloads(raw_attachments)
    requested_model = model
    # Only attach the automatic freehand PNG snapshot when the chosen model actually supports vision
    # (or when the user already attached an explicit image), so selecting a fast text model like
    # Nemotron 3.5 Lightning never silently hijacks the turn onto a slower/degraded VL model.
    include_freehand_image = bool(
        freehand_snapshot_data_url
        and freehand_snapshot_data_url.startswith("data:image/")
        and (
            bool(user_image_items)
            or (requested_model is not None and _is_vision_model(requested_model))
        )
    )
    if include_freehand_image and freehand_snapshot_data_url:
        raw_attachments.append(
            {
                "name": "canvas-freehand-sketch.png",
                "size_bytes": len(freehand_snapshot_data_url),
                "image_data_url": freehand_snapshot_data_url,
            }
        )
    text_items, image_items = (
        _extract_ephemeral_payloads(raw_attachments)
        if include_freehand_image
        else (user_text_items, user_image_items)
    )

    effective_tier: Literal["light", "medium", "reasoning"] = (
        "medium" if image_items else ("reasoning" if effort == "high" else "light")
    )
    if user_image_items and mode == "managed" and requested_model and not _is_vision_model(requested_model):
        requested_model = None

    max_tokens = min(
        settings.chat_max_output_tokens,
        _EFFORT_MAX_TOKENS.get(effort, 8192),
    )
    if chat_model_override is not None:
        chat_model = chat_model_override
        resolved_model = requested_model or "scripted-canvas-model"
    else:
        chat_model, resolved_model = chat_model_for_request(
            mode=mode,
            model=requested_model,
            byok_api_key=byok_api_key,
            base_url=base_url,
            tier=effective_tier,
            max_output_tokens=max_tokens,
            reasoning=(effort == "high"),
            reasoning_effort=("medium" if effort == "high" else None),
        )

    if not sess["messages"] and sess["project_name"] in ("Untitled Discovery", "Untitled Project", "New Blueprint"):
        new_title = derive_project_title_from_prompt(clean_query)
        await session.execute(
            text("UPDATE projects SET name = :n WHERE project_uuid = :p"),
            {"n": new_title, "p": str(project_uuid)},
        )
        sess["project_name"] = new_title

    human_uuid = str(uuid.uuid4())
    ai_uuid = str(turn_id) if turn_id else str(uuid.uuid4())

    existing_checkpoints = [
        dict(cp)
        for cp in (state.get("turn_checkpoints") or [])
        if isinstance(cp, dict) and cp.get("human_message_uuid")
    ]
    pre_turn_checkpoint = _build_turn_checkpoint(
        human_uuid=human_uuid,
        convo_uuid=resolved_convo_uuid,
        active_phase=active_phase,
        target_board_uuid=target_board_uuid,
        boards=boards,
        state=state,
    )
    state["turn_checkpoints"] = (existing_checkpoints + [pre_turn_checkpoint])[-15:]

    # Clear pending_questions and auto-resolve stale open analogy/tradeoff cards in Postgres immediately
    # before starting the LLM call so refreshing mid-turn or after answering never brings them back.
    state["pending_questions"] = []
    state.pop("pending_questions_message_uuid", None)
    raw_existing_cards = state.get("cards")
    if isinstance(raw_existing_cards, list):
        resolved_cards: list[dict[str, Any]] = []
        for card_item in raw_existing_cards:
            if isinstance(card_item, dict):
                c_copy = dict(card_item)
                if c_copy.get("kind") in ("analogy", "tradeoff") and c_copy.get("status", "proposed") in ("proposed", "open"):
                    c_copy["status"] = "skipped"
                resolved_cards.append(c_copy)
        state["cards"] = resolved_cards
    await session.execute(
        text(
            """
            INSERT INTO messages (message_uuid, convo_uuid, user_uuid, content, type, status, mode, model)
            VALUES (:m, :c, :u, :content, 'human', 'answered', :mode, :model)
            """
        ),
        {
            "m": human_uuid,
            "c": resolved_convo_uuid,
            "u": str(user_uuid),
            "content": scrub_secrets(clean_query),
            "mode": mode,
            "model": resolved_model,
        },
    )
    await session.execute(
        text(
            """
            INSERT INTO messages (message_uuid, convo_uuid, user_uuid, content, type, status, mode, model)
            VALUES (:m, :c, :u, '', 'ai', 'streaming', :mode, :model)
            """
        ),
        {
            "m": ai_uuid,
            "c": resolved_convo_uuid,
            "u": str(user_uuid),
            "mode": mode,
            "model": resolved_model,
        },
    )
    await session.execute(
        text(
            """
            UPDATE canvas_sessions
            SET state_json = CAST(:st AS jsonb),
                updated_at = now()
            WHERE session_uuid = :s
            """
        ),
        {"st": json.dumps(state), "s": resolved_session_uuid},
    )

    quota_event_uuid: str | None = None
    if consume_quota and mode == "managed":
        quota_event_uuid = await check_and_consume_quota(
            session,
            user_uuid=str(user_uuid),
            project_uuid=str(project_uuid),
            kind="llm_call",
            amount=1,
            message_uuid=ai_uuid,
        )
    if hasattr(session, "commit"):
        await session.commit()

    await _emit(
        "init",
        {
            "turn_id": ai_uuid,
            "session_uuid": resolved_session_uuid,
            "project_uuid": str(project_uuid),
            "project_name": sess["project_name"],
            "human_message_uuid": human_uuid,
            "ai_message_uuid": ai_uuid,
            "phase": active_phase,
            "active_board_uuid": target_board_uuid,
        },
    )

    reserved_micros = (
        usd_to_micros(settings.llm_min_cost_per_call_usd) if quota_event_uuid is not None else 0
    )

    all_loaded_messages = list(sess.get("messages") or [])
    if compacted_wm:
        recent_messages = [
            m
            for m in all_loaded_messages
            if not m.get("created_at") or str(m["created_at"]) > compacted_wm
        ]
        if not recent_messages:
            recent_messages = all_loaded_messages[-settings.chat_recent_history_messages :]
    else:
        recent_messages = all_loaded_messages
    initial_dossier = load_dossier_from_state(state)
    if not initial_dossier.original_user_prompt:
        first_human = next(
            (str(m.get("content") or "").strip()[:2000] for m in all_loaded_messages if m.get("type") == "human" and str(m.get("content") or "").strip()),
            clean_query[:2000],
        )
        initial_dossier = initial_dossier.model_copy(update={"original_user_prompt": first_human})

    is_vision = bool(image_items) and (
        chat_model_override is not None or _is_vision_model(resolved_model) or mode == "managed"
    )
    multimodal_content = _build_multimodal_user_content(
        clean_query,
        text_items=text_items,
        image_items=image_items,
        is_vision=is_vision,
    )

    try:
        await _emit(
            "trace",
            {"id": "canvas-architect", "kind": "step", "status": "running", "title": "Designing architecture & reply"},
        )

        async def _on_reply_delta(delta: str) -> None:
            await _emit("token", {"delta": delta})

        existing_graph_nodes: list[dict[str, Any]] = []
        try:
            existing_graph_nodes = await load_project_graph_summary(
                session, project_uuid=str(project_uuid)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not preload existing graph nodes: %s", scrub_secrets(str(exc)))
            if hasattr(session, "rollback"):
                try:
                    await session.rollback()
                except Exception:  # noqa: BLE001, S110
                    pass

        source_scope, excluded_docs, docs_meta, workspace_manifest = await load_canvas_workspace_context(
            session,
            project_uuid=str(project_uuid),
            convo_uuid=resolved_convo_uuid,
            user_uuid=str(user_uuid),
        )
        # End read-only transaction so the pooled DB connection is returned before
        # long-running retrieval tools, mini-research, and LLM streaming HTTP calls begin.
        if isinstance(session, AsyncSession):
            await session.commit()

        active_board_memory_parts = [
            str((active_board or {}).get("user_memory_notes") or "").strip(),
            str((active_board or {}).get("memory_summary") or "").strip(),
        ]
        active_board_memory = "\n\n".join(p for p in active_board_memory_parts if p)
        existing_open_questions = merge_open_questions(
            list(state.get("pending_questions") or []),
            [],
            answered_ids=answered_question_ids or (),
            query_text=clean_query,
        )
        document_evidence, research_brief = await _gather_canvas_evidence(
            session=session,
            user_uuid=str(user_uuid),
            project_uuid=str(project_uuid),
            convo_uuid=resolved_convo_uuid,
            project_name=sess["project_name"],
            phase=active_phase,
            query=clean_query,
            vision=initial_dossier.vision,
            board_memory=active_board_memory,
            effort=effort,
            mode=mode,
            requested_model=requested_model,
            resolved_model=resolved_model,
            byok_api_key=byok_api_key,
            base_url=base_url,
            serp_api_key=serp_api_key,
            search_limits_override=search_limits_override,
            web_search=web_search,
            source_scope=source_scope,
            excluded_docs=excluded_docs,
            docs_meta=docs_meta,
            workspace_manifest=workspace_manifest,
            has_graph_nodes=bool(existing_graph_nodes),
            recent_messages=recent_messages,
            conversation_summary=convo_summary,
            quoted_elements=quoted_elements,
            chat_model_override=chat_model_override,
            emit=_emit,
        )

        turn_out, total_input_tokens, total_output_tokens, streamed_live = await run_single_pass_discovery_llm(
            session=session,
            chat_model=chat_model,
            phase=active_phase,
            project_name=sess["project_name"],
            boards=boards,
            active_board=active_board,
            dossier=initial_dossier,
            digest=digest,
            quoted_elements=quoted_elements,
            existing_graph_nodes=existing_graph_nodes,
            research_brief=research_brief,
            workspace_manifest=workspace_manifest or None,
            document_evidence=document_evidence,
            phase_ready=bool(state.get("phase_ready")),
            vault_ready=bool(state.get("vault_ready")),
            open_questions=existing_open_questions,
            recent_messages=recent_messages,
            conversation_summary=convo_summary,
            user_content=multimodal_content,
            clean_query=clean_query,
            effort=effort,
            on_reply_delta=_on_reply_delta,
        )
        retrieval_metrics = (document_evidence or {}).get("metrics") or {}
        total_input_tokens += int(retrieval_metrics.get("input_tokens") or 0)
        total_output_tokens += int(retrieval_metrics.get("output_tokens") or 0)
        retrieval_llm_calls = int(retrieval_metrics.get("llm_calls") or 0)
        if mode == "managed" and isinstance(session, AsyncSession) and retrieval_llm_calls > 0:
            reserved_micros += retrieval_llm_calls * usd_to_micros(settings.llm_min_cost_per_call_usd)

        # Let the agent itself set a clean project title on early turns rather than relying on regex string chopping
        if turn_out.project_title and (
            not sess["messages"]
            or sess["project_name"] in ("Untitled Discovery", "Untitled Project", "New Blueprint")
            or sess["project_name"] == derive_project_title_from_prompt(clean_query)
        ):
            clean_proj_title = " ".join(turn_out.project_title.strip().split()[:4])[:64].strip()
            if clean_proj_title and clean_proj_title != sess["project_name"]:
                await session.execute(
                    text("UPDATE projects SET name = :n WHERE project_uuid = :p"),
                    {"n": clean_proj_title, "p": str(project_uuid)},
                )
                sess["project_name"] = clean_proj_title

        clean_answer = scrub_secrets(turn_out.reply.strip())
        if not streamed_live:
            await _emit("token", {"delta": clean_answer})

        # 1. Update living dossier & feature checklist
        updated_dossier = apply_analyst_update(
            initial_dossier,
            turn_out.dossier_patch,
            user_query=clean_query,
        )
        state["dossier"] = updated_dossier.model_dump()
        projected_features = project_dossier_to_features(updated_dossier)
        if projected_features:
            state["features"] = projected_features
            await _emit("checklist_updated", {"features": projected_features})

        # 2. Persist & emit diagram patch (commits BEFORE SSE events)
        emitted_patches: list[dict[str, Any]] = []
        if turn_out.diagram is not None and turn_out.diagram.action != "none":
            try:
                diag_res = await persist_and_emit_diagram(
                    session=session,
                    session_uuid=resolved_session_uuid,
                    project_uuid=str(project_uuid),
                    phase=active_phase,
                    boards=boards,
                    active_board=active_board,
                    diagram=turn_out.diagram,
                    on_emit=_emit,
                )
                if diag_res:
                    emitted_patches.append(diag_res["patch"])
                    target_board_uuid = diag_res["board"]["board_uuid"]
            except Exception as exc:  # noqa: BLE001
                logger.warning("Canvas diagram persist failed (non-fatal): %s", exc)

        # 3. Emit optional inline decision/inspiration card + readiness nudge
        emitted_cards: list[dict[str, Any]] = []

        async def _append_card(card: CanvasCard) -> None:
            c_dict = card.model_dump()
            cards = [dict(c) for c in state.get("cards", [])]
            cards.append(c_dict)
            state["cards"] = cards[-60:]
            emitted_cards.append(c_dict)
            await _emit("card", {"card": c_dict})

        if turn_out.card:
            try:
                built_card = build_canvas_card_from_dict(turn_out.card, phase=active_phase, ai_uuid=ai_uuid)
                if built_card is not None:
                    await _append_card(built_card)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Canvas card skipped (non-fatal): %s", exc)

        if (
            turn_out.readiness_nudge == "mark_vault_ready"
            and active_phase == "system_design"
            and not state.get("vault_ready")
        ):
            state["vault_ready"] = True
            await _append_card(
                CanvasCard(
                    card_id=f"card-{uuid.uuid4().hex[:10]}",
                    kind="vault_ready",
                    title="Blueprint Ready — Generate Project Vault",
                    summary=turn_out.readiness_summary or "Architecture, data model, and UI direction are ready.",
                    phase=active_phase,
                    message_uuid=ai_uuid,
                    highlights=turn_out.readiness_highlights,
                )
            )

        # 4. Accumulate open questions into persistent queue (resolving any answered on this turn)
        new_emitted_questions = [q.model_dump() for q in turn_out.questions]
        target_board_for_q = next(
            (b for b in boards if b.get("board_uuid") == target_board_uuid),
            active_board,
        )
        emitted_questions = merge_open_questions(
            existing_open_questions,
            new_emitted_questions,
            answered_ids=answered_question_ids or (),
            query_text=clean_query,
            board_uuid=str(target_board_uuid) if target_board_uuid else None,
            board_title=str((target_board_for_q or {}).get("title") or "") or None,
            message_uuid=ai_uuid,
        )
        state["pending_questions"] = emitted_questions
        if new_emitted_questions:
            state["pending_questions_message_uuid"] = ai_uuid
        if emitted_questions or answered_question_ids:
            await _emit(
                "questions",
                {
                    "questions": emitted_questions,
                    "new_count": len(new_emitted_questions),
                    "message_uuid": ai_uuid,
                },
            )

        # 5. Stage Knowledge Graph deltas instead of auto-writing after every turn (user clicks Update Graph manually):
        _stage_pending_graph_updates(
            state,
            raw_nodes=list(turn_out.graph_updates.nodes),
            raw_edges=list(turn_out.graph_updates.edges),
            ai_uuid=ai_uuid,
        )

        turn_sources = list((research_brief or {}).get("sources") or [])
        turn_failed = list((research_brief or {}).get("failed_urls") or [])
        doc_visited = list((document_evidence or {}).get("visited_resources") or [])
        _merge_canvas_visited_resources(
            state,
            ai_uuid=ai_uuid,
            doc_visited=doc_visited,
            turn_sources=turn_sources,
            turn_failed=turn_failed,
        )
        pending_graph_count = len(state["pending_graph_updates"]["nodes"])
        graph_updates_summary: dict[str, Any] = {
            "synced_nodes": [],
            "synced_edges": [],
            "total_nodes": sess["graph_node_count"],
            "pending_nodes": pending_graph_count,
            "pending_edges": len(state["pending_graph_updates"]["edges"]),
        }
        if turn_out.graph_updates.nodes or turn_out.graph_updates.edges:
            await _emit(
                "graph_pending",
                {
                    "pending_nodes": pending_graph_count,
                    "pending_edges": len(state["pending_graph_updates"]["edges"]),
                    "total_nodes": sess["graph_node_count"],
                },
            )

        await _emit(
            "trace",
            {"id": "canvas-architect", "kind": "step", "status": "done", "title": "Ready"},
        )

        # 2b. Persist per-board rolling memory so every chat thread on this board shares context
        board_memory_payload = await _persist_board_memory_if_changed(
            session=session,
            project_uuid=str(project_uuid),
            boards=boards,
            active_board=active_board,
            target_board_uuid=target_board_uuid,
            turn_out=turn_out,
            emitted_patches=emitted_patches,
            clean_query=clean_query,
        )

        await session.execute(
            text(
                """
                UPDATE messages
                SET content = :content,
                    status = 'answered',
                    input_tokens = :in_tok,
                    output_tokens = :out_tok,
                    updated_at = now()
                WHERE message_uuid = :m
                """
            ),
            {
                "content": clean_answer,
                "in_tok": total_input_tokens,
                "out_tok": total_output_tokens,
                "m": ai_uuid,
            },
        )
        generated_title, title_handed_off = await _apply_or_defer_canvas_title(
            session=session,
            parallel_title_task=parallel_title_task,
            resolved_convo_uuid=resolved_convo_uuid,
            early_convo_title=early_convo_title,
            existing_session_title=str(sess.get("session_title") or "").strip(),
            state=state,
            defer_post_turn_work=defer_post_turn_work,
        )

        await session.execute(
            text(
                """
                UPDATE canvas_sessions
                SET phase = :phase,
                    active_board_uuid = CAST(:b AS uuid),
                    state_json = CAST(:st AS jsonb),
                    updated_at = now()
                WHERE session_uuid = :s
                """
            ),
            {
                "phase": active_phase,
                "b": target_board_uuid,
                "st": json.dumps(state),
                "s": resolved_session_uuid,
            },
        )
        if session is not None and mode == "managed":
            await reconcile_llm_token_cost(
                session,
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                reserved_micros=reserved_micros,
            )
        if hasattr(session, "commit"):
            await session.commit()

        # Best-effort rolling auto-compaction: on live streaming turns, run in background AFTER
        # emitting `done` so the user never waits on an extra compaction LLM call.
        compact_res: dict[str, Any] | None = None
        if not defer_post_turn_work:
            compact_res = await _maybe_auto_compact_canvas(
                session=session,
                project_uuid=str(project_uuid),
                convo_uuid=resolved_convo_uuid,
                user_uuid=str(user_uuid),
                mode=mode,
                model=resolved_model,
                byok_api_key=byok_api_key,
                base_url=base_url,
                emit=_emit,
            )

        final_summary = (compact_res or {}).get("summary") or convo_summary
        final_compacted_cnt = int(
            (compact_res or {}).get("compacted_message_count")
            or window_info.get("compacted_message_count")
            or 0
        )
        final_msg_count = window_msg_count + 2

        done_payload = {
            "session_uuid": resolved_session_uuid,
            "convo_uuid": resolved_convo_uuid,
            "conversation_title": generated_title or early_convo_title,
            "generated_title": generated_title,
            "project_uuid": str(project_uuid),
            "project_name": sess["project_name"],
            "ai_message_uuid": ai_uuid,
            "answer": clean_answer,
            "phase": active_phase,
            "active_board_uuid": target_board_uuid,
            "board_memory": board_memory_payload,
            "state": state,
            "cards": emitted_cards,
            "patches": emitted_patches,
            "questions": emitted_questions,
            "graph_sync": graph_updates_summary,
            "web_sources": turn_sources,
            "failed_urls": turn_failed,
            "visited_resources": list(state.get("visited_resources") or []),
            "compaction": compact_res,
            "window": {
                "summary": final_summary,
                "compacted_message_count": final_compacted_cnt,
                "compacted_at": (compact_res or {}).get("compacted_at") or window_info.get("compacted_at"),
                "message_count": final_msg_count,
                "max_messages": window_max_msgs,
                "window_full": final_msg_count >= window_max_msgs,
            },
            "doc_count": len(source_scope) if source_scope else int(sess.get("doc_count") or 0),
            "metrics": {
                "llm_calls": 1 + int(retrieval_metrics.get("llm_calls") or 0),
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "tool_calls_used": int(retrieval_metrics.get("tool_calls_used") or 0),
                "document_chunks_retrieved": len((document_evidence or {}).get("chunks") or []),
            },
        }
        await _emit("done", done_payload)

        if defer_post_turn_work and isinstance(session, AsyncSession):
            async def _bg_compact_canvas() -> None:
                try:
                    async with SessionLocal() as bg_sess:
                        async def _noop_emit(_k: str, _p: dict[str, Any]) -> None:
                            return None

                        await _maybe_auto_compact_canvas(
                            session=bg_sess,
                            project_uuid=str(project_uuid),
                            convo_uuid=resolved_convo_uuid,
                            user_uuid=str(user_uuid),
                            mode=mode,
                            model=resolved_model,
                            byok_api_key=byok_api_key,
                            base_url=base_url,
                            emit=_noop_emit,
                        )
                except Exception as bg_exc:  # noqa: BLE001
                    logger.warning(
                        "Background canvas auto-compaction skipped (%s): %s",
                        resolved_convo_uuid,
                        scrub_secrets(str(bg_exc)),
                    )

            post_turn_tasks.spawn(_bg_compact_canvas(), name=f"canvas-compact-{resolved_convo_uuid[:8]}")

        return done_payload

    except asyncio.CancelledError:
        _cancel_task_if_pending(parallel_title_task, handed_off=title_handed_off)
        if quota_event_uuid is not None:
            try:
                await refund_usage_event(session, quota_event_uuid)
            except Exception as refund_exc:  # noqa: BLE001
                logger.debug("Canvas cancel quota refund failed: %s", refund_exc)
        try:
            await session.execute(
                text(
                    """
                    UPDATE messages
                    SET status = 'cancelled', error = 'Response stopped by user.', updated_at = now()
                    WHERE message_uuid = :m
                    """
                ),
                {"m": ai_uuid},
            )
            if hasattr(session, "commit"):
                await session.commit()
        except Exception as cancel_exc:  # noqa: BLE001
            logger.debug("Could not mark canvas message cancelled: %s", cancel_exc)
        raise
    except Exception as exc:
        _cancel_task_if_pending(parallel_title_task, handed_off=title_handed_off)
        if hasattr(session, "rollback"):
            try:
                await session.rollback()
            except Exception as rb_exc:  # noqa: BLE001
                logger.debug("Canvas turn rollback failed: %s", rb_exc)
        if quota_event_uuid is not None:
            try:
                await refund_usage_event(session, quota_event_uuid)
                if hasattr(session, "commit"):
                    await session.commit()
            except Exception as refund_exc:  # noqa: BLE001
                logger.debug("Canvas error quota refund failed: %s", refund_exc)
        try:
            await session.execute(
                text(
                    """
                    UPDATE messages
                    SET status = 'failed', error = :err, updated_at = now()
                    WHERE message_uuid = :m
                    """
                ),
                {"err": scrub_secrets(str(exc))[:500], "m": ai_uuid},
            )
            if hasattr(session, "commit"):
                await session.commit()
        except Exception as status_exc:  # noqa: BLE001
            logger.debug("Could not mark canvas message failed: %s", status_exc)
        raise
