import type { MouseEvent as ReactMouseEvent } from 'react'
import { flushSync } from 'react-dom'
import {
  ApiError,
  createConversationApi,
  createProjectApi,
  createProjectInviteApi,
  createResearchRunApi,
  fetchConversationsApi,
  fetchProjectDocumentsApi,
  fetchProjectsApi,
  fetchResearchRunApi,
  getEffectiveIdToken,
  sendConversationMessageApi,
  sendConversationMessageStreamApi,
  streamResearchEvents,
  uploadDocumentApi,
  validateUploadFile,
  type ArtifactRecord,
  type ConversationApiRecord,
  type ConversationCitationApiRecord,
  type ConversationMessageApiRecord,
  type EphemeralAttachmentPayload,
  type ProjectDocumentRecord,
  type ProjectRecord,
  type ProjectSummaryStatus,
  type ResearchClarification,
  type ResearchEvent,
  type ResearchModelSet,
  type ResearchReport,
  type ResearchRun,
  type ResearchRunStatus,
  type ResearchTaskStatus,
} from './api'

export type MemberRole = 'owner' | 'edit' | 'view'
export type InviteRole = 'edit' | 'view'
export type DocumentStatus = 'pending' | 'uploaded' | 'processing' | 'ready' | 'failed'
export type DocumentKind =
  | 'architecture_diagram'
  | 'table'
  | 'photo'
  | 'screenshot'
  | 'other'
export type ConversationVisibility = 'shared' | 'private'
export type MessageStatus =
  | 'pending'
  | 'streaming'
  | 'paused'
  | 'answered'
  | 'failed'
  | 'cancelled'
export type ExecutionMode = 'managed' | 'byok'
export type EffortLevel = 'low' | 'medium' | 'high'
export type AgentQueryMode = 'normal' | 'web' | 'deep_research'

export interface ProjectInviteRecord {
  invite_uuid: string
  project_uuid: string
  email: string
  role: InviteRole
  invited_by: string
  expires_at: string
  accepted_at: string | null
  created_at: string
}

export interface WorkspaceProject {
  project_uuid: string
  name: string
  description: string
  summary_md?: string | null
  summary_updated_at?: string | null
  summary_status?: ProjectSummaryStatus
  summary_error?: string | null
  summary_source_count?: number
  created_by: string
  role: MemberRole
  max_members: number
  max_docs: number
  max_chunks: number
  max_graph_nodes: number
  daily_llm_calls: number
  daily_uploads: number
  created_at: string
  doc_count?: number
  convo_count?: number
  member_count?: number
  pending_invite_count?: number
  invites: ProjectInviteRecord[]
  /** Standing notes the agent reads in every conversation of this project. */
  memory?: string
  memory_enabled?: boolean
}

export interface WorkspaceDocument {
  doc_uuid: string
  project_uuid: string
  filename: string
  doc_hash: string
  uploaded_by: string
  mime_type: string
  size_bytes: number
  storage_path: string
  status: DocumentStatus
  doc_kind: DocumentKind
  description: string
  page_count: number | null
  error: string | null
  created_at: string
}

export interface MessageCitation {
  citation_id: string
  source_kind: 'chunk' | 'node' | 'url' | 'user'
  source_id: string
  doc_uuid?: string
  filename: string
  heading_path: string
  page_label: string
  page_start?: number
  page_end?: number
  para_start?: number
  para_end?: number
  excerpt: string
  rank: number
  score: string
}

export interface MessageTraceStep {
  id: string
  kind: 'reasoning' | 'rag_hybrid' | 'graph_query' | 'web_search'
  title: string
  description?: string
  status?: 'running' | 'error' | 'pending'
  output?: string
}

export interface VisitedResourceItem {
  id: string
  kind: 'web' | 'document' | 'graph'
  title: string
  url?: string | null
  doc_uuid?: string | null
  subtitle?: string | null
  page_label?: string | null
  page_start?: number | null
  page_end?: number | null
  para_start?: number | null
  para_end?: number | null
  excerpt?: string | null
  status?: string
  cited?: boolean
  source?: string | null
  http_status?: number | null
  error?: string | null
  message_uuid?: string | null
}

export interface WorkspaceMessage {
  message_uuid: string
  convo_uuid: string
  user_uuid: string | null
  content: string
  type: 'human' | 'ai'
  status: MessageStatus
  mode: ExecutionMode
  model: string
  effort: EffortLevel
  research_mode: AgentQueryMode
  input_tokens: number
  output_tokens: number
  source_scope: string[]
  citations: MessageCitation[]
  visited_resources?: VisitedResourceItem[]
  trace_steps: MessageTraceStep[]
  attachments?: { id: string; name: string; size_bytes: number }[]
  error?: string | null
  /** Linked Deep Research v2 run UUID when this turn represents a research run. */
  research_run_uuid?: string | null
  /** True when the server returned no message id (e.g. offline fallback); such answers cannot be exported. */
  local_only?: boolean
  created_at: string
}

export type ConversationKind = 'normal' | 'canvas'

export interface WorkspaceConversation {
  convo_uuid: string
  project_uuid: string
  created_by: string
  title: string
  visibility: ConversationVisibility
  kind?: ConversationKind
  session_uuid?: string | null
  session_title?: string | null
  board_uuid?: string | null
  board_title?: string | null
  board_count?: number
  excluded_doc_uuids: string[]
  summary?: string | null
  compacted_message_count?: number
  compacted_at?: string | null
  message_count?: number
  max_messages?: number
  has_active_turn?: boolean
  created_at: string
  updated_at: string
}

export interface CreateWorkspaceInput {
  name: string
  description: string
  max_members?: number
  max_docs?: number
  max_chunks?: number
  max_graph_nodes?: number
  daily_llm_calls?: number
  daily_uploads?: number
  invites: { email: string; role: InviteRole }[]
}

export type AgentOrbStyle = 'sphere' | 'ring'

interface PersistedWorkspaceState {
  projects: WorkspaceProject[]
  documents: WorkspaceDocument[]
  conversations: WorkspaceConversation[]
  messages: WorkspaceMessage[]
  theme: 'dark' | 'light'
  agent_orb_style: AgentOrbStyle
}

const STORAGE_KEY = 'kc_workspace_store_v5'
const PROJECT_META_KEY = 'kc_project_meta_v1'

interface ProjectLocalMeta {
  description?: string
  memory?: string
  memory_enabled?: boolean
}

function readAllProjectLocalMeta(): Record<string, ProjectLocalMeta> {
  try {
    const raw = window.localStorage.getItem(PROJECT_META_KEY)
    if (!raw) return {}
    return JSON.parse(raw) as Record<string, ProjectLocalMeta>
  } catch {
    return {}
  }
}

export function saveProjectLocalMeta(
  projectUuid: string,
  meta: ProjectLocalMeta,
): void {
  try {
    const all = readAllProjectLocalMeta()
    all[projectUuid] = { ...all[projectUuid], ...meta }
    window.localStorage.setItem(PROJECT_META_KEY, JSON.stringify(all))
  } catch {
    // ignore localStorage quota errors
  }
}

function buildInitialSeedState(): PersistedWorkspaceState {
  return {
    projects: [],
    documents: [],
    conversations: [],
    messages: [],
    theme: 'dark',
    agent_orb_style: 'sphere',
  }
}

const THEME_STORAGE_KEY = 'kc_theme'
const LEGACY_LANDING_THEME_KEY = 'kc_landing_theme'
const THEME_CHANGE_EVENT = 'kc-theme-change'

export function getSystemTheme(): 'dark' | 'light' {
  if (typeof window === 'undefined' || !window.matchMedia) return 'dark'
  return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

function readExplicitThemeOverride(): 'dark' | 'light' | null {
  if (typeof window === 'undefined') return null
  try {
    const unified = window.localStorage.getItem(THEME_STORAGE_KEY)
    if (unified === 'light' || unified === 'dark') {
      return unified
    }
    const landing = window.localStorage.getItem(LEGACY_LANDING_THEME_KEY)
    if (landing === 'light' || landing === 'dark') {
      return landing
    }
  } catch {
    // ignore storage errors
  }
  return null
}

function syncThemeDocument(
  resolved: 'dark' | 'light',
  explicitOverride: 'dark' | 'light' | null,
): void {
  if (typeof document === 'undefined') return
  const metaScheme = document.querySelector('meta[name="color-scheme"]')
  if (metaScheme) {
    metaScheme.setAttribute('content', explicitOverride ?? 'light dark')
  }
  const metaTheme = document.querySelector('meta[name="theme-color"]')
  if (metaTheme) {
    metaTheme.setAttribute('content', resolved === 'light' ? '#f8f9fc' : '#040117')
  }
  document.documentElement.classList.toggle('dark', resolved === 'dark')
}

export function getAppTheme(): 'dark' | 'light' {
  return readExplicitThemeOverride() ?? getSystemTheme()
}

export function setAppTheme(theme: 'dark' | 'light'): void {
  const systemTheme = getSystemTheme()
  const explicitOverride: 'dark' | 'light' | null =
    theme === systemTheme ? null : theme

  try {
    if (explicitOverride) {
      window.localStorage.setItem(THEME_STORAGE_KEY, explicitOverride)
      window.localStorage.setItem(LEGACY_LANDING_THEME_KEY, explicitOverride)
    } else {
      window.localStorage.removeItem(THEME_STORAGE_KEY)
      window.localStorage.removeItem(LEGACY_LANDING_THEME_KEY)
    }
    const rawStore = window.localStorage.getItem(STORAGE_KEY)
    if (rawStore) {
      const parsed = JSON.parse(rawStore) as Partial<PersistedWorkspaceState>
      parsed.theme = theme
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(parsed))
    }
  } catch {
    // ignore storage errors
  }
  syncThemeDocument(theme, explicitOverride)
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(THEME_CHANGE_EVENT, { detail: theme }))
  }
}

