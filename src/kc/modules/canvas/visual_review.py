"""Vision-based Excalidraw Visual Self-Correction Loop.

Inspects the actual rendered Excalidraw PNG (exported client-side via `exportToBlob`) alongside
the board's semantic graph using the vision model (`nemotron-3.5-super-vl`), catches hallucinated
nodes, clipped/overlapping labels, disconnected orphans, or tangled arrows, and returns at most
ONE targeted `SemanticBoardPatch` repair when real visual or semantic defects are found.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Literal

import openai
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.models import (
    ainvoke_metered,
    chat_model_for_request,
    message_text,
)
from src.kc.modules.canvas.patch_engine import (
    apply_semantic_patch_to_index,
    lint_semantic_board,
)
from src.kc.modules.canvas.schemas import SemanticBoardPatch
from src.kc.modules.canvas.service import get_or_create_canvas_session
from src.kc.modules.canvas.turn_engine import DiagramSpec, extract_json_object
from src.kc.modules.chat.agent import _is_vision_model

logger = logging.getLogger(__name__)

VISUAL_CRITIC_SYSTEM_PROMPT = """\
You are CosmoGraph's **Visual Diagram Critic & Layout QA Engineer**.
You are looking at an ACTUAL RENDERED SCREENSHOT of an interactive Excalidraw board alongside its
underlying `semantic_index` JSON, project phase, and the user's latest request.

Inspect the rendered image AND the semantic graph strictly for REAL visual or layout defects:
1. **Duplicate / Clearly Broken Nodes Only:**
   - Exact duplicate boxes saying the same thing or an obviously disconnected bogus artifact.
   - NEVER remove legitimate user-requested features, services, databases, hosting, or architecture
     components — even on an `inception` board, if the user and architect built them, KEEP them.
2. **Label Clutter / Overflow / Illegibility:**
   - Node labels longer than ~34 characters that wrap awkwardly or clip against shapes/diamonds;
     edge labels longer than ~24 characters colliding with boxes or other arrows.
3. **Broken Topology / Disconnected Orphans / Tangled Flow:**
   - Isolated orphan nodes with zero edges (connect them rather than deleting them), backwards
     spaghetti crossings, duplicate edges between the same two nodes, or decision diamonds missing
     clear branch labels (`Yes`/`No` or condition).
4. **Poor Stage / Frame Grouping:**
   - Nodes floating ungrouped outside frames, empty frames, or all nodes stuffed into a single frame
     instead of clear left-to-right (`LR`) stages.

Return ONLY ONE valid JSON object (no markdown outside JSON):
{
  "status": "pass" | "repair",
  "issues": ["Short concrete issue observed in screenshot (empty if status is pass)"],
  "repair_diagram": null | {
    "action": "patch_active",
    "direction": "LR",
    "frames": [{"id": "f_1", "label": "1. Stage"}],
    "nodes": [{"id": "existing_or_new_id", "label": "Crisp Label", "kind": "actor|process|decision|store|module|external|runtime", "group_id": "f_1"}],
    "edges": [{"id": "e1", "source": "a", "target": "b", "label": "short", "style": "solid"}],
    "remove_ids": ["id_of_duplicate_node_or_edge"],
    "summary": "1-sentence summary of visual fixes"
  }
}

CRITICAL RULES:
- **Be honest, NOT destructive:** If the diagram is already clean, readable, and well-framed in the
  screenshot, return `{"status": "pass", "issues": [], "repair_diagram": null}`.
- **Preserve the user's architecture:** Never mass-delete existing nodes or enforce an artificial
  low node-count cap. Focus on concise labels (2-5 words, <= 34 chars), clean edges, and valid `group_id`
  framing while keeping every existing architectural node intact.
