"""Shared schema, stage maps, and preset generator prompt for Project State Vaults (`kc.vault.v1`)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.kc.modules.graph.gateway import (
    ALLOWED_EDGE_TYPES,
    ALLOWED_NODE_TYPES,
    ALLOWED_STATUSES,
    QUESTION_STATUSES,
)

VAULT_SCHEMA_VERSION = "kc.vault.v1"

MAX_VAULT_ZIP_BYTES = 25 * 1024 * 1024  # 25 MB compressed
MAX_VAULT_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB total uncompressed
MAX_VAULT_MD_FILES = 200
MAX_VAULT_FILE_BYTES = 500 * 1024  # 500 KB per markdown file


@dataclass(frozen=True)
class NodeTypeSpec:
    node_type: str
    layer: Literal["Why", "What"]
    prefix: str
    rel_path: str
    plural_title: str


NODE_TYPE_SPECS: dict[str, NodeTypeSpec] = {
    "Decision": NodeTypeSpec("Decision", "Why", "DEC", "graph/why/decisions.md", "Decisions"),
    "Requirement": NodeTypeSpec("Requirement", "Why", "REQ", "graph/why/requirements.md", "Requirements"),
    "Constraint": NodeTypeSpec("Constraint", "Why", "CON", "graph/why/constraints.md", "Constraints"),
    "Assumption": NodeTypeSpec("Assumption", "Why", "ASM", "graph/why/assumptions.md", "Assumptions"),
    "Question": NodeTypeSpec("Question", "Why", "Q", "graph/why/questions.md", "Open & Resolved Questions"),
    "Alternative": NodeTypeSpec("Alternative", "Why", "ALT", "graph/why/alternatives.md", "Alternatives Considered"),
    "Module": NodeTypeSpec("Module", "What", "MOD", "graph/what/modules.md", "Modules & Components"),
    "DataStore": NodeTypeSpec("DataStore", "What", "DS", "graph/what/data-stores.md", "Data Stores"),
    "DataObject": NodeTypeSpec("DataObject", "What", "DO", "graph/what/data-objects.md", "Data Objects"),
    "Runtime": NodeTypeSpec("Runtime", "What", "RT", "graph/what/runtimes.md", "Runtimes & Environments"),
    "ExternalEntity": NodeTypeSpec("ExternalEntity", "What", "EXT", "graph/what/external-entities.md", "External Entities"),
}

STATUS_ORDER: dict[str, int] = {
    "agreed": 0,
    "open": 1,
    "resolved": 2,
    "deferred": 3,
    "superseded": 4,
    "rejected": 5,
}
HISTORICAL_STATUSES = {"superseded", "rejected"}

EXPORT_STAGES: dict[str, tuple[int, str]] = {
    "queued": (5, "Queued for export"),
    "collecting_state": (15, "Collecting project state"),
    "analyzing_graph": (30, "Running graph analytics & lint"),
    "rendering_vault": (45, "Rendering Markdown vault"),
    "synthesizing_brief": (65, "Synthesizing implementation brief"),
    "synthesizing_agents_md": (85, "Generating custom AGENTS.md"),
    "packaging_zip": (95, "Packaging ZIP archive"),
    "ready": (100, "Vault ready to download"),
}

IMPORT_STAGES: dict[str, tuple[int, str]] = {
    "queued": (5, "Queued for import"),
    "validating_archive": (15, "Validating ZIP archive"),
    "parsing_vault": (30, "Parsing vault structure"),
    "ingesting_documents": (55, "Indexing Markdown documents"),
    "merging_graph": (80, "Merging knowledge graph & artifacts"),
    "syncing_graph": (95, "Syncing knowledge graph"),
    "ready": (100, "Vault imported"),
}


def stage_progress(job_type: str, stage: str | None, status: str) -> tuple[int, str]:
    table = EXPORT_STAGES if job_type == "vault_export" else IMPORT_STAGES
    if status == "succeeded":
        return table["ready"]
    if status == "cancelled":
        return (0, "Cancelled")
    if status in ("failed", "dead"):
        return (0, "Failed")
    key = (stage or "queued").strip().lower()
    if key in table:
        return table[key]
    return table["queued"]


def slugify(value: str, max_len: int = 64) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    if not cleaned:
        return "item"
    return cleaned[:max_len].rstrip("-") or "item"


class VaultEvidenceRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    kind: str = "chunk"
    ref: str = ""
    filename: str | None = None
    excerpt: str | None = None


class VaultNodeRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    short_id: str
    node_uuid: str | None = None
    type: str
    layer: str | None = None
    role: str | None = None
    name: str
    status: str = "agreed"
    summary: str = ""
    text: str = ""
    aliases: list[str] = Field(default_factory=list)
    evidence: list[VaultEvidenceRecord] = Field(default_factory=list)

    @field_validator("type")
    @classmethod
    def _validate_node_type(cls, value: str) -> str:
        if value not in ALLOWED_NODE_TYPES:
            raise ValueError(f"Unsupported node type: {value!r}")
        return value

    @field_validator("status")
    @classmethod
    def _validate_status(cls, value: str | None) -> str:
        norm = (value or "open").strip().lower()
        if norm not in ALLOWED_STATUSES:
            raise ValueError(f"Unsupported node status: {value!r} (allowed: {sorted(ALLOWED_STATUSES)})")
        return norm

    @model_validator(mode="after")
    def _normalize_question_status(self) -> VaultNodeRecord:
        if self.type == "Question" and self.status not in QUESTION_STATUSES:
            self.status = "open"
        return self


class VaultEdgeRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    src_short_id: str
    dst_short_id: str
    type: str
    kind: str | None = None
    scope: Literal["full", "partial"] | None = None
    aspects: list[str] = Field(default_factory=list)

    @field_validator("type")
    @classmethod
    def _validate_edge_type(cls, value: str) -> str:
        if value not in ALLOWED_EDGE_TYPES:
            raise ValueError(f"Unsupported edge type: {value!r}")
        return value

    @model_validator(mode="after")
    def _normalize_supersedes_scope(self) -> VaultEdgeRecord:
        if self.type == "SUPERSEDES" and self.scope not in ("full", "partial"):
            self.scope = "full"
        return self


class VaultArtifactRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    path: str
    type: str = "other"
    title: str
    status: Literal["draft", "final"] = "final"


class VaultFileRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")
    path: str
    kind: str = "markdown"
    bytes: int = 0


class VaultProjectMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    project_uuid: str | None = None
    name: str
    description: str = ""


class VaultManifestV1(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    schema_version: Literal["kc.vault.v1"] = Field(alias="schema", default="kc.vault.v1")
    exported_at: str = ""
    project: VaultProjectMeta
    options: dict[str, Any] = Field(default_factory=dict)
    ai_synthesized: dict[str, Any] = Field(default_factory=dict)
    stats: dict[str, Any] = Field(default_factory=dict)
    files: list[VaultFileRecord] = Field(default_factory=list)
    nodes: list[VaultNodeRecord] = Field(default_factory=list)
    edges: list[VaultEdgeRecord] = Field(default_factory=list)
    artifacts: list[VaultArtifactRecord] = Field(default_factory=list)


VAULT_GENERATOR_PROMPT = """\
Inspect this project/codebase thoroughly and generate a compressed, machine-readable Markdown Vault folder formatted for **CosmoGraph (`kc.vault.v1`)** so a fresh LLM, coding agent, or CosmoGraph's **Import Vault (.zip)** tool can understand the complete current state of the project and implement or extend it immediately.

