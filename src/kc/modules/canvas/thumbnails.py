"""Deterministic lightweight SVG mini-previews and starter templates for Discovery Canvas boards."""
from __future__ import annotations

from html import escape
from typing import Any

from src.kc.modules.canvas.schemas import CanvasPhase, DiagramKind

# Palette aligned with Knowledge Cartographer visual identity (restrained cyan, ice-blue, violet, slate)
_NODE_COLORS: dict[str, tuple[str, str]] = {
    "actor": ("#0ea5e9", "#e0f2fe"),      # cyan / ice-blue
    "process": ("#38bdf8", "#f0f9ff"),    # sky
    "module": ("#6366f1", "#eef2ff"),     # indigo-violet
    "decision": ("#8b5cf6", "#f5f3ff"),   # violet
    "store": ("#06b6d4", "#ecfeff"),      # cyan-teal
    "external": ("#64748b", "#f1f5f9"),   # slate
    "runtime": ("#4f46e5", "#eef2ff"),    # deep indigo
    "note": ("#94a3b8", "#f8fafc"),       # soft slate
}

BOARD_STARTER_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "blank": [
        {"title": "User Journey", "phase": "inception", "diagram_kind": "flowchart"},
    ],
    "product_starter": [
        {"title": "User Journey", "phase": "inception", "diagram_kind": "flowchart"},
        {"title": "Core Data Flow", "phase": "inception", "diagram_kind": "dfd"},
    ],
    "system_blueprint": [
        {"title": "System Architecture", "phase": "system_design", "diagram_kind": "architecture"},
        {"title": "Data Flow & Storage", "phase": "system_design", "diagram_kind": "dfd"},
        {"title": "Deployment Topology", "phase": "system_design", "diagram_kind": "deployment"},
    ],
}


def resolve_starter_template(template_id: str | None) -> list[dict[str, Any]]:
    key = (template_id or "blank").strip().lower()
    specs = BOARD_STARTER_TEMPLATES.get(key) or BOARD_STARTER_TEMPLATES["blank"]
    return [dict(item) for item in specs]