export function toggleAppTheme(): 'dark' | 'light' {
  const next: 'dark' | 'light' = getAppTheme() === 'dark' ? 'light' : 'dark'
  setAppTheme(next)
  return next
}

export function subscribeAppTheme(
  listener: (theme: 'dark' | 'light') => void,
): () => void {
  if (typeof window === 'undefined') return () => { }

  const onCustom = (event: Event): void => {
    const detail = (event as CustomEvent<'dark' | 'light'>).detail
    if (detail === 'light' || detail === 'dark') {
      listener(detail)
    }
  }

  const onStorage = (event: StorageEvent): void => {
    if (
      event.key === THEME_STORAGE_KEY ||
      event.key === LEGACY_LANDING_THEME_KEY ||
      event.key === STORAGE_KEY
    ) {
      const explicit = readExplicitThemeOverride()
      const next = explicit ?? getSystemTheme()
      syncThemeDocument(next, explicit)
      listener(next)
    }
  }

  const mql = window.matchMedia?.('(prefers-color-scheme: light)')
  const onSystemChange = (): void => {
    const explicit = readExplicitThemeOverride()
    if (explicit) {
      return
    }
    const next = getSystemTheme()
    syncThemeDocument(next, null)
    listener(next)
  }

  window.addEventListener(THEME_CHANGE_EVENT, onCustom)
  window.addEventListener('storage', onStorage)
  mql?.addEventListener('change', onSystemChange)
  return () => {
    window.removeEventListener(THEME_CHANGE_EVENT, onCustom)
    window.removeEventListener('storage', onStorage)
    mql?.removeEventListener('change', onSystemChange)
  }
}

const ORB_STYLE_STORAGE_KEY = 'kc_agent_orb_style'
const ORB_STYLE_CHANGE_EVENT = 'kc-orb-style-change'

export function getAgentOrbStyle(): AgentOrbStyle {
  try {
    const direct = window.localStorage.getItem(ORB_STYLE_STORAGE_KEY)
    if (direct === 'sphere' || direct === 'ring') {
      return direct
    }
    const rawStore = window.localStorage.getItem(STORAGE_KEY)
    if (rawStore) {
      const parsed = JSON.parse(rawStore) as Partial<PersistedWorkspaceState>
      if (parsed.agent_orb_style === 'sphere' || parsed.agent_orb_style === 'ring') {
        return parsed.agent_orb_style
      }
    }
  } catch {
    // ignore storage errors
  }
  return 'sphere'
}

export function setAgentOrbStyle(style: AgentOrbStyle): void {
  try {
    window.localStorage.setItem(ORB_STYLE_STORAGE_KEY, style)
    const rawStore = window.localStorage.getItem(STORAGE_KEY)
    if (rawStore) {
      const parsed = JSON.parse(rawStore) as Partial<PersistedWorkspaceState>
      parsed.agent_orb_style = style
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(parsed))
    }
  } catch {
    // ignore storage errors
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(
      new CustomEvent(ORB_STYLE_CHANGE_EVENT, { detail: style }),
    )
  }
}

export function subscribeAgentOrbStyle(
  listener: (style: AgentOrbStyle) => void,
): () => void {
  if (typeof window === 'undefined') return () => { }

  const onCustom = (event: Event): void => {
    const detail = (event as CustomEvent<AgentOrbStyle>).detail
    if (detail === 'sphere' || detail === 'ring') {
      listener(detail)
    }
  }

  const onStorage = (event: StorageEvent): void => {
    if (event.key === ORB_STYLE_STORAGE_KEY || event.key === STORAGE_KEY) {
      const next = getAgentOrbStyle()
      listener(next)
    }
  }

  window.addEventListener(ORB_STYLE_CHANGE_EVENT, onCustom)
  window.addEventListener('storage', onStorage)
  return () => {
    window.removeEventListener(ORB_STYLE_CHANGE_EVENT, onCustom)
    window.removeEventListener('storage', onStorage)
  }
}

/**
 * Runs a full-page circular clip-path View Transition expanding outward from
 * the clicked toggle button (per Akash Hamirwasia's View Transitions pattern).
 */
export async function runThemeViewTransition(
  trigger: ReactMouseEvent<HTMLElement> | HTMLElement | null | undefined,
  applyThemeUpdate: () => void,
): Promise<void> {
  const triggerEl =
    trigger && 'currentTarget' in trigger
      ? trigger.currentTarget
      : (trigger ?? null)

  const prefersReducedMotion =
    typeof window !== 'undefined' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches

  const docWithVT = document as Document & {
    startViewTransition?: (callback: () => void) => {
      ready: Promise<void>
      finished: Promise<void>
    }
  }

  if (!docWithVT.startViewTransition || prefersReducedMotion || !triggerEl) {
    applyThemeUpdate()
    return
  }

  const { top, left, width, height } = triggerEl.getBoundingClientRect()
  const x = left + width / 2
  const y = top + height / 2
  const right = window.innerWidth - left
  const bottom = window.innerHeight - top
  const maxRadius = Math.hypot(Math.max(left, right), Math.max(top, bottom))

  const transition = docWithVT.startViewTransition(() => {
    flushSync(() => {
      applyThemeUpdate()
    })
  })

  try {
    await transition.ready
    document.documentElement.animate(
      {
        clipPath: [
          `circle(0px at ${x}px ${y}px)`,
          `circle(${maxRadius}px at ${x}px ${y}px)`,
        ],
      },
      {
        duration: 500,
        easing: 'ease-in-out',
        pseudoElement: '::view-transition-new(root)',
      },
    )
  } catch {
    // Ignore aborted view transitions
  } finally {
    void transition.finished.finally(() => {
      if (triggerEl && document.contains(triggerEl)) {
        triggerEl.focus({ preventScroll: true })
      }
    })
  }
}

export function loadWorkspaceState(): PersistedWorkspaceState {
  try {
    // Purge legacy seeded storage keys so real backend state is never shadowed by old fixtures
    try {
      window.localStorage.removeItem('kc_workspace_store_v1')
      window.localStorage.removeItem('kc_workspace_store_v2')
      window.localStorage.removeItem('kc_workspace_store_v3')
      window.localStorage.removeItem('kc_workspace_store_v4')
    } catch {
      // ignore
    }

    const explicitTheme = readExplicitThemeOverride()
    const resolvedTheme = explicitTheme ?? getSystemTheme()
    syncThemeDocument(resolvedTheme, explicitTheme)
    const resolvedOrbStyle = getAgentOrbStyle()

    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) {
      const initial: PersistedWorkspaceState = {
        ...buildInitialSeedState(),
        theme: resolvedTheme,
        agent_orb_style: resolvedOrbStyle,
      }
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(initial))
      window.localStorage.setItem(ORB_STYLE_STORAGE_KEY, resolvedOrbStyle)
      return initial
    }
    const parsed = JSON.parse(raw) as Partial<PersistedWorkspaceState>
    return {
      projects: Array.isArray(parsed.projects) ? parsed.projects : [],
      documents: Array.isArray(parsed.documents) ? parsed.documents : [],
      conversations: Array.isArray(parsed.conversations) ? parsed.conversations : [],
      messages: Array.isArray(parsed.messages) ? parsed.messages : [],
      theme: resolvedTheme,
      agent_orb_style: resolvedOrbStyle,
    }
  } catch {
    return buildInitialSeedState()
  }
}

export function saveWorkspaceState(state: PersistedWorkspaceState): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state))
    if (state.agent_orb_style) {
      window.localStorage.setItem(ORB_STYLE_STORAGE_KEY, state.agent_orb_style)
    }
  } catch {
    // ignore localStorage quota errors
  }
  if (typeof window !== 'undefined') {
    if (state.agent_orb_style) {
      window.dispatchEvent(
        new CustomEvent(ORB_STYLE_CHANGE_EVENT, { detail: state.agent_orb_style }),
      )
    }
  }
}