## Output Folder Structure
Create a single directory `<project-slug>-vault/` containing:

1. `AGENTS.md` — Concise navigation & operating guide for coding agents:
   - What this project is, tech stack, and architectural boundaries
   - Exact reading order (progressive disclosure: start with `IMPLEMENTATION_BRIEF.md` -> `INDEX.md` -> active `graph/why/` -> `graph/what/` -> `artifacts/`)
   - Non-negotiable agreed decisions, constraints, and active pitfalls to avoid
   - Status semantics (`agreed` = active invariant, `open` = unresolved, `superseded`/`rejected` = historical only, do not implement)
2. `INDEX.md` — Compact table of contents listing every generated file, item counts, and key active items.
3. `IMPLEMENTATION_BRIEF.md` — Actionable architecture & implementation brief:
   - System overview, runtime topology, and key data flows
   - Agreed invariants and constraints
   - Unresolved blockers / open questions
   - Concrete, phased implementation checklist linking to vault files using relative Markdown links
4. `graph/summary.md` — High-level component map with a Mermaid `flowchart LR` diagram of the `What` layer.
5. `graph/why/` — Only create files that have >= 1 item:
   - `decisions.md` (prefix `DEC`), `requirements.md` (prefix `REQ`), `constraints.md` (prefix `CON`), `assumptions.md` (prefix `ASM`), `questions.md` (prefix `Q`), `alternatives.md` (prefix `ALT`)
   - Put active items under `## Active` and `superseded`/`rejected` items under `## Historical (Superseded / Rejected)`
   - Format each node as `### <SHORT_ID> — <Name>` with status, 1-sentence summary, concise technical details, typed relationships, and grounded file/doc evidence excerpts.
