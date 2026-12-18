"""Project State Vault exporter: DB collection, graph analytics, Markdown rendering, and ZIP packaging (`kc.vault.v1`)."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import posixpath
import re
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.llm import scrub_secrets
from src.kc.core.models import ainvoke_metered, chat_model_for_request, message_text
from src.kc.modules.canvas.patch_engine import semantic_index_to_mermaid
from src.kc.modules.exports.service import build_research_report_markdown
from src.kc.modules.graph import analytics as graph_analytics
from src.kc.modules.graph.gateway import NODE_TYPE_META
from src.kc.modules.ingestion.parsers.parse import JobCancelledError
from src.kc.modules.usage.budget import AppShutdownError, assert_not_shutdown_sync
from src.kc.modules.usage.service import check_and_consume_quota, refund_usage_event
from src.kc.modules.vault.schema import (
    HISTORICAL_STATUSES,
    NODE_TYPE_SPECS,
    STATUS_ORDER,
    VAULT_SCHEMA_VERSION,
    slugify,
)

logger = logging.getLogger(__name__)

MAX_NODE_SUMMARY_CHARS = 1_200
MAX_NODE_TEXT_CHARS = 8_000
MAX_EVIDENCE_ITEMS = 8
MAX_EVIDENCE_EXCERPT_CHARS = 600
MAX_ARTIFACT_CHARS = 200_000
MAX_RESEARCH_CHARS = 200_000
MAX_CONVO_TURN_CHARS = 24_000
MAX_CONVO_FILE_CHARS = 200_000
MAX_MERMAID_NODES = 60
MAX_MERMAID_EDGES = 100


@dataclass
class VaultProjectState:
    project_uuid: str
    name: str
    description: str = ""
    summary_md: str = ""
    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    documents: list[dict[str, Any]] = field(default_factory=list)
    diagrams: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    research_reports: list[dict[str, Any]] = field(default_factory=list)
    shared_conversations: list[dict[str, Any]] = field(default_factory=list)
    canvas_boards: list[dict[str, Any]] = field(default_factory=list)
    canvas_session: dict[str, Any] | None = None


def _truncate(value: str | None, limit: int) -> str:
    cleaned = scrub_secrets((value or "").strip())
    if len(cleaned) <= limit:
        return cleaned
    cutoff = max(1, limit - 1)
    piece = cleaned[:cutoff]
    # Prefer a clean word/line boundary in the trailing 25% so words are not chopped mid-token.
    floor = max(1, int(cutoff * 0.75))
    ws_idx = max(piece.rfind("\n"), piece.rfind(" "), piece.rfind("\t"))
    if ws_idx >= floor:
        piece = piece[:ws_idx]
    return piece.rstrip(" ,;:-") + "…"


def _truncate_doc(value: str | None, limit: int) -> str:
    cleaned = scrub_secrets((value or "").strip())
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[:limit].rstrip()}\n\n<!-- truncated: original length {len(cleaned)} chars -->"


def _anchor_slug(heading_text: str) -> str:
    s = re.sub(r"[^a-z0-9\s-]", "", heading_text.lower())
    s = re.sub(r"[\s-]+", "-", s).strip("-")
    return s or "node"


def _rel_link(from_path: str, to_path: str, anchor: str | None = None) -> str:
    from_dir = posixpath.dirname(from_path) or "."
    rel = posixpath.relpath(to_path, start=from_dir)
    if anchor:
        return f"{rel}#{anchor}"
    return rel


def _yaml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'


def _frontmatter(fields: dict[str, Any]) -> str:
    lines = ["---"]
    for key, val in fields.items():
        if val is None:
            continue
        if isinstance(val, bool):
            lines.append(f"{key}: {'true' if val else 'false'}")
        elif isinstance(val, (int, float)):
            lines.append(f"{key}: {val}")
        elif isinstance(val, list):
            encoded = ", ".join(_yaml_quote(str(v)) for v in val)
            lines.append(f"{key}: [{encoded}]")
        else:
            lines.append(f"{key}: {_yaml_quote(str(val))}")
    lines.append("---")
    return "\n".join(lines)


async def collect_project_vault_state(
    session: AsyncSession,
    project_uuid: str,
    *,
    include_research: bool = True,
    include_conversations: bool = False,
) -> VaultProjectState:
    """Collect the project's full structured state from Postgres (strictly excluding private chats & deleted rows)."""
    p_str = str(project_uuid)

    proj = (
        await session.execute(
            text(
                """
                SELECT project_uuid, name, description, summary_md
                FROM projects
                WHERE project_uuid = :p AND deleted_at IS NULL
                """
            ),
            {"p": p_str},
        )
    ).mappings().first()
    if proj is None:
        raise LookupError("Project not found")

    node_rows = (
        await session.execute(
            text(
                """
                SELECT node_uuid, type, role, layer, name, summary, text, aliases, status
                FROM nodes
                WHERE project_uuid = :p
                ORDER BY type, name, node_uuid
                """
            ),
            {"p": p_str},
        )
    ).mappings().all()

    node_ids = [str(r["node_uuid"]) for r in node_rows]
    evidence_by_node: dict[str, list[dict[str, Any]]] = {nid: [] for nid in node_ids}
    if node_ids:
        ev_rows = (
            await session.execute(
                text(
                    """
                    SELECT ne.node_uuid, e.kind, e.ref, e.excerpt, d.filename
                    FROM node_evidence ne
                    JOIN evidence e ON e.id = ne.evidence_id
                    LEFT JOIN documents d ON d.project_uuid = e.project_uuid AND d.doc_uuid = e.doc_uuid
                    WHERE e.project_uuid = :p
                      AND ne.node_uuid IS NOT NULL
                      AND (e.doc_uuid IS NULL OR d.deleted_at IS NULL)
                    ORDER BY e.id ASC
                    """
                ),
                {"p": p_str},
            )
        ).mappings().all()
        for ev in ev_rows:
            nid = str(ev["node_uuid"])
            if nid in evidence_by_node:
                evidence_by_node[nid].append(
                    {
                        "kind": str(ev.get("kind") or "chunk"),
                        "ref": str(ev.get("ref") or ""),
                        "filename": str(ev["filename"]) if ev.get("filename") else None,
                        "excerpt": str(ev["excerpt"]) if ev.get("excerpt") else None,
                    }
                )

    nodes: list[dict[str, Any]] = []
    for r in node_rows:
        nid = str(r["node_uuid"])
        ntype = str(r.get("type") or "")
        default_layer, default_role = NODE_TYPE_META.get(ntype, ("Why", "Decision"))
        nodes.append(
            {
                "node_uuid": nid,
                "type": ntype,
                "layer": str(r.get("layer") or default_layer),
                "role": str(r.get("role") or default_role),
                "name": str(r.get("name") or "").strip() or "Untitled",
                "summary": str(r.get("summary") or ""),
                "text": str(r.get("text") or ""),
                "aliases": [str(a) for a in (r.get("aliases") or []) if str(a).strip()],
                "status": str(r.get("status") or "agreed").strip().lower(),
                "evidence": evidence_by_node.get(nid, []),
            }
        )

    edge_rows = (
        await session.execute(
            text(
                """
                SELECT edge_uuid, src_node, dst_node, type, kind, scope, aspects
                FROM edges
                WHERE project_uuid = :p
                ORDER BY type, src_node, dst_node
                """
            ),
            {"p": p_str},
        )
    ).mappings().all()
    edges = [
        {
            "edge_uuid": str(r["edge_uuid"]),
            "src_node": str(r["src_node"]),
            "dst_node": str(r["dst_node"]),
            "type": str(r["type"]),
            "kind": str(r["kind"]) if r.get("kind") else None,
            "scope": str(r["scope"]) if r.get("scope") else None,
            "aspects": [str(a) for a in (r.get("aspects") or []) if str(a).strip()],
        }
        for r in edge_rows
    ]

    doc_rows = (
        await session.execute(
            text(
                """
                SELECT doc_uuid, filename, doc_kind, page_count, description, created_at
                FROM documents
                WHERE project_uuid = :p
                  AND deleted_at IS NULL
                  AND status = 'ready'
                ORDER BY created_at DESC
                """
            ),
            {"p": p_str},
        )
    ).mappings().all()
    documents = [
        {
            "doc_uuid": str(r["doc_uuid"]),
            "filename": str(r.get("filename") or "document"),
            "doc_kind": str(r.get("doc_kind") or "other"),
            "page_count": int(r["page_count"]) if r.get("page_count") is not None else None,
            "description": str(r.get("description") or ""),
        }
        for r in doc_rows
    ]

    diagrams: list[dict[str, Any]] = []
    try:
        diag_rows = (
            await session.execute(
                text(
                    """
                    SELECT d.filename, c.page_start, c.payload, c.text
                    FROM chunks c
                    JOIN documents d ON d.project_uuid = c.project_uuid AND d.doc_uuid = c.doc_uuid
                    WHERE c.project_uuid = :p
                      AND d.deleted_at IS NULL
                      AND d.status = 'ready'
                      AND c.kind = 'image'
                    ORDER BY d.filename, c.ordinal
                    LIMIT 40
                    """
                ),
                {"p": p_str},
            )
        ).mappings().all()
        for r in diag_rows:
            payload = r.get("payload") or {}
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except ValueError:
                    payload = {}
            mermaid = str(payload.get("mermaid") or "").strip() if isinstance(payload, dict) else ""
            desc = str(payload.get("description") or r.get("text") or "").strip() if isinstance(payload, dict) else str(r.get("text") or "").strip()
            if mermaid or desc:
                diagrams.append(
                    {
                        "filename": str(r.get("filename") or "image"),
                        "page_start": int(r["page_start"]) if r.get("page_start") is not None else None,
                        "description": desc,
                        "mermaid": mermaid,
                    }
                )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping diagram chunk collection for project %s: %s", p_str, exc)

    art_rows = (
        await session.execute(
            text(
                """
                SELECT a.artifact_uuid, a.type, a.title, a.status, a.current_version, av.content
                FROM artifacts a
                JOIN artifact_versions av
                  ON av.artifact_uuid = a.artifact_uuid AND av.version = a.current_version
                WHERE a.project_uuid = :p AND a.deleted_at IS NULL
                ORDER BY a.updated_at DESC
                """
            ),
            {"p": p_str},
        )
    ).mappings().all()
    artifacts = [
        {
            "artifact_uuid": str(r["artifact_uuid"]),
            "type": str(r.get("type") or "other"),
            "title": str(r.get("title") or "Untitled Artifact"),
            "status": str(r.get("status") or "draft"),
            "version": int(r.get("current_version") or 1),
            "content": str(r.get("content") or ""),
        }
        for r in art_rows
    ]

    research_reports: list[dict[str, Any]] = []
    if include_research:
        run_rows = (
            await session.execute(
                text(
                    """
                    SELECT r.run_uuid, r.question, r.report, r.model_set, r.mode, r.finished_at
                    FROM research_runs r
                    JOIN conversations c ON c.convo_uuid = r.convo_uuid
                    WHERE r.project_uuid = :p
                      AND r.status = 'completed'
                      AND r.report IS NOT NULL
                      AND c.deleted_at IS NULL
                      AND c.visibility = 'shared'
                    ORDER BY r.finished_at DESC NULLS LAST, r.updated_at DESC
                    LIMIT 20
                    """
                ),
                {"p": p_str},
            )
        ).mappings().all()
        for r in run_rows:
            raw_report = r.get("report")
            if isinstance(raw_report, str):
                try:
                    raw_report = json.loads(raw_report)
                except ValueError:
                    raw_report = None
            if not isinstance(raw_report, dict):
                continue
            run_payload = {
                "run_uuid": str(r["run_uuid"]),
                "question": str(r.get("question") or ""),
                "model_set": r.get("model_set"),
                "mode": r.get("mode"),
                "report": raw_report,
            }
            try:
                title, md = build_research_report_markdown(
                    run_payload, variant="clean", include_references=True
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("Skipping research report %s in vault export: %s", r.get("run_uuid"), exc)
                continue
            research_reports.append(
                {
                    "run_uuid": str(r["run_uuid"]),
                    "title": title,
                    "markdown": md,
                }
            )

    shared_conversations: list[dict[str, Any]] = []
    if include_conversations:
        convo_rows = (
            await session.execute(
                text(
                    """
                    SELECT convo_uuid, title, summary, compacted_through_created_at
                    FROM conversations
                    WHERE project_uuid = :p
                      AND deleted_at IS NULL
                      AND visibility = 'shared'
                    ORDER BY updated_at DESC
                    LIMIT 20
                    """
                ),
                {"p": p_str},
            )
        ).mappings().all()
        for c in convo_rows:
            cid = str(c["convo_uuid"])
            summary = str(c.get("summary") or "").strip()
            msg_limit = 20 if summary else 40
            msg_rows = (
                await session.execute(
                    text(
                        """
                        SELECT type, content, created_at
                        FROM messages
                        WHERE convo_uuid = :c
                          AND status = 'answered'
                          AND content IS NOT NULL
                        ORDER BY created_at DESC, CASE WHEN type = 'ai' THEN 0 ELSE 1 END ASC
                        LIMIT :lim
                        """
                    ),
                    {"c": cid, "lim": msg_limit},
                )
            ).mappings().all()
            recent_turns = [
                {"type": str(m["type"]), "content": str(m["content"])}
                for m in reversed(msg_rows)
                if str(m.get("content") or "").strip()
            ]
            if summary or recent_turns:
                shared_conversations.append(
                    {
                        "convo_uuid": cid,
                        "title": str(c.get("title") or "Shared Conversation"),
                        "summary": summary,
                        "recent_turns": recent_turns,
                    }
                )

    canvas_session: dict[str, Any] | None = None
    try:
        cs_row = (
            await session.execute(
                text(
                    """
                    SELECT session_uuid, phase, state_json
                    FROM canvas_sessions
                    WHERE project_uuid = :p
                    LIMIT 1
                    """
                ),
                {"p": p_str},
            )
        ).mappings().first()
        if cs_row is not None:
            raw_state = cs_row.get("state_json") or {}
            if isinstance(raw_state, str):
                try:
                    raw_state = json.loads(raw_state)
                except ValueError:
                    raw_state = {}
            if isinstance(raw_state, dict) and raw_state:
                canvas_session = {
                    "session_uuid": str(cs_row["session_uuid"]),
                    "phase": str(cs_row.get("phase") or "inception"),
                    "state": raw_state,
                }
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping canvas_sessions collection for project %s: %s", p_str, exc)

    canvas_boards: list[dict[str, Any]] = []
    try:
        board_rows = (
            await session.execute(
                text(
                    """
                    SELECT board_uuid, phase, title, diagram_kind, semantic_index_json, scene_json
                    FROM canvas_boards
                    WHERE project_uuid = :p
                    ORDER BY phase ASC, ordinal ASC, created_at ASC
                    LIMIT 40
                    """
                ),
                {"p": p_str},
            )
        ).mappings().all()
        for r in board_rows:
            sem = r.get("semantic_index_json") or {}
            if isinstance(sem, str):
                try:
                    sem = json.loads(sem)
                except ValueError:
                    sem = {}
            scene = r.get("scene_json") or {}
            if isinstance(scene, str):
                try:
                    scene = json.loads(scene)
                except ValueError:
                    scene = {}
            frames_list = list(sem.get("frames") or []) if isinstance(sem, dict) else []
            nodes_list = list(sem.get("nodes") or []) if isinstance(sem, dict) else []
            edges_list = list(sem.get("edges") or []) if isinstance(sem, dict) else []
            direction = str(sem.get("direction") or "LR") if isinstance(sem, dict) else "LR"
            mermaid = str(sem.get("mermaid") or "").strip() if isinstance(sem, dict) else ""
            if not mermaid and nodes_list and isinstance(sem, dict):
                mermaid = semantic_index_to_mermaid(sem)
            elements_list = list(scene.get("elements") or []) if isinstance(scene, dict) else []
            if nodes_list or mermaid or elements_list:
                canvas_boards.append(
                    {
                        "board_uuid": str(r["board_uuid"]),
                        "phase": str(r.get("phase") or "inception"),
                        "title": str(r.get("title") or "Discovery Board"),
                        "diagram_kind": str(r.get("diagram_kind") or "flowchart"),
                        "direction": direction,
                        "frames": frames_list,
                        "nodes": nodes_list,
                        "edges": edges_list,
                        "mermaid": mermaid,
                        "element_count": len(elements_list),
                    }
                )
    except Exception as exc:  # noqa: BLE001
        logger.debug("Skipping canvas_boards collection for project %s: %s", p_str, exc)

    return VaultProjectState(
        project_uuid=p_str,
        name=str(proj.get("name") or "Project"),
        description=str(proj.get("description") or ""),
        summary_md=str(proj.get("summary_md") or ""),
        nodes=nodes,
        edges=edges,
        documents=documents,
        diagrams=diagrams,
        artifacts=artifacts,
        research_reports=research_reports,
        shared_conversations=shared_conversations,
        canvas_boards=canvas_boards,
        canvas_session=canvas_session,
    )


async def analyze_vault_graph(project_uuid: str, state: VaultProjectState) -> dict[str, Any]:
    """Run architecture lint and structural importance safely (never fails the export)."""
    if not state.nodes:
        return {"lint": {"total_findings": 0, "findings": []}, "structure": {"top_hubs": [], "clusters": []}}

    lint_res: dict[str, Any] = {"total_findings": 0, "findings": []}
    struct_res: dict[str, Any] = {"top_hubs": [], "clusters": []}
    try:
        lint_res = await graph_analytics.architecture_lint(project_uuid=str(project_uuid))
    except Exception as exc:  # noqa: BLE001
        logger.debug("Vault export architecture_lint skipped: %s", exc)
    try:
        struct_res = await graph_analytics.structural_importance(project_uuid=str(project_uuid), top_k=12)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Vault export structural_importance skipped: %s", exc)
    return {"lint": lint_res, "structure": struct_res}


def _mermaid_node_id(short_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", short_id)


def _mermaid_label(text_val: str) -> str:
    clean = re.sub(r'["`\[\](){}<>|]', " ", text_val)
    clean = " ".join(clean.split())
    return clean[:48] if clean else "Node"


def build_what_layer_mermaid(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> str:
    """Build a deterministic Mermaid `flowchart LR` diagram of What-layer components and edges."""
    what_nodes = [n for n in nodes if str(n.get("layer") or "") == "What"][:MAX_MERMAID_NODES]
    if not what_nodes:
        return ""
    included = {str(n["short_id"]): n for n in what_nodes}
    lines = ["flowchart LR"]
    for sid, n in included.items():
        mid = _mermaid_node_id(sid)
        lbl = f"{sid}: {_mermaid_label(str(n.get('name') or sid))}"
        ntype = str(n.get("type") or "")
        if ntype == "DataStore":
            lines.append(f'    {mid}[("{lbl}")]')
        elif ntype == "ExternalEntity":
            lines.append(f'    {mid}(["{lbl}"])')
        elif ntype == "Runtime":
            lines.append(f'    {mid}[["{lbl}"]]')
        else:
            lines.append(f'    {mid}["{lbl}"]')

    edge_count = 0
    for e in edges:
        src = str(e.get("src_short_id") or "")
        dst = str(e.get("dst_short_id") or "")
        if src in included and dst in included:
            etype = str(e.get("type") or "RELATES")
            lines.append(f"    {_mermaid_node_id(src)} -->|{etype}| {_mermaid_node_id(dst)}")
            edge_count += 1
            if edge_count >= MAX_MERMAID_EDGES:
                break
    return "\n".join(lines)


def _assign_short_ids(nodes: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Assign stable short IDs (DEC-01, MOD-01, ...) ordered by (status_rank, name.lower(), node_uuid)."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for node in nodes:
        ntype = str(node.get("type") or "")
        if ntype not in NODE_TYPE_SPECS:
            continue
        grouped.setdefault(ntype, []).append(node)

    enriched: list[dict[str, Any]] = []
    by_uuid: dict[str, dict[str, Any]] = {}
    for ntype, spec in NODE_TYPE_SPECS.items():
        items = grouped.get(ntype, [])
        items.sort(
            key=lambda n: (
                STATUS_ORDER.get(str(n.get("status") or "agreed").lower(), 99),
                str(n.get("name") or "").lower(),
                str(n.get("node_uuid") or ""),
            )
        )
        for idx, item in enumerate(items, start=1):
            short_id = f"{spec.prefix}-{idx:02d}"
            heading_text = f"{short_id} — {scrub_secrets(str(item.get('name') or 'Untitled'))}"
            record = {
                **item,
                "short_id": short_id,
                "layer": spec.layer,
                "vault_path": spec.rel_path,
                "anchor": _anchor_slug(heading_text),
                "heading_text": heading_text,
            }
            enriched.append(record)
            by_uuid[str(item["node_uuid"])] = record
    return enriched, by_uuid


def _render_node_section(
    node: dict[str, Any],
    *,
    outgoing: list[tuple[dict[str, Any], dict[str, Any]]],
    incoming: list[tuple[dict[str, Any], dict[str, Any]]],
) -> str:
    lines: list[str] = [f"### {node['heading_text']}", ""]
    lines.append(f"- **Status:** `{node.get('status') or 'agreed'}`")
    aliases = node.get("aliases") or []
    if aliases:
        lines.append(f"- **Aliases:** {', '.join(scrub_secrets(str(a)) for a in aliases[:8])}")
    summary = _truncate(node.get("summary"), MAX_NODE_SUMMARY_CHARS)
    if summary:
        lines.append(f"- **Summary:** {summary}")
    body_text = _truncate(node.get("text"), MAX_NODE_TEXT_CHARS)
    if body_text and body_text != summary:
        lines.extend(["", body_text])

    if outgoing or incoming:
        lines.extend(["", "**Relationships:**"])
        for edge, target in outgoing:
            extra = ""
            if edge.get("scope"):
                extra = f" (scope: {edge['scope']}" + (f", aspects: {', '.join(edge['aspects'])}" if edge.get("aspects") else "") + ")"
            link = _rel_link(node["vault_path"], target["vault_path"], target["anchor"])
            lines.append(f"- `{edge['type']}`{extra} -> [{target['short_id']} {scrub_secrets(target['name'])}]({link})")
        for edge, source in incoming:
            link = _rel_link(node["vault_path"], source["vault_path"], source["anchor"])
            lines.append(f"- <- `{edge['type']}` from [{source['short_id']} {scrub_secrets(source['name'])}]({link})")

    ev_list = list(node.get("evidence") or [])[:MAX_EVIDENCE_ITEMS]
    if ev_list:
        lines.extend(["", "**Evidence:**"])
        for ev in ev_list:
            src_label = scrub_secrets(str(ev.get("filename") or ev.get("ref") or ev.get("kind") or "Source"))
            ref = scrub_secrets(str(ev.get("ref") or ""))
            excerpt = _truncate(ev.get("excerpt"), MAX_EVIDENCE_EXCERPT_CHARS)
            loc = f"{src_label} ({ref})" if (ev.get("filename") and ref and ref != src_label) else src_label
            if excerpt:
                lines.append(f'- `{loc}`: "{excerpt}"')
            else:
                lines.append(f"- `{loc}`")
    return "\n".join(lines)


def _render_deterministic_agents_md(
    state: VaultProjectState,
    *,
    stats: dict[str, Any],
    file_paths: list[str],
    has_brief: bool,
) -> str:
    proj_name = scrub_secrets(state.name)
    proj_desc = _truncate(state.description, 500)
    reading_order = []
    if has_brief:
        reading_order.append("1. `IMPLEMENTATION_BRIEF.md` — Executive architecture overview, invariants, blockers, and build checklist.")
    if "PROJECT_SUMMARY.md" in file_paths:
        reading_order.append(f"{len(reading_order) + 1}. `PROJECT_SUMMARY.md` — High-level project executive summary and current scope.")
    if "canvas/discovery-dossier.md" in file_paths:
        reading_order.append(f"{len(reading_order) + 1}. `canvas/discovery-dossier.md` — Discovery Canvas vision, personas, user stories, constraints, open gaps, and adopted tradeoff cards.")
    reading_order.extend(
        [
            f"{len(reading_order) + 1}. `INDEX.md` — File inventory, item counts, and quick status summary.",
            f"{len(reading_order) + 2}. `graph/summary.md` and `graph/lint.md` — Component topology, Mermaid architecture diagram, and active drift/blockers.",
            f"{len(reading_order) + 3}. `graph/why/` — Read active `decisions.md`, `requirements.md`, `constraints.md`, and open `questions.md` before changing architecture.",
            f"{len(reading_order) + 4}. `graph/what/` — Read `modules.md`, `data-stores.md`, `data-objects.md`, `runtimes.md`, and `external-entities.md` to map component boundaries.",
            f"{len(reading_order) + 5}. `artifacts/` and `sources/manifest.md` — Inspect ADRs, PRDs, architecture plans, and extracted diagrams (`sources/diagrams.md`).",
        ]
    )

    lines = [
        _frontmatter(
            {
                "schema": VAULT_SCHEMA_VERSION,
                "kind": "agents_guide",
                "project": proj_name,
                "ai_synthesized": False,
            }
        ),
        "",
        f"# AGENTS.md — {proj_name}",
        "",
        (
            "This folder is a compressed, machine-readable **CosmoGraph Project State Vault** (`kc.vault.v1`). "
            "Follow progressive disclosure: do not ingest every file at once—start with the orientation files below and follow relative links on demand."
        ),
        "",
    ]
    if proj_desc:
        lines.extend(["## Project Overview", "", proj_desc, ""])

    lines.extend(
        [
            "## Snapshot Metrics",
            "",
            f"- **Graph nodes:** {stats['node_count']} | **Relationships:** {stats['edge_count']} | **Lint findings:** {stats['lint_issue_count']}",
            f"- **Documents:** {stats['document_count']} | **Artifacts:** {stats['artifact_count']} | **Research reports:** {stats['research_count']} | **Shared conversations:** {stats['conversation_count']}",
            "",
            "## Recommended Reading Order",
            "",
            *reading_order,
            "",
            "## Status Semantics (Read Carefully Before Implementing)",
            "",
            "- `agreed` — Active team invariant. Preserve unless explicitly instructed to change it.",
            "- `open` — Unresolved question or pending decision. Do not guess silently; surface it or propose a resolution.",
            "- `deferred` — Intentionally postponed out of current scope.",
            "- `superseded` / `rejected` — Historical context only (placed under `## Historical`). **Do not implement**; follow the `SUPERSEDES` / `REJECTED_FOR` link to the active choice.",
            "",
            "## Key Vault Files",
            "",
            *[f"- `{p}`" for p in sorted(file_paths)],
            "",
        ]
    )
    return "\n".join(lines)


def build_index_markdown(
    state: VaultProjectState,
    *,
    files: dict[str, str],
    stats: dict[str, Any],
    node_counts_by_type: dict[str, int],
    exported_at: str,
) -> str:
    proj_name = scrub_secrets(state.name)
    lines = [
        _frontmatter(
            {
                "schema": VAULT_SCHEMA_VERSION,
                "kind": "index",
                "project": proj_name,
                "exported_at": exported_at,
                "file_count": len(files) + 1,
            }
        ),
        "",
        f"# Vault Index — {proj_name}",
        "",
        "## Knowledge Graph Coverage",
        "",
        "| Category | Layer | Count | File |",
        "| --- | --- | ---: | --- |",
    ]
    for ntype, spec in NODE_TYPE_SPECS.items():
        cnt = node_counts_by_type.get(ntype, 0)
        file_col = f"[{spec.rel_path}]({spec.rel_path})" if spec.rel_path in files else "*(none)*"
        lines.append(f"| {spec.plural_title} | {spec.layer} | {cnt} | {file_col} |")

    canvas_paths = [p for p in sorted(files.keys()) if p.startswith("canvas/")]
    if canvas_paths:
        lines.extend(["", "## Discovery Canvas Blueprints", ""])
        for cpath in canvas_paths:
            lines.append(f"- [{cpath}]({cpath})")

    lines.extend(
        [
            "",
            "## Vault File Inventory",
            "",
            "| Path | Bytes | Approx Tokens |",
            "| --- | ---: | ---: |",
        ]
    )
    for path in sorted(files.keys()):
        raw_bytes = len(files[path].encode("utf-8"))
        approx_tok = max(1, raw_bytes // 4)
        lines.append(f"| [{path}]({path}) | {raw_bytes:,} | ~{approx_tok:,} |")

    lines.extend(
        [
            "",
            f"*Exported `{exported_at}` · {stats['node_count']} nodes · {stats['edge_count']} edges · {stats['artifact_count']} artifacts.*",
            "",
        ]
    )
    return "\n".join(lines)


def _unique_slug_path(folder: str, title: str, used: set[str]) -> str:
    base = slugify(title)
    candidate = f"{folder}/{base}.md"
    idx = 2
    while candidate in used:
        candidate = f"{folder}/{base}-{idx}.md"
        idx += 1
    used.add(candidate)
    return candidate


def _render_canvas_dossier_md(state: VaultProjectState, proj_name: str) -> str | None:
    """Render `canvas/discovery-dossier.md` from `canvas_sessions.state_json` when present."""
    cs = state.canvas_session
    if not isinstance(cs, dict):
        return None
    raw_state = cs.get("state")
    if not isinstance(raw_state, dict):
        return None

    phase = str(cs.get("phase") or "inception")
    raw_dossier = raw_state.get("dossier")
    dossier: dict[str, Any] = raw_dossier if isinstance(raw_dossier, dict) else {}
    features = [f for f in (raw_state.get("features") or []) if isinstance(f, dict)]
    cards = [c for c in (raw_state.get("cards") or []) if isinstance(c, dict)]

    orig_prompt = scrub_secrets(str(dossier.get("original_user_prompt") or "").strip())
    vision = scrub_secrets(str(dossier.get("vision") or "").strip())
    skeleton = scrub_secrets(str(dossier.get("walking_skeleton_summary") or "").strip())
    personas = [p for p in (dossier.get("personas") or []) if isinstance(p, dict)]
    stories = [s for s in (dossier.get("stories") or []) if isinstance(s, dict)]
    raw_dimensions = dossier.get("dimensions")
    dimensions: dict[str, Any] = raw_dimensions if isinstance(raw_dimensions, dict) else {}
    raw_constraints = [scrub_secrets(str(c).strip()) for c in (dossier.get("constraints_notes") or []) if str(c).strip()]
    # Deduplicate constraints while preserving order
    constraints: list[str] = list(dict.fromkeys(raw_constraints))
    open_gaps = [g for g in (dossier.get("open_gaps") or []) if isinstance(g, dict)]
    pivots = [p for p in (dossier.get("pivots") or []) if isinstance(p, dict)]

    has_dim_progress = any(str(v).lower() not in ("", "unknown") for v in dimensions.values())
    meaningful_cards = [
        c for c in cards
        if c.get("kind") in ("tradeoff", "analogy", "inspiration")
        or (c.get("kind") == "phase_transition" and (c.get("summary") or c.get("highlights")))
    ]
    if not any([orig_prompt, vision, skeleton, personas, stories, features, constraints, open_gaps, pivots, has_dim_progress, meaningful_cards]):
        return None

    lines: list[str] = [
        _frontmatter(
            {
                "schema": VAULT_SCHEMA_VERSION,
                "kind": "canvas_dossier",
                "project": proj_name,
                "phase": phase,
            }
        ),
        "",
        f"# Discovery Dossier — {proj_name}",
        "",
    ]

    if vision:
        lines.extend(["## Product Vision", "", vision, ""])
    if orig_prompt and orig_prompt != vision:
        lines.extend(["## Original Problem Statement", "", orig_prompt, ""])
    if skeleton:
        lines.extend(["## Walking Skeleton Flow", "", skeleton, ""])

    if has_dim_progress:
        lines.extend(
            [
                "## Discovery Readiness",
                "",
                "| Dimension | Status |",
                "| --- | --- |",
            ]
        )
        for dim_k, dim_v in dimensions.items():
            label = str(dim_k).replace("_", " ").title()
            lines.append(f"| {label} | `{scrub_secrets(str(dim_v))}` |")
        lines.append("")

    if personas:
        lines.extend(["## Target Personas", ""])
        for p in personas:
            pname = scrub_secrets(str(p.get("name") or p.get("id") or "User"))
            goal = scrub_secrets(str(p.get("goal") or "").strip())
            pain = scrub_secrets(str(p.get("pain_point") or "").strip())
            lines.append(f"### {pname}")
            if goal:
                lines.append(f"- **Goal:** {goal}")
            if pain:
                lines.append(f"- **Pain point:** {pain}")
            lines.append("")

    # Combine stories + any extra features not already listed by story id/title
    seen_story_keys: set[str] = set()
    if stories or features:
        lines.extend(["## User Stories & MVP Scope", ""])
        for st in stories:
            sid = str(st.get("id") or "").strip()
            title = scrub_secrets(str(st.get("title") or sid or "Story"))
            seen_story_keys.add(sid.lower())
            seen_story_keys.add(title.lower())
            epic = scrub_secrets(str(st.get("epic") or "Core"))
            prio = scrub_secrets(str(st.get("priority") or "mvp_now"))
            status = scrub_secrets(str(st.get("status") or "open"))
            desc = scrub_secrets(str(st.get("description") or "").strip())
            acs = [scrub_secrets(str(a).strip()) for a in (st.get("acceptance_criteria") or []) if str(a).strip()]
            lines.append(f"### {title}")
            lines.append(f"- **Epic:** {epic} | **Priority:** `{prio}` | **Status:** `{status}`")
            if desc:
                lines.append(f"- **Description:** {desc}")
            if acs:
                lines.append("- **Acceptance criteria:**")
                for ac in acs:
                    lines.append(f"  - {ac}")
            lines.append("")

        for feat in features:
            fid = str(feat.get("id") or "").strip()
            ftitle = scrub_secrets(str(feat.get("title") or fid or "Feature"))
            if fid.lower() in seen_story_keys or ftitle.lower() in seen_story_keys:
                continue
            fstatus = scrub_secrets(str(feat.get("status") or "open"))
            fdesc = scrub_secrets(str(feat.get("description") or "").strip())
            lines.append(f"- **{ftitle}** (`{fstatus}`)" + (f" — {fdesc}" if fdesc else ""))
        lines.append("")

    if constraints:
        lines.extend(["## Agreed Constraints & Architecture Notes", ""])
        for c in constraints:
            lines.append(f"- {c}")
        lines.append("")

    if open_gaps:
        lines.extend(["## Open Discovery Gaps", ""])
        for g in open_gaps:
            q_intent = scrub_secrets(str(g.get("question_intent") or "").strip())
            if not q_intent:
                continue
            dim = scrub_secrets(str(g.get("dimension") or "").replace("_", " "))
            prio = scrub_secrets(str(g.get("priority") or "medium"))
            rat = scrub_secrets(str(g.get("rationale") or "").strip())
            meta = f"[{prio.upper()}]" + (f" ({dim})" if dim else "")
            lines.append(f"- **{meta}** {q_intent}" + (f" — {rat}" if rat else ""))
        lines.append("")

    if meaningful_cards:
        lines.extend(["## Tradeoffs, Decisions & Inspiration Cards", ""])
        for card in meaningful_cards:
            ctitle = scrub_secrets(str(card.get("title") or "Decision Card"))
            ckind = scrub_secrets(str(card.get("kind") or "card"))
            cstatus = scrub_secrets(str(card.get("status") or "proposed"))
            csum = scrub_secrets(str(card.get("summary") or "").strip())
            chosen = str(card.get("chosen_option_id") or "").strip()
            lines.append(f"### {ctitle} (`{ckind}` · `{cstatus}`)")
            if csum:
                lines.append(csum)
            highlights = [scrub_secrets(str(h).strip()) for h in (card.get("highlights") or []) if str(h).strip()]
            for h in highlights:
                lines.append(f"- {h}")
            for opt in (card.get("tradeoff_options") or []):
                if not isinstance(opt, dict):
                    continue
                oid = str(opt.get("id") or "")
                oname = scrub_secrets(str(opt.get("name") or oid or "Option"))
                tags: list[str] = []
                if chosen and oid == chosen:
                    tags.append("CHOSEN")
                if opt.get("recommended"):
                    tags.append("recommended")
                if opt.get("cost_tier"):
                    tags.append(scrub_secrets(str(opt["cost_tier"])))
                tag_str = f" ({', '.join(tags)})" if tags else ""
                pros = "; ".join(scrub_secrets(str(x)) for x in (opt.get("pros") or []) if str(x).strip())
                cons = "; ".join(scrub_secrets(str(x)) for x in (opt.get("cons") or []) if str(x).strip())
                detail_parts = []
                if pros:
                    detail_parts.append(f"Pros: {pros}")
                if cons:
                    detail_parts.append(f"Cons: {cons}")
                lines.append(f"- **{oname}**{tag_str}" + (f" — {' | '.join(detail_parts)}" if detail_parts else ""))
            for opt in (card.get("analogy_options") or []):
                if not isinstance(opt, dict):
                    continue
                oid = str(opt.get("id") or "")
                oname = scrub_secrets(str(opt.get("name") or opt.get("title") or oid or "Option"))
                odesc = scrub_secrets(str(opt.get("description") or opt.get("summary") or "").strip())
                chosen_tag = " (CHOSEN)" if (chosen and oid == chosen) else ""
                lines.append(f"- **{oname}**{chosen_tag}" + (f" — {odesc}" if odesc else ""))
            lines.append("")

    if pivots:
        lines.extend(["## Direction Pivots", ""])
        for pv in pivots:
            psum = scrub_secrets(str(pv.get("summary") or "").strip())
            if psum:
                lines.append(f"- {psum}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_deterministic_vault(
    state: VaultProjectState,
    analytics: dict[str, Any],
    *,
    include_ai_synthesis: bool = False,
    include_research: bool = True,
    include_conversations: bool = False,
) -> tuple[dict[str, str], dict[str, Any]]:
    """Render the complete deterministic Markdown Vault + `vault.json` manifest in memory."""
    exported_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    proj_name = scrub_secrets(state.name)
    proj_desc = scrub_secrets(state.description)

    enriched_nodes, by_uuid = _assign_short_ids(state.nodes)
    outgoing_map: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {n["node_uuid"]: [] for n in enriched_nodes}
    incoming_map: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = {n["node_uuid"]: [] for n in enriched_nodes}
    manifest_edges: list[dict[str, Any]] = []

    for e in state.edges:
        src = by_uuid.get(str(e.get("src_node") or ""))
        dst = by_uuid.get(str(e.get("dst_node") or ""))
        if not src or not dst:
            continue
        outgoing_map[src["node_uuid"]].append((e, dst))
        incoming_map[dst["node_uuid"]].append((e, src))
        manifest_edges.append(
            {
                "src_short_id": src["short_id"],
                "dst_short_id": dst["short_id"],
                "type": e["type"],
                "kind": e.get("kind"),
                "scope": e.get("scope"),
                "aspects": list(e.get("aspects") or []),
            }
        )

    files: dict[str, str] = {}
    node_counts_by_type: dict[str, int] = {}
    by_type: dict[str, list[dict[str, Any]]] = {}
    for n in enriched_nodes:
        by_type.setdefault(n["type"], []).append(n)

    # 1. graph/why/*.md and graph/what/*.md (omit empty categories)
    for ntype, spec in NODE_TYPE_SPECS.items():
        items = by_type.get(ntype, [])
        node_counts_by_type[ntype] = len(items)
        if not items:
            continue
        header = _frontmatter(
            {
                "schema": VAULT_SCHEMA_VERSION,
                "kind": "graph_nodes",
                "layer": spec.layer,
                "node_type": ntype,
                "count": len(items),
                "project": proj_name,
            }
        )
        parts = [header, "", f"# {spec.plural_title}", ""]
        if spec.layer == "Why":
            active = [n for n in items if str(n.get("status") or "agreed") not in HISTORICAL_STATUSES]
            historical = [n for n in items if str(n.get("status") or "agreed") in HISTORICAL_STATUSES]
            parts.extend(["## Active", ""])
            if active:
                for n in active:
                    parts.append(_render_node_section(n, outgoing=outgoing_map[n["node_uuid"]], incoming=incoming_map[n["node_uuid"]]))
                    parts.append("")
            else:
                parts.extend(["*No active items.*", ""])
            if historical:
                parts.extend(["## Historical (Superseded / Rejected)", ""])
                for n in historical:
                    parts.append(_render_node_section(n, outgoing=outgoing_map[n["node_uuid"]], incoming=incoming_map[n["node_uuid"]]))
                    parts.append("")
        else:
            for n in items:
                parts.append(_render_node_section(n, outgoing=outgoing_map[n["node_uuid"]], incoming=incoming_map[n["node_uuid"]]))
                parts.append("")
        files[spec.rel_path] = "\n".join(parts).strip() + "\n"

    # 2. graph/summary.md (hubs, clusters, What-layer Mermaid diagram)
    struct = dict(analytics.get("structure") or {})
    top_hubs = list(struct.get("top_nodes") or struct.get("top_hubs") or [])
    mermaid_src = build_what_layer_mermaid(enriched_nodes, manifest_edges)
    summary_lines = [
        _frontmatter({"schema": VAULT_SCHEMA_VERSION, "kind": "graph_summary", "project": proj_name}),
        "",
        f"# Graph Topology Summary — {proj_name}",
        "",
        f"- **Total nodes:** {len(enriched_nodes)}",
        f"- **Total relationships:** {len(manifest_edges)}",
        "",
    ]
    if mermaid_src:
        summary_lines.extend(["## System Structure (What Layer)", "", "```mermaid", mermaid_src, "```", ""])
    if top_hubs:
        summary_lines.extend(["## Structural Hubs (PageRank)", ""])
        for hub in top_hubs[:10]:
            h_node = by_uuid.get(str(hub.get("node_uuid") or ""))
            nested_node = hub.get("node") if isinstance(hub.get("node"), dict) else {}
            fallback_name = nested_node.get("name") or hub.get("name") or "Node"
            label = f"{h_node['short_id']} {scrub_secrets(h_node['name'])}" if h_node else scrub_secrets(str(fallback_name))
            score = hub.get("pagerank")
            score_str = f" (`pagerank={score:.3f}`)" if isinstance(score, (int, float)) else ""
            summary_lines.append(f"- **{label}**{score_str}")
        summary_lines.append("")
    files["graph/summary.md"] = "\n".join(summary_lines).strip() + "\n"

    # 3. graph/lint.md
    lint = dict(analytics.get("lint") or {})
    findings = list(lint.get("issues") or lint.get("findings") or [])
    lint_lines = [
        _frontmatter(
            {
                "schema": VAULT_SCHEMA_VERSION,
                "kind": "architecture_lint",
                "project": proj_name,
                "finding_count": len(findings),
            }
        ),
        "",
        f"# Architecture Lint Findings — {proj_name}",
        "",
    ]
    if not findings:
        lint_lines.append("No active architectural drift findings detected.")
    else:
        for idx, item in enumerate(findings, start=1):
            rule = scrub_secrets(str(item.get("rule") or "drift"))
            sev = scrub_secrets(str(item.get("severity") or "medium"))
            msg = scrub_secrets(
                str(item.get("detail") or item.get("summary") or item.get("message") or json.dumps(item, default=str))
            )
            lint_lines.append(f"{idx}. **[{sev.upper()}] `{rule}`** — {msg}")
    files["graph/lint.md"] = "\n".join(lint_lines).strip() + "\n"

    # 4. sources/manifest.md and sources/diagrams.md
    manifest_lines = [
        _frontmatter(
            {
                "schema": VAULT_SCHEMA_VERSION,
                "kind": "sources_manifest",
                "project": proj_name,
                "document_count": len(state.documents),
            }
        ),
        "",
        f"# Source Documents Manifest — {proj_name}",
        "",
    ]
    if not state.documents:
        manifest_lines.append("*No ready source documents indexed.*")
    else:
        manifest_lines.extend(["| Filename | Kind | Pages | Summary |", "| --- | --- | ---: | --- |"])
        for d in state.documents:
            fname = scrub_secrets(str(d.get("filename") or "document")).replace("|", "\\|")
            dkind = scrub_secrets(str(d.get("doc_kind") or "other")).replace("|", "\\|")
            pages = str(d["page_count"]) if d.get("page_count") else "—"
            desc = _truncate(d.get("description"), 600).replace("|", "\\|").replace("\n", " ")
            manifest_lines.append(f"| `{fname}` | {dkind} | {pages} | {desc or '—'} |")
    files["sources/manifest.md"] = "\n".join(manifest_lines).strip() + "\n"

    if state.summary_md and state.summary_md.strip():
        summary_body = scrub_secrets(state.summary_md.strip())
        files["PROJECT_SUMMARY.md"] = (
            _frontmatter(
                {
                    "schema": VAULT_SCHEMA_VERSION,
                    "kind": "project_summary",
                    "project": proj_name,
                }
            )
            + f"\n\n# Project Summary — {proj_name}\n\n{summary_body}\n"
        )

    if state.diagrams:
        diag_lines = [
            _frontmatter(
                {
                    "schema": VAULT_SCHEMA_VERSION,
                    "kind": "source_diagrams",
                    "project": proj_name,
                    "diagram_count": len(state.diagrams),
                }
            ),
            "",
            f"# Extracted Diagrams & Figures — {proj_name}",
            "",
        ]
        for idx, diag in enumerate(state.diagrams, start=1):
            fname = scrub_secrets(str(diag.get("filename") or "source"))
            page_str = f" (p. {diag['page_start']})" if diag.get("page_start") else ""
            diag_lines.append(f"## Figure {idx}: `{fname}`{page_str}")
            diag_lines.append("")
            desc = _truncate(diag.get("description"), 2_000)
            if desc:
                diag_lines.extend([desc, ""])
            mermaid = scrub_secrets(str(diag.get("mermaid") or "").strip())
            if mermaid:
                diag_lines.extend(["```mermaid", mermaid, "```", ""])
        files["sources/diagrams.md"] = "\n".join(diag_lines).strip() + "\n"

    # 5. artifacts/*.md
    used_paths: set[str] = set()
    manifest_artifacts: list[dict[str, Any]] = []
    for art in state.artifacts:
        title = scrub_secrets(str(art.get("title") or "Artifact"))
        atype = str(art.get("type") or "other")
        astatus = "final" if str(art.get("status") or "draft") == "final" else "draft"
        rel_path = _unique_slug_path("artifacts", title, used_paths)
        body = _truncate_doc(art.get("content"), MAX_ARTIFACT_CHARS)
        fm = _frontmatter(
            {
                "schema": VAULT_SCHEMA_VERSION,
                "kind": "artifact",
                "title": title,
                "type": atype,
                "status": astatus,
                "version": int(art.get("version") or 1),
            }
        )
        files[rel_path] = f"{fm}\n\n{body}\n"
        manifest_artifacts.append({"path": rel_path, "type": atype, "title": title, "status": astatus})

    # 6. Optional research/*.md
    for run in state.research_reports:
        title = scrub_secrets(str(run.get("title") or "Research Report"))
        rel_path = _unique_slug_path("research", title, used_paths)
        body = _truncate_doc(run.get("markdown"), MAX_RESEARCH_CHARS)
        fm = _frontmatter({"schema": VAULT_SCHEMA_VERSION, "kind": "research_report", "title": title})
        files[rel_path] = f"{fm}\n\n{body}\n"

    # 7. Optional conversations/*.md (shared only)
    for convo in state.shared_conversations:
        title = scrub_secrets(str(convo.get("title") or "Shared Conversation"))
        rel_path = _unique_slug_path("conversations", title, used_paths)
        c_lines = [
            _frontmatter(
                {
                    "schema": VAULT_SCHEMA_VERSION,
                    "kind": "shared_conversation",
                    "title": title,
                    "visibility": "shared",
                }
            ),
            "",
            f"# {title}",
            "",
        ]
        summary = scrub_secrets(str(convo.get("summary") or "").strip())
        if summary:
            c_lines.extend(["## Compacted Memory", "", summary, ""])
        turns = list(convo.get("recent_turns") or [])
        if turns:
            c_lines.extend(["## Recent Turns", ""])
            header_chars = sum(len(ln) + 1 for ln in c_lines)
            remaining_convo_chars = max(4_000, MAX_CONVO_FILE_CHARS - header_chars)
            rendered_turns: list[str] = []
            # Keep the most recent turns intact if a very long conversation exceeds the per-file budget.
            for t in reversed(turns):
                speaker = "User" if t.get("type") == "human" else "Assistant"
                turn_body = _truncate(t.get("content"), MAX_CONVO_TURN_CHARS)
                turn_block = f"### {speaker}\n\n{turn_body}\n"
                if rendered_turns and len(turn_block) > remaining_convo_chars:
                    break
                rendered_turns.append(turn_block)
                remaining_convo_chars -= len(turn_block)
            c_lines.extend(reversed(rendered_turns))
        files[rel_path] = "\n".join(c_lines).strip() + "\n"

    # 7b. Optional canvas/*.md (Discovery Canvas dossier & boards)
    dossier_md = _render_canvas_dossier_md(state, proj_name)
    if dossier_md:
        used_paths.add("canvas/discovery-dossier.md")
        files["canvas/discovery-dossier.md"] = dossier_md

    rendered_canvas_count = 0
    for board in state.canvas_boards:
        b_title = scrub_secrets(str(board.get("title") or "Discovery Board"))
        b_phase = str(board.get("phase") or "inception")
        b_kind = str(board.get("diagram_kind") or "flowchart")
        rel_path = _unique_slug_path("canvas", f"{b_phase}-{b_title}", used_paths)
        b_frames = [f for f in (board.get("frames") or []) if isinstance(f, dict)]
        b_nodes = [bn for bn in (board.get("nodes") or []) if isinstance(bn, dict)]
        b_edges = [be for be in (board.get("edges") or []) if isinstance(be, dict)]
        b_mermaid = scrub_secrets(str(board.get("mermaid") or "").strip())
        if not b_mermaid and b_nodes:
            b_mermaid = scrub_secrets(
                semantic_index_to_mermaid(
                    {
                        "direction": str(board.get("direction") or "LR"),
                        "frames": b_frames,
                        "nodes": b_nodes,
                        "edges": b_edges,
                    }
                ).strip()
            )
        if not b_nodes and not b_mermaid and not int(board.get("element_count") or 0):
            continue
        rendered_canvas_count += 1
        b_lines = [
            _frontmatter(
                {
                    "schema": VAULT_SCHEMA_VERSION,
                    "kind": "canvas_board",
                    "phase": b_phase,
                    "diagram_kind": b_kind,
                    "title": b_title,
                    "board_uuid": str(board.get("board_uuid") or ""),
                }
            ),
            "",
            f"# {b_title} ({b_phase.replace('_', ' ').title()} · {b_kind})",
            "",
        ]
        if b_mermaid:
            b_lines.extend(["## Diagram", "", "```mermaid", b_mermaid, "```", ""])
        if b_nodes:
            b_lines.extend(["## Elements", ""])
            frame_labels = {
                str(f.get("id")): scrub_secrets(str(f.get("label") or f.get("id") or "Group"))
                for f in b_frames
                if f.get("id")
            }
            if frame_labels:
                grouped_nodes: dict[str, list[dict[str, Any]]] = {}
                ungrouped_nodes: list[dict[str, Any]] = []
                for bn in b_nodes[:200]:
                    gid = str(bn.get("group_id") or "").strip()
                    if gid and gid in frame_labels:
                        grouped_nodes.setdefault(gid, []).append(bn)
                    else:
                        ungrouped_nodes.append(bn)
                for f in b_frames:
                    fid = str(f.get("id") or "")
                    group_items = grouped_nodes.get(fid, [])
                    if not group_items:
                        continue
                    b_lines.extend([f"### {frame_labels[fid]}", ""])
                    for bn in group_items:
                        lbl = scrub_secrets(str(bn.get("label") or bn.get("id") or "Item"))
                        nkind = scrub_secrets(str(bn.get("kind") or "process"))
                        desc = _truncate(bn.get("description"), 1_000)
                        b_lines.append(f"- **{lbl}** (`{nkind}`)" + (f" — {desc}" if desc else ""))
                    b_lines.append("")
                if ungrouped_nodes:
                    b_lines.extend(["### Other Elements", ""])
                    for bn in ungrouped_nodes:
                        lbl = scrub_secrets(str(bn.get("label") or bn.get("id") or "Item"))
                        nkind = scrub_secrets(str(bn.get("kind") or "process"))
                        desc = _truncate(bn.get("description"), 1_000)
                        b_lines.append(f"- **{lbl}** (`{nkind}`)" + (f" — {desc}" if desc else ""))
                    b_lines.append("")
            else:
                for bn in b_nodes[:200]:
                    lbl = scrub_secrets(str(bn.get("label") or bn.get("id") or "Item"))
                    nkind = scrub_secrets(str(bn.get("kind") or "process"))
                    desc = _truncate(bn.get("description"), 1_000)
                    b_lines.append(f"- **{lbl}** (`{nkind}`)" + (f" — {desc}" if desc else ""))
                b_lines.append("")
        if b_edges:
            node_labels = {str(bn.get("id")): scrub_secrets(str(bn.get("label") or bn.get("id"))) for bn in b_nodes}
            b_lines.extend(["## Flows & Relationships", ""])
            for be in b_edges[:300]:
                s_lbl = node_labels.get(str(be.get("source") or ""), str(be.get("source") or ""))
                t_lbl = node_labels.get(str(be.get("target") or ""), str(be.get("target") or ""))
                e_lbl = scrub_secrets(str(be.get("label") or "").strip())
                rel_txt = f" — *{e_lbl}*" if e_lbl else ""
                b_lines.append(f"- {s_lbl} -> {t_lbl}{rel_txt}")
            b_lines.append("")
        files[rel_path] = "\n".join(b_lines).strip() + "\n"

    stats: dict[str, Any] = {
        "node_count": len(enriched_nodes),
        "edge_count": len(manifest_edges),
        "lint_issue_count": len(findings),
        "document_count": len(state.documents),
        "diagram_count": len(state.diagrams),
        "artifact_count": len(manifest_artifacts),
        "research_count": len(state.research_reports),
        "conversation_count": len(state.shared_conversations),
        "canvas_board_count": rendered_canvas_count,
    }

    # 8. Deterministic AGENTS.md, INDEX.md, and vault.json
    prelim_paths = sorted([*files.keys(), "AGENTS.md", "INDEX.md", "vault.json"])
    files["AGENTS.md"] = _render_deterministic_agents_md(
        state, stats=stats, file_paths=prelim_paths, has_brief=False
    )
    files["INDEX.md"] = build_index_markdown(
        state,
        files={**files, "vault.json": "{}"},
        stats=stats,
        node_counts_by_type=node_counts_by_type,
        exported_at=exported_at,
    )

    manifest_nodes = [
        {
            "short_id": n["short_id"],
            "node_uuid": n["node_uuid"],
            "type": n["type"],
            "layer": n["layer"],
            "role": n["role"],
            "name": scrub_secrets(n["name"]),
            "status": n["status"],
            "summary": _truncate(n.get("summary"), MAX_NODE_SUMMARY_CHARS),
            "text": _truncate(n.get("text"), MAX_NODE_TEXT_CHARS),
            "aliases": [scrub_secrets(a) for a in (n.get("aliases") or [])],
            "evidence": [
                {
                    "kind": ev.get("kind") or "chunk",
                    "ref": scrub_secrets(str(ev.get("ref") or "")),
                    "filename": scrub_secrets(str(ev["filename"])) if ev.get("filename") else None,
                    "excerpt": _truncate(ev.get("excerpt"), MAX_EVIDENCE_EXCERPT_CHARS) if ev.get("excerpt") else None,
                }
                for ev in (n.get("evidence") or [])[:MAX_EVIDENCE_ITEMS]
            ],
        }
        for n in enriched_nodes
    ]

    file_records = [
        {"path": p, "kind": _file_kind(p), "bytes": len(c.encode("utf-8"))}
        for p, c in sorted(files.items())
    ]
    stats["file_count"] = len(files) + 1  # including vault.json

    manifest_obj = {
        "schema": VAULT_SCHEMA_VERSION,
        "exported_at": exported_at,
        "project": {
            "project_uuid": state.project_uuid,
            "name": proj_name,
            "description": proj_desc,
        },
        "options": {
            "include_ai_synthesis": include_ai_synthesis,
            "include_research": include_research,
            "include_conversations": include_conversations,
        },
        "ai_synthesized": {
            "implementation_brief": False,
            "custom_agents_md": False,
            "model": None,
        },
        "stats": stats,
        "files": file_records,
        "nodes": manifest_nodes,
        "edges": manifest_edges,
        "artifacts": manifest_artifacts,
    }
    files["vault.json"] = json.dumps(manifest_obj, indent=2, ensure_ascii=False) + "\n"
    # Refresh INDEX.md with exact vault.json byte count, then sync vault.json's INDEX.md entry
    files["INDEX.md"] = build_index_markdown(
        state,
        files={k: v for k, v in files.items() if k != "INDEX.md"},
        stats=stats,
        node_counts_by_type=node_counts_by_type,
        exported_at=exported_at,
    )
    manifest_obj["files"] = [
        {"path": p, "kind": _file_kind(p), "bytes": len(c.encode("utf-8"))}
        for p, c in sorted(files.items())
        if p != "vault.json"
    ]
    files["vault.json"] = json.dumps(manifest_obj, indent=2, ensure_ascii=False) + "\n"
    stats["file_count"] = len(files)
    return files, {
        **stats,
        "exported_at": exported_at,
        "node_counts_by_type": node_counts_by_type,
    }


def _file_kind(rel_path: str) -> str:
    if rel_path == "AGENTS.md":
        return "agents_guide"
    if rel_path == "INDEX.md":
        return "index"
    if rel_path == "IMPLEMENTATION_BRIEF.md":
        return "implementation_brief"
    if rel_path == "PROJECT_SUMMARY.md":
        return "project_summary"
    if rel_path == "vault.json":
        return "manifest"
    if rel_path.startswith("graph/why/"):
        return "graph_why"
    if rel_path.startswith("graph/what/"):
        return "graph_what"
    if rel_path.startswith("graph/"):
        return "graph_meta"
    if rel_path.startswith("sources/"):
        return "sources"
    if rel_path.startswith("artifacts/"):
        return "artifact"
    if rel_path.startswith("research/"):
        return "research"
    if rel_path.startswith("conversations/"):
        return "conversation"
    if rel_path.startswith("canvas/"):
        return "canvas"
    return "markdown"


def package_vault_zip(root_folder: str, files: dict[str, str]) -> bytes:
    """Create a clean, deterministic UTF-8 ZIP archive under `root_folder/`."""
    clean_root = slugify(root_folder, max_len=64)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel_path in sorted(files.keys()):
            norm = posixpath.normpath(rel_path.replace("\\", "/")).lstrip("/")
            if norm.startswith(".."):
                continue
            info = zipfile.ZipInfo(f"{clean_root}/{norm}", date_time=(2026, 12, 17, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, files[rel_path].encode("utf-8"))
    return buf.getvalue()


MAX_BRIEF_CONTEXT_CHARS = 48_000
MAX_AGENTS_CONTEXT_CHARS = 28_000
VAULT_LLM_CALL_TIMEOUT_SECONDS = 120.0
VAULT_LLM_MAX_OUTPUT_TOKENS = 16_384
VAULT_LLM_MAX_CONTINUATIONS = 2

_TRUNCATED_FINISH_REASONS = frozenset({"length", "max_tokens", "max_output_tokens", "model_length"})
_FRONTMATTER_STRIP_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n*", re.DOTALL)
_OUTER_FENCE_RE = re.compile(r"\A```(?:markdown|md)?\r?\n(.*?)\r?\n```\Z", re.DOTALL | re.IGNORECASE)

_BRIEF_SYSTEM_PROMPT = """\
You are a senior principal software architect writing `IMPLEMENTATION_BRIEF.md` for a Markdown Project State Vault (`kc.vault.v1`).
A coding agent will read this file FIRST to understand the project and implement it.

Ground every statement strictly in the provided vault snapshot (never invent components, libraries, or decisions). Cite graph nodes using exact short IDs (e.g., `DEC-01`, `REQ-02`, `MOD-01`, `Q-01`) and relative Markdown links to existing vault files. Distinguish agreed invariants from open questions/risks/lint findings, and warn against implementing `superseded` or `rejected` items. Omit secrets, tokens, raw UUIDs, YAML frontmatter, and outer code fences. Output ONLY the six sections below — never echo these instructions — and write concisely so all six sections finish cleanly through the final checklist item:

1. `# Implementation Brief — <Project Name>`
2. `## Executive Overview` (1-2 concise paragraphs)
3. `## System Architecture & Key Components` (`What`-layer modules, data stores, runtimes, external entities, and primary flows)
4. `## Agreed Invariants & Constraints` (non-negotiable decisions, discovery dossier constraints, and requirements with short IDs)
5. `## Open Questions, Risks & Lint Findings` (open gaps, blockers, or architectural lint issues)
6. `## Phased Implementation Checklist` (concrete, ordered `- [ ]` tasks pointing to exact vault files)
"""

_AGENTS_SYSTEM_PROMPT = """\
You are writing a custom, project-tailored `AGENTS.md` operating manual for the root of a Markdown Project State Vault (`kc.vault.v1`).
Coding agents (Claude Code, Cursor, Antigravity, Codex) will read `AGENTS.md` first to navigate the vault efficiently.

Tailor every section specifically to this project's domain, stack, architecture, and actual file tree. Reference ONLY file paths present in the Vault File Inventory. Omit secrets, tokens, raw UUIDs, YAML frontmatter, and outer code fences. Output ONLY the six sections below — never echo these instructions — and keep every section tight and complete:

1. `# AGENTS.md — <Project Name>`
2. `## What This Project Is` (3-5 sentence domain & architecture summary)
3. `## Progressive-Disclosure Reading Order` (exact ordered paths tailored to this vault, starting with `IMPLEMENTATION_BRIEF.md` if present, then `PROJECT_SUMMARY.md` / `canvas/discovery-dossier.md` if present, `INDEX.md`, active `graph/why/`, `graph/what/`, and key `artifacts/`)
4. `## Non-Negotiable Rules & Pitfalls` (top agreed decisions, constraints, and superseded items NOT to resurrect)
5. `## Status Semantics` (`agreed`, `open`, `deferred`, `superseded`, `rejected`, `resolved`)
6. `## Directory Map` (concise guide to the directories present in this vault)
"""


def _append_section_within_budget(
    chunks: list[str],
    remaining: int,
    title: str,
    body: str,
    *,
    max_section_chars: int | None = None,
) -> int:
    if remaining <= 200 or not body.strip():
        return remaining
    header = f"\n\n=== {title} ===\n"
    allowed = remaining - len(header)
    if max_section_chars is not None:
        allowed = min(allowed, max_section_chars)
    if allowed <= 80:
        return remaining
    snippet = body.strip()
    if len(snippet) > allowed:
        cutoff = max(1, allowed - 32)
        piece = snippet[:cutoff]
        nl = piece.rfind("\n")
        if nl >= int(cutoff * 0.65):
            piece = piece[:nl]
        snippet = piece.rstrip() + "\n[...truncated for budget...]"
    chunks.append(header + snippet)
    return remaining - len(header) - len(snippet)


def _build_brief_synthesis_context(files: dict[str, str], state: VaultProjectState) -> str:
    chunks: list[str] = [
        f"Project: {scrub_secrets(state.name)}",
        f"\nDescription: {_truncate(state.description, 1_000) or '(none)'}",
    ]
    remaining = MAX_BRIEF_CONTEXT_CHARS - sum(len(c) for c in chunks)
    priority_specs: list[tuple[str, int]] = [
        ("INDEX.md", 4_000),
        ("PROJECT_SUMMARY.md", 4_000),
        ("canvas/discovery-dossier.md", 8_000),
        ("graph/summary.md", 4_500),
        ("graph/lint.md", 3_000),
        ("graph/why/decisions.md", 4_500),
        ("graph/why/requirements.md", 4_500),
        ("graph/why/constraints.md", 4_000),
        ("graph/why/questions.md", 3_500),
        ("graph/why/assumptions.md", 3_000),
        ("graph/why/alternatives.md", 3_000),
        ("graph/what/modules.md", 6_500),
        ("graph/what/data-stores.md", 4_000),
        ("graph/what/data-objects.md", 4_000),
        ("graph/what/runtimes.md", 3_500),
        ("graph/what/external-entities.md", 3_500),
        ("sources/manifest.md", 3_000),
        ("sources/diagrams.md", 3_000),
    ]
    included: set[str] = set()
    for path, section_cap in priority_specs:
        if path in files:
            remaining = _append_section_within_budget(
                chunks, remaining, path, files[path], max_section_chars=section_cap
            )
            included.add(path)

    for path in sorted(files.keys()):
        if path in included:
            continue
        if path.startswith(("canvas/", "artifacts/", "research/", "conversations/")):
            cap = 4_500 if path.startswith(("artifacts/", "research/")) else 4_000
            remaining = _append_section_within_budget(
                chunks, remaining, path, files[path], max_section_chars=cap
            )
            if remaining <= 400:
                break
    return "".join(chunks)


def _build_agents_synthesis_context(
    files: dict[str, str],
    state: VaultProjectState,
    brief_md: str | None,
) -> str:
    inventory = "\n".join(f"- {p} ({len(c.encode('utf-8'))} bytes)" for p, c in sorted(files.items()))
    chunks: list[str] = [
        f"Project: {scrub_secrets(state.name)}",
        f"\nDescription: {_truncate(state.description, 1_000) or '(none)'}",
        f"\n\n=== ACTUAL VAULT FILE INVENTORY ===\n{inventory}",
    ]
    remaining = MAX_AGENTS_CONTEXT_CHARS - sum(len(c) for c in chunks)
    if brief_md:
        remaining = _append_section_within_budget(
            chunks, remaining, "IMPLEMENTATION_BRIEF.md", brief_md, max_section_chars=12_000
        )
    agents_specs: list[tuple[str, int]] = [
        ("PROJECT_SUMMARY.md", 2_500),
        ("canvas/discovery-dossier.md", 4_000),
        ("INDEX.md", 3_000),
        ("graph/summary.md", 3_000),
        ("graph/lint.md", 2_000),
        ("graph/why/decisions.md", 3_000),
        ("graph/what/modules.md", 3_500),
    ]
    for path, section_cap in agents_specs:
        if path in files:
            remaining = _append_section_within_budget(
                chunks, remaining, path, files[path], max_section_chars=section_cap
            )
    return "".join(chunks)


def _response_finish_reason(msg: Any) -> str:
    for attr in ("response_metadata", "additional_kwargs"):
        meta = getattr(msg, attr, None)
        if not isinstance(meta, dict):
            continue
        for key in ("finish_reason", "stop_reason"):
            val = meta.get(key)
            if val:
                return str(val).strip().lower()
    return ""


def _is_truncated_response(msg: Any) -> bool:
    return _response_finish_reason(msg) in _TRUNCATED_FINISH_REASONS


def _clean_synthesized_markdown(raw: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL)
    cleaned = re.sub(r"<think>.*$", "", cleaned, flags=re.DOTALL)
    cleaned = scrub_secrets(cleaned.strip())
    fence_match = _OUTER_FENCE_RE.match(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    cleaned = _FRONTMATTER_STRIP_RE.sub("", cleaned, count=1).strip()
    return cleaned


def _stitch_continuation(existing: str, addition: str) -> str:
    """Seamlessly join a continuation chunk while stripping any short repeated overlap."""
    if not existing:
        return addition
    if not addition:
        return existing
    max_overlap = min(len(existing), len(addition), 160)
    for k in range(max_overlap, 11, -1):
        if existing.endswith(addition[:k]):
            return existing + addition[k:]
    return existing + addition


async def _invoke_complete_markdown(
    chat_model: BaseChatModel,
    *,
    system_prompt: str,
    user_context: str,
    meter_standalone: bool,
    check_cancel: Callable[[], Awaitable[None]] | None = None,
    on_initial_done: Callable[[], None] | None = None,
) -> tuple[str, bool]:
    """Invoke the chat model and automatically continue if output is cut off at token limit."""
    messages: list[BaseMessage] = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_context),
    ]
    msg = await asyncio.wait_for(
        ainvoke_metered(
            chat_model,
            messages,
            session=None,
            meter_standalone=meter_standalone,
        ),
        timeout=VAULT_LLM_CALL_TIMEOUT_SECONDS,
    )
    if on_initial_done is not None:
        on_initial_done()

    accumulated = scrub_secrets(message_text(msg))
    truncated = _is_truncated_response(msg)

    for _round in range(VAULT_LLM_MAX_CONTINUATIONS):
        if not truncated or not accumulated.strip():
            break
        if check_cancel:
            await check_cancel()
        cont_messages: list[BaseMessage] = [
            *messages,
            AIMessage(content=accumulated),
            HumanMessage(
                content=(
                    "Your previous response was cut off by the output token limit. "
                    "Continue directly from the exact point where you stopped without repeating any "
                    "prior text or headings, and finish all remaining sections completely."
                )
            ),
        ]
        try:
            cont_msg = await asyncio.wait_for(
                ainvoke_metered(
                    chat_model,
                    cont_messages,
                    session=None,
                    meter_standalone=meter_standalone,
                ),
                timeout=VAULT_LLM_CALL_TIMEOUT_SECONDS,
            )
        except (asyncio.CancelledError, JobCancelledError, AppShutdownError):
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vault synthesis continuation failed: %s", scrub_secrets(str(exc)))
            break

        addition = scrub_secrets(message_text(cont_msg))
        if not addition.strip():
            break
        accumulated = _stitch_continuation(accumulated, addition)
        truncated = _is_truncated_response(cont_msg)

    return _clean_synthesized_markdown(accumulated), truncated


async def synthesize_ai_vault_files(
    vault_files: dict[str, str],
    state: VaultProjectState,
    analytics: dict[str, Any],
    *,
    session: AsyncSession | None,
    user_uuid: str,
    mode: Literal["managed", "byok"] = "managed",
    model: BaseChatModel | str | None = None,
    byok_api_key: str | None = None,
    base_url: str | None = None,
    on_stage: Callable[[str], Awaitable[None]] | None = None,
    check_cancel: Callable[[], Awaitable[None]] | None = None,
) -> tuple[dict[str, str], dict[str, Any], list[str]]:
    """Run 2 grounded LLM passes to produce `IMPLEMENTATION_BRIEF.md` and a project-tailored `AGENTS.md`.

    Automatically continues if a model hits its output token limit (`finish_reason='length'`),
    gracefully falls back to the deterministic vault on transient LLM errors (with explicit warnings),
    and preserves quota refunds on cancellation or shutdown.
    """
    assert_not_shutdown_sync()
    updated = dict(vault_files)
    warnings: list[str] = []

    if isinstance(model, BaseChatModel):
        chat_model = model
        resolved_model = str(getattr(model, "model_name", None) or getattr(model, "model", None) or settings.chat_model)
    else:
        chat_model, resolved_model = chat_model_for_request(
            mode=mode,
            model=model,
            byok_api_key=byok_api_key,
            base_url=base_url,
            tier="light",
            max_output_tokens=VAULT_LLM_MAX_OUTPUT_TOKENS,
            reasoning=False,
        )

    quota_event_uuids: list[str] = []
    if mode == "managed" and session is not None:
        # Reserve 2 llm_call units up front and commit to release row locks before LLM I/O.
        for _ in range(2):
            ev_id = await check_and_consume_quota(
                session,
                user_uuid=str(user_uuid),
                project_uuid=str(state.project_uuid),
                kind="llm_call",
                amount=1,
            )
            if ev_id:
                quota_event_uuids.append(ev_id)
        if hasattr(session, "commit"):
            await session.commit()

    async def _refund_remaining() -> None:
        if session is None or not quota_event_uuids:
            return
        while quota_event_uuids:
            ev_id = quota_event_uuids.pop()
            try:
                await refund_usage_event(session, ev_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Vault synthesis quota refund failed: %s", scrub_secrets(str(exc)))
        if hasattr(session, "commit"):
            try:
                await session.commit()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Vault synthesis quota refund commit skipped: %s", scrub_secrets(str(exc)))

    def _consume_reserved_slot() -> None:
        if quota_event_uuids:
            quota_event_uuids.pop(0)

    brief_ok = False
    agents_ok = False
    brief_md: str | None = None

    try:
        if check_cancel:
            await check_cancel()

        # Pass 1: Synthesize IMPLEMENTATION_BRIEF.md
        if on_stage:
            await on_stage("synthesizing_brief")
        brief_ctx = _build_brief_synthesis_context(updated, state)
        try:
            raw_brief, brief_truncated = await _invoke_complete_markdown(
                chat_model,
                system_prompt=_BRIEF_SYSTEM_PROMPT,
                user_context=brief_ctx,
                meter_standalone=(mode == "managed" and session is None),
                check_cancel=check_cancel,
                on_initial_done=_consume_reserved_slot,
            )
            if raw_brief:
                fm = _frontmatter(
                    {
                        "schema": VAULT_SCHEMA_VERSION,
                        "kind": "implementation_brief",
                        "project": scrub_secrets(state.name),
                        "ai_synthesized": True,
                        "model": resolved_model,
                    }
                )
                brief_md = f"{fm}\n\n{raw_brief}\n"
                updated["IMPLEMENTATION_BRIEF.md"] = brief_md
                brief_ok = True
                if brief_truncated:
                    warnings.append(
                        "IMPLEMENTATION_BRIEF.md reached the model output token limit even after continuation; verify the final checklist section."
                    )
            else:
                warnings.append("AI model returned an empty implementation brief; omitted IMPLEMENTATION_BRIEF.md.")
        except (asyncio.CancelledError, JobCancelledError, AppShutdownError):
            raise
        except TimeoutError:
            logger.warning("Vault IMPLEMENTATION_BRIEF synthesis timed out after %.0fs", VAULT_LLM_CALL_TIMEOUT_SECONDS)
            warnings.append(
                f"IMPLEMENTATION_BRIEF.md synthesis timed out after {int(VAULT_LLM_CALL_TIMEOUT_SECONDS)}s; deterministic vault files are intact."
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vault IMPLEMENTATION_BRIEF synthesis failed: %s", scrub_secrets(str(exc)))
            warnings.append(
                f"Could not synthesize IMPLEMENTATION_BRIEF.md ({scrub_secrets(str(exc))[:140]}); deterministic vault files are intact."
            )

        if check_cancel:
            await check_cancel()

        # Pass 2: Synthesize project-tailored AGENTS.md
        if on_stage:
            await on_stage("synthesizing_agents_md")
        agents_ctx = _build_agents_synthesis_context(updated, state, brief_md)
        try:
            raw_agents, agents_truncated = await _invoke_complete_markdown(
                chat_model,
                system_prompt=_AGENTS_SYSTEM_PROMPT,
                user_context=agents_ctx,
                meter_standalone=(mode == "managed" and session is None),
                check_cancel=check_cancel,
                on_initial_done=_consume_reserved_slot,
            )
            if raw_agents:
                fm = _frontmatter(
                    {
                        "schema": VAULT_SCHEMA_VERSION,
                        "kind": "agents_guide",
                        "project": scrub_secrets(state.name),
                        "ai_synthesized": True,
                        "model": resolved_model,
                    }
                )
                updated["AGENTS.md"] = f"{fm}\n\n{raw_agents}\n"
                agents_ok = True
                if agents_truncated:
                    warnings.append(
                        "AGENTS.md reached the model output token limit even after continuation; deterministic graph and vault files remain complete."
                    )
            else:
                warnings.append("AI model returned an empty AGENTS.md; kept deterministic AGENTS.md template.")
        except (asyncio.CancelledError, JobCancelledError, AppShutdownError):
            raise
        except TimeoutError:
            logger.warning("Vault custom AGENTS.md synthesis timed out after %.0fs", VAULT_LLM_CALL_TIMEOUT_SECONDS)
            warnings.append(
                f"Custom AGENTS.md synthesis timed out after {int(VAULT_LLM_CALL_TIMEOUT_SECONDS)}s; kept deterministic AGENTS.md template."
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vault custom AGENTS.md synthesis failed: %s", scrub_secrets(str(exc)))
            warnings.append(
                f"Could not generate custom AGENTS.md ({scrub_secrets(str(exc))[:140]}); kept deterministic AGENTS.md template."
            )
    except (asyncio.CancelledError, JobCancelledError, AppShutdownError):
        await _refund_remaining()
        raise

    # Refund any unconsumed quota units if an LLM call threw before consuming.
    await _refund_remaining()

    ai_meta = {
        "implementation_brief": brief_ok,
        "custom_agents_md": agents_ok,
        "model": resolved_model if (brief_ok or agents_ok) else None,
    }

    # Refresh INDEX.md and vault.json together so byte counts and file lists stay synchronized.
    try:
        manifest_obj = json.loads(updated["vault.json"])
    except Exception:  # noqa: BLE001
        manifest_obj = {}
    if isinstance(manifest_obj, dict):
        manifest_obj["ai_synthesized"] = ai_meta
        stats_obj = dict(manifest_obj.get("stats") or {})
        stats_obj["file_count"] = len(updated)
        manifest_obj["stats"] = stats_obj
        node_counts = {
            ntype: sum(1 for n in (manifest_obj.get("nodes") or []) if n.get("type") == ntype)
            for ntype in NODE_TYPE_SPECS
        }
        exported_at = str(manifest_obj.get("exported_at") or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        index_stats = {
            "node_count": stats_obj.get("node_count", len(state.nodes)),
            "edge_count": stats_obj.get("edge_count", len(state.edges)),
            "artifact_count": stats_obj.get("artifact_count", len(state.artifacts)),
        }
        # Two-pass sync stabilizes exact byte counts between INDEX.md and vault.json.
        for _ in range(2):
            updated["INDEX.md"] = build_index_markdown(
                state,
                files={k: v for k, v in updated.items() if k != "INDEX.md"},
                stats=index_stats,
                node_counts_by_type=node_counts,
                exported_at=exported_at,
            )
            manifest_obj["files"] = [
                {"path": p, "kind": _file_kind(p), "bytes": len(c.encode("utf-8"))}
                for p, c in sorted(updated.items())
                if p != "vault.json"
            ]
            updated["vault.json"] = json.dumps(manifest_obj, indent=2, ensure_ascii=False) + "\n"
        updated["INDEX.md"] = build_index_markdown(
            state,
            files={k: v for k, v in updated.items() if k != "INDEX.md"},
            stats=index_stats,
            node_counts_by_type=node_counts,
            exported_at=exported_at,
        )
        manifest_obj["files"] = [
            {"path": p, "kind": _file_kind(p), "bytes": len(c.encode("utf-8"))}
            for p, c in sorted(updated.items())
            if p != "vault.json"
        ]
        updated["vault.json"] = json.dumps(manifest_obj, indent=2, ensure_ascii=False) + "\n"

    return updated, ai_meta, warnings