/**
 * Removes a project and everything scoped to it (documents, conversations,
 * messages). The backend performs a soft delete plus a cleanup job; locally
 * the rows are simply dropped.
 */
export function removeProjectFromState(
  state: PersistedWorkspaceState,
  projectUuid: string,
): PersistedWorkspaceState {
  const convoIds = new Set(
    state.conversations
      .filter((c) => c.project_uuid === projectUuid)
      .map((c) => c.convo_uuid),
  )
  return {
    ...state,
    projects: state.projects.filter((p) => p.project_uuid !== projectUuid),
    documents: state.documents.filter((d) => d.project_uuid !== projectUuid),
    conversations: state.conversations.filter((c) => !convoIds.has(c.convo_uuid)),
    messages: state.messages.filter((m) => !convoIds.has(m.convo_uuid)),
  }
}

// ---------------------------------------------------------------------------
// Web search settings (per user, not per project)
// ---------------------------------------------------------------------------

/** Managed search: Vertex grounding, fixed per-user daily allowance. */
export const MANAGED_SEARCHES_PER_USER_PER_DAY = 15

export interface SearchLimits {
  serp_per_hour: number | null
  serp_per_day: number | null
  serp_per_month: number | null
}

const SEARCH_LIMITS_KEY = 'kc_search_limits_v2'

export const DEFAULT_SEARCH_LIMITS: SearchLimits = {
  serp_per_hour: null,
  serp_per_day: null,
  serp_per_month: null,
}

/** Returns an error message, or null when the limits are valid. */
export function validateSearchLimits(limits: SearchLimits): string | null {
  const { serp_per_hour, serp_per_day, serp_per_month } = limits
  const values = [serp_per_hour, serp_per_day, serp_per_month]
  if (values.some((v) => v !== null && (!Number.isInteger(v) || v < 0))) {
    return 'Limits must be whole numbers of zero or more, or blank for unlimited.'
  }
  return null
}

function normalizeLoadedLimit(value: unknown): number | null {
  if (value === null || value === undefined) return null
  if (typeof value === 'number' && Number.isInteger(value) && value >= 0) return value
  return null
}

export function loadSearchLimits(): SearchLimits {
  try {
    const raw = window.localStorage.getItem(SEARCH_LIMITS_KEY)
    if (!raw) return DEFAULT_SEARCH_LIMITS
    const parsedRaw = JSON.parse(raw) as Partial<Record<keyof SearchLimits, unknown>>
    const parsed: SearchLimits = {
      serp_per_hour: normalizeLoadedLimit(parsedRaw.serp_per_hour),
      serp_per_day: normalizeLoadedLimit(parsedRaw.serp_per_day),
      serp_per_month: normalizeLoadedLimit(parsedRaw.serp_per_month),
    }
    return parsed
  } catch {
    return DEFAULT_SEARCH_LIMITS
  }
}

export function saveSearchLimits(limits: SearchLimits): void {
  try {
    window.localStorage.setItem(SEARCH_LIMITS_KEY, JSON.stringify(limits))
  } catch {
    // ignore localStorage quota errors
  }
}

// Browser-local API key storage with a 30-day TTL (never sent to or stored in our server DB;
// only forwarded per-request over HTTPS headers when the user triggers search/BYOK turns).
const SERP_API_KEY_STORAGE = 'kc_serp_api_key_v2'
const LLM_BYOK_KEY_STORAGE = 'kc_llm_byok_key_v2'
const LEGACY_SERP_API_KEY_STORAGE = 'kc_serp_api_key_v1'
const LEGACY_LLM_BYOK_KEY_STORAGE = 'kc_llm_byok_key_v1'
export const API_KEY_TTL_DAYS = 30
const API_KEY_TTL_MS = API_KEY_TTL_DAYS * 24 * 60 * 60 * 1000

interface StoredApiKeyEntry {
  value: string
  savedAt: number
  expiresAt: number
}

function readStoredApiKey(storageKey: string, legacyKey: string): string | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(storageKey)
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<StoredApiKeyEntry>
      if (
        typeof parsed?.value === 'string' &&
        parsed.value.trim() &&
        typeof parsed.expiresAt === 'number' &&
        Date.now() < parsed.expiresAt
      ) {
        return parsed.value.trim()
      }
      window.localStorage.removeItem(storageKey)
    }
    const legacy = window.localStorage.getItem(legacyKey)
    if (legacy && legacy.trim()) {
      writeStoredApiKey(storageKey, legacy.trim())
      window.localStorage.removeItem(legacyKey)
      return legacy.trim()
    }
  } catch {
    // ignore storage errors
  }
  return null
}

function writeStoredApiKey(storageKey: string, value: string | null): void {
  if (typeof window === 'undefined') return
  try {
    if (!value || !value.trim()) {
      window.localStorage.removeItem(storageKey)
      return
    }
    const now = Date.now()
    const entry: StoredApiKeyEntry = {
      value: value.trim(),
      savedAt: now,
      expiresAt: now + API_KEY_TTL_MS,
    }
    window.localStorage.setItem(storageKey, JSON.stringify(entry))
  } catch {
    // ignore storage quota errors
  }
}

let serpApiKeyCache: string | null = readStoredApiKey(
  SERP_API_KEY_STORAGE,
  LEGACY_SERP_API_KEY_STORAGE,
)
let llmByokKeyCache: string | null = readStoredApiKey(
  LLM_BYOK_KEY_STORAGE,
  LEGACY_LLM_BYOK_KEY_STORAGE,
)

const apiKeyListeners = new Set<() => void>()

function notifyApiKeyListeners(): void {
  for (const listener of apiKeyListeners) {
    try {
      listener()
    } catch {
      // ignore listener errors
    }
  }
}

export function subscribeApiKeys(listener: () => void): () => void {
  apiKeyListeners.add(listener)
  return () => {
    apiKeyListeners.delete(listener)
  }
}

export function getSerpApiKey(): string | null {
  if (!serpApiKeyCache) {
    serpApiKeyCache = readStoredApiKey(SERP_API_KEY_STORAGE, LEGACY_SERP_API_KEY_STORAGE)
  }
  return serpApiKeyCache
}

export function setSerpApiKey(key: string | null): void {
  const clean = key && key.trim() ? key.trim() : null
  serpApiKeyCache = clean
  writeStoredApiKey(SERP_API_KEY_STORAGE, clean)
  notifyApiKeyListeners()
}

export function getLlmByokKey(): string | null {
  if (!llmByokKeyCache) {
    llmByokKeyCache = readStoredApiKey(LLM_BYOK_KEY_STORAGE, LEGACY_LLM_BYOK_KEY_STORAGE)
  }
  return llmByokKeyCache
}

export function setLlmByokKey(key: string | null): void {
  const clean = key && key.trim() ? key.trim() : null
  llmByokKeyCache = clean
  writeStoredApiKey(LLM_BYOK_KEY_STORAGE, clean)
  notifyApiKeyListeners()
}

function mapApiProjectToWorkspace(
  row: ProjectRecord,
  existing?: WorkspaceProject,
  metaMap?: Record<string, ProjectLocalMeta>,
): WorkspaceProject {
  const localMeta = metaMap?.[row.project_uuid]
  const resolvedDescription =
    row.description !== undefined
      ? (row.description ?? '')
      : (localMeta?.description ?? existing?.description ?? '')
  return {
    project_uuid: row.project_uuid,
    name: row.name,
    description: resolvedDescription,
    summary_md: row.summary_md !== undefined ? row.summary_md : existing?.summary_md ?? null,
    summary_updated_at:
      row.summary_updated_at !== undefined
        ? row.summary_updated_at
        : existing?.summary_updated_at ?? null,
    summary_status: row.summary_status ?? existing?.summary_status ?? 'idle',
    summary_error: row.summary_error !== undefined ? row.summary_error : existing?.summary_error ?? null,
    summary_source_count:
      row.summary_source_count !== undefined
        ? row.summary_source_count
        : existing?.summary_source_count ?? 0,
    created_by: row.created_by || existing?.created_by || 'current_user',
    role: row.role,
    max_members: row.max_members ?? existing?.max_members ?? 4,
    max_docs: row.max_docs ?? existing?.max_docs ?? 50,
    max_chunks: row.max_chunks ?? existing?.max_chunks ?? 15000,
    max_graph_nodes: row.max_graph_nodes ?? existing?.max_graph_nodes ?? 1000,
    daily_llm_calls: row.daily_llm_calls ?? existing?.daily_llm_calls ?? 150,
    daily_uploads: row.daily_uploads ?? existing?.daily_uploads ?? 25,
    created_at: row.created_at || existing?.created_at || new Date().toISOString(),
    doc_count: row.doc_count ?? existing?.doc_count,
    convo_count: row.convo_count ?? existing?.convo_count,
    member_count: row.member_count ?? existing?.member_count,
    pending_invite_count: row.pending_invite_count ?? existing?.pending_invite_count,
    invites: (row.invites || []).map((inv) => ({
      invite_uuid: inv.invite_uuid,
      project_uuid: inv.project_uuid,
      email: inv.email,
      role: inv.role,
      invited_by: inv.invited_by,
      expires_at: inv.expires_at || new Date(Date.now() + 7 * 86400000).toISOString(),
      accepted_at: inv.accepted_at,
      created_at: inv.created_at || new Date().toISOString(),
    })),
    memory: localMeta?.memory ?? existing?.memory,
    memory_enabled: localMeta?.memory_enabled ?? existing?.memory_enabled ?? true,
  }
}