def _truncate_label(raw: str, max_len: int = 16) -> str:
    clean = " ".join((raw or "").split()).strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def render_board_thumbnail_svg(
    semantic_index: dict[str, Any] | None,
    *,
    diagram_kind: DiagramKind | str = "flowchart",
    title: str = "",
) -> str:
    """Render a compact, self-contained 320x180 SVG preview from `semantic_index_json` (no external assets)."""
    sem = semantic_index if isinstance(semantic_index, dict) else {}
    raw_nodes = [n for n in (sem.get("nodes") or []) if isinstance(n, dict)][:12]
    raw_edges = [e for e in (sem.get("edges") or []) if isinstance(e, dict)][:18]
    raw_frames = [f for f in (sem.get("frames") or []) if isinstance(f, dict)][:4]

    width, height = 320, 180
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        "<defs>",
        (
            '<pattern id="dg" width="14" height="14" patternUnits="userSpaceOnUse">'
            '<circle cx="1.5" cy="1.5" r="0.9" fill="#94a3b8" fill-opacity="0.28"/></pattern>'
        ),
        (
            '<marker id="arr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="5" markerHeight="5" orient="auto">'
            '<path d="M 0 1 L 7 4 L 0 7 z" fill="#64748b" fill-opacity="0.65"/></marker>'
        ),
        "</defs>",
        f'<rect width="{width}" height="{height}" rx="8" fill="#0f172a"/>',
        f'<rect width="{width}" height="{height}" rx="8" fill="url(#dg)"/>',
    ]

    if not raw_nodes:
        # Clean schematic placeholder tailored to diagram kind
        badge = escape(str(diagram_kind or "board").upper())
        subtitle = escape(_truncate_label(title or "Blank Canvas", 28))
        parts.extend(
            [
                '<rect x="34" y="42" width="70" height="34" rx="6" fill="#0ea5e9" fill-opacity="0.14" stroke="#38bdf8" stroke-opacity="0.55" stroke-width="1.2"/>',
                '<rect x="125" y="42" width="70" height="34" rx="6" fill="#6366f1" fill-opacity="0.14" stroke="#818cf8" stroke-opacity="0.55" stroke-width="1.2"/>',
                '<rect x="216" y="42" width="70" height="34" rx="6" fill="#06b6d4" fill-opacity="0.14" stroke="#22d3ee" stroke-opacity="0.55" stroke-width="1.2"/>',
                '<line x1="104" y1="59" x2="123" y2="59" stroke="#64748b" stroke-width="1.2" marker-end="url(#arr)"/>',
                '<line x1="195" y1="59" x2="214" y2="59" stroke="#64748b" stroke-width="1.2" marker-end="url(#arr)"/>',
                '<rect x="125" y="98" width="70" height="28" rx="6" fill="#8b5cf6" fill-opacity="0.12" stroke="#a78bfa" stroke-opacity="0.45" stroke-dasharray="3 2" stroke-width="1.1"/>',
                '<line x1="160" y1="76" x2="160" y2="96" stroke="#64748b" stroke-width="1.2" marker-end="url(#arr)"/>',
                f'<text x="160" y="148" text-anchor="middle" font-family="ui-sans-serif,system-ui,sans-serif" font-size="10" font-weight="600" fill="#cbd5e1">{subtitle}</text>',
                f'<text x="160" y="163" text-anchor="middle" font-family="ui-monospace,monospace" font-size="8.5" fill="#64748b">{badge} · READY TO SKETCH</text>',
                "</svg>",
            ]
        )
        return "".join(parts)

    # Group nodes into columns (by frame if frames exist, else 3 balanced columns)
    frame_ids = [str(f.get("id") or "") for f in raw_frames if f.get("id")]
    columns: list[tuple[str, list[dict[str, Any]]]] = []
    if frame_ids:
        frame_labels = {str(f.get("id") or ""): str(f.get("label") or "") for f in raw_frames}
        by_frame: dict[str, list[dict[str, Any]]] = {fid: [] for fid in frame_ids}
        unassigned: list[dict[str, Any]] = []
        for n in raw_nodes:
            gid = str(n.get("group_id") or "")
            if gid in by_frame:
                by_frame[gid].append(n)
            else:
                unassigned.append(n)
        for fid in frame_ids:
            if by_frame[fid]:
                columns.append((frame_labels.get(fid, ""), by_frame[fid]))
        if unassigned:
            columns.append(("", unassigned))
    else:
        col_count = min(3, max(1, (len(raw_nodes) + 2) // 3))
        per_col = (len(raw_nodes) + col_count - 1) // col_count
        for idx in range(0, len(raw_nodes), per_col):
            columns.append(("", raw_nodes[idx : idx + per_col]))

    col_count = max(1, len(columns))
    pad_x = 14
    gap_x = 12
    usable_w = width - 2 * pad_x - gap_x * (col_count - 1)
    col_w = usable_w / col_count

    node_centers: dict[str, tuple[float, float, float, float]] = {}

    for col_idx, (col_label, col_nodes) in enumerate(columns):
        cx = pad_x + col_idx * (col_w + gap_x)
        if col_label:
            parts.append(
                f'<rect x="{cx:.1f}" y="12" width="{col_w:.1f}" height="{height - 24}" rx="6" '
                'fill="#1e293b" fill-opacity="0.55" stroke="#334155" stroke-width="0.9"/>'
            )
            parts.append(
                f'<text x="{cx + 6:.1f}" y="24" font-family="ui-sans-serif,system-ui,sans-serif" '
                f'font-size="7.5" font-weight="600" fill="#94a3b8">{escape(_truncate_label(col_label, 14))}</text>'
            )
        top_y = 32.0 if col_label else 18.0
        avail_h = height - top_y - 16.0
        n_rows = max(1, len(col_nodes))
        box_h = min(28.0, max(18.0, (avail_h - (n_rows - 1) * 7.0) / n_rows))
        total_h = n_rows * box_h + (n_rows - 1) * 7.0
        start_y = top_y + max(0.0, (avail_h - total_h) / 2.0)
        box_w = max(36.0, col_w - 10.0)
        bx = cx + (col_w - box_w) / 2.0

        for r_idx, node in enumerate(col_nodes):
            by = start_y + r_idx * (box_h + 7.0)
            nid = str(node.get("id") or f"n{col_idx}_{r_idx}")
            node_centers[nid] = (bx + box_w / 2.0, by + box_h / 2.0, box_w, box_h)

    # Render edges underneath nodes
    for edge in raw_edges:
        src = node_centers.get(str(edge.get("source") or ""))
        dst = node_centers.get(str(edge.get("target") or ""))
        if not src or not dst:
            continue
        sx, sy, sw, _sh = src
        dx, dy, dw, _dh = dst
        if abs(dx - sx) > 12:
            x1 = sx + (sw / 2.0 if dx > sx else -sw / 2.0)
            x2 = dx + (-dw / 2.0 if dx > sx else dw / 2.0)
            y1, y2 = sy, dy
        else:
            x1, x2 = sx, dx
            y1 = sy + (10.0 if dy > sy else -10.0)
            y2 = dy + (-10.0 if dy > sy else 10.0)
        dash = ' stroke-dasharray="3 2"' if str(edge.get("style") or "") == "dashed" else ""
        parts.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="#94a3b8" stroke-opacity="0.55" stroke-width="1.1"{dash} marker-end="url(#arr)"/>'
        )

    # Render nodes on top
    for col_idx, (_col_label, col_nodes) in enumerate(columns):
        for r_idx, node in enumerate(col_nodes):
            nid = str(node.get("id") or f"n{col_idx}_{r_idx}")
            pos = node_centers.get(nid)
            if not pos:
                continue
            cx_n, cy_n, bw, bh = pos
            bx = cx_n - bw / 2.0
            by = cy_n - bh / 2.0
            n_kind = str(node.get("kind") or "process").lower()
            stroke, _ = _NODE_COLORS.get(n_kind, _NODE_COLORS["process"])
            label = escape(_truncate_label(str(node.get("label") or nid), 13))
            rx = "10" if n_kind in ("actor", "store") else ("3" if n_kind == "decision" else "5")
            parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="{rx}" '
                f'fill="{stroke}" fill-opacity="0.18" stroke="{stroke}" stroke-opacity="0.85" stroke-width="1.15"/>'
            )
            parts.append(
                f'<text x="{cx_n:.1f}" y="{cy_n + 2.8:.1f}" text-anchor="middle" '
                f'font-family="ui-sans-serif,system-ui,sans-serif" font-size="8" font-weight="500" '
                f'fill="#f1f5f9">{label}</text>'
            )

    parts.append("</svg>")
    return "".join(parts)


__all__ = [
    "BOARD_STARTER_TEMPLATES",
    "CanvasPhase",
    "DiagramKind",
    "render_board_thumbnail_svg",
    "resolve_starter_template",
]
