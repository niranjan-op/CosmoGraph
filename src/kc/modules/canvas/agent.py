"""Single-pass streaming Discovery Canvas turn orchestrator."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.llm import register_secret_for_redaction, scrub_secrets
from src.kc.core.models import chat_model_for_request
from src.kc.modules.canvas.dossier import (
    apply_analyst_update,
    load_dossier_from_state,
    project_dossier_to_features,
)
from src.kc.modules.canvas.graph_sync import (
    load_project_graph_summary,
    sync_canvas_graph_updates,
)
from src.kc.modules.canvas.inspiration import search_inspiration_and_examples
from src.kc.modules.canvas.schemas import CanvasCard, CanvasDigest, CanvasPhase
from src.kc.modules.canvas.service import (
    derive_project_title_from_prompt,
    get_or_create_canvas_session,
)
from src.kc.modules.canvas.turn_engine import (
    build_canvas_card_from_dict,
    persist_and_emit_diagram,
    run_single_pass_discovery_llm,
)
from src.kc.modules.chat.agent import (
    _extract_ephemeral_payloads,
    _is_vision_model,
)
from src.kc.modules.usage.budget import (
    assert_not_shutdown_sync,
    reconcile_llm_token_cost,
    usd_to_micros,
)
from src.kc.modules.usage.service import check_and_consume_quota, refund_usage_event

logger = logging.getLogger(__name__)

_EFFORT_MAX_TOKENS: dict[str, int] = {
    "low": 2048,
    "medium": 8192,
    "high": 16384,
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


async def run_canvas_turn(
    *,
    session: AsyncSession,
    project_uuid: str,
    user_uuid: str,
    query: str,
    board_uuid: str | None = None,
    phase: CanvasPhase | None = None,
    digest: CanvasDigest | None = None,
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
    consume_quota: bool = True,
    on_event: Callable[[str, dict[str, Any]], Awaitable[None] | None] | None = None,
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
        safe_payload = json.loads(scrub_secrets(json.dumps(payload, default=str)))
        res = on_event(kind, safe_payload)
        if inspect.isawaitable(res):
            await res

    sess = await get_or_create_canvas_session(
        session, project_uuid=str(project_uuid), user_uuid=str(user_uuid)
    )
    session_uuid = sess["session_uuid"]
    convo_uuid = sess["convo_uuid"]
    active_phase: CanvasPhase = phase or sess["phase"]
    boards: list[dict[str, Any]] = list(sess["boards"])
    state: dict[str, Any] = dict(sess["state"])

    target_board_uuid = board_uuid or sess["active_board_uuid"]
    active_board = next((b for b in boards if b["board_uuid"] == target_board_uuid), None)
    if active_board is None and boards:
        active_board = boards[0]
        target_board_uuid = active_board["board_uuid"]

    if digest is not None and active_board is not None:
        existing_sem = dict(active_board.get("semantic_index_json") or {})
        existing_sem["direction"] = digest.direction
        existing_sem["frames"] = [f.model_dump() for f in digest.frames]
        existing_sem["nodes"] = [n.model_dump() for n in digest.nodes]
        existing_sem["edges"] = [e.model_dump() for e in digest.edges]
        active_board["semantic_index_json"] = existing_sem

    raw_attachments = list(ephemeral_attachments or [])
    if freehand_snapshot_data_url and freehand_snapshot_data_url.startswith("data:image/"):
        raw_attachments.append(
            {
                "name": "canvas-freehand-sketch.png",
                "size_bytes": len(freehand_snapshot_data_url),
                "image_data_url": freehand_snapshot_data_url,
            }
        )
    text_items, image_items = _extract_ephemeral_payloads(raw_attachments)

    effective_tier: Literal["light", "medium", "reasoning"] = (
        "medium" if image_items else ("light" if effort == "low" else "reasoning")
    )
    requested_model = model
    if image_items and mode == "managed" and requested_model and not _is_vision_model(requested_model):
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
            reasoning=(effort != "low"),
        )

    if not sess["messages"] and sess["project_name"] in ("Untitled Discovery", "Untitled Project", "New Blueprint"):
        new_title = derive_project_title_from_prompt(clean_query)
        await session.execute(
            text("UPDATE projects SET name = :n WHERE project_uuid = :p"),
            {"n": new_title, "p": str(project_uuid)},
        )
        sess["project_name"] = new_title

    human_uuid = str(uuid.uuid4())
    ai_uuid = str(uuid.uuid4())
    await session.execute(
        text(
            """
            INSERT INTO messages (message_uuid, convo_uuid, user_uuid, content, type, status, mode, model)
            VALUES (:m, :c, :u, :content, 'human', 'answered', :mode, :model)
            """
        ),
        {
            "m": human_uuid,
            "c": convo_uuid,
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
            "c": convo_uuid,
            "u": str(user_uuid),
            "mode": mode,
            "model": resolved_model,
        },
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
            "session_uuid": session_uuid,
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

    state["pending_questions"] = []
    recent_messages = list(sess.get("messages") or [])
    initial_dossier = load_dossier_from_state(state)
    if not initial_dossier.original_user_prompt:
        first_human = next(
            (str(m.get("content") or "").strip()[:2000] for m in recent_messages if m.get("type") == "human" and str(m.get("content") or "").strip()),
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
            logger.debug("Could not preload existing graph nodes: %s", exc)

        web_search_results: list[dict[str, Any]] = []
        if web_search:
            await _emit(
                "trace",
                {"id": "canvas-web-search", "kind": "tool", "status": "running", "title": "Searching the web"},
            )
            try:
                search_query = f"{sess['project_name']} {clean_query}".strip()[:180]
                web_res = await search_inspiration_and_examples(
                    session=session,
                    user_uuid=str(user_uuid),
                    project_uuid=str(project_uuid),
                    query=search_query,
                    include_web=True,
                    mode=mode,
                    serp_api_key=serp_api_key,
                    search_limits_override=search_limits_override,
                    limit=5,
                )
                web_search_results = list(web_res.get("web_results") or [])
                await _emit(
                    "trace",
                    {
                        "id": "canvas-web-search",
                        "kind": "tool",
                        "status": "done",
                        "title": (
                            f"Found {len(web_search_results)} web reference(s)"
                            if web_search_results
                            else f"Web search ({web_res.get('web_status', 'no results')})"
                        ),
                    },
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Canvas web search failed (non-fatal): %s", exc)
                await _emit(
                    "trace",
                    {"id": "canvas-web-search", "kind": "tool", "status": "error", "title": "Web search unavailable"},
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
            existing_graph_nodes=existing_graph_nodes,
            web_search_results=web_search_results,
            phase_ready=bool(state.get("phase_ready")),
            vault_ready=bool(state.get("vault_ready")),
            recent_messages=recent_messages,
            user_content=multimodal_content,
            clean_query=clean_query,
            effort=effort,
            on_reply_delta=_on_reply_delta,
        )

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
                    session_uuid=session_uuid,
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
            turn_out.readiness_nudge == "propose_system_design"
            and active_phase == "inception"
            and not state.get("phase_ready")
            and updated_dossier.turn_count >= 2
        ):
            state["phase_ready"] = True
            await _append_card(
                CanvasCard(
                    card_id=f"card-{uuid.uuid4().hex[:10]}",
                    kind="phase_transition",
                    title="Ready for System Design",
                    summary=turn_out.readiness_summary or "Core user flow and MVP scope look solid.",
                    phase=active_phase,
                    message_uuid=ai_uuid,
                    target_phase="system_design",
                    highlights=turn_out.readiness_highlights,
                )
            )
        elif (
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

        # 4. Emit interactive QuestionDeck immediately
        emitted_questions = [q.model_dump() for q in turn_out.questions]
        state["pending_questions"] = emitted_questions
        if emitted_questions:
            await _emit("questions", {"questions": emitted_questions, "message_uuid": ai_uuid})

        # 5. Fast Knowledge Graph persistence (batch lookup + concurrent node writes + async AuraDB sync)
        graph_updates_summary: dict[str, Any] = {
            "synced_nodes": [],
            "synced_edges": [],
            "total_nodes": sess["graph_node_count"],
        }
        if turn_out.graph_updates.nodes or turn_out.graph_updates.edges:
            try:
                kg_res = await sync_canvas_graph_updates(
                    session,
                    project_uuid=str(project_uuid),
                    session_uuid=session_uuid,
                    message_uuid=ai_uuid,
                    user_uuid=str(user_uuid),
                    convo_uuid=convo_uuid,
                    nodes=turn_out.graph_updates.nodes,
                    edges=turn_out.graph_updates.edges,
                )
                graph_updates_summary = {
                    "synced_nodes": kg_res.get("synced_nodes") or [],
                    "synced_edges": kg_res.get("synced_edges") or [],
                    "total_nodes": kg_res.get("total_nodes", sess["graph_node_count"]),
                }
                await _emit("graph_synced", kg_res)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Canvas graph sync failed (non-fatal): %s", exc)

        await _emit(
            "trace",
            {"id": "canvas-architect", "kind": "step", "status": "done", "title": "Ready"},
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
                "s": session_uuid,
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

        done_payload = {
            "session_uuid": session_uuid,
            "project_uuid": str(project_uuid),
            "project_name": sess["project_name"],
            "ai_message_uuid": ai_uuid,
            "answer": clean_answer,
            "phase": active_phase,
            "active_board_uuid": target_board_uuid,
            "state": state,
            "cards": emitted_cards,
            "patches": emitted_patches,
            "questions": emitted_questions,
            "graph_sync": graph_updates_summary,
            "metrics": {
                "llm_calls": 1,
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
            },
        }
        await _emit("done", done_payload)
        return done_payload

    except asyncio.CancelledError:
        if quota_event_uuid is not None:
            try:
                await refund_usage_event(session, quota_event_uuid)
            except Exception as refund_exc:  # noqa: BLE001
                logger.debug("Canvas cancel quota refund failed: %s", refund_exc)
        raise
    except Exception as exc:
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