export function mapApiDocumentToWorkspace(doc: ProjectDocumentRecord): WorkspaceDocument {
  return {
    doc_uuid: doc.doc_uuid,
    project_uuid: doc.project_uuid,
    filename: doc.filename,
    doc_hash: doc.doc_hash,
    uploaded_by: doc.uploaded_by,
    mime_type: doc.mime_type || 'application/octet-stream',
    size_bytes: doc.size_bytes ?? 0,
    storage_path: doc.storage_path || '',
    status: doc.status,
    doc_kind: (doc.doc_kind as DocumentKind) || inferDocKind(doc.filename),
    description:
      doc.description ||
      (doc.status === 'failed'
        ? doc.error || 'Document ingestion failed.'
        : doc.status === 'ready'
          ? 'Indexed and ready for retrieval.'
          : `Queued for background parsing (${doc.status})...`),
    page_count: doc.page_count,
    error: doc.error,
    created_at: doc.created_at || new Date().toISOString(),
  }
}

export function mapApiConversationToWorkspace(
  convo: ConversationApiRecord,
): WorkspaceConversation {
  return {
    convo_uuid: convo.convo_uuid,
    project_uuid: convo.project_uuid,
    created_by: convo.created_by,
    title: convo.title || 'New conversation',
    visibility: convo.visibility,
    kind: convo.kind ?? 'normal',
    session_uuid: convo.session_uuid ?? null,
    board_count: convo.board_count ?? 0,
    excluded_doc_uuids: convo.excluded_doc_uuids || [],
    summary: convo.summary ?? null,
    compacted_message_count: convo.compacted_message_count ?? 0,
    compacted_at: convo.compacted_at ?? null,
    message_count: convo.message_count ?? 0,
    max_messages: convo.max_messages ?? 200,
    has_active_turn: Boolean(convo.has_active_turn),
    created_at: convo.created_at || new Date().toISOString(),
    updated_at: convo.updated_at || convo.created_at || new Date().toISOString(),
  }
}

export function mapApiCitationToWorkspace(
  cit: ConversationCitationApiRecord,
  idx: number,
): MessageCitation {
  return {
    citation_id: cit.citation_id || `cit-${idx + 1}`,
    source_kind: cit.source_kind === 'node' ? 'chunk' : cit.source_kind,
    source_id: cit.source_id,
    doc_uuid: cit.doc_uuid ?? undefined,
    filename: cit.filename || 'Document Source',
    heading_path: cit.heading_path || 'Retrieved Section',
    page_label: cit.page_label || 'p. 1, ¶ 1',
    page_start: cit.page_start,
    page_end: cit.page_end,
    para_start: cit.para_start,
    para_end: cit.para_end,
    excerpt: cit.excerpt || '',
    rank: cit.rank || idx + 1,
    score: cit.score || 'Verified',
  }
}

export function mapApiMessageToWorkspace(
  msg: ConversationMessageApiRecord,
): WorkspaceMessage {
  return {
    message_uuid: msg.message_uuid,
    convo_uuid: msg.convo_uuid,
    user_uuid: msg.user_uuid,
    content: msg.content || (msg.error ? `Error: ${msg.error}` : ''),
    type: msg.type,
    status: msg.status,
    mode: msg.mode || 'managed',
    model: msg.model || 'gemini-2.5-flash',
    effort: 'medium',
    research_mode: 'normal',
    input_tokens: msg.input_tokens || 0,
    output_tokens: msg.output_tokens || 0,
    source_scope: msg.source_scope || [],
    citations: (msg.citations || []).map(mapApiCitationToWorkspace),
    trace_steps: [],
    error: msg.error,
    created_at: msg.created_at || new Date().toISOString(),
  }
}

export async function syncProjectsWithBackend(
  idToken: string | undefined,
  currentState: PersistedWorkspaceState,
): Promise<WorkspaceProject[]> {
  const token = getEffectiveIdToken(idToken)
  if (!token) {
    return []
  }
  const remoteRows = await fetchProjectsApi(token)
  const existingById = new Map(
    currentState.projects.map((p) => [p.project_uuid, p]),
  )
  const metaMap = readAllProjectLocalMeta()
  return remoteRows.map((row) =>
    mapApiProjectToWorkspace(row, existingById.get(row.project_uuid), metaMap),
  )
}

export async function syncProjectWorkspaceData(
  idToken: string | undefined,
  projectUuid: string,
): Promise<{
  documents: WorkspaceDocument[]
  conversations: WorkspaceConversation[]
}> {
  const token = getEffectiveIdToken(idToken)
  if (!token) {
    throw new Error('Authentication required to load project workspace data.')
  }
  const [docsRows, convosRows] = await Promise.all([
    fetchProjectDocumentsApi(token, projectUuid),
    fetchConversationsApi(token, projectUuid),
  ])
  return {
    documents: docsRows.map(mapApiDocumentToWorkspace),
    conversations: convosRows.map(mapApiConversationToWorkspace),
  }
}

export async function createWorkspaceProject(
  idToken: string | undefined,
  userUid: string,
  input: CreateWorkspaceInput,
): Promise<WorkspaceProject> {
  const token = getEffectiveIdToken(idToken)
  if (!token) {
    throw new Error('Sign in required to create a workspace.')
  }
  const cleanName = input.name.trim()
  const cleanDesc = input.description.trim()
  const created = await createProjectApi(token, cleanName)

  saveProjectLocalMeta(created.project_uuid, {
    description:
      cleanDesc ||
      'Shared knowledge workspace for document ingestion, cited RAG retrieval, and decision graph tracking.',
    memory_enabled: true,
  })

  const createdInvites: ProjectInviteRecord[] = []
  for (const inv of input.invites.filter((i) => i.email.trim().length > 0).slice(0, 3)) {
    const savedInv = await createProjectInviteApi(
      token,
      created.project_uuid,
      inv.email.trim().toLowerCase(),
      inv.role,
    )
    createdInvites.push({
      invite_uuid: savedInv.invite_uuid,
      project_uuid: savedInv.project_uuid,
      email: savedInv.email,
      role: savedInv.role,
      invited_by: savedInv.invited_by || userUid,
      expires_at: savedInv.expires_at || new Date(Date.now() + 7 * 86400000).toISOString(),
      accepted_at: savedInv.accepted_at,
      created_at: savedInv.created_at || new Date().toISOString(),
    })
  }

  const metaMap = readAllProjectLocalMeta()
  const hydrated = mapApiProjectToWorkspace(created, undefined, metaMap)
  hydrated.invites = createdInvites
  return hydrated
}

export function inferDocKind(filename: string): DocumentKind {
  const lower = filename.toLowerCase()
  if (lower.endsWith('.png') || lower.endsWith('.jpg') || lower.endsWith('.jpeg')) {
    if (lower.includes('diagram') || lower.includes('arch') || lower.includes('topology')) {
      return 'architecture_diagram'
    }
    if (lower.includes('screen') || lower.includes('ui')) {
      return 'screenshot'
    }
    return 'photo'
  }
  if (lower.endsWith('.csv') || lower.endsWith('.xlsx')) {
    return 'table'
  }
  return 'other'
}

