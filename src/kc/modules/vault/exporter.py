"""Project State Vault exporter: DB collection, graph analytics, Markdown rendering, and ZIP packaging (`kc.vault.v1`)."""
from __future__ import annotations

import io
import json
import logging
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.llm import scrub_secrets
from src.kc.modules.exports.service import build_research_report_markdown
from src.kc.modules.graph import analytics as graph_analytics
from src.kc.modules.graph.gateway import NODE_TYPE_META
from src.kc.modules.vault.schema import (
    HISTORICAL_STATUSES,
    NODE_TYPE_SPECS,
    STATUS_ORDER,
    VAULT_SCHEMA_VERSION,
    slugify,
)

logger = logging.getLogger(__name__)

MAX_NODE_SUMMARY_CHARS = 400
MAX_NODE_TEXT_CHARS = 2_000
MAX_EVIDENCE_ITEMS = 3
MAX_EVIDENCE_EXCERPT_CHARS = 240
MAX_ARTIFACT_CHARS = 80_000
MAX_RESEARCH_CHARS = 80_000
MAX_CONVO_TURN_CHARS = 1_200
MAX_MERMAID_NODES = 40
MAX_MERMAID_EDGES = 60


@dataclass
class VaultProjectState:
    project_uuid: str
    name: str
    description: str = ""
    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    documents: list[dict[str, Any]] = field(default_factory=list)
    diagrams: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    research_reports: list[dict[str, Any]] = field(default_factory=list)
    shared_conversations: list[dict[str, Any]] = field(default_factory=list)


def _truncate(value: str | None, limit: int) -> str:
    cleaned = scrub_secrets((value or "").strip())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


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
                SELECT project_uuid, name, description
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
                    SELECT run_uuid, question, report, model_set, mode, finished_at
                    FROM research_runs
                    WHERE project_uuid = :p
                      AND status = 'completed'
                      AND report IS NOT NULL
                    ORDER BY finished_at DESC NULLS LAST, updated_at DESC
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
            except Exception:  # noqa: BLE001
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
            msg_limit = 8 if summary else 16
            msg_rows = (
                await session.execute(
                    text(
                        """
                        SELECT type, content, created_at
                        FROM messages
                        WHERE convo_uuid = :c
                          AND status = 'answered'
                          AND content IS NOT NULL
                        ORDER BY created_at DESC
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

    return VaultProjectState(
        project_uuid=p_str,
        name=str(proj.get("name") or "Project"),
        description=str(proj.get("description") or ""),
        nodes=nodes,
        edges=edges,
        documents=documents,
        diagrams=diagrams,
        artifacts=artifacts,
        research_reports=research_reports,
        shared_conversations=shared_conversations,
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
        "This folder is a compressed, machine-readable **CosmoGraph Project State Vault** (`kc.vault.v1`). "
        "Follow progressive disclosure: do not ingest every file at once—start with the orientation files below and follow relative links on demand.",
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
    top_hubs = list(struct.get("top_hubs") or [])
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
            label = f"{h_node['short_id']} {scrub_secrets(h_node['name'])}" if h_node else scrub_secrets(str(hub.get("name") or "Node"))
            score = hub.get("pagerank")
            score_str = f" (`pagerank={score:.3f}`)" if isinstance(score, (int, float)) else ""
            summary_lines.append(f"- **{label}**{score_str}")
        summary_lines.append("")
    files["graph/summary.md"] = "\n".join(summary_lines).strip() + "\n"

    # 3. graph/lint.md
    lint = dict(analytics.get("lint") or {})
    findings = list(lint.get("findings") or [])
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
            msg = scrub_secrets(str(item.get("summary") or item.get("message") or json.dumps(item, default=str)))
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
            desc = _truncate(d.get("description"), 240).replace("|", "\\|").replace("\n", " ")
            manifest_lines.append(f"| `{fname}` | {dkind} | {pages} | {desc or '—'} |")
    files["sources/manifest.md"] = "\n".join(manifest_lines).strip() + "\n"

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
            desc = _truncate(diag.get("description"), 600)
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
            for t in turns:
                speaker = "User" if t.get("type") == "human" else "Assistant"
                c_lines.append(f"### {speaker}")
                c_lines.append("")
                c_lines.append(_truncate(t.get("content"), MAX_CONVO_TURN_CHARS))
                c_lines.append("")
        files[rel_path] = "\n".join(c_lines).strip() + "\n"

    stats: dict[str, Any] = {
        "node_count": len(enriched_nodes),
        "edge_count": len(manifest_edges),
        "lint_issue_count": len(findings),
        "document_count": len(state.documents),
        "diagram_count": len(state.diagrams),
        "artifact_count": len(manifest_artifacts),
        "research_count": len(state.research_reports),
        "conversation_count": len(state.shared_conversations),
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
    # Refresh INDEX.md with exact vault.json byte count
    files["INDEX.md"] = build_index_markdown(
        state,
        files={k: v for k, v in files.items() if k != "INDEX.md"},
        stats=stats,
        node_counts_by_type=node_counts_by_type,
        exported_at=exported_at,
    )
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
