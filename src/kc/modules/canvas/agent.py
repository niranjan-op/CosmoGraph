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
    normalize_graph_node_key,
)
from src.kc.modules.canvas.mini_research import run_canvas_mini_research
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


async def run_canvas_turn(
    *,
    session: AsyncSession,
    project_uuid: str,
    user_uuid: str,
    query: str,
    turn_id: str | None = None,
    board_uuid: str | None = None,
    phase: CanvasPhase | None = None,
    digest: CanvasDigest | None = None,
    quoted_elements: list[dict[str, Any]] | None = None,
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
        "medium" if image_items else ("light" if effort == "low" else ("reasoning" if effort == "high" else "medium"))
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
    await session.execute(
        text(
            """
            UPDATE canvas_sessions
            SET state_json = CAST(:st AS jsonb),
                updated_at = now()
            WHERE session_uuid = :s
            """
        ),
        {"st": json.dumps(state), "s": session_uuid},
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
            # End read-only transaction so the pooled DB connection is returned before
            # long-running mini-research and LLM streaming HTTP calls begin.
            if isinstance(session, AsyncSession):
                await session.commit()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Could not preload existing graph nodes: %s", exc)
            if hasattr(session, "rollback"):
                try:
                    await session.rollback()
                except Exception:  # noqa: BLE001, S110
                    pass

        research_brief: dict[str, Any] | None = None
        if web_search:
            async def _on_research_trace(step: dict[str, Any]) -> None:
                await _emit("trace", step)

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
                        max_output_tokens=360,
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

            if planner_llm is not None and subagent_factory is not None:
                try:
                    research_brief = await run_canvas_mini_research(
                        session=session,
                        user_uuid=str(user_uuid),
                        project_uuid=str(project_uuid),
                        convo_uuid=convo_uuid,
                        project_name=sess["project_name"],
                        phase=active_phase,
                        query=clean_query,
                        vision=initial_dossier.vision,
                        effort=effort,
                        mode=mode,
                        model=resolved_model,
                        byok_api_key=byok_api_key,
                        base_url=base_url,
                        serp_api_key=serp_api_key,
                        search_limits_override=search_limits_override,
                        recent_messages=recent_messages,
                        quoted_elements=quoted_elements,
                        planner_model=planner_llm,
                        subagent_model_factory=subagent_factory,
                        on_trace=_on_research_trace,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Canvas mini-research wave failed (non-fatal): %s", exc)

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
            phase_ready=bool(state.get("phase_ready")),
            vault_ready=bool(state.get("vault_ready")),
            recent_messages=recent_messages,
            user_content=multimodal_content,
            clean_query=clean_query,
            effort=effort,
            on_reply_delta=_on_reply_delta,
        )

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
            state["pending_questions_message_uuid"] = ai_uuid
            await _emit("questions", {"questions": emitted_questions, "message_uuid": ai_uuid})
        else:
            state.pop("pending_questions_message_uuid", None)

        # 5. Stage Knowledge Graph deltas instead of auto-writing after every turn (user clicks Update Graph manually):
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
        for raw_n in turn_out.graph_updates.nodes:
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
        for raw_e in turn_out.graph_updates.edges:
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

        turn_sources = list((research_brief or {}).get("sources") or [])
        turn_failed = list((research_brief or {}).get("failed_urls") or [])
        if turn_sources or turn_failed:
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
            "web_sources": turn_sources,
            "failed_urls": turn_failed,
            "visited_resources": list(state.get("visited_resources") or []),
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