export async function enqueueWorkspaceDocuments(
  idToken: string | undefined,
  projectUuid: string,
  files: File[],
  onProgress?: (statusText: string) => void,
): Promise<{ uploaded: WorkspaceDocument[]; duplicates: string[]; errors: string[] }> {
  const token = getEffectiveIdToken(idToken)
  if (!token) {
    throw new Error('Sign in required to upload source documents.')
  }

  const errors: string[] = []
  const validFiles: File[] = []
  for (const file of files) {
    const validationError = validateUploadFile(file)
    if (validationError) {
      errors.push(validationError)
    } else {
      validFiles.push(file)
    }
  }
  if (validFiles.length === 0) {
    if (errors.length > 0) throw new Error(errors.join(' '))
    return { uploaded: [], duplicates: [], errors: [] }
  }

  // Enqueue every file onto the Postgres job queue concurrently (bounded) so a page refresh never drops remaining files.
  const uploadedIds = new Set<string>()
  const duplicates: string[] = []
  const MAX_CONCURRENT_UPLOADS = 3
  let completedCount = 0
  let nextIndex = 0

  onProgress?.(
    validFiles.length > 1
      ? `Uploading ${validFiles.length} files to background queue...`
      : `Uploading ${validFiles[0].name} to background queue...`,
  )

  const runUploadWorker = async (): Promise<void> => {
    while (nextIndex < validFiles.length) {
      const idx = nextIndex
      nextIndex += 1
      const file = validFiles[idx]
      try {
        const res = await uploadDocumentApi(token, projectUuid, file, true)
        if (res.duplicate) {
          duplicates.push(file.name)
        } else {
          uploadedIds.add(res.doc_uuid)
        }
      } catch (err) {
        errors.push(
          err instanceof Error ? `${file.name}: ${err.message}` : `Failed to upload ${file.name}.`,
        )
      } finally {
        completedCount += 1
        if (validFiles.length > 1 && completedCount < validFiles.length) {
          onProgress?.(`Queued ${completedCount}/${validFiles.length} files...`)
        }
      }
    }
  }

  const workerCount = Math.min(MAX_CONCURRENT_UPLOADS, validFiles.length)
  await Promise.all(Array.from({ length: workerCount }, () => runUploadWorker()))

  const docs = await fetchProjectDocumentsApi(token, projectUuid, { forceRefresh: true })
  const uploaded = docs
    .filter((d) => uploadedIds.has(d.doc_uuid))
    .map(mapApiDocumentToWorkspace)
  return { uploaded, duplicates, errors }
}

export interface ResearchTaskProgress {
  task_id: string
  objective?: string
  owns?: string[]
  specialty?: string
  status: ResearchTaskStatus
  verified_findings?: number
  escalated?: boolean
  last_tool?: string
}

export interface ResearchRunLiveState {
  run: ResearchRun
  events: ResearchEvent[]
  wave: number
  tasks: Record<string, ResearchTaskProgress>
  clarifications: ResearchClarification[]
  evidenceCount: number
  verifiedFindingsCount: number
  traceSteps: MessageTraceStep[]
  lastEventId: number
  streamConnected: boolean
  errorMessage?: string | null
}

function normalizeResearchClarifications(raw: unknown): ResearchClarification[] {
  if (!Array.isArray(raw)) return []
  const out: ResearchClarification[] = []
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue
    const rec = item as Record<string, unknown>
    const answer = String(rec.answer ?? '').trim()
    if (!answer) continue
    const question = String(rec.question ?? '').trim()
    out.push({ question, answer })
  }
  return out
}

const TERMINAL_RESEARCH_STATUSES = new Set<ResearchRunStatus>([
  'completed',
  'failed',
  'cancelled',
])

export function isResearchRunTerminal(status: ResearchRunStatus): boolean {
  return TERMINAL_RESEARCH_STATUSES.has(status)
}

export function createInitialResearchRunState(run: ResearchRun): ResearchRunLiveState {
  const base: ResearchRunLiveState = {
    run,
    events: [],
    wave: 0,
    tasks: {},
    clarifications: normalizeResearchClarifications(run.clarifications),
    evidenceCount: run.report?.citations?.length ?? 0,
    verifiedFindingsCount: 0,
    traceSteps: [],
    lastEventId: 0,
    streamConnected: false,
    errorMessage: null,
  }
  return syncResearchRunSnapshot(base, run)
}

export function syncResearchRunSnapshot(
  state: ResearchRunLiveState,
  run: ResearchRun,
): ResearchRunLiveState {
  const nextTasks: Record<string, ResearchTaskProgress> = { ...state.tasks }
  if (run.pending_interrupt?.type === 'approve_plan') {
    for (const t of run.pending_interrupt.tasks) {
      nextTasks[t.task_id] = {
        ...nextTasks[t.task_id],
        task_id: t.task_id,
        objective: t.objective,
        owns: t.owns,
        specialty: t.specialty,
        status: t.status,
      }
    }
  }
  const snapshotClarifications = normalizeResearchClarifications(run.clarifications)
  const reportCitationCount = run.report?.citations?.length ?? 0
  return {
    ...state,
    run,
    tasks: nextTasks,
    clarifications:
      snapshotClarifications.length > 0 ? snapshotClarifications : state.clarifications,
    evidenceCount: Math.max(state.evidenceCount, reportCitationCount),
  }
}

function upsertTraceStep(
  steps: MessageTraceStep[],
  nextStep: MessageTraceStep,
): MessageTraceStep[] {
  const idx = steps.findIndex((s) => s.id === nextStep.id)
  if (idx >= 0) {
    return steps.map((s, i) => (i === idx ? nextStep : s))
  }
  return [...steps, nextStep]
}

