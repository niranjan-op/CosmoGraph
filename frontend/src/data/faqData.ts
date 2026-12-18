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
      'Start from a blank idea (/canvas/new) or open any project board. Discovery Canvas pairs Excalidraw with an AI architect across Inception and System Design. It lays out orthogonal diagrams, keeps elements you move by hand, reads freehand sketches, and syncs agreed trade-offs to your Knowledge Graph with 1-click Undo.',
  },
  {
    id: 'supported-formats',
    category: 'Ingestion',
    question: 'Which document formats and vaults can I upload?',
    answer:
      'You can upload PDF, DOCX, PPTX, XLSX, CSV, HTML, Markdown, and PNG or JPEG files (checked by extension and file header). Docling extracts tables and diagram descriptions, and you can also import CosmoGraph (kc.vault.v1), Claude, or Obsidian Markdown vaults as a .zip archive.',
  },
  {
    id: 'page-citations',
    category: 'Citations',
    question: 'How does CosmoGraph verify page and paragraph citations?',
    answer:
      'Each indexed passage stores its document ID, heading path, and exact page and paragraph numbers (such as p. 4, ¶ 2). Hybrid search combines local BAAI/bge-base-en-v1.5 embeddings with BM25/tsvector keyword matching using Reciprocal Rank Fusion, and every cited claim is checked against your selected sources.',
  },
  {
    id: 'decision-graph',
    category: '2D/3D Graph',
    question: 'How do the 2D/3D Knowledge Graph and human approval work?',
    answer:
      'Projects track Why entities (Decision, Requirement, Constraint, Assumption, Question, Alternative) and What entities (Module, DataStore, DataObject, Runtime, ExternalEntity) in an interactive 2D/3D view with Timelapse and Architecture Lint. Contradictions and Graph Garden merge suggestions always wait for human approval before updating the shared graph.',
  },
  {
    id: 'deep-research-v2',
    category: 'Deep Research',
    question: 'How is Deep Research different from everyday Rustin chat?',
    answer:
      'Regular chat gives quick answers from your ticked sources, supports temporary attachments, and exports to PDF or DOCX. Deep Research runs a resumable LangGraph workflow that clarifies scope, pauses so you can approve the task plan, runs parallel sub-agents, checks findings against an evidence ledger, and exports to Markdown, PDF, or Word.',
  },
  {
    id: 'project-state-vault',
    category: 'Agent Vault',
    question: 'What is inside an exported kc.vault.v1 Project State Vault?',
    answer:
      'Exporting a project creates a .zip containing AGENTS.md, INDEX.md, an AI-written IMPLEMENTATION_BRIEF.md, Active and Historical graph/why/ and graph/what/ files, Architecture Lint findings, Mermaid copies of your Canvas boards, artifacts, and optional research reports. Secrets are scrubbed and private chats are left out. You can also copy the Vault-Generator prompt to package any existing repo as an importable vault.',
  },
  {
    id: 'source-scoping',
    category: 'Workspace',
    question: 'Can I exclude specific files from a conversation?',
    answer:
      'Yes. Each conversation keeps its own source checklist ("Answering from N of M sources"). Unchecking a document hides its passages and linked graph nodes from retrieval in that thread without deleting the file from your Knowledge Base.',
  },
  {
    id: 'roles-collaboration',
    category: 'Teams',
    question: 'How do team roles, invites, and private conversations work?',
    answer:
      'Each project allows up to 4 members with Owner, Editor, or Viewer roles, and email invites expire after 7 days. Conversations can be Shared (visible to project members) or Private (visible only to you and left out of Vault exports).',
  },
  {
    id: 'quotas-byok',
    category: 'Models & BYOK',
    question: 'How do tiered models, daily quotas, and BYOK work?',
    answer:
      'CosmoGraph maps light, medium, reasoning, and vision tiers (such as the NVIDIA Nemotron models on OpenRouter, which you can remap in Settings) with daily LLM, upload, and web-search budgets. You can switch to Bring-Your-Own-Key (BYOK) mode anytime using OpenRouter, Gemini, or SerpApi keys stored only in your browser and request headers, never on disk or in server logs.',
  },
]