"""


async def review_and_repair_canvas_board(
    *,
    session: AsyncSession,
    project_uuid: str,
    board_uuid: str,
    user_uuid: str,
    snapshot_data_url: str,
    last_user_prompt: str = "",
    mode: Literal["managed", "byok"] = "managed",
    model: str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
    chat_model_override: Any | None = None,
) -> dict[str, Any]:
    """Run a single vision critique pass on a rendered Excalidraw PNG and apply a repair patch if needed."""
    if not snapshot_data_url.startswith("data:image/"):
        return {"status": "pass", "issues": [], "patch": None}

    sess = await get_or_create_canvas_session(
        session,
        project_uuid=str(project_uuid),
        user_uuid=str(user_uuid),
    )
    if isinstance(session, AsyncSession):
        await session.commit()
    boards = list(sess.get("boards") or [])
    target_board = next((b for b in boards if str(b.get("board_uuid")) == str(board_uuid)), None)
    if target_board is None:
        return {"status": "pass", "issues": [], "patch": None}

    current_sem = dict(target_board.get("semantic_index_json") or {})
    current_nodes = list(current_sem.get("nodes") or [])
    if len(current_nodes) == 0:
        return {"status": "pass", "issues": [], "patch": None}

    # Resolve vision-capable model (in managed mode, always use vision tier `nemotron-3.5-super-vl:free`)
    if chat_model_override is not None:
        vision_model = chat_model_override
    else:
        if mode == "byok":
            requested = (model or "").strip() or None
            if requested and not _is_vision_model(requested):
                return {"status": "skipped", "issues": ["Selected BYOK model does not support vision"], "patch": None}
            vision_model, _ = chat_model_for_request(
                mode="byok",
                model=requested,
                byok_api_key=byok_api_key,
                base_url=base_url,
                tier="medium",
                max_output_tokens=6144,
                reasoning=False,
            )
        else:
            vision_model, _ = chat_model_for_request(
                mode="managed",
                model=None,
                tier="medium",  # nvidia/nemotron-3.5-super-vl:free (vision-capable)
                max_output_tokens=6144,
                reasoning=False,
            )

    active_model: Any = vision_model
    json_mode_bound = False
    if isinstance(vision_model, ChatOpenAI):
        try:
            active_model = vision_model.bind(response_format={"type": "json_object"})
            json_mode_bound = True
        except Exception as exc:  # noqa: BLE001
            logger.debug("Visual critic could not bind json_object: %s", exc)

    state = dict(sess.get("state") or {})
    dossier_val = state.get("dossier")
    dossier_raw: dict[str, Any] = dossier_val if isinstance(dossier_val, dict) else {}
    context_payload = {
        "project_name": sess.get("project_name"),
        "phase": target_board.get("phase") or sess.get("phase") or "inception",
        "board_title": target_board.get("title"),
        "diagram_kind": target_board.get("diagram_kind"),
        "original_user_prompt": str(dossier_raw.get("original_user_prompt") or "")[:600],
        "latest_user_prompt": (last_user_prompt or "")[:800],
        "current_semantic_index": {
            "direction": current_sem.get("direction", "LR"),
            "frames": current_sem.get("frames") or [],
            "nodes": current_nodes,
            "edges": current_sem.get("edges") or [],
        },
    }

    messages = [
        SystemMessage(content=VISUAL_CRITIC_SYSTEM_PROMPT),
        HumanMessage(
            content=[
                {
                    "type": "text",
                    "text": (
                        "Inspect this rendered Excalidraw board screenshot against the semantic graph and user request. "
                        "Return `pass` if it is clean and faithful, or `repair` with concrete fixes.\n"
                        f"Board context:\n{json.dumps(context_payload, ensure_ascii=False, separators=(',', ':'))}"
                    ),
                },
                {
                    "type": "image_url",
                    "image_url": {"url": snapshot_data_url},
                },
            ]
        ),
    ]

    try:
        ai_msg = await ainvoke_metered(active_model, messages, session=session)
        raw_text = message_text(ai_msg).strip()
    except openai.LengthFinishReasonError as len_exc:
        completion = getattr(len_exc, "completion", None)
        choices = getattr(completion, "choices", None) or []
        raw_text = (
            str(getattr(getattr(choices[0], "message", None), "content", "") or "").strip()
            if choices
            else ""
        )
    except Exception as exc:  # noqa: BLE001
        if json_mode_bound and ("400" in str(exc) or "response_format" in str(exc).lower()):
            ai_msg = await ainvoke_metered(vision_model, messages, session=session)
            raw_text = message_text(ai_msg).strip()
        else:
            logger.warning("Canvas visual review failed due to model error: %s", exc)
            return {"status": "error", "issues": [str(exc)[:200]], "patch": None}

    parsed = extract_json_object(raw_text)
    if not isinstance(parsed, dict):
        return {"status": "error", "issues": ["Visual critic returned malformed JSON"], "patch": None}

    status = str(parsed.get("status") or "pass").strip().lower()
    raw_issues = parsed.get("issues")
    issues = [str(i).strip()[:200] for i in (raw_issues if isinstance(raw_issues, list) else []) if str(i).strip()][:5]
    raw_repair = parsed.get("repair_diagram")

    if status != "repair" or not isinstance(raw_repair, dict):
        return {"status": "pass", "issues": issues, "patch": None}

    try:
        repair_spec = DiagramSpec.model_validate({**raw_repair, "action": "patch_active"})
    except Exception as exc:  # noqa: BLE001
        logger.warning("Visual critic repair_diagram failed validation: %s", exc)
        return {"status": "error", "issues": issues, "patch": None}

    if not repair_spec.nodes and not repair_spec.remove_ids and not repair_spec.edges:
        return {"status": "pass", "issues": issues, "patch": None}

    existing_node_ids = {
        str(n.get("id")) for n in current_nodes if isinstance(n, dict) and n.get("id")
    }
    max_allowed_node_removals = max(1, min(2, len(existing_node_ids) // 3))
    removed_existing_nodes = [rid for rid in repair_spec.remove_ids if rid in existing_node_ids]
    safe_remove_ids = list(repair_spec.remove_ids)
    if len(removed_existing_nodes) > max_allowed_node_removals:
        # Block destructive mass-deletions of existing architecture nodes; keep non-node removals only.
        logger.warning(
            "Visual critic attempted to delete %d/%d existing nodes on board %s; blocking node removals",
            len(removed_existing_nodes),
            len(existing_node_ids),
            board_uuid,
        )
        safe_remove_ids = [rid for rid in safe_remove_ids if rid not in existing_node_ids]
        if not repair_spec.nodes and not repair_spec.edges and not safe_remove_ids:
            return {"status": "pass", "issues": [], "patch": None}

    probe_patch = SemanticBoardPatch(
        board_uuid=str(target_board["board_uuid"]),
        direction=repair_spec.direction,
        upsert_frames=repair_spec.frames,
        upsert_nodes=repair_spec.nodes,
        upsert_edges=repair_spec.edges,
        remove_ids=safe_remove_ids,
        summary=repair_spec.summary or (issues[0] if issues else "Visual self-correction"),
    )
    merged_index, merge_warnings = apply_semantic_patch_to_index(current_sem, probe_patch)
    # Never allow a visual repair to wipe the board or silently shrink it beyond the safety threshold
    merged_node_count = len(merged_index.get("nodes") or [])
    if merged_node_count == 0 or merged_node_count < len(existing_node_ids) - max_allowed_node_removals:
        return {"status": "pass", "issues": [], "patch": None}

    final_index = merged_index
    lint_report = lint_semantic_board(final_index)
    final_direction: Literal["LR", "TB"] = (
        "TB" if str(final_index.get("direction") or "LR").upper() == "TB" else "LR"
    )
    expected_rev = int(target_board.get("revision") or 1)
    next_revision = expected_rev + 1

    upd = await session.execute(
        text(
            """
            UPDATE canvas_boards
            SET semantic_index_json = CAST(:sem AS jsonb),
                revision = :rev,
                updated_at = now()
            WHERE board_uuid = :b AND revision = :expected_rev
            RETURNING board_uuid
            """
        ),
        {
            "sem": json.dumps(final_index),
            "rev": next_revision,
            "b": str(target_board["board_uuid"]),
            "expected_rev": expected_rev,
        },
    )
    if hasattr(upd, "first") and upd.first() is None:
        return {"status": "skipped", "issues": ["Board was edited while visual review was running"], "patch": None}
    if hasattr(session, "commit"):
        await session.commit()

    patch_payload = {
        "board_uuid": str(target_board["board_uuid"]),
        "direction": final_direction,
        "upsert_frames": final_index.get("frames") or [],
        "upsert_nodes": final_index.get("nodes") or [],
        "upsert_edges": final_index.get("edges") or [],
        "remove_ids": safe_remove_ids,
        "summary": repair_spec.summary or "Visual self-correction applied",
        "semantic_index": final_index,
        "revision": next_revision,
        "lint_warnings": lint_report.warnings + merge_warnings,
    }
    return {
        "status": "repaired",
        "issues": issues,
        "patch": patch_payload,
    }