export function applyResearchEventToState(
  state: ResearchRunLiveState,
  event: ResearchEvent,
): ResearchRunLiveState {
  if (event.event_id <= state.lastEventId) {
    return state
  }

  const p = event.payload || {}
  const nextEvents = [...state.events, event]
  let wave = state.wave
  const tasks: Record<string, ResearchTaskProgress> = { ...state.tasks }
  let clarifications = state.clarifications
  let evidenceCount = state.evidenceCount
  let verifiedFindingsCount = state.verifiedFindingsCount
  let traceSteps = state.traceSteps
  let errorMessage = state.errorMessage ?? null

  switch (event.kind) {
    case 'analyse_completed': {
      const qCount = Number(p.question_count ?? 0)
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-analyse',
        kind: 'reasoning',
        title:
          qCount > 0
            ? `Analysed question (${qCount} clarifying question${qCount === 1 ? '' : 's'})`
            : 'Analysed question, moving to requirements',
      })
      break
    }
    case 'clarify_requested': {
      const questions = Array.isArray(p.questions) ? p.questions : []
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-clarify',
        kind: 'reasoning',
        title: `Waiting for clarification (${questions.length} question${questions.length === 1 ? '' : 's'})`,
        status: 'pending',
      })
      break
    }
    case 'clarify_completed': {
      const skipped = Boolean(p.skipped)
      const count = Number(p.answer_count ?? 0)
      const eventClarifications = normalizeResearchClarifications(p.clarifications)
      if (eventClarifications.length > 0) {
        clarifications = eventClarifications
      }
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-clarify',
        kind: 'reasoning',
        title: skipped
          ? 'Clarifications skipped'
          : `Clarifications received (${count} answer${count === 1 ? '' : 's'})`,
      })
      break
    }
    case 'requirements_extracted': {
      const count = Number(p.count ?? 0)
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-reqs',
        kind: 'reasoning',
        title: `Extracted ${count} research requirement${count === 1 ? '' : 's'}`,
      })
      break
    }
    case 'plan_created': {
      const taskIds = Array.isArray(p.task_ids) ? (p.task_ids as string[]) : []
      const round = Number(p.repair_round ?? 0)
      for (const tid of taskIds) {
        if (!tasks[tid]) {
          tasks[tid] = { task_id: tid, status: 'pending' }
        }
      }
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-plan-${round}`,
        kind: 'reasoning',
        title: `Drafted research plan (${taskIds.length || Number(p.task_count ?? 0)} tasks)`,
        description: round > 0 ? `Repair round ${round}` : undefined,
      })
      break
    }
    case 'plan_validated': {
      const valid = Boolean(p.valid)
      const vCount = Number(p.violation_count ?? 0)
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-validate-${Number(p.repair_round ?? 0)}`,
        kind: 'reasoning',
        title: valid
          ? 'Plan passed validation checks'
          : `Plan validation flagged ${vCount} warning${vCount === 1 ? '' : 's'}`,
        status: valid ? undefined : 'pending',
      })
      break
    }
    case 'approval_requested': {
      const taskCount = Number(p.task_count ?? 0)
      const reqCount = Number(p.requirement_count ?? 0)
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-approval',
        kind: 'reasoning',
        title: `Awaiting plan approval (${reqCount} requirements, ${taskCount} tasks)`,
        status: 'pending',
      })
      break
    }
    case 'plan_edited': {
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-approval',
        kind: 'reasoning',
        title: 'Re-planning with your edits...',
        status: 'running',
      })
      break
    }
    case 'plan_approved': {
      const taskCount = Number(p.task_count ?? 0)
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-approval',
        kind: 'reasoning',
        title: `Plan approved (${taskCount} tasks queued)`,
      })
      break
    }
    case 'wave_dispatched': {
      wave = Math.max(wave, Number(p.wave ?? wave + 1))
      const taskIds = Array.isArray(p.task_ids) ? (p.task_ids as string[]) : []
      for (const tid of taskIds) {
        tasks[tid] = {
          ...(tasks[tid] ?? { task_id: tid }),
          task_id: tid,
          status: 'running',
        }
      }
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-wave-${wave}`,
        kind: 'reasoning',
        title: `Wave ${wave} dispatched`,
        description: taskIds.length > 0 ? taskIds.join(', ') : undefined,
        status: 'running',
      })
      break
    }
    case 'subagent_started': {
      const tid = String(p.task_id || '')
      if (tid) {
        const specialty = typeof p.specialty === 'string' ? p.specialty : tasks[tid]?.specialty
        tasks[tid] = {
          ...(tasks[tid] ?? { task_id: tid }),
          task_id: tid,
          specialty,
          status: 'running',
        }
        traceSteps = upsertTraceStep(traceSteps, {
          id: `dr-task-${tid}`,
          kind: 'rag_hybrid',
          title: `${tid}: ${specialty || 'Running sub-agent'}`,
          status: 'running',
        })
      }
      break
    }
    case 'subagent_tool': {
      const tid = String(p.task_id || '')
      const toolTitle =
        typeof p.title === 'string'
          ? p.title
          : typeof p.kind === 'string'
            ? p.kind
            : 'Tool lookup'
      const toolKind = String(p.kind || '')
      if (toolKind === 'rag_hybrid' || toolKind === 'graph_query' || toolKind === 'web_search') {
        evidenceCount += 1
      }
      if (tid) {
        tasks[tid] = {
          ...(tasks[tid] ?? { task_id: tid, status: 'running' }),
          task_id: tid,
          last_tool: toolTitle,
        }
        traceSteps = upsertTraceStep(traceSteps, {
          id: `dr-task-${tid}`,
          kind:
            toolKind === 'graph_query'
              ? 'graph_query'
              : toolKind === 'web_search'
                ? 'web_search'
                : 'rag_hybrid',
          title: `${tid}: ${tasks[tid]?.specialty || 'Researching'}`,
          description: toolTitle,
          status: 'running',
        })
      }
      break
    }
    case 'subagent_escalated': {
      const tid = String(p.task_id || '')
      if (tid) {
        tasks[tid] = {
          ...(tasks[tid] ?? { task_id: tid, status: 'running' }),
          task_id: tid,
          escalated: true,
        }
        const rawReason = typeof p.reason === 'string' ? p.reason.split('\n')[0].trim() : ''
        const shortReason =
          rawReason.length > 140 ? `${rawReason.slice(0, 139)}…` : rawReason || undefined
        traceSteps = upsertTraceStep(traceSteps, {
          id: `dr-task-${tid}`,
          kind: 'reasoning',
          title: `${tid}: Escalated to reasoning tier`,
          description: shortReason,
          status: 'running',
        })
      }
      break
    }
    case 'subagent_finished': {
      const tid = String(p.task_id || '')
      const rawStatus = String(p.status || 'complete') as ResearchTaskStatus
      const verified = Number(p.verified_findings ?? 0)
      verifiedFindingsCount += verified
      evidenceCount = Math.max(evidenceCount, verifiedFindingsCount)
      if (tid) {
        tasks[tid] = {
          ...(tasks[tid] ?? { task_id: tid }),
          task_id: tid,
          status: rawStatus,
          verified_findings: verified,
          escalated: Boolean(p.escalated ?? tasks[tid]?.escalated),
        }
        traceSteps = upsertTraceStep(traceSteps, {
          id: `dr-task-${tid}`,
          kind: 'rag_hybrid',
          title: `${tid}: ${tasks[tid]?.specialty || 'Sub-agent'} (${rawStatus})`,
          description: `${verified} verified finding${verified === 1 ? '' : 's'}`,
          status: rawStatus === 'failed' ? 'error' : undefined,
        })
      }
      break
    }
    case 'wave_assessed': {
      const w = Number(p.wave ?? wave)
      wave = Math.max(wave, w)
      const reason = typeof p.reason === 'string' ? p.reason.replace(/_/g, ' ') : 'assessed'
      const added = p.new_verified !== undefined ? ` · +${Number(p.new_verified)} verified` : ''
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-wave-${w}`,
        kind: 'reasoning',
        title: `Wave ${w} complete (${reason}${added})`,
      })
      break
    }
    case 'followup_tasks_created': {
      const taskIds = Array.isArray(p.task_ids) ? (p.task_ids as string[]) : []
      for (const tid of taskIds) {
        if (!tasks[tid]) {
          tasks[tid] = { task_id: tid, status: 'pending' }
        }
      }
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-followup-${event.event_id}`,
        kind: 'reasoning',
        title: `Spawned ${taskIds.length} follow-up task${taskIds.length === 1 ? '' : 's'}`,
        description: taskIds.join(', '),
      })
      break
    }
    case 'conflicts_detected': {
      const count = Number(p.count ?? (Array.isArray(p.conflicts) ? p.conflicts.length : 0))
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-conflicts-${event.event_id}`,
        kind: 'reasoning',
        title: `Conflicting sources detected (${count}), waiting for your input`,
        status: 'pending',
      })
      break
    }
    case 'conflicts_resolved': {
      const resolvedCount = Number(p.resolved_count ?? 0)
      const hasPriority = Boolean(p.has_source_priority)
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-conflicts-resolved-${event.event_id}`,
        kind: 'reasoning',
        title: hasPriority
          ? 'Applied source priority & resumed'
          : resolvedCount > 0
            ? `Resolved ${resolvedCount} conflict${resolvedCount === 1 ? '' : 's'}, resuming`
            : 'Proceeding with noted conflicts',
      })
      break
    }
    case 'cap_hit': {
      const reason = p.reason === 'global' ? 'Global daily cap' : 'Per-run LLM budget'
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-cap-${event.event_id}`,
        kind: 'reasoning',
        title: `Paused: ${reason} reached`,
        status: 'pending',
      })
      break
    }
    case 'cap_hit_resolved': {
      const choice = String(p.choice || 'report_now')
      traceSteps = upsertTraceStep(traceSteps, {
        id: `dr-cap-res-${event.event_id}`,
        kind: 'reasoning',
        title:
          choice === 'wait'
            ? 'Scheduled to resume after daily reset'
            : 'Proceeding to write report now',
      })
      break
    }
    case 'run_paused_for_reset': {
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-paused-reset',
        kind: 'reasoning',
        title: 'Paused until daily reset',
        description: typeof p.resets_at === 'string' ? `Resets at ${p.resets_at}` : undefined,
        status: 'pending',
      })
      break
    }
    case 'report_drafted': {
      const secCount = Number(p.section_count ?? 0)
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-report-draft',
        kind: 'reasoning',
        title: `Drafted report (${secCount} section${secCount === 1 ? '' : 's'})`,
      })
      break
    }
    case 'report_verified': {
      const kept = Number(p.kept_sentences ?? 0)
      const citationCount = Number(p.citation_count ?? 0)
      evidenceCount = Math.max(evidenceCount, citationCount)
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-report-verify',
        kind: 'reasoning',
        title: `Verified report citations (${kept} claims · ${citationCount} sources)`,
      })
      break
    }
    case 'report_polished': {
      const docType = typeof p.document_type === 'string' && p.document_type ? p.document_type : 'document'
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-report-polish',
        kind: 'reasoning',
        title: `Formatted submission-ready ${docType}`,
      })
      break
    }
    case 'run_finished': {
      const citationCount = Number(p.citation_count ?? 0)
      evidenceCount = Math.max(evidenceCount, citationCount)
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-finished',
        kind: 'reasoning',
        title: 'Deep research complete',
        description: `${citationCount} verified citation${citationCount === 1 ? '' : 's'}`,
      })
      break
    }
    case 'run_failed': {
      errorMessage = typeof p.error === 'string' ? p.error : 'Deep research run failed.'
      traceSteps = upsertTraceStep(traceSteps, {
        id: 'dr-failed',
        kind: 'reasoning',
        title: 'Deep research failed',
        description: errorMessage,
        status: 'error',
      })
      break
    }
    default:
      break
  }

  return {
    ...state,
    events: nextEvents,
    wave,
    tasks,
    clarifications,
    evidenceCount,
    verifiedFindingsCount,
    traceSteps,
    lastEventId: event.event_id,
    errorMessage,
  }
}

