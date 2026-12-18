"""Hardened Project State Vault importer (`kc.vault.v1` round-trip & external Markdown vaults)."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import posixpath
import re
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.kc.core.config import settings
from src.kc.core.llm import scrub_secrets
from src.kc.core.models import chat_model_for_request
from src.kc.modules.artifacts.service import normalize_artifact_type
from src.kc.modules.graph.extractor import extract_and_sync_document_graph
from src.kc.modules.graph.gateway import (
    ALLOWED_STATUSES,
    NODE_TYPE_META,
    create_edge,
    create_or_merge_node,
)
from src.kc.modules.graph.read_tools import invalidate_allowed_nodes_cache
from src.kc.modules.graph.sync import sync_project_to_aura
from src.kc.modules.ingestion.embedder import EMBED_DIMS, embed_documents
from src.kc.modules.vault.schema import (
    MAX_VAULT_FILE_BYTES,
    MAX_VAULT_MD_FILES,
    MAX_VAULT_UNCOMPRESSED_BYTES,
    MAX_VAULT_ZIP_BYTES,
    NODE_TYPE_SPECS,
    VAULT_SCHEMA_VERSION,
    VaultManifestV1,
    VaultNodeRecord,
)

logger = logging.getLogger(__name__)

_PATH_TO_NODE_TYPE: dict[str, str] = {spec.rel_path: ntype for ntype, spec in NODE_TYPE_SPECS.items()}
_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n*", re.DOTALL)
_NODE_HEADING_RE = re.compile(r"^###\s+(?:([A-Z]{1,4}-\d+)\s*[—–-]\s*)?(.+?)\s*$")
_STATUS_LINE_RE = re.compile(r"^-\s+\*\*Status:\*\*\s*`?([a-zA-Z_-]+)`?", re.IGNORECASE)
_SUMMARY_LINE_RE = re.compile(r"^-\s+\*\*Summary:\*\*\s*(.+)$", re.IGNORECASE)
_MAX_CHUNK_CHARS = 1_200
_MAX_EXTERNAL_EXTRACT_DOCS = 12


class VaultArchiveError(ValueError):
    """Raised when an uploaded vault archive is corrupt, unsafe, or exceeds safety limits."""


@dataclass
class ParsedVaultArchive:
    vault_kind: Literal["kc_vault_v1", "markdown_vault"]
    manifest: VaultManifestV1 | None
    markdown_files: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _is_unsafe_zip_member(raw_name: str, info: zipfile.ZipInfo) -> bool:
    if not raw_name or "\x00" in raw_name:
        return True
    # Symlink check (POSIX S_IFLNK = 0o120000)
    mode = (info.external_attr >> 16) & 0o170000
    if mode == 0o120000:
        return True
    normalized = raw_name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        return True
    parts = [p for p in normalized.split("/") if p]
    return any(p == ".." for p in parts)


def _is_ignored_path(rel_path: str) -> bool:
    parts = [p for p in rel_path.split("/") if p]
    if not parts:
        return True
    for part in parts:
        if part == "__MACOSX" or part in (".DS_Store", "Thumbs.db"):
            return True
        if part.startswith("."):
            return True
    return False


def _strip_common_wrapper(entries: dict[str, bytes]) -> dict[str, bytes]:
    if not entries:
        return entries
    first_segments = {p.split("/", 1)[0] for p in entries if "/" in p}
    has_root_level = any("/" not in p for p in entries)
    if not has_root_level and len(first_segments) == 1:
        prefix = next(iter(first_segments)) + "/"
        return {p[len(prefix) :]: data for p, data in entries.items()}
    return entries


def validate_and_read_vault_zip(zip_bytes: bytes) -> ParsedVaultArchive:
    """Validate ZIP structure, security limits, and extract normalized Markdown + optional `vault.json`."""
    if not zip_bytes:
        raise VaultArchiveError("Uploaded vault archive is empty.")
    if len(zip_bytes) > MAX_VAULT_ZIP_BYTES:
        raise VaultArchiveError(
            f"Vault archive exceeds maximum compressed size ({MAX_VAULT_ZIP_BYTES // (1024 * 1024)} MB)."
        )
    buf = io.BytesIO(zip_bytes)
    if not zipfile.is_zipfile(buf):
        raise VaultArchiveError("Uploaded file is not a valid ZIP archive.")

    raw_entries: dict[str, bytes] = {}
    warnings: list[str] = []
    total_header_uncompressed = 0
    total_actual_uncompressed = 0

    buf.seek(0)
    try:
        with zipfile.ZipFile(buf, "r") as zf:
            infos = zf.infolist()
            for info in infos:
                if info.is_dir():
                    continue
                if _is_unsafe_zip_member(info.filename, info):
                    raise VaultArchiveError(f"Unsafe path in archive: {info.filename!r}")
                norm = posixpath.normpath(info.filename.replace("\\", "/")).lstrip("/")
                if _is_ignored_path(norm):
                    continue
                total_header_uncompressed += max(0, int(info.file_size))
                if total_header_uncompressed > MAX_VAULT_UNCOMPRESSED_BYTES:
                    raise VaultArchiveError(
                        f"Vault archive exceeds maximum uncompressed size ({MAX_VAULT_UNCOMPRESSED_BYTES // (1024 * 1024)} MB)."
                    )
                remaining_budget = MAX_VAULT_UNCOMPRESSED_BYTES - total_actual_uncompressed
                with zf.open(info, "r") as member:
                    data = member.read(remaining_budget + 1)
                total_actual_uncompressed += len(data)
                if total_actual_uncompressed > MAX_VAULT_UNCOMPRESSED_BYTES:
                    raise VaultArchiveError(
                        f"Vault archive exceeds maximum uncompressed size ({MAX_VAULT_UNCOMPRESSED_BYTES // (1024 * 1024)} MB)."
                    )
                if norm.lower().endswith(".md") or norm.lower().endswith("/vault.json") or norm.lower() == "vault.json":
                    raw_entries[norm] = data
    except VaultArchiveError:
        raise
    except zipfile.BadZipFile as exc:
        raise VaultArchiveError("Uploaded file is a corrupted ZIP archive.") from exc

    stripped = _strip_common_wrapper(raw_entries)
    markdown_files: dict[str, str] = {}
    manifest: VaultManifestV1 | None = None

    if "vault.json" in stripped:
        try:
            manifest_raw = json.loads(stripped["vault.json"].decode("utf-8"))
            if isinstance(manifest_raw, dict) and manifest_raw.get("schema") == VAULT_SCHEMA_VERSION:
                manifest = VaultManifestV1.model_validate(manifest_raw)
            else:
                warnings.append("Found vault.json with unsupported schema; importing as generic Markdown vault.")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Could not parse vault.json ({scrub_secrets(str(exc))[:120]}); importing as Markdown vault.")

    for rel_path, data in sorted(stripped.items()):
        if not rel_path.lower().endswith(".md"):
            continue
        if len(markdown_files) >= MAX_VAULT_MD_FILES:
            raise VaultArchiveError(f"Vault archive exceeds maximum of {MAX_VAULT_MD_FILES} Markdown files.")
        if len(data) > MAX_VAULT_FILE_BYTES:
            warnings.append(f"Skipped oversized Markdown file `{rel_path}` (> {MAX_VAULT_FILE_BYTES // 1024} KB).")
            continue
        try:
            text_val = data.decode("utf-8")
        except UnicodeDecodeError:
            warnings.append(f"Skipped non-UTF-8 file `{rel_path}`.")
            continue
        if text_val.strip():
            markdown_files[rel_path] = text_val

    if not markdown_files and manifest is None:
        raise VaultArchiveError("Vault archive contains no readable Markdown files or valid vault.json.")

    vault_kind: Literal["kc_vault_v1", "markdown_vault"] = "kc_vault_v1" if manifest is not None else "markdown_vault"
    return ParsedVaultArchive(
        vault_kind=vault_kind,
        manifest=manifest,
        markdown_files=markdown_files,
        warnings=warnings,
    )


def strip_frontmatter(content: str) -> tuple[dict[str, str], str]:
    match = _FRONTMATTER_RE.match(content or "")
    if not match:
        return {}, (content or "").strip()
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, content[match.end() :].strip()


def parse_structured_graph_markdown(rel_path: str, content: str) -> list[VaultNodeRecord]:
    """Parse structured `graph/why/*.md` or `graph/what/*.md` files into `VaultNodeRecord` items."""
    norm_path = rel_path.replace("\\", "/").lstrip("/")
    node_type = _PATH_TO_NODE_TYPE.get(norm_path)
    if not node_type:
        return []
    spec = NODE_TYPE_SPECS[node_type]
    _, body = strip_frontmatter(content)

    nodes: list[VaultNodeRecord] = []
    current_heading: tuple[str | None, str] | None = None
    current_lines: list[str] = []

    def _flush() -> None:
        if current_heading is None:
            return
        short_id, name = current_heading
        status = "open" if node_type == "Question" else "agreed"
        summary = ""
        body_parts: list[str] = []
        in_meta_block = False
        for ln in current_lines:
            stripped = ln.strip()
            if stripped.startswith(("**Relationships:**", "**Evidence:**")):
                in_meta_block = True
                continue
            if in_meta_block:
                continue
            m_st = _STATUS_LINE_RE.match(stripped)
            if m_st:
                cand = m_st.group(1).strip().lower()
                if cand in ALLOWED_STATUSES:
                    status = cand
                continue
            m_sum = _SUMMARY_LINE_RE.match(stripped)
            if m_sum:
                summary = m_sum.group(1).strip()
                continue
            if stripped.startswith("- **Aliases:**"):
                continue
            if stripped:
                body_parts.append(stripped)
        sid = short_id or f"{spec.prefix}-{len(nodes) + 1:02d}"
        nodes.append(
            VaultNodeRecord(
                short_id=sid,
                type=node_type,
                layer=spec.layer,
                role=NODE_TYPE_META[node_type][1],
                name=name.strip(),
                status=status,
                summary=summary or (body_parts[0][:240] if body_parts else name.strip()),
                text="\n\n".join(body_parts)[:2000],
            )
        )

    for line in body.splitlines():
        if line.startswith("## "):
            _flush()
            current_heading = None
            current_lines = []
            continue
        m_h = _NODE_HEADING_RE.match(line)
        if m_h:
            _flush()
            current_heading = (m_h.group(1), m_h.group(2))
            current_lines = []
        elif current_heading is not None:
            current_lines.append(line)
    _flush()
    return nodes


def _split_markdown_chunks(doc_uuid: str, rel_path: str, content: str) -> list[dict[str, Any]]:
    _, body = strip_frontmatter(content)
    if not body:
        return []
    sections: list[tuple[str, str]] = []
    heading = rel_path
    buf: list[str] = []
    in_fence = False
    fence_marker = ""
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            marker = stripped[:3]
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif stripped.startswith(fence_marker):
                in_fence = False
                fence_marker = ""
            buf.append(line)
            continue
        if not in_fence and re.match(r"^#{1,6}\s+", line):
            if buf:
                sections.append((heading, "\n".join(buf).strip()))
                buf = []
            heading = f"{rel_path} > {line.lstrip('#').strip()}"
        else:
            buf.append(line)
    if buf:
        sections.append((heading, "\n".join(buf).strip()))

    chunks: list[dict[str, Any]] = []
    ordinal = 0
    for h_path, sec_text in sections:
        if not sec_text:
            continue
        start = 0
        while start < len(sec_text):
            end = min(len(sec_text), start + _MAX_CHUNK_CHARS)
            if end < len(sec_text):
                cut = sec_text.rfind("\n", start + _MAX_CHUNK_CHARS // 2, end)
                if cut <= start:
                    cut = sec_text.rfind(" ", start + _MAX_CHUNK_CHARS // 2, end)
                if cut > start:
                    end = cut
            piece = sec_text[start:end].strip()
            if piece:
                text_hash = hashlib.sha256(piece.encode("utf-8")).hexdigest()[:16]
                chunks.append(
                    {
                        "chunk_id": f"{doc_uuid}-v{ordinal}-{text_hash[:8]}",
                        "ordinal": ordinal,
                        "kind": "text",
                        "heading_path": h_path[:240],
                        "text": piece,
                        "embed_text": f"{h_path}\n{piece}",
                        "text_hash": text_hash,
                        "payload": {"source": "vault_import", "vault_path": rel_path},
                    }
                )
                ordinal += 1
            start = end
    return chunks


async def _ingest_vault_markdown_doc(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    rel_path: str,
    content: str,
) -> tuple[str | None, list[dict[str, Any]], bool]:
    """Index one Markdown vault file into `documents` + `chunks` (skipping exact `doc_hash` duplicates)."""
    raw_bytes = content.encode("utf-8")
    doc_hash = hashlib.sha256(raw_bytes).hexdigest()
    existing = (
        await session.execute(
            text(
                """
                SELECT doc_uuid FROM documents
                WHERE project_uuid = :p AND doc_hash = :h AND deleted_at IS NULL
                """
            ),
            {"p": str(project_uuid), "h": doc_hash},
        )
    ).first()
    if existing is not None:
        return None, [], True

    filename = f"vault/{rel_path}" if not rel_path.startswith("vault/") else rel_path
    _, body = strip_frontmatter(content)
    first_line = next((ln.lstrip("#").strip() for ln in body.splitlines() if ln.strip()), rel_path)
    description = f"Imported vault file ({rel_path}): {first_line}"[:240]

    doc_uuid_str = str(uuid.uuid4())
    inserted_doc_uuid = (
        await session.execute(
            text(
                """
                INSERT INTO documents (
                    doc_uuid, project_uuid, filename, doc_hash, uploaded_by,
                    mime_type, size_bytes, status, doc_kind, description, page_count, deleted_at
                )
                VALUES (
                    :d, :p, :fn, :h, :u,
                    'text/markdown', :sz, 'ready', 'vault_doc', :desc, 1, NULL
                )
                ON CONFLICT (project_uuid, doc_hash) DO UPDATE SET
                    filename = EXCLUDED.filename,
                    uploaded_by = EXCLUDED.uploaded_by,
                    mime_type = EXCLUDED.mime_type,
                    size_bytes = EXCLUDED.size_bytes,
                    status = 'ready',
                    doc_kind = 'vault_doc',
                    description = EXCLUDED.description,
                    page_count = 1,
                    error = NULL,
                    deleted_at = NULL
                RETURNING doc_uuid
                """
            ),
            {
                "d": doc_uuid_str,
                "p": str(project_uuid),
                "fn": filename[:240],
                "h": doc_hash,
                "u": str(user_uuid),
                "sz": len(raw_bytes),
                "desc": description,
            },
        )
    ).scalar_one()
    doc_uuid_str = str(inserted_doc_uuid)
    await session.execute(
        text("DELETE FROM chunks WHERE project_uuid = :p AND doc_uuid = :d"),
        {"p": str(project_uuid), "d": doc_uuid_str},
    )

    chunks = _split_markdown_chunks(doc_uuid_str, rel_path, content)
    if chunks:
        vectors: list[list[float] | None] = [None] * len(chunks)
        try:
            embedded = await embed_documents([c["embed_text"] for c in chunks])
            if len(embedded) == len(chunks):
                vectors = list(embedded)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vault chunk embedding skipped for %s: %s", rel_path, scrub_secrets(str(exc)))

        for chunk, vec in zip(chunks, vectors, strict=False):
            await session.execute(
                text(
                    """
                    INSERT INTO chunks (
                        chunk_id, project_uuid, doc_uuid, ordinal, kind, heading_path,
                        page_start, page_end, text, embed_text, text_hash, payload,
                        embedding, embed_model, dims
                    )
                    VALUES (
                        :cid, :p, :d, :ord, :kind, :hp,
                        1, 1, :txt, :etxt, :th, CAST(:payload AS jsonb),
                        CAST(:emb AS vector), :em, :dims
                    )
                    ON CONFLICT (project_uuid, chunk_id) DO NOTHING
                    """
                ),
                {
                    "cid": chunk["chunk_id"],
                    "p": str(project_uuid),
                    "d": doc_uuid_str,
                    "ord": chunk["ordinal"],
                    "kind": chunk["kind"],
                    "hp": chunk["heading_path"],
                    "txt": chunk["text"],
                    "etxt": chunk["embed_text"],
                    "th": chunk["text_hash"],
                    "payload": json.dumps(chunk["payload"]),
                    "emb": str(vec) if vec is not None else None,
                    "em": settings.embed_model if vec is not None else None,
                    "dims": EMBED_DIMS if vec is not None else None,
                },
            )
    return doc_uuid_str, chunks, False


async def _restore_vault_artifact(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    title: str,
    artifact_type: str,
    status: str,
    content: str,
) -> bool:
    """Restore an artifact version if an identical title+content artifact does not already exist."""
    clean_title = title.strip()[:200] or "Imported Artifact"
    _, body = strip_frontmatter(content)
    if not body:
        return False

    existing = (
        await session.execute(
            text(
                """
                SELECT av.content
                FROM artifacts a
                JOIN artifact_versions av ON av.artifact_uuid = a.artifact_uuid AND av.version = a.current_version
                WHERE a.project_uuid = :p AND a.deleted_at IS NULL AND lower(a.title) = lower(:t)
                LIMIT 1
                """
            ),
            {"p": str(project_uuid), "t": clean_title},
        )
    ).mappings().first()
    if existing and str(existing.get("content") or "").strip() == body:
        return False

    art_uuid = str(uuid.uuid4())
    norm_type = normalize_artifact_type(artifact_type)
    norm_status = "final" if status == "final" else "draft"
    await session.execute(
        text(
            """
            INSERT INTO artifacts (artifact_uuid, project_uuid, created_by, type, title, status, current_version)
            VALUES (:a, :p, :u, :t, :title, :st, 1)
            """
        ),
        {
            "a": art_uuid,
            "p": str(project_uuid),
            "u": str(user_uuid),
            "t": norm_type,
            "title": clean_title,
            "st": norm_status,
        },
    )
    await session.execute(
        text(
            """
            INSERT INTO artifact_versions (artifact_uuid, version, content, source_refs, model, mode)
            VALUES (:a, 1, :c, '[]'::jsonb, 'vault-import', 'managed')
            """
        ),
        {"a": art_uuid, "c": body},
    )
    return True


def _prioritize_external_extraction_docs(
    ingested_docs: list[tuple[str, str, list[dict[str, Any]]]],
) -> list[tuple[str, str, list[dict[str, Any]]]]:
    """Select up to `_MAX_EXTERNAL_EXTRACT_DOCS` highest-signal docs for LLM graph extraction."""
    def _rank(item: tuple[str, str, list[dict[str, Any]]]) -> tuple[int, int]:
        rel_path, _, chunks = item
        low = rel_path.lower()
        if low in ("implementation_brief.md", "agents.md", "readme.md"):
            prio = 0
        elif low.startswith("artifacts/"):
            prio = 1
        elif low.startswith("graph/"):
            prio = 3  # Already parsed deterministically when structured
        else:
            prio = 2
        return (prio, -sum(len(c.get("text") or "") for c in chunks))

    filtered = [item for item in ingested_docs if not item[0].startswith(("graph/why/", "graph/what/"))]
    filtered.sort(key=_rank)
    return filtered[:_MAX_EXTERNAL_EXTRACT_DOCS]


async def import_project_vault(
    session: AsyncSession,
    *,
    project_uuid: str,
    user_uuid: str,
    zip_bytes: bytes,
    mode: Literal["managed", "byok"] = "managed",
    byok_api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
    on_stage: Callable[[str], Awaitable[None]] | None = None,
    check_cancel: Callable[[], Awaitable[None]] | None = None,
) -> dict[str, Any]:
    """Import a CosmoGraph (`kc.vault.v1`) or external Markdown Vault `.zip` into an existing project."""
    p_str = str(project_uuid)
    u_str = str(user_uuid)

    if check_cancel:
        await check_cancel()
    if on_stage:
        await on_stage("validating_archive")
    parsed = validate_and_read_vault_zip(zip_bytes)
    warnings = list(parsed.warnings)

    if check_cancel:
        await check_cancel()
    if on_stage:
        await on_stage("parsing_vault")

    if on_stage:
        await on_stage("ingesting_documents")
    files_ingested = 0
    files_skipped = 0
    ingested_for_extraction: list[tuple[str, str, list[dict[str, Any]]]] = []

    for rel_path, content in sorted(parsed.markdown_files.items()):
        if check_cancel:
            await check_cancel()
        doc_uuid, chunks, skipped = await _ingest_vault_markdown_doc(
            session,
            project_uuid=p_str,
            user_uuid=u_str,
            rel_path=rel_path,
            content=content,
        )
        if skipped:
            files_skipped += 1
        else:
            files_ingested += 1
            if doc_uuid and chunks:
                ingested_for_extraction.append((rel_path, doc_uuid, chunks))

    if session is not None and hasattr(session, "commit"):
        await session.commit()

    if check_cancel:
        await check_cancel()
    if on_stage:
        await on_stage("merging_graph")

    nodes_merged = 0
    edges_merged = 0
    artifacts_restored = 0

    if parsed.vault_kind == "kc_vault_v1" and parsed.manifest is not None:
        short_id_to_uuid: dict[str, str] = {}
        for node in parsed.manifest.nodes:
            if check_cancel:
                await check_cancel()
            ev_items = [
                {
                    "kind": ev.kind if ev.kind in ("chunk", "chat", "url", "commit") else "chunk",
                    "ref": ev.ref or ev.filename or "vault-import",
                    "excerpt": ev.excerpt,
                }
                for ev in node.evidence
            ]
            try:
                res = await create_or_merge_node(
                    project_uuid=p_str,
                    node_type=node.type,
                    name=node.name,
                    summary=node.summary,
                    body_text=node.text,
                    role=node.role,
                    layer=node.layer,
                    aliases=node.aliases,
                    status=node.status,
                    created_by=u_str,
                    evidence=ev_items or None,
                    action="check",
                )
                nid = str(res.get("node_uuid") or "")
                if not nid and res.get("candidates"):
                    nid = str(res["candidates"][0].get("node_uuid") or "")
                if nid:
                    short_id_to_uuid[node.short_id] = nid
                    nodes_merged += 1
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Skipped node {node.short_id} ({node.name}): {scrub_secrets(str(exc))[:120]}")

        seen_edges: set[tuple[str, str, str]] = set()
        for edge in parsed.manifest.edges:
            if check_cancel:
                await check_cancel()
            src_id = short_id_to_uuid.get(edge.src_short_id)
            dst_id = short_id_to_uuid.get(edge.dst_short_id)
            if not src_id or not dst_id or src_id == dst_id:
                continue
            ekey = (src_id, dst_id, edge.type)
            if ekey in seen_edges:
                continue
            seen_edges.add(ekey)
            try:
                await create_edge(
                    project_uuid=p_str,
                    src_node=src_id,
                    dst_node=dst_id,
                    edge_type=edge.type,
                    kind=edge.kind,
                    scope=edge.scope,
                    aspects=edge.aspects or None,
                )
                edges_merged += 1
            except Exception as exc:  # noqa: BLE001
                warnings.append(
                    f"Skipped edge {edge.src_short_id}->{edge.dst_short_id} ({edge.type}): {scrub_secrets(str(exc))[:120]}"
                )

        # Restore artifacts listed in manifest (and any artifacts/*.md)
        listed_paths = {a.path for a in parsed.manifest.artifacts}
        for art in parsed.manifest.artifacts:
            content = parsed.markdown_files.get(art.path)
            if not content:
                continue
            if await _restore_vault_artifact(
                session,
                project_uuid=p_str,
                user_uuid=u_str,
                title=art.title,
                artifact_type=art.type,
                status=art.status,
                content=content,
            ):
                artifacts_restored += 1

        for rel_path, content in parsed.markdown_files.items():
            if rel_path.startswith("artifacts/") and rel_path not in listed_paths:
                meta, _ = strip_frontmatter(content)
                title = meta.get("title") or posixpath.splitext(posixpath.basename(rel_path))[0].replace("-", " ").title()
                if await _restore_vault_artifact(
                    session,
                    project_uuid=p_str,
                    user_uuid=u_str,
                    title=title,
                    artifact_type=meta.get("type", "other"),
                    status=meta.get("status", "final"),
                    content=content,
                ):
                    artifacts_restored += 1
    else:
        # External / agent-generated Markdown vault:
        # 1. Deterministically import any structured graph/why/*.md & graph/what/*.md nodes
        for rel_path, content in sorted(parsed.markdown_files.items()):
            for node in parse_structured_graph_markdown(rel_path, content):
                if check_cancel:
                    await check_cancel()
                try:
                    res = await create_or_merge_node(
                        project_uuid=p_str,
                        node_type=node.type,
                        name=node.name,
                        summary=node.summary,
                        body_text=node.text,
                        role=node.role,
                        layer=node.layer,
                        status=node.status,
                        created_by=u_str,
                    )
                    if res.get("node_uuid") or res.get("candidates"):
                        nodes_merged += 1
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"Skipped parsed node {node.name}: {scrub_secrets(str(exc))[:120]}")

        # 2. Restore artifacts/*.md if present
        for rel_path, content in sorted(parsed.markdown_files.items()):
            if rel_path.startswith("artifacts/"):
                meta, _ = strip_frontmatter(content)
                title = meta.get("title") or posixpath.splitext(posixpath.basename(rel_path))[0].replace("-", " ").title()
                if await _restore_vault_artifact(
                    session,
                    project_uuid=p_str,
                    user_uuid=u_str,
                    title=title,
                    artifact_type=meta.get("type", "other"),
                    status=meta.get("status", "final"),
                    content=content,
                ):
                    artifacts_restored += 1

        # 3. Extract graph entities from top narrative markdown docs (bounded to avoid quota explosion)
        extraction_llm = None
        if mode == "byok" or model:
            try:
                extraction_llm, _ = chat_model_for_request(
                    mode=mode,
                    model=model,
                    byok_api_key=byok_api_key,
                    base_url=base_url,
                    tier="light",
                )
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Graph extraction skipped model override: {scrub_secrets(str(exc))[:120]}")

        for rel_path, doc_uuid, chunks in _prioritize_external_extraction_docs(ingested_for_extraction):
            if check_cancel:
                await check_cancel()
            try:
                ext_res = await extract_and_sync_document_graph(
                    project_uuid=p_str,
                    doc_uuid=doc_uuid,
                    filename=rel_path,
                    chunks=chunks,
                    user_uuid=u_str,
                    model=extraction_llm,
                    meter_managed=(mode != "byok"),
                )
                if isinstance(ext_res, dict):
                    nodes_merged += int(
                        ext_res.get("nodes_processed")
                        or ext_res.get("nodes_written")
                        or ext_res.get("nodes_created")
                        or 0
                    )
                    edges_merged += int(
                        ext_res.get("edges_processed")
                        or ext_res.get("edges_written")
                        or ext_res.get("edges_created")
                        or 0
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("External vault graph extraction skipped for %s: %s", rel_path, scrub_secrets(str(exc)))

    if session is not None and hasattr(session, "commit"):
        await session.commit()

    if check_cancel:
        await check_cancel()
    if on_stage:
        await on_stage("syncing_graph")

    invalidate_allowed_nodes_cache(p_str)
    try:
        await sync_project_to_aura(p_str)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Aura sync skipped after vault import for project %s: %s", p_str, scrub_secrets(str(exc)))

    return {
        "vault_kind": parsed.vault_kind,
        "files_ingested": files_ingested,
        "files_skipped": files_skipped,
        "nodes_merged": nodes_merged,
        "edges_merged": edges_merged,
        "artifacts_restored": artifacts_restored,
        "warnings": warnings,
    }
