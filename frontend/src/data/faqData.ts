export interface FaqItem {
  id: string
  category: string
  question: string
  answer: string
}

export const FAQ_LAST_UPDATED = '2026-12-18'

export const FAQ_ITEMS: FaqItem[] = [
  {
    id: 'discovery-canvas',
    category: 'Discovery Canvas',
    question: 'How does Discovery Canvas co-editing work?',
    answer:
      'Start from a blank idea (/canvas/new) or open any project board. Discovery Canvas pairs Excalidraw with an Agile AI architect across Inception and System Design—arranging clean ELK orthogonal diagrams, preserving elements you drag, reading freehand sketches via vision, and syncing agreed trade-offs into your Knowledge Graph with 1-click Undo.',
  },
  {
    id: 'supported-formats',
    category: 'Ingestion',
    question: 'Which document formats and vaults can I upload?',
    answer:
      'Upload PDF, DOCX, PPTX, XLSX, CSV, HTML, Markdown, and PNG/JPEG files (validated by extension and magic bytes). Docling extracts structured tables and diagram Mermaid/descriptions, and you can also import CosmoGraph (kc.vault.v1), Claude, or Obsidian Markdown vaults as a .zip archive.',
  },
  {
    id: 'page-citations',
    category: 'Citations',
    question: 'How does CosmoGraph verify page and paragraph citations?',
    answer:
      'Every parsed passage stores its document ID, heading path, and exact page and paragraph coordinates (e.g. p. 4, ¶ 2). Hybrid search fuses local BAAI/bge-base-en-v1.5 embeddings with BM25/tsvector keyword scores via Reciprocal Rank Fusion, and every cited claim is verified against your active source scope.',
  },
  {
    id: 'decision-graph',
    category: '2D/3D Graph',
    question: 'How do the 2D/3D Knowledge Graph and human approval work?',
    answer:
      'Projects map Why entities (Decision, Requirement, Constraint, Assumption, Question, Alternative) and What entities (Module, DataStore, DataObject, Runtime, ExternalEntity) in an interactive 2D/3D canvas with Timelapse and Architecture Lint. Contradictions and background Graph Garden merge suggestions always wait for human approval before writing to the shared graph.',
  },
  {
    id: 'deep-research-v2',
    category: 'Deep Research',
    question: 'How is Deep Research different from everyday Rustin chat?',
    answer:
      'Everyday chat answers quickly across your ticked source checklist and supports ephemeral attachments plus 1-click PDF/DOCX export. Deep Research runs a resumable LangGraph workflow that clarifies scope, pauses for your approval on a validated task DAG, dispatches parallel specialist sub-agents, verifies every finding against an evidence ledger, and exports to Markdown, PDF, or Word.',
  },
  {
    id: 'project-state-vault',
    category: 'Agent Vault',
    question: 'What is inside an exported kc.vault.v1 Project State Vault?',
    answer:
      'Exporting a project generates a progressive-disclosure .zip containing AGENTS.md, INDEX.md, an AI-synthesized IMPLEMENTATION_BRIEF.md, Active vs. Historical graph/why/ and graph/what/ files, Architecture Lint findings, Mermaid mirrors of your Canvas boards, artifacts, and optional research reports—with secrets scrubbed and private chats excluded. You can also copy the built-in Vault-Generator Prompt to turn any repo into an importable vault.',
  },
  {
    id: 'source-scoping',
    category: 'Workspace',
    question: 'Can I exclude specific files from a conversation?',
    answer:
      'Yes. Each conversation keeps its own source checklist ("Answering from N of M sources"). Unchecking a document excludes its passages and linked graph nodes from retrieval for that thread without deleting the file from your Knowledge Base.',
  },
  {
    id: 'roles-collaboration',
    category: 'Teams',
    question: 'How do team roles, invites, and private conversations work?',
    answer:
      'Each project supports up to 4 collaborators with Owner, Editor, or Viewer roles and email invites expiring after 7 days. Conversations can be Shared (visible to project members) or Private (visible only to you and excluded from Vault exports).',
  },
  {
    id: 'quotas-byok',
    category: 'Models & BYOK',
    question: 'How do tiered models, daily quotas, and BYOK work?',
    answer:
      'CosmoGraph maps light, medium, reasoning, and vision tiers (such as the NVIDIA Nemotron family via OpenRouter, remappable in Settings) with visible daily LLM, upload, and web-search budgets. You can switch anytime to Bring-Your-Own-Key (BYOK) mode using OpenRouter, Gemini, or SerpApi keys kept strictly in browser headers—never persisted on disk or in logs.',
  },
]