export function formatResearchReportCitations(
  report: ResearchReport | null | undefined,
  docs: WorkspaceDocument[],
): MessageCitation[] {
  if (!report?.citations?.length) return []
  return report.citations.map((item, idx) => {
    const matchedDoc = item.doc_uuid
      ? docs.find((d) => d.doc_uuid === item.doc_uuid)
      : undefined
    const filename =
      item.title ||
      matchedDoc?.filename ||
      (item.type === 'url' && item.url ? item.url : item.id)
    const pageLabel =
      item.type === 'url'
        ? 'web'
        : item.type === 'user'
          ? 'prompt'
          : item.page !== null && item.page !== undefined
            ? `p. ${item.page}`
            : item.type === 'node'
              ? 'graph'
              : 'excerpt'
    return {
      citation_id: `dr-cit-${item.id}-${idx + 1}`,
      source_kind: item.type,
      source_id: item.type === 'url' && item.url ? item.url : item.id,
      doc_uuid: item.doc_uuid ?? undefined,
      filename,
      heading_path:
        item.type === 'node'
          ? 'Knowledge Graph Entity'
          : item.type === 'url'
            ? 'Web Source'
            : item.type === 'user'
              ? 'User-Provided Context'
              : 'Verified Passage',
      page_label: pageLabel,
      page_start: item.page ?? undefined,
      page_end: item.page ?? undefined,
      excerpt: (item.text || '').slice(0, 260),
      rank: idx + 1,
      score: 'Verified',
    }
  })
}

export function buildResearchReportMarkdownBody(report: ResearchReport): string {
  if (report.deliverable_markdown && report.deliverable_markdown.trim()) {
    return report.deliverable_markdown.trim()
  }
  if (report.sections && report.sections.length > 0) {
    const parts: string[] = []
    if (report.title) parts.push(`# ${report.title}`)
    if (report.executive_summary) parts.push(report.executive_summary)
    for (const sec of report.sections) {
      const body = sec.sentences
        .map((s) => s.text)
        .filter(Boolean)
        .join(' ')
      if (body) {
        parts.push(`## ${sec.heading}\n\n${body}`)
      }
    }
    return parts.join('\n\n')
  }
  return report.markdown || report.executive_summary || ''
}

const SNAPSHOT_REFRESH_EVENT_KINDS = new Set([
  'clarify_requested',
  'approval_requested',
  'plan_approved',
  'conflicts_detected',
  'cap_hit',
  'run_paused_for_reset',
  'run_finished',
  'run_failed',
  'run_cancelled',
])

function snapshotMatchesEvent(run: ResearchRun, eventKind?: string): boolean {
  if (!eventKind) return true
  switch (eventKind) {
    case 'clarify_requested':
      return run.pending_interrupt?.type === 'clarify' || isResearchRunTerminal(run.status)
    case 'approval_requested':
      return run.pending_interrupt?.type === 'approve_plan' || isResearchRunTerminal(run.status)
    case 'conflicts_detected':
      return run.pending_interrupt?.type === 'resolve_conflicts' || isResearchRunTerminal(run.status)
    case 'cap_hit':
      return run.pending_interrupt?.type === 'cap_hit' || isResearchRunTerminal(run.status)
    case 'run_paused_for_reset':
      return Boolean(run.resume_after) || run.status === 'paused' || isResearchRunTerminal(run.status)
    case 'run_finished':
      return run.status === 'completed' && Boolean(run.report)
    case 'run_failed':
    case 'run_cancelled':
      return isResearchRunTerminal(run.status)
    default:
      return true
  }
}

export async function subscribeResearchRun(params: {
  idToken: string
  projectUuid: string
  runUuid: string
  initialRun?: ResearchRun
  after?: number
  signal?: AbortSignal
  onStateChange: (next: ResearchRunLiveState) => void
  onError?: (err: unknown) => void
}): Promise<ResearchRunLiveState> {
  const { idToken, projectUuid, runUuid, signal, onStateChange, onError } = params
  const baseRun =
    params.initialRun ?? (await fetchResearchRunApi(idToken, projectUuid, runUuid))
  let current = createInitialResearchRunState(baseRun)
  current = { ...current, streamConnected: !isResearchRunTerminal(baseRun.status) }
  onStateChange(current)

  if (isResearchRunTerminal(baseRun.status)) {
    return current
  }

  let refreshSeq = 0
  const waitMs = (ms: number): Promise<void> =>
    new Promise((resolve) => {
      if (signal?.aborted) {
        resolve()
        return
      }
      const timer = window.setTimeout(() => {
        signal?.removeEventListener('abort', onAbort)
        resolve()
      }, ms)
      const onAbort = () => {
        window.clearTimeout(timer)
        resolve()
      }
      signal?.addEventListener('abort', onAbort, { once: true })
    })

  // Events in research_events commit independently before LangGraph finishes checkpointing
  // and updating research_runs.pending_interrupt / report. Retry briefly until the DB row commits.
  const refreshRunSnapshot = async (expectedEventKind?: string): Promise<void> => {
    if (signal?.aborted) return
    const mySeq = ++refreshSeq
    const delays = expectedEventKind ? [0, 250, 500, 1000, 1500, 2000] : [0]
    for (const delay of delays) {
      if (signal?.aborted || mySeq !== refreshSeq) return
      if (delay > 0) {
        await waitMs(delay)
      }
      if (signal?.aborted || mySeq !== refreshSeq) return
      try {
        const latest = await fetchResearchRunApi(idToken, projectUuid, runUuid)
        if (signal?.aborted || mySeq !== refreshSeq) return
        current = syncResearchRunSnapshot(current, latest)
        if (isResearchRunTerminal(latest.status)) {
          current = { ...current, streamConnected: false }
        }
        onStateChange(current)
        if (snapshotMatchesEvent(latest, expectedEventKind)) {
          return
        }
      } catch {
        // Non-fatal snapshot refresh failure; try next backoff step
      }
    }
  }

  void refreshRunSnapshot()

  await streamResearchEvents(idToken, projectUuid, runUuid, {
    after: params.after ?? 0,
    signal,
    onEvent: (ev) => {
      current = applyResearchEventToState(current, ev)
      onStateChange(current)
      if (SNAPSHOT_REFRESH_EVENT_KINDS.has(ev.kind)) {
        void refreshRunSnapshot(ev.kind)
      }
    },
    onError: (err) => {
      onError?.(err)
    },
  })

  if (!signal?.aborted) {
    await refreshRunSnapshot('run_finished')
    current = {
      ...current,
      streamConnected: false,
    }
    onStateChange(current)
  }
  return current
}