6. `graph/what/` — Only create files that have >= 1 item:
   - `modules.md` (prefix `MOD`), `data-stores.md` (prefix `DS`), `data-objects.md` (prefix `DO`), `runtimes.md` (prefix `RT`), `external-entities.md` (prefix `EXT`)
7. `sources/manifest.md` — Concise inventory of the most important source docs, specs, configs, and entrypoints inspected.
8. `artifacts/<slug>.md` — Any key ADRs, PRDs, specs, or architecture plans in concise Markdown with YAML frontmatter (`title`, `type`, `status`).
9. `vault.json` — Strict JSON manifest matching `kc.vault.v1` so CosmoGraph can deterministically merge the knowledge graph:
   - `"schema": "kc.vault.v1"`
   - `"project": { "name": "...", "description": "..." }`
   - `"nodes"`: array of `{ "short_id", "type", "layer", "name", "status", "summary", "text", "aliases", "evidence": [{ "kind": "chunk", "ref": "path/to/file", "excerpt": "..." }] }`
   - `"edges"`: array of `{ "src_short_id", "dst_short_id", "type", "scope": "full" | "partial" | null, "aspects": [] }` (`SUPERSEDES` edges MUST set `scope` to `"full"` or `"partial"`)
   - `"artifacts"`: array of `{ "path": "artifacts/<slug>.md", "type": "architecture_plan|adr|prd|report|diagram|other", "title": "...", "status": "final|draft" }`

## Strict Schema Vocabulary
- **Allowed Node Types (11):**
  - Why layer: `Decision`, `Requirement`, `Constraint`, `Assumption`, `Question`, `Alternative`
  - What layer: `Module`, `DataStore`, `DataObject`, `Runtime`, `ExternalEntity`
- **Allowed Edge Types (11):**
  - `DECOMPOSES_INTO`, `FLOWS_TO`, `READS`, `WRITES`, `HOSTS`, `JUSTIFIES`, `REJECTED_FOR`, `SUPERSEDES`, `SATISFIES`, `RELIES_ON`, `RESOLVES`
- **Allowed Statuses (6):**
  - `open`, `agreed`, `deferred`, `rejected`, `superseded`, `resolved`

## Grounding & Hygiene Rules
- Cite real file paths, symbols, or doc headings for every major node; do not invent decisions or modules that do not exist.
- Never include API keys, passwords, tokens, `.env` secrets, or private credentials anywhere in the vault.
- Keep it compressed: prefer structured summaries, typed links, and crisp invariants over pasting full source files.
- Finally, compress `<project-slug>-vault/` into `<project-slug>-vault.zip` at the workspace root and report the file path and counts of nodes, edges, and markdown files created.
"""