export async function queryWorkspaceAgent(params: {
  idToken?: string
  projectUuid: string
  convoUuid: string
  query: string
  includedDocs: WorkspaceDocument[]
  excludedDocUuids: string[]
  mode: ExecutionMode
  model: string
  modelSet?: ResearchModelSet
  webEnabled?: boolean
  effort: EffortLevel
  researchMode: AgentQueryMode
  ephemeralAttachments?: EphemeralAttachmentPayload[]
  attachedDocNames?: string[]
  signal?: AbortSignal
  onInit?: (init: {
    message_uuid?: string | null
    human_message_uuid?: string | null
    research_run_uuid?: string | null
  }) => void
  onTraceUpdate?: (steps: MessageTraceStep[]) => void
  onResearchRunUpdate?: (run: ResearchRun) => void
}): Promise<{
  content: string
  cancelled?: boolean
  citations: MessageCitation[]
  visitedResources?: VisitedResourceItem[]
  traceSteps: MessageTraceStep[]
  artifacts?: ArtifactRecord[]
  conversationTitle?: string | null
  inputTokens: number
  outputTokens: number
  humanMessageUuid?: string | null
  aiMessageUuid?: string | null
  researchRun?: ResearchRun | null
  compaction?: {
    compacted: boolean
    summary?: string | null
    newly_compacted_messages?: number
    compacted_message_count?: number
    compacted_at?: string | null
  } | null
  window?: {
    message_count: number
    max_messages: number
    compacted_message_count: number
    has_summary: boolean
  } | null
  windowFull?: boolean
}> {
  const {
    idToken,
    projectUuid,
    convoUuid,
    query,
    includedDocs,
    excludedDocUuids,
    researchMode,
    signal,
    onInit,
    onTraceUpdate,
    onResearchRunUpdate,
  } = params

  const token = getEffectiveIdToken(idToken)
  if (!token) {
    return {
      content: 'Authentication required before querying the agent. Please sign in and retry.',
      citations: [],
      traceSteps: [
        {
          id: crypto.randomUUID(),
          kind: 'reasoning',
          title: 'Authentication required',
          status: 'error',
        },
      ],
      inputTokens: 0,
      outputTokens: 0,
    }
  }

  const byokKey = params.mode === 'byok' ? getLlmByokKey() : null
  const serpKey = getSerpApiKey()
  const searchLimits = loadSearchLimits()
  const historySlice = loadWorkspaceState()
    .messages.filter((m) => m.convo_uuid === convoUuid && m.status === 'answered')
    .slice(-6)
    .map((m) => ({ type: m.type, content: m.content }))

  try {
    let targetConvoUuid = convoUuid
    if (!targetConvoUuid || targetConvoUuid === 'draft') {
      const createdConvo = await createConversationApi(token, projectUuid, {
        title: query.length > 48 ? `${query.slice(0, 48).trim()}...` : query,
        visibility: 'shared',
      })
      targetConvoUuid = createdConvo.convo_uuid
    }

    if (researchMode === 'deep_research') {
      const modelSet: ResearchModelSet =
        params.modelSet ?? (params.model.startsWith('gemini') ? 'gemini' : 'nvidia')
      const createdRun = await createResearchRunApi(
        token,
        projectUuid,
        {
          question: query,
          convo_uuid: targetConvoUuid,
          model_set: modelSet,
          mode: params.mode,
          web_enabled: Boolean(params.webEnabled),
          excluded_doc_uuids: excludedDocUuids,
          model: params.mode === 'byok' ? params.model : undefined,
        },
        {
          byokKey,
          serpKey,
        },
      )
      onInit?.({ research_run_uuid: createdRun.run_uuid })
      onResearchRunUpdate?.(createdRun)
      return {
        content: '',
        citations: [],
        traceSteps: [],
        inputTokens: 0,
        outputTokens: 0,
        researchRun: createdRun,
      }
    }

    let liveSteps: MessageTraceStep[] = [
      {
        id: 'tr-connect',
        kind: 'reasoning',
        title: 'Preparing retrieval & tools...',
        status: 'running',
      },
    ]
    onTraceUpdate?.([...liveSteps])

    const handleTraceStep = (step: MessageTraceStep) => {
      const next = liveSteps.filter((s) => s.id !== 'tr-connect')
      const idx = next.findIndex((s) => s.id === step.id)
      if (idx >= 0) {
        next[idx] = step
      } else {
        next.push(step)
      }
      liveSteps = next
      onTraceUpdate?.([...liveSteps])
    }

    const requestPayload = {
      query,
      excluded_doc_uuids: excludedDocUuids,
      k_chunks: 8,
      k_nodes: 5,
      search_mode: 'hybrid' as const,
      use_graph: true,
      use_tools: true,
      mode: params.mode,
      model: params.model,
      effort: params.effort,
      research_mode: (researchMode === 'web' ? 'web' : 'quick') as 'web' | 'quick',
      history: historySlice,
      search_limits: searchLimits as unknown as Record<string, number | null>,
      ephemeral_attachments:
        params.ephemeralAttachments && params.ephemeralAttachments.length > 0
          ? params.ephemeralAttachments
          : undefined,
      attached_doc_names:
        params.attachedDocNames && params.attachedDocNames.length > 0
          ? params.attachedDocNames
          : undefined,
      byokKey,
      serpKey,
    }

    let data: Awaited<ReturnType<typeof sendConversationMessageApi>>
    try {
      data = await sendConversationMessageStreamApi(
        token,
        projectUuid,
        targetConvoUuid,
        requestPayload,
        handleTraceStep,
        {
          signal,
          onInit: (init) =>
            onInit?.({
              message_uuid: init.message_uuid,
              human_message_uuid: init.human_message_uuid,
            }),
        },
      )
    } catch (streamErr) {
      if (streamErr instanceof DOMException && streamErr.name === 'AbortError') {
        return {
          cancelled: true,
          content: 'Response stopped by user.',
          citations: [],
          traceSteps: liveSteps.filter((s) => s.id !== 'tr-connect'),
          inputTokens: 0,
          outputTokens: 0,
        }
      }
      if (streamErr instanceof ApiError && streamErr.status === 404) {
        data = await sendConversationMessageApi(token, projectUuid, targetConvoUuid, requestPayload)
      } else {
        throw streamErr
      }
    }

    if (data.cancelled) {
      return {
        cancelled: true,
        content: data.answer || 'Response stopped by user.',
        citations: [],
        traceSteps:
          Array.isArray(data.trace_steps) && data.trace_steps.length > 0
            ? data.trace_steps
            : liveSteps.filter((s) => s.id !== 'tr-connect'),
        inputTokens: 0,
        outputTokens: 0,
        humanMessageUuid: data.human_message_uuid,
        aiMessageUuid: data.message_uuid,
      }
    }

    const citations: MessageCitation[] =
      Array.isArray(data.citation_details) && data.citation_details.length > 0
        ? data.citation_details.map(mapApiCitationToWorkspace)
        : (data.chunks || []).slice(0, 4).map((c, idx) => {
          const docMatch = includedDocs.find((d) => d.doc_uuid === c.doc_uuid)
          return {
            citation_id: `live-cit-${idx + 1}`,
            source_kind: 'chunk',
            source_id: c.chunk_id || `chunk_${idx + 1}`,
            doc_uuid: c.doc_uuid,
            filename: docMatch?.filename || 'Document Source',
            heading_path: c.heading_path || 'Retrieved Section',
            page_label: c.page_start ? `p. ${c.page_start}, ¶ 1` : 'p. 1, ¶ 1',
            page_start: c.page_start ?? 1,
            page_end: c.page_start ?? 1,
            para_start: 1,
            para_end: 1,
            excerpt: (c.text || '').slice(0, 220),
            rank: idx + 1,
            score: c.score ? `RRF ${c.score.toFixed(2)}` : 'Hybrid',
          }
        })

    const traceSteps: MessageTraceStep[] =
      Array.isArray(data.trace_steps) && data.trace_steps.length > 0
        ? data.trace_steps
        : [
          {
            id: crypto.randomUUID(),
            kind: 'rag_hybrid',
            title: `Searched ${includedDocs.length} enabled source${includedDocs.length === 1 ? '' : 's'}`,
            description: `${citations.length} citations grounded`,
          },
        ]

    const mergedArtifacts: ArtifactRecord[] = []
    const seenArtifactIds = new Set<string>()
    for (const art of [...(data.created_artifacts || []), ...(data.artifacts || [])]) {
      if (art?.artifact_uuid && !seenArtifactIds.has(art.artifact_uuid)) {
        seenArtifactIds.add(art.artifact_uuid)
        mergedArtifacts.push(art)
      }
    }

    return {
      content: data.answer || 'No response returned by the agent.',
      citations,
      visitedResources: Array.isArray(data.visited_resources) ? data.visited_resources : [],
      traceSteps,
      artifacts: mergedArtifacts,
      conversationTitle: data.conversation_title ?? null,
      inputTokens: data.metrics?.input_tokens ?? 0,
      outputTokens: data.metrics?.output_tokens ?? 0,
      humanMessageUuid: data.human_message_uuid,
      aiMessageUuid: data.message_uuid,
      compaction: data.compaction ?? null,
      window: data.window ?? null,
    }
  } catch (err) {
    if (err instanceof ApiError) {
      const detail = err.detail
      if (
        detail &&
        typeof detail === 'object' &&
        (detail as { code?: string }).code === 'CONVERSATION_WINDOW_FULL'
      ) {
        const d = detail as { message?: string; message_count?: number; max_messages?: number; has_summary?: boolean }
        return {
          content:
            d.message ||
            'This conversation reached its message window limit. Start a new chat with your compacted summary to keep going.',
          citations: [],
          traceSteps: [
            {
              id: crypto.randomUUID(),
              kind: 'reasoning',
              title: 'Conversation window limit reached',
              status: 'error',
              output: String(d.message || 'Window full'),
            },
          ],
          inputTokens: 0,
          outputTokens: 0,
          windowFull: true,
          window: {
            message_count: d.message_count ?? 200,
            max_messages: d.max_messages ?? 200,
            compacted_message_count: 0,
            has_summary: Boolean(d.has_summary),
          },
        }
      }
      if (
        detail &&
        typeof detail === 'object' &&
        (detail as { code?: string }).code === 'QUOTA_EXCEEDED'
      ) {
        const d = detail as { message?: string; byok_available?: boolean }
        return {
          content: `${d.message || 'Daily managed quota exceeded.'}${d.byok_available ? ' Switch to BYOK mode with your own Gemini API key in Settings -> Search & Keys to continue immediately.' : ''}`,
          citations: [],
          traceSteps: [
            {
              id: crypto.randomUUID(),
              kind: 'reasoning',
              title: 'Managed quota cap reached',
              status: 'error',
              output: String(d.message || 'Quota exceeded'),
            },
          ],
          inputTokens: 0,
          outputTokens: 0,
        }
      }
      return {
        content: `Request error (${err.status}): ${err.message}`,
        citations: [],
        traceSteps: [
          {
            id: crypto.randomUUID(),
            kind: 'reasoning',
            title: `Backend rejected request (${err.status})`,
            status: 'error',
            output: err.message,
          },
        ],
        inputTokens: 0,
        outputTokens: 0,
      }
    }

    const msg = err instanceof Error ? err.message : 'Network error communicating with backend.'
    return {
      content: `Unable to reach the CosmoGraph backend: ${msg}`,
      citations: [],
      traceSteps: [
        {
          id: crypto.randomUUID(),
          kind: 'reasoning',
          title: 'Backend connection failed',
          status: 'error',
          output: msg,
        },
      ],
      inputTokens: 0,
      outputTokens: 0,
    }
  }
}
