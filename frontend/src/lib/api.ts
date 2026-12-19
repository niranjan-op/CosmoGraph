import { getDeviceId } from './device'
import { getFirebaseAuth } from './firebase'
import {
  fetchDedupedQuery,
  invalidateCachesForMutationUrl,
  invalidateQueryTag,
} from './queryCache'
import type {
  CanvasBoardRecord,
  CanvasCard,
  CanvasDigest,
  CanvasPhase,
  CanvasSessionPayload,
  CanvasTraceStep,
  DiagramKind,
  DiscoveryQuestion,
  FeatureItem,
  FeatureStatus,
  QuotedCanvasElement,
  SemanticBoardPatch,
} from '../components/canvas/types'

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, '') || 'http://127.0.0.1:8000'

export interface InviteDeliveryInfo {
  provider: string
  status: 'skipped' | 'sent' | 'failed'
  detail?: string | null
}

export interface ProjectInviteApiRecord {
  invite_uuid: string
  project_uuid: string
  email: string
  role: 'edit' | 'view'
  invited_by: string
  inviter_name?: string | null
  inviter_email?: string | null
  status?: 'pending' | 'accepted' | 'declined' | 'revoked' | 'expired'
  is_expired?: boolean
  expires_at: string | null
  accepted_at: string | null
  declined_at?: string | null
  revoked_at?: string | null
  last_sent_at?: string | null
  created_at: string | null
  invite_url?: string
  delivery?: InviteDeliveryInfo
}

export interface ProjectMemberApiRecord {
  user_uuid: string
  email: string
  display_name: string | null
  role: 'owner' | 'edit' | 'view'
  joined_at: string | null
  is_self: boolean
}

export interface ProjectAccessApiRecord {
  project_uuid: string
  project_name: string
  caller_role: 'owner' | 'edit' | 'view'
  max_members: number
  active_members_count: number
  pending_invites_count: number
  seats_used: number
  members: ProjectMemberApiRecord[]
  invites: ProjectInviteApiRecord[]
}

export interface PendingUserInviteApiRecord extends ProjectInviteApiRecord {
  project_name: string
  project_description?: string | null
}

export interface InviteTokenPreviewApiRecord {
  invite_uuid: string
  project_uuid: string
  project_name: string
  project_description?: string | null
  role: 'edit' | 'view'
  inviter_name: string
  invited_email_masked: string
  invited_email?: string
  signed_in_email?: string
  email_matches?: boolean
  already_member?: boolean
  existing_role?: 'owner' | 'edit' | 'view' | null
  status: 'pending' | 'accepted' | 'declined' | 'revoked' | 'expired'
  expires_at: string | null
  created_at: string | null
}

export interface AcceptInviteApiResponse {
  accepted: boolean
  already_member?: boolean
  project_uuid: string
  project_name: string
  role: 'owner' | 'edit' | 'view'
}

export type ProjectSummaryStatus = 'idle' | 'queued' | 'generating' | 'ready' | 'failed'

export interface ProjectSummaryRecord {
  project_uuid: string
  summary_md: string | null
  summary_updated_at: string | null
  summary_status: ProjectSummaryStatus
  summary_error: string | null
  summary_source_count: number
  job_id?: string | null
  already_queued?: boolean
}

export interface ProjectRecord {
  project_uuid: string
  name: string
  description?: string | null
  summary_md?: string | null
  summary_updated_at?: string | null
  summary_status?: ProjectSummaryStatus
  summary_error?: string | null
  summary_source_count?: number
  role: 'owner' | 'edit' | 'view'
  created_by?: string
  max_members?: number
  max_docs?: number
  max_chunks?: number
  max_graph_nodes?: number
  daily_llm_calls?: number
  daily_uploads?: number
  created_at?: string | null
  doc_count?: number
  convo_count?: number
  member_count?: number
  pending_invite_count?: number
  invites?: ProjectInviteApiRecord[]
}

export interface ConversationApiRecord {
  convo_uuid: string
  project_uuid: string
  created_by: string
  title: string
  visibility: 'shared' | 'private'
  kind?: 'normal' | 'canvas'
  session_uuid?: string | null
  board_count?: number
  excluded_doc_uuids: string[]
  summary?: string | null
  compacted_message_count?: number
  compacted_at?: string | null
  message_count?: number
  max_messages?: number
  has_active_turn?: boolean
  created_at: string | null
  updated_at: string | null
}

export interface ConversationCitationApiRecord {
  citation_id: string
  source_kind: 'chunk' | 'node' | 'url'
  source_id: string
  doc_uuid?: string | null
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

export interface ConversationMessageApiRecord {
  message_uuid: string
  convo_uuid: string
  user_uuid: string | null
  content: string
  type: 'human' | 'ai'
  status: 'pending' | 'streaming' | 'paused' | 'answered' | 'failed' | 'cancelled'
  mode: 'managed' | 'byok'
  model: string
  input_tokens: number
  output_tokens: number
  source_scope: string[]
  citations?: ConversationCitationApiRecord[]
  error?: string | null
  created_at: string | null
}

export interface ConversationDetailApiRecord extends ConversationApiRecord {
  messages: ConversationMessageApiRecord[]
}

export interface JobStatusRecord {
  job_id: string
  project_uuid: string
  doc_uuid: string | null
  type: string
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'dead' | 'cancelled'
  stage: string | null
  cancel_requested?: boolean
  attempts: number
  max_attempts: number
  error: string | null
  payload?: Record<string, unknown> | null
  created_at: string | null
  started_at: string | null
  finished_at: string | null
}

export interface UsageResourceItem {
  key: string
  label: string
  category: 'ai' | 'search' | 'storage' | 'research' | 'workspace' | string
  used: number
  limit: number | null
  window: 'daily' | 'hourly' | 'monthly' | 'concurrent' | 'total' | string
  unit: string
  active_used?: number
  total_used?: number
  today_used?: number
  input_used?: number
  output_used?: number
  total_input_used?: number
  total_output_used?: number
  max_file_bytes?: number
  max_per_conversation?: number
  max_steps_per_run?: number
  max_searches_per_run?: number
}

export interface UsageTotalsRecord {
  llm_calls: number
  llm_input_tokens: number
  llm_output_tokens: number
  llm_total_tokens: number
  web_searches: number
  serp_searches: number
  serp_used_hour: number
  serp_used_month: number
  deep_research_runs: number
  active_research_runs: number
  documents_uploaded: number
  storage_bytes: number
  artifacts_created: number
  conversations: number
  messages: number
}

export interface UsageSummaryRecord {
  day: string
  resets_at?: string
  daily_used: {
    llm_call: number
    doc_upload: number
    web_search: number
    serp_search: number
    deep_research_runs?: number
    llm_input_tokens?: number
    llm_output_tokens?: number
    llm_total_tokens?: number
    artifacts_created?: number
    messages_sent?: number
    upload_bytes?: number
  }
  daily_limits: {
    llm_call: number
    doc_upload: number
    web_search: number
    serp_search: number | null
    active_research_runs?: number
    max_file_size_bytes?: number
    max_messages_per_conversation?: number
    max_query_chars?: number
    query_rate_per_minute?: number
    global_daily_exports?: number
    global_daily_upload_mb?: number
  }
  search_limits: {
    serp_per_hour: number | null
    serp_per_day: number | null
    serp_per_month: number | null
  }
  totals?: UsageTotalsRecord
  resources?: UsageResourceItem[]
  web_search_status?: {
    vertex_enabled: boolean
    openrouter_enabled?: boolean
  }
  global_budget?: Record<string, unknown>
}

export interface KnowledgeBaseStatsRecord {
  project_uuid: string
  total_nodes: number
  total_relationships: number
  node_types_count: number
  node_types: Record<string, number>
  relationship_types: Record<string, number>
  total_passages: number
  total_documents: number
  ready_documents: number
  total_pages: number
  total_size_bytes: number
  total_artifacts: number
  graph_status: 'synced' | 'ready' | string
}

export interface ProjectGraphSourceDocRecord {
  doc_uuid: string
  filename: string
}

export interface ProjectGraphEvidenceRecord {
  kind: string
  ref: string
  doc_uuid: string | null
  filename: string | null
  excerpt: string | null
}

export interface ProjectGraphNodeRecord {
  node_uuid: string
  type: string
  role: string | null
  layer: string | null
  name: string
  summary: string | null
  text: string | null
  aliases: string[]
  status: string | null
  created_at?: string | null
  updated_at?: string | null
  source_docs?: ProjectGraphSourceDocRecord[]
  evidence?: ProjectGraphEvidenceRecord[]
}

export interface ProjectGraphEdgeRecord {
  edge_uuid: string
  src_node: string
  dst_node: string
  type: string
  kind: string | null
  scope: string | null
  aspects: string[]
  status: string | null
}

export interface ProjectGraphRecord {
  nodes: ProjectGraphNodeRecord[]
  edges: ProjectGraphEdgeRecord[]
  total_nodes?: number
  total_edges?: number
  truncated?: boolean
}

export interface ConversationTraceStepApiRecord {
  id: string
  kind: 'reasoning' | 'rag_hybrid' | 'graph_query' | 'web_search'
  title: string
  description?: string
  status?: 'running' | 'error' | 'pending'
  output?: string
}

export interface VisitedResourceApiRecord {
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
  status?: 'fetched' | 'found' | 'cited' | 'blocked' | 'examined' | 'prompt' | string
  cited?: boolean
  source?: string | null
  http_status?: number | null
  error?: string | null
  message_uuid?: string | null
}

export interface ConversationMessageTurnResponse {
  answer?: string
  cancelled?: boolean
  message_uuid?: string | null
  human_message_uuid?: string | null
  convo_uuid?: string | null
  conversation_title?: string | null
  citation_details?: ConversationCitationApiRecord[]
  artifacts?: ArtifactRecord[]
  created_artifacts?: ArtifactRecord[]
  visited_resources?: VisitedResourceApiRecord[]
  trace_steps?: ConversationTraceStepApiRecord[]
  metrics?: {
    embed_queries?: number
    llm_calls?: number
    tool_calls_used?: number
    input_tokens?: number
    output_tokens?: number
  }
  chunks?: Array<{
    chunk_id?: string
    doc_uuid?: string
    heading_path?: string
    page_start?: number
    text?: string
    score?: number
  }>
  mode?: string
  model?: string
  source_scope?: string[]
  compaction?: {
    compacted: boolean
    convo_uuid?: string
    summary?: string | null
    newly_compacted_messages?: number
    compacted_message_count?: number
    remaining_recent_messages?: number
    compacted_at?: string | null
  } | null
  window?: {
    message_count: number
    max_messages: number
    compacted_message_count: number
    has_summary: boolean
  } | null
}

export interface ConversationCompactResponse {
  compacted: boolean
  convo_uuid: string
  summary: string | null
  newly_compacted_messages: number
  compacted_message_count: number
  remaining_recent_messages: number
  compacted_at: string | null
}

export class ApiError extends Error {
  status: number
  detail: unknown
  code?: string | null
  resetsAt?: string | null
  body?: Record<string, unknown>

  constructor(
    message: string,
    status: number,
    detail?: unknown,
    body?: Record<string, unknown>,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.body = body
    const detailObj =
      detail && typeof detail === 'object' ? (detail as Record<string, unknown>) : null
    const rawCode = body?.code ?? detailObj?.code
    const rawResets = body?.resets_at ?? detailObj?.resets_at
    this.code = typeof rawCode === 'string' ? rawCode : null
    this.resetsAt = typeof rawResets === 'string' ? rawResets : null
  }
}

const DEFAULT_LOCAL_DEV_TOKEN =
  'dev:dev_user_1:niranjan@cosmograph.local:Niranjan Gadgil'

/**
 * Return true if `token` is a standard JWT whose `exp` claim is expired (or within `skewSeconds` of expiring).
 * Non-JWT tokens (such as local `dev:` tokens) return false.
 */
export function isJwtExpired(token: string, skewSeconds = 60): boolean {
  if (!token || token.startsWith('dev:')) return false
  const parts = token.split('.')
  if (parts.length !== 3) return false
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/')
    const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, '=')
    const payload = JSON.parse(atob(padded)) as { exp?: unknown }
    if (typeof payload.exp !== 'number') return false
    return Date.now() / 1000 >= payload.exp - skewSeconds
  } catch {
    return false
  }
}

export function getEffectiveIdToken(idToken?: string | null): string {
  if (idToken && idToken.trim()) {
    const cleaned = idToken.trim()
    if (!isJwtExpired(cleaned)) {
      return cleaned
    }
  }
  if (typeof window !== 'undefined') {
    try {
      const saved = window.localStorage.getItem('kc_workspace_session')
      if (saved) {
        const parsed = JSON.parse(saved) as { idToken?: string }
        if (parsed.idToken && parsed.idToken.trim()) {
          const cleaned = parsed.idToken.trim()
          if (!isJwtExpired(cleaned)) {
            return cleaned
          }
        }
      }
    } catch {
      // ignore localStorage read errors
    }
  }
  const hasProdFirebase = Boolean(
    import.meta.env.VITE_FIREBASE_API_KEY &&
    import.meta.env.VITE_FIREBASE_API_KEY !== 'demo-local-api-key',
  )
  return hasProdFirebase ? '' : DEFAULT_LOCAL_DEV_TOKEN
}

export async function resolveFreshIdToken(
  idToken?: string | null,
  forceRefresh = false,
): Promise<string> {
  const candidate = getEffectiveIdToken(idToken)
  if (!forceRefresh && candidate && !isJwtExpired(candidate, 120)) {
    return candidate
  }
  if (typeof window !== 'undefined') {
    try {
      const currentUser = getFirebaseAuth().currentUser
      if (currentUser) {
        const fresh = await currentUser.getIdToken(forceRefresh || !candidate || isJwtExpired(candidate, 120))
        if (fresh) {
          try {
            const raw = window.localStorage.getItem('kc_workspace_session')
            if (raw) {
              const parsed = JSON.parse(raw) as Record<string, unknown>
              window.localStorage.setItem(
                'kc_workspace_session',
                JSON.stringify({ ...parsed, idToken: fresh }),
              )
            }
          } catch {
            // ignore storage errors
          }
          return fresh
        }
      }
    } catch {
      // fall through to candidate token if Firebase refresh is unavailable
    }
  }
  return candidate
}

export function isTransientNetworkError(err: unknown): boolean {
  if (!(err instanceof Error)) return false
  if (err.name === 'AbortError') return false
  const msg = err.message.toLowerCase()
  return (
    err instanceof TypeError ||
    msg.includes('failed to fetch') ||
    msg.includes('networkerror') ||
    msg.includes('network error') ||
    msg.includes('load failed') ||
    msg.includes('network request failed') ||
    msg.includes('incomplete chunked') ||
    msg.includes('http2')
  )
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === 'AbortError') ||
    (err instanceof Error && err.name === 'AbortError')
  )
}

function isResumableStreamDropError(err: unknown): boolean {
  if (isAbortError(err)) return false
  if (isTransientNetworkError(err)) return true
  if (err instanceof ApiError) {
    const code =
      err.detail && typeof err.detail === 'object' && 'code' in err.detail
        ? String((err.detail as { code?: unknown }).code || '')
        : ''
    if (
      code === 'APP_DAILY_LIMIT_REACHED' ||
      code === 'TURN_INTERRUPTED' ||
      code === 'INTERNAL_ERROR' ||
      code === 'UPSTREAM_LLM_ERROR' ||
      code === 'UPSTREAM_TIMEOUT' ||
      code === 'UPSTREAM_RATE_LIMITED'
    ) {
      return false
    }
    if (code === 'STREAM_TRUNCATED') {
      return true
    }
    return err.status === 502 || err.status === 503 || err.status === 504
  }
  return false
}

async function sleepWithAbort(ms: number, signal?: AbortSignal): Promise<void> {
  if (signal?.aborted) {
    throw new DOMException('Aborted', 'AbortError')
  }
  await new Promise<void>((resolve, reject) => {
    const onAbort = () => {
      globalThis.clearTimeout(timer)
      reject(new DOMException('Aborted', 'AbortError'))
    }
    const timer = globalThis.setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

export async function apiFetch(
  url: string,
  idToken: string,
  options?: {
    method?: string
    body?: BodyInit | null
    signal?: AbortSignal
    byokKey?: string | null
    serpKey?: string | null
    json?: boolean
    extraHeaders?: Record<string, string>
    retryNetwork?: boolean
  },
): Promise<Response> {
  const method = (options?.method || 'GET').toUpperCase()
  const allowRetry = options?.retryNetwork ?? (method === 'GET' || method === 'PUT' || method === 'HEAD')
  const maxAttempts = allowRetry ? 3 : 1
  let token = await resolveFreshIdToken(idToken, false)
  let refreshedOn401 = false

  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    try {
      const res = await fetch(url, {
        method,
        signal: options?.signal,
        headers: {
          ...buildRuntimeHeaders(token, {
            json: options?.json,
            byokKey: options?.byokKey,
            serpKey: options?.serpKey,
          }),
          ...(options?.extraHeaders || {}),
        },
        body: options?.body,
      })

      if (res.status === 401 && !refreshedOn401) {
        refreshedOn401 = true
        const fresh = await resolveFreshIdToken(token, true)
        if (fresh && fresh !== token) {
          token = fresh
          attempt -= 1
          continue
        }
      }

      const isDailyShutdown = res.status === 503 && res.headers.get('X-KC-Shutdown') === 'daily-limit'
      if (
        allowRetry &&
        !isDailyShutdown &&
        (res.status === 502 || res.status === 503 || res.status === 504) &&
        attempt + 1 < maxAttempts
      ) {
        await new Promise((r) => window.setTimeout(r, 400 * (attempt + 1)))
        continue
      }
      if (res.ok && method !== 'GET' && method !== 'HEAD') {
        invalidateCachesForMutationUrl(url)
      }
      return res
    } catch (err) {
      if (allowRetry && isTransientNetworkError(err) && attempt + 1 < maxAttempts) {
        await new Promise((r) => window.setTimeout(r, 400 * (attempt + 1)))
        continue
      }
      throw err
    }
  }
  throw new ApiError('Network request failed after retries. Please try again.', 503)
}

export interface DailyShutdownInfo {
  code: string
  shutdown: boolean
  reason_code: string
  message: string
  detail?: string | null
  resets_at: string
  retry_after_seconds: number
}

export interface SystemStatusResponse {
  status: 'operational' | 'shutdown'
  shutdown: boolean
  reason_code: string | null
  message: string
  detail: string | null
  resets_at: string
  retry_after_seconds: number
  budget?: {
    daily_limit_usd: number
    fixed_infra_reserved_usd: number
    variable_limit_usd: number
    estimated_total_spent_usd: number
    percent_used: number
  }
}

type ShutdownListener = (info: DailyShutdownInfo | null) => void
const shutdownListeners = new Set<ShutdownListener>()

export function subscribeDailyShutdown(listener: ShutdownListener): () => void {
  shutdownListeners.add(listener)
  return () => {
    shutdownListeners.delete(listener)
  }
}

export function notifyDailyShutdown(info: DailyShutdownInfo | null): void {
  for (const listener of shutdownListeners) {
    listener(info)
  }
}

function nextUtcMidnightFallbackIso(): string {
  const now = new Date()
  const next = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1, 0, 0, 0),
  )
  return next.toISOString()
}

export function detectShutdownResponse(res: Response, body: unknown): DailyShutdownInfo | null {
  if (res.status !== 503) return null
  const record = body && typeof body === 'object' ? (body as Record<string, unknown>) : null
  const detail = record && 'detail' in record ? record.detail : record
  const detailObj = detail && typeof detail === 'object' ? (detail as Record<string, unknown>) : null
  const isShutdownHeader = res.headers.get('X-KC-Shutdown') === 'daily-limit'
  const isShutdownCode = detailObj?.code === 'APP_DAILY_LIMIT_REACHED'
  if (!isShutdownHeader && !isShutdownCode) return null

  const retryHeader = Number(res.headers.get('Retry-After'))
  const info: DailyShutdownInfo = {
    code: String(detailObj?.code || 'APP_DAILY_LIMIT_REACHED'),
    shutdown: true,
    reason_code: String(detailObj?.reason_code || 'DAILY_LIMIT_REACHED'),
    message: String(
      detailObj?.message ||
      'CosmoGraph has reached its daily capacity limit and is resting until tomorrow. Please come back after the daily reset.',
    ),
    detail: detailObj?.detail ? String(detailObj.detail) : null,
    resets_at: String(detailObj?.resets_at || nextUtcMidnightFallbackIso()),
    retry_after_seconds: Number.isFinite(Number(detailObj?.retry_after_seconds))
      ? Number(detailObj?.retry_after_seconds)
      : Number.isFinite(retryHeader) && retryHeader > 0
        ? retryHeader
        : 3600,
  }
  notifyDailyShutdown(info)
  return info
}

export async function fetchSystemStatus(): Promise<SystemStatusResponse | null> {
  try {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), 3000)
    const res = await fetch(`${API_BASE_URL}/system/status`, {
      signal: controller.signal,
    })
    window.clearTimeout(timer)
    if (!res.ok) return null
    return (await res.json()) as SystemStatusResponse
  } catch {
    return null
  }
}

async function readApiResponse<T>(res: Response, fallbackMsg = 'Request failed'): Promise<T> {
  if (!res.ok) {
    const body = (await res.json().catch(() => ({ detail: res.statusText }))) as Record<
      string,
      unknown
    >
    const shutdownInfo = detectShutdownResponse(res, body)
    if (shutdownInfo) {
      throw new ApiError(shutdownInfo.message, res.status, shutdownInfo, body)
    }
    const detail = body?.detail
    const message =
      typeof detail === 'string'
        ? detail
        : detail && typeof detail === 'object' && 'message' in detail
          ? String((detail as { message?: string }).message || fallbackMsg)
          : fallbackMsg
    throw new ApiError(message || `${fallbackMsg} (${res.status})`, res.status, detail, body)
  }
  return (await res.json()) as T
}

export interface UploadResponse {
  doc_uuid: string
  job_uuid: string | null
  status?: string
  duplicate?: boolean
}

export interface ProjectDocumentRecord {
  doc_uuid: string
  project_uuid: string
  filename: string
  doc_hash: string
  uploaded_by: string
  mime_type: string | null
  size_bytes: number | null
  storage_path: string | null
  status: 'pending' | 'uploaded' | 'processing' | 'ready' | 'failed'
  doc_kind: string
  description: string
  page_count: number | null
  error: string | null
  created_at: string | null
}

export type ResearchModelSet = 'nvidia' | 'gemini'

export type ResearchRunStatus =
  | 'drafting'
  | 'awaiting_input'
  | 'running'
  | 'paused'
  | 'completed'
  | 'failed'
  | 'cancelled'

export type ResearchTaskStatus =
  | 'pending'
  | 'running'
  | 'complete'
  | 'partial'
  | 'blocked'
  | 'failed'

export interface ResearchRequirement {
  id: string
  text: string
  source: 'question' | 'clarification' | 'user_edit'
}

export interface ResearchTaskBudget {
  max_tool_calls: number
  max_output_tokens: number
}

export interface ResearchTask {
  task_id: string
  objective: string
  owns: string[]
  reads: string[]
  depends_on: string[]
  specialty: string
  tools: string[]
  budget: ResearchTaskBudget
  acceptance_criteria: string[]
  out_of_scope: string[]
  output_schema: 'findings_v1'
  status: ResearchTaskStatus
}

export interface PlanViolation {
  rule:
  | 'completeness'
  | 'exclusivity'
  | 'dependency'
  | 'budget'
  | 'tools'
  | 'independence'
  | 'coverage'
  detail: string
  task_ids: string[]
  requirement_ids: string[]
}

export interface ResearchEvidenceItem {
  id: string
  type: 'chunk' | 'node' | 'url' | 'user'
  doc_uuid?: string | null
  page?: number | null
  url?: string | null
  title?: string | null
  text: string
}

export interface ResearchReportSentence {
  text: string
  evidence_ids: string[]
}

export interface ResearchReportSection {
  requirement_id: string
  heading: string
  sentences: ResearchReportSentence[]
}

export interface ResearchReport {
  title: string
  subtitle?: string | null
  document_type?: string | null
  executive_summary: string
  sections: ResearchReportSection[]
  evidence_gaps: string[]
  conflicts: string[]
  citations: ResearchEvidenceItem[]
  markdown: string
  deliverable_markdown?: string | null
  artifact_uuid?: string | null
  preferred_format?: ArtifactExportFormat
}

export interface ResearchExportOptions {
  variant?: 'clean' | 'audit'
  includeReferences?: boolean
  author?: string
  organization?: string
  version?: string
}

export type PendingInterrupt =
  | {
    type: 'clarify'
    questions: string[]
  }
  | {
    type: 'approve_plan'
    requirements: ResearchRequirement[]
    tasks: ResearchTask[]
    violations: PlanViolation[]
  }
  | {
    type: 'resolve_conflicts'
    conflicts: string[]
  }
  | {
    type: 'cap_hit'
    reason: 'global' | 'run_budget'
    resets_at?: string
    options: Array<'report_now' | 'wait'>
  }
  | {
    type: 'keys_required'
  }

export interface ResearchClarification {
  question: string
  answer: string
}

export interface ResearchRun {
  run_uuid: string
  project_uuid: string
  convo_uuid: string
  user_uuid: string
  question: string
  status: ResearchRunStatus
  mode: 'managed' | 'byok'
  model_set: ResearchModelSet | null
  web_enabled: boolean
  source_scope: string[]
  pending_interrupt: PendingInterrupt | null
  clarifications?: ResearchClarification[]
  report: ResearchReport | null
  stop_reason: string | null
  approved_at: string | null
  quota_consumed_at: string | null
  quota_refunded_at: string | null
  resume_after: string | null
  created_at: string | null
  updated_at: string | null
  finished_at: string | null
  expires_at: string | null
}

export interface ResearchEvent {
  event_id: number
  created_at: string | null
  kind: string
  payload: Record<string, unknown>
}

export type ResearchRespondPayload =
  | { action: 'skip'; model?: string; base_url?: string }
  | { answers: string[]; model?: string; base_url?: string }
  | { action: 'approve'; model?: string; base_url?: string }
  | {
    action: 'edit'
    requirements: Array<{ id?: string; text: string; source?: string }>
    note?: string
    model?: string
    base_url?: string
  }
  | {
    action?: 'proceed'
    resolutions?: Array<{ conflict: string; resolution: string }>
    source_priority?: string
    model?: string
    base_url?: string
  }
  | { action: 'report_now' | 'wait'; model?: string; base_url?: string }

export type ModelTierName = 'light' | 'medium' | 'reasoning'

export interface ModelTierMap {
  light: string
  medium: string
  reasoning: string
}

export type ModelSetsResponse = Record<ResearchModelSet, ModelTierMap>

export type ModelCatalogResponse = Record<ResearchModelSet, Record<ModelTierName, string[]>>

export type ExpertiseLevel = 'beginner' | 'intermediate' | 'advanced' | 'expert'

export interface UserProfileExpertise {
  area: string
  level: ExpertiseLevel
}

export interface UserProfile {
  name?: string | null
  profession?: string | null
  interests?: string[]
  expertise?: UserProfileExpertise[]
  updated_at?: string | null
}

export interface ArtifactRecord {
  artifact_uuid: string
  project_uuid: string
  convo_uuid: string | null
  created_by?: string
  type: string
  title: string
  status: string
  version?: number
  current_version: number
  preferred_format?: ArtifactExportFormat
  format?: ArtifactExportFormat
  content?: string
  source_refs?: { chunk_ids?: string[]; node_uuids?: string[] }
  model?: string
  mode?: string
  created_at?: string | null
  updated_at?: string | null
}

export interface ArtifactVersionRecord {
  version: number
  content: string
  source_refs?: { chunk_ids?: string[]; node_uuids?: string[] }
  model?: string
  mode?: string
  created_at?: string | null
}

export interface ArtifactDetailRecord extends ArtifactRecord {
  versions: ArtifactVersionRecord[]
}

export interface DocumentChunkRecord {
  chunk_id: string
  doc_uuid: string
  ordinal: number
  kind: string
  heading_path: string
  page_start: number
  page_end: number
  para_start: number
  para_end: number
  page_label: string
  text: string
  payload: Record<string, unknown>
}

export function buildRuntimeHeaders(
  idToken: string,
  options?: { byokKey?: string | null; serpKey?: string | null; json?: boolean },
): Record<string, string> {
  const headers: Record<string, string> = {
    Authorization: `Bearer ${idToken}`,
    'X-Device-Id': getDeviceId(),
  }
  if (options?.json) {
    headers['Content-Type'] = 'application/json'
  }
  if (options?.byokKey?.trim()) {
    headers['X-LLM-Api-Key'] = options.byokKey.trim()
  }
  if (options?.serpKey?.trim()) {
    headers['X-SerpApi-Key'] = options.serpKey.trim()
  }
  return headers
}

export const SUPPORTED_EXTENSIONS = [
  '.pdf',
  '.png',
  '.jpg',
  '.jpeg',
  '.md',
  '.txt',
  '.docx',
  '.csv',
  '.xlsx',
] as const

const EXTENSION_TO_MIME: Record<string, string> = {
  '.pdf': 'application/pdf',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.md': 'text/markdown',
  '.txt': 'text/plain',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.csv': 'text/csv',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
}

export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024 // 5 MB cap matching src/kc/modules/ingestion/parsers/types.py

export function validateUploadFile(file: File): string | null {
  const lower = file.name.toLowerCase()
  const hasValidExt = SUPPORTED_EXTENSIONS.some((ext) => lower.endsWith(ext))
  if (!hasValidExt) {
    return `Unsupported file format "${file.name}". Allowed: ${SUPPORTED_EXTENSIONS.join(', ')}.`
  }
  if (file.size <= 0) {
    return `File "${file.name}" is empty (0 bytes).`
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    const mb = (file.size / (1024 * 1024)).toFixed(2)
    return `File "${file.name}" is ${mb} MB, which exceeds the 5 MB per-document limit.`
  }
  return null
}

function normalizeUploadFile(file: File): File {
  const lower = file.name.toLowerCase()
  const matchedExt = SUPPORTED_EXTENSIONS.find((ext) => lower.endsWith(ext))
  if (!matchedExt) {
    return file
  }
  const expectedMime = EXTENSION_TO_MIME[matchedExt]
  if (expectedMime && file.type !== expectedMime) {
    return new File([file], file.name, {
      type: expectedMime,
      lastModified: file.lastModified,
    })
  }
  return file
}

export async function checkBackendHealth(): Promise<boolean> {
  try {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), 8000)
    // Use /system/status rather than /healthz because Google Frontend on Cloud Run intercepts /healthz with 404.
    const res = await fetch(`${API_BASE_URL}/system/status`, {
      signal: controller.signal,
    })
    window.clearTimeout(timer)
    return res.ok
  } catch {
    return false
  }
}

export async function startDeviceSession(
  idToken: string,
  customDeviceId?: string,
): Promise<{ ok: boolean }> {
  const res = await fetch(`${API_BASE_URL}/session/start`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${idToken}`,
      'X-Device-Id': customDeviceId || getDeviceId(),
    },
  })
  return readApiResponse<{ ok: boolean }>(res, 'Session start failed')
}

export function projectsQueryKey(): string {
  return 'q:projects'
}

export function boardsDashboardQueryKey(opts?: {
  projectUuid?: string | null
  sessionUuid?: string | null
  diagramKind?: DiagramKind | 'all' | null
  search?: string | null
  sort?: 'updated_desc' | 'created_desc' | 'title_asc'
  limit?: number
}): string {
  const p = opts?.projectUuid || ''
  const s = opts?.sessionUuid || ''
  const k = opts?.diagramKind && opts.diagramKind !== 'all' ? opts.diagramKind : ''
  const q = (opts?.search || '').trim().toLowerCase()
  const sort = opts?.sort || 'updated_desc'
  const lim = opts?.limit || 120
  return `q:boards:${p}:${s}:${k}:${q}:${sort}:${lim}`
}

export function projectCanvasQueryKey(
  projectUuid: string,
  opts?: { sessionUuid?: string | null; convoUuid?: string | null; lazy?: boolean },
): string {
  return `q:canvas:${projectUuid}:${opts?.sessionUuid || ''}:${opts?.convoUuid || ''}:${opts?.lazy ? '1' : '0'}`
}

export function canvasSessionsQueryKey(projectUuid: string): string {
  return `q:canvas_sessions:${projectUuid}`
}

export function projectArtifactsQueryKey(projectUuid: string): string {
  return `q:artifacts:${projectUuid}`
}

export function projectJobsQueryKey(projectUuid: string, activeOnly = true): string {
  return `q:jobs:${projectUuid}:${activeOnly ? '1' : '0'}`
}

export function kbStatsQueryKey(projectUuid: string): string {
  return `q:kb_stats:${projectUuid}`
}

export async function fetchProjectsApi(idToken: string): Promise<ProjectRecord[]> {
  return fetchDedupedQuery(
    projectsQueryKey(),
    async () => {
      const res = await apiFetch(`${API_BASE_URL}/projects`, idToken)
      return readApiResponse<ProjectRecord[]>(res, 'Failed to load projects')
    },
    { staleMs: 30_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags: ['global:projects'] },
  )
}

export async function createProjectApi(
  idToken: string,
  name: string,
): Promise<ProjectRecord> {
  const url = `${API_BASE_URL}/projects?name=${encodeURIComponent(name.trim())}`
  const res = await apiFetch(url, idToken, { method: 'POST' })
  const data = await readApiResponse<ProjectRecord>(res, 'Failed to create project')
  return {
    ...data,
    role: data.role || 'owner',
  }
}

export async function updateProjectApi(
  idToken: string,
  projectUuid: string,
  name: string,
): Promise<{ project_uuid: string; name: string; description?: string | null }> {
  const url = `${API_BASE_URL}/projects/${projectUuid}?name=${encodeURIComponent(name.trim())}`
  const res = await apiFetch(url, idToken, { method: 'PATCH' })
  return readApiResponse<{ project_uuid: string; name: string; description?: string | null }>(
    res,
    'Failed to update project',
  )
}

export async function updateProjectDescriptionApi(
  idToken: string,
  projectUuid: string,
  description: string | null,
): Promise<{ project_uuid: string; name: string; description: string | null }> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}`, {
    method: 'PATCH',
    headers: buildRuntimeHeaders(idToken, { json: true }),
    body: JSON.stringify({ description }),
  })
  return readApiResponse<{ project_uuid: string; name: string; description: string | null }>(
    res,
    'Failed to update project description',
  )
}

export async function fetchProjectSummaryApi(
  idToken: string,
  projectUuid: string,
): Promise<ProjectSummaryRecord> {
  return fetchDedupedQuery(
    `q:summary:${projectUuid}`,
    async () => {
      const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/summary`, idToken)
      return readApiResponse<ProjectSummaryRecord>(res, 'Failed to load project summary')
    },
    { staleMs: 25_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags: [`project:${projectUuid}`] },
  )
}

export async function refreshProjectSummaryApi(
  idToken: string,
  projectUuid: string,
): Promise<ProjectSummaryRecord> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/summary/refresh`, idToken, {
    method: 'POST',
  })
  return readApiResponse<ProjectSummaryRecord>(res, 'Failed to queue project summary refresh')
}

export async function deleteProjectApi(
  idToken: string,
  projectUuid: string,
): Promise<{ deleted: boolean; project_uuid: string }> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}`, idToken, {
    method: 'DELETE',
  })
  return readApiResponse<{ deleted: boolean; project_uuid: string }>(res, 'Failed to delete project')
}

export async function fetchProjectAccessApi(
  idToken: string,
  projectUuid: string,
): Promise<ProjectAccessApiRecord> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/members`, idToken, {
    method: 'GET',
  })
  return readApiResponse<ProjectAccessApiRecord>(res, 'Failed to load project members')
}

export async function updateProjectMemberRoleApi(
  idToken: string,
  projectUuid: string,
  memberUserUuid: string,
  role: 'edit' | 'view',
): Promise<{ user_uuid: string; email: string; display_name: string | null; role: 'edit' | 'view' }> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/members/${memberUserUuid}`,
    idToken,
    {
      method: 'PATCH',
      json: true,
      body: JSON.stringify({ role }),
    },
  )
  return readApiResponse(res, 'Failed to update member role')
}

export async function removeProjectMemberApi(
  idToken: string,
  projectUuid: string,
  memberUserUuid: string,
): Promise<{ removed: boolean; user_uuid: string }> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/members/${memberUserUuid}`,
    idToken,
    { method: 'DELETE' },
  )
  return readApiResponse(res, 'Failed to remove member')
}

export async function leaveProjectApi(
  idToken: string,
  projectUuid: string,
): Promise<{ left: boolean; project_uuid: string }> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/leave`, idToken, {
    method: 'POST',
  })
  return readApiResponse(res, 'Failed to leave project')
}

export async function transferProjectOwnershipApi(
  idToken: string,
  projectUuid: string,
  newOwnerUserUuid: string,
): Promise<{
  transferred: boolean
  project_uuid: string
  previous_owner_uuid: string
  new_owner_uuid: string
}> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/transfer-ownership`,
    idToken,
    {
      method: 'POST',
      json: true,
      body: JSON.stringify({ new_owner_user_uuid: newOwnerUserUuid }),
    },
  )
  return readApiResponse(res, 'Failed to transfer ownership')
}

export async function createProjectInviteApi(
  idToken: string,
  projectUuid: string,
  email: string,
  role: 'edit' | 'view',
): Promise<ProjectInviteApiRecord> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/invites`, idToken, {
    method: 'POST',
    json: true,
    body: JSON.stringify({ email: email.trim().toLowerCase(), role }),
  })
  return readApiResponse<ProjectInviteApiRecord>(res, 'Failed to invite collaborator')
}

export async function updateProjectInviteRoleApi(
  idToken: string,
  projectUuid: string,
  inviteUuid: string,
  role: 'edit' | 'view',
): Promise<ProjectInviteApiRecord> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/invites/${inviteUuid}`,
    idToken,
    {
      method: 'PATCH',
      json: true,
      body: JSON.stringify({ role }),
    },
  )
  return readApiResponse<ProjectInviteApiRecord>(res, 'Failed to update invite role')
}

export async function resendProjectInviteApi(
  idToken: string,
  projectUuid: string,
  inviteUuid: string,
): Promise<ProjectInviteApiRecord> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/invites/${inviteUuid}/resend`,
    idToken,
    { method: 'POST' },
  )
  return readApiResponse<ProjectInviteApiRecord>(res, 'Failed to resend invitation')
}

export async function deleteProjectInviteApi(
  idToken: string,
  projectUuid: string,
  inviteUuid: string,
): Promise<{ deleted: boolean; revoked?: boolean; invite_uuid: string }> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/invites/${inviteUuid}`,
    idToken,
    { method: 'DELETE' },
  )
  return readApiResponse(res, 'Failed to revoke invite')
}

export async function fetchMyPendingInvitesApi(
  idToken: string,
): Promise<PendingUserInviteApiRecord[]> {
  const res = await apiFetch(`${API_BASE_URL}/me/invites`, idToken, { method: 'GET' })
  return readApiResponse<PendingUserInviteApiRecord[]>(res, 'Failed to load pending invitations')
}

export async function acceptMyInviteApi(
  idToken: string,
  inviteUuid: string,
): Promise<AcceptInviteApiResponse> {
  const res = await apiFetch(`${API_BASE_URL}/me/invites/${inviteUuid}/accept`, idToken, {
    method: 'POST',
  })
  return readApiResponse<AcceptInviteApiResponse>(res, 'Failed to accept invitation')
}

export async function declineMyInviteApi(
  idToken: string,
  inviteUuid: string,
): Promise<{ declined: boolean; invite_uuid: string }> {
  const res = await apiFetch(`${API_BASE_URL}/me/invites/${inviteUuid}/decline`, idToken, {
    method: 'POST',
  })
  return readApiResponse(res, 'Failed to decline invitation')
}

export async function fetchInviteTokenPreviewApi(
  token: string,
  idToken?: string | null,
): Promise<InviteTokenPreviewApiRecord> {
  const headers: Record<string, string> = idToken ? buildRuntimeHeaders(idToken) : {}
  const res = await fetch(`${API_BASE_URL}/invites/${encodeURIComponent(token)}`, {
    method: 'GET',
    headers,
  })
  return readApiResponse<InviteTokenPreviewApiRecord>(res, 'Invitation link not found')
}

export async function acceptInviteByTokenApi(
  idToken: string,
  token: string,
): Promise<AcceptInviteApiResponse> {
  const res = await apiFetch(
    `${API_BASE_URL}/invites/${encodeURIComponent(token)}/accept`,
    idToken,
    { method: 'POST' },
  )
  return readApiResponse<AcceptInviteApiResponse>(res, 'Failed to accept invitation')
}

export async function declineInviteByTokenApi(
  idToken: string,
  token: string,
): Promise<{ declined: boolean; invite_uuid: string }> {
  const res = await apiFetch(
    `${API_BASE_URL}/invites/${encodeURIComponent(token)}/decline`,
    idToken,
    { method: 'POST' },
  )
  return readApiResponse(res, 'Failed to decline invitation')
}

export async function uploadDocumentApi(
  idToken: string,
  projectUuid: string,
  file: File,
  normalizeMime = true,
): Promise<UploadResponse> {
  const form = new FormData()
  form.append('file', normalizeMime ? normalizeUploadFile(file) : file)
  const url = `${API_BASE_URL}/upload?project_uuid=${encodeURIComponent(projectUuid)}`
  const res = await fetch(url, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${idToken}`,
      'X-Device-Id': getDeviceId(),
    },
    body: form,
  })
  const payload = await readApiResponse<UploadResponse>(res, 'Upload failed')
  invalidateQueryTag(`project:${projectUuid}`)
  invalidateQueryTag('global:projects')
  return payload
}

export async function fetchProjectDocumentsApi(
  idToken: string,
  projectUuid: string,
  opts?: { forceRefresh?: boolean },
): Promise<ProjectDocumentRecord[]> {
  return fetchDedupedQuery(
    `q:documents:${projectUuid}`,
    async () => {
      const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/documents`, idToken)
      return readApiResponse<ProjectDocumentRecord[]>(res, 'Failed to load documents')
    },
    {
      staleMs: 20_000,
      maxAgeMs: 3 * 60_000,
      allowFreshHit: !opts?.forceRefresh,
      tags: [`project:${projectUuid}`],
    },
  )
}

export async function deleteDocumentApi(
  idToken: string,
  projectUuid: string,
  docUuid: string,
): Promise<{
  deleted: boolean
  doc_uuid: string
  deleted_chunks?: number
  deleted_nodes?: number
  deleted_edges?: number
}> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/documents/${docUuid}`, idToken, {
    method: 'DELETE',
  })
  return readApiResponse(res, 'Failed to delete document')
}

export async function fetchDocumentChunksApi(
  idToken: string,
  projectUuid: string,
  docUuid: string,
): Promise<DocumentChunkRecord[]> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/documents/${docUuid}/chunks`,
    {
      headers: buildRuntimeHeaders(idToken),
    },
  )
  return readApiResponse<DocumentChunkRecord[]>(res, 'Failed to load document chunks')
}

export async function checkDocumentConflictsApi(
  idToken: string,
  projectUuid: string,
  docUuid: string,
): Promise<{
  project_uuid: string
  doc_uuid: string
  conflicts: Array<{
    node_uuid: string
    node_name: string
    chunk_id: string
    severity: string
    explanation: string
  }>
}> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/documents/${docUuid}/conflicts`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse(res, 'Failed to check document conflicts')
}

export async function fetchJobStatusApi(
  idToken: string,
  jobUuid: string,
): Promise<JobStatusRecord> {
  const res = await fetch(`${API_BASE_URL}/jobs/${jobUuid}`, {
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse<JobStatusRecord>(res, 'Failed to load job status')
}

export async function fetchProjectJobsApi(
  idToken: string,
  projectUuid: string,
  activeOnly = true,
  opts?: { forceRefresh?: boolean },
): Promise<JobStatusRecord[]> {
  return fetchDedupedQuery(
    projectJobsQueryKey(projectUuid, activeOnly),
    async () => {
      const res = await apiFetch(
        `${API_BASE_URL}/projects/${projectUuid}/jobs?active_only=${activeOnly ? 'true' : 'false'}`,
        idToken,
      )
      return readApiResponse<JobStatusRecord[]>(res, 'Failed to load project jobs')
    },
    {
      staleMs: 8_000,
      maxAgeMs: 60_000,
      allowFreshHit: !opts?.forceRefresh,
      tags: [`project:${projectUuid}`],
    },
  )
}

export async function cancelJobApi(
  idToken: string,
  jobUuid: string,
): Promise<JobStatusRecord> {
  const res = await fetch(`${API_BASE_URL}/jobs/${jobUuid}/cancel`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse<JobStatusRecord>(res, 'Failed to cancel job')
}

export async function fetchConversationsApi(
  idToken: string,
  projectUuid: string,
  kind?: 'all' | 'normal' | 'canvas',
): Promise<ConversationApiRecord[]> {
  const qs = kind && kind !== 'all' ? `?kind=${encodeURIComponent(kind)}` : ''
  return fetchDedupedQuery(
    `q:convos:${projectUuid}:${kind || 'all'}`,
    async () => {
      const res = await apiFetch(
        `${API_BASE_URL}/projects/${projectUuid}/conversations${qs}`,
        idToken,
      )
      return readApiResponse<ConversationApiRecord[]>(res, 'Failed to load conversations')
    },
    { staleMs: 20_000, maxAgeMs: 3 * 60_000, allowFreshHit: true, tags: [`project:${projectUuid}`] },
  )
}

export async function createConversationApi(
  idToken: string,
  projectUuid: string,
  payload: {
    title?: string
    visibility?: 'shared' | 'private'
    kind?: 'normal' | 'canvas'
    template_id?: 'blank' | 'product_starter' | 'system_blueprint'
    carry_over_from_convo_uuid?: string
    byokKey?: string | null
  },
): Promise<ConversationApiRecord> {
  const { byokKey, ...bodyPayload } = payload
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/conversations`, idToken, {
    method: 'POST',
    json: true,
    byokKey: byokKey ?? null,
    body: JSON.stringify(bodyPayload),
  })
  return readApiResponse<ConversationApiRecord>(res, 'Failed to create conversation')
}

export async function compactConversationApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  payload?: {
    mode?: 'managed' | 'byok'
    model?: string
    force?: boolean
    byokKey?: string | null
  },
): Promise<ConversationCompactResponse> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}/compact`,
    {
      method: 'POST',
      headers: buildRuntimeHeaders(idToken, {
        json: true,
        byokKey: payload?.byokKey,
      }),
      body: JSON.stringify({
        mode: payload?.mode ?? 'managed',
        model: payload?.model,
        force: payload?.force ?? true,
      }),
    },
  )
  return readApiResponse<ConversationCompactResponse>(res, 'Failed to compact conversation')
}

export async function fetchConversationDetailApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
): Promise<ConversationDetailApiRecord> {
  return fetchDedupedQuery(
    `q:convo_detail:${projectUuid}:${convoUuid}`,
    async () => {
      const res = await apiFetch(
        `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}`,
        idToken,
      )
      return readApiResponse<ConversationDetailApiRecord>(res, 'Failed to load conversation detail')
    },
    { staleMs: 15_000, maxAgeMs: 3 * 60_000, allowFreshHit: true, tags: [`project:${projectUuid}`] },
  )
}

export async function updateConversationApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  payload: { title?: string; visibility?: 'shared' | 'private' },
): Promise<ConversationApiRecord> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}`, {
    method: 'PATCH',
    headers: buildRuntimeHeaders(idToken, { json: true }),
    body: JSON.stringify(payload),
  })
  return readApiResponse<ConversationApiRecord>(res, 'Failed to update conversation')
}

export async function deleteConversationApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
): Promise<{ deleted: boolean; convo_uuid: string }> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}`, {
    method: 'DELETE',
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse<{ deleted: boolean; convo_uuid: string }>(res, 'Failed to delete conversation')
}

export interface RewindConversationResponse {
  convo_uuid: string
  deleted_count: number
  deleted_message_uuids: string[]
  restored_prompt: string | null
  remaining_count: number
}

export async function rewindConversationApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  payload: { message_uuid: string; include_target?: boolean },
): Promise<RewindConversationResponse> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}/rewind`,
    idToken,
    {
      method: 'POST',
      json: true,
      body: JSON.stringify({
        message_uuid: payload.message_uuid,
        include_target: payload.include_target ?? true,
      }),
    },
  )
  return readApiResponse<RewindConversationResponse>(res, 'Failed to rewind conversation')
}

export async function updateExcludedSourcesApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  excludedDocUuids: string[],
): Promise<{ convo_uuid: string; excluded_doc_uuids: string[] }> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}/excluded-sources`,
    {
      method: 'PUT',
      headers: buildRuntimeHeaders(idToken, { json: true }),
      body: JSON.stringify({ excluded_doc_uuids: excludedDocUuids }),
    },
  )
  return readApiResponse<{ convo_uuid: string; excluded_doc_uuids: string[] }>(
    res,
    'Failed to update excluded sources',
  )
}

export interface EphemeralAttachmentPayload {
  name: string
  content?: string
  image_data_url?: string
}

export interface TemporaryAttachmentExtractResponse {
  name: string
  size_bytes: number
  content: string
  truncated: boolean
}

export async function extractTemporaryFileApi(
  idToken: string,
  projectUuid: string,
  file: File,
): Promise<TemporaryAttachmentExtractResponse> {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/extract-temporary`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken),
    body: form,
  })
  return readApiResponse<TemporaryAttachmentExtractResponse>(
    res,
    `Failed to read temporary attachment ${file.name}`,
  )
}

export async function sendConversationMessageApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  payload: {
    query: string
    excluded_doc_uuids?: string[]
    k_chunks?: number
    k_nodes?: number
    search_mode?: 'hybrid' | 'vector' | 'keyword'
    use_graph?: boolean
    use_tools?: boolean
    mode: 'managed' | 'byok'
    model?: string
    effort?: 'low' | 'medium' | 'high'
    research_mode?: 'normal' | 'quick' | 'web' | 'deep' | 'deep_research'
    history?: Array<{ type: string; content: string }>
    search_limits?: Record<string, number | null>
    ephemeral_attachments?: EphemeralAttachmentPayload[]
    attached_doc_names?: string[]
    byokKey?: string | null
    serpKey?: string | null
  },
): Promise<ConversationMessageTurnResponse> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}/messages`,
    {
      method: 'POST',
      headers: buildRuntimeHeaders(idToken, {
        json: true,
        byokKey: payload.byokKey,
        serpKey: payload.serpKey,
      }),
      body: JSON.stringify({
        query: payload.query,
        excluded_doc_uuids: payload.excluded_doc_uuids,
        k_chunks: payload.k_chunks ?? 8,
        k_nodes: payload.k_nodes ?? 5,
        search_mode: payload.search_mode ?? 'hybrid',
        use_graph: payload.use_graph ?? true,
        use_tools: payload.use_tools ?? true,
        mode: payload.mode,
        model: payload.model,
        effort: payload.effort ?? 'medium',
        research_mode: payload.research_mode ?? 'quick',
        history: payload.history,
        search_limits: payload.search_limits,
        ephemeral_attachments: payload.ephemeral_attachments,
        attached_doc_names: payload.attached_doc_names,
      }),
    },
  )
  return readApiResponse<ConversationMessageTurnResponse>(res, 'Failed to send message')
}

export interface StreamMessageInitEvent {
  message_uuid: string
  human_message_uuid?: string | null
  convo_uuid?: string | null
  status?: string
}

async function consumeChatSseResponse(
  res: Response,
  onTraceStep?: (step: ConversationTraceStepApiRecord) => void,
  onInit?: (init: StreamMessageInitEvent) => void,
  onTokenDelta?: (delta: string) => void,
  onTokenReset?: () => void,
): Promise<ConversationMessageTurnResponse> {
  if (!res.ok || !res.body) {
    return readApiResponse<ConversationMessageTurnResponse>(res, 'Failed to send message')
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let finalPayload: ConversationMessageTurnResponse | null = null

  const processFrame = (rawFrame: string) => {
    const lines = rawFrame.split('\n')
    let eventName = 'message'
    const dataLines: string[] = []
    for (const line of lines) {
      if (!line || line.startsWith(':')) continue
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trimStart())
      }
    }
    if (dataLines.length === 0) return
    const parsed = JSON.parse(dataLines.join('\n')) as unknown
    if (eventName === 'init') {
      onInit?.(parsed as StreamMessageInitEvent)
    } else if (eventName === 'trace') {
      onTraceStep?.(parsed as ConversationTraceStepApiRecord)
    } else if (eventName === 'token') {
      const delta = (parsed as { delta?: string } | null)?.delta
      if (typeof delta === 'string' && delta) {
        onTokenDelta?.(delta)
      }
    } else if (eventName === 'token_reset') {
      onTokenReset?.()
    } else if (eventName === 'done') {
      finalPayload = parsed as ConversationMessageTurnResponse
    } else if (eventName === 'cancelled') {
      const cObj = (parsed || {}) as {
        message_uuid?: string | null
        human_message_uuid?: string | null
        convo_uuid?: string | null
        message?: string
        trace_steps?: ConversationTraceStepApiRecord[]
      }
      finalPayload = {
        cancelled: true,
        answer: cObj.message || 'Response stopped by user.',
        message_uuid: cObj.message_uuid,
        human_message_uuid: cObj.human_message_uuid,
        convo_uuid: cObj.convo_uuid,
        trace_steps: cObj.trace_steps || [],
      }
    } else if (eventName === 'error') {
      const errObj = (parsed || {}) as {
        status?: number
        detail?: unknown
        headers?: Record<string, string>
      }
      const status = typeof errObj.status === 'number' ? errObj.status : 500
      const detail = errObj.detail
      if (status === 503) {
        const fakeRes = new Response(JSON.stringify({ detail }), {
          status: 503,
          headers: errObj.headers || {},
        })
        const shutdownInfo = detectShutdownResponse(fakeRes, { detail })
        if (shutdownInfo) {
          throw new ApiError(shutdownInfo.message, 503, shutdownInfo)
        }
      }
      const message =
        typeof detail === 'string'
          ? detail
          : detail && typeof detail === 'object' && 'message' in detail
            ? String((detail as { message?: string }).message || 'Failed to send message')
            : `Failed to send message (${status})`
      throw new ApiError(message, status, detail)
    }
  }

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      processFrame(frame)
      boundary = buffer.indexOf('\n\n')
    }
  }
  buffer += decoder.decode().replace(/\r\n/g, '\n')
  if (buffer.trim()) {
    processFrame(buffer)
  }

  if (!finalPayload) {
    throw new ApiError('Stream ended before response completed', 502, { code: 'STREAM_TRUNCATED' })
  }
  return finalPayload
}

export async function sendConversationMessageStreamApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  payload: {
    query: string
    excluded_doc_uuids?: string[]
    k_chunks?: number
    k_nodes?: number
    search_mode?: 'hybrid' | 'vector' | 'keyword'
    use_graph?: boolean
    use_tools?: boolean
    mode: 'managed' | 'byok'
    model?: string
    effort?: 'low' | 'medium' | 'high'
    research_mode?: 'normal' | 'quick' | 'web' | 'deep' | 'deep_research'
    history?: Array<{ type: string; content: string }>
    search_limits?: Record<string, number | null>
    ephemeral_attachments?: EphemeralAttachmentPayload[]
    attached_doc_names?: string[]
    byokKey?: string | null
    serpKey?: string | null
  },
  onTraceStep?: (step: ConversationTraceStepApiRecord) => void,
  options?: {
    signal?: AbortSignal
    onInit?: (init: StreamMessageInitEvent) => void
    onTokenDelta?: (delta: string) => void
    onTokenReset?: () => void
  },
): Promise<ConversationMessageTurnResponse> {
  const captured = { messageUuid: null as string | null }
  const handleInit = (init: StreamMessageInitEvent) => {
    if (init.message_uuid) {
      captured.messageUuid = init.message_uuid
    }
    options?.onInit?.(init)
  }

  try {
    const res = await apiFetch(
      `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}/messages/stream`,
      idToken,
      {
        method: 'POST',
        signal: options?.signal,
        json: true,
        byokKey: payload.byokKey,
        serpKey: payload.serpKey,
        extraHeaders: { Accept: 'text/event-stream' },
        retryNetwork: false,
        body: JSON.stringify({
          query: payload.query,
          excluded_doc_uuids: payload.excluded_doc_uuids,
          k_chunks: payload.k_chunks ?? 8,
          k_nodes: payload.k_nodes ?? 5,
          search_mode: payload.search_mode ?? 'hybrid',
          use_graph: payload.use_graph ?? true,
          use_tools: payload.use_tools ?? true,
          mode: payload.mode,
          model: payload.model,
          effort: payload.effort ?? 'medium',
          research_mode: payload.research_mode ?? 'quick',
          history: payload.history,
          search_limits: payload.search_limits,
          ephemeral_attachments: payload.ephemeral_attachments,
          attached_doc_names: payload.attached_doc_names,
        }),
      },
    )

    return await consumeChatSseResponse(
      res,
      onTraceStep,
      handleInit,
      options?.onTokenDelta,
      options?.onTokenReset,
    )
  } catch (err) {
    const resumeMsgId = captured.messageUuid
    if (!resumeMsgId || !isResumableStreamDropError(err)) {
      throw err
    }
    let lastErr: unknown = err
    for (let attempt = 1; attempt <= 4; attempt += 1) {
      await sleepWithAbort(Math.min(2000, 500 * attempt), options?.signal)
      try {
        options?.onTokenReset?.()
        return await resumeConversationMessageStreamApi(
          idToken,
          projectUuid,
          convoUuid,
          resumeMsgId,
          onTraceStep,
          {
            signal: options?.signal,
            onInit: handleInit,
            onTokenDelta: options?.onTokenDelta,
            onTokenReset: options?.onTokenReset,
          },
        )
      } catch (resumeErr) {
        if (!isResumableStreamDropError(resumeErr)) {
          throw resumeErr
        }
        lastErr = resumeErr
      }
    }
    throw lastErr
  }
}

export async function resumeConversationMessageStreamApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  messageUuid: string,
  onTraceStep?: (step: ConversationTraceStepApiRecord) => void,
  options?: {
    signal?: AbortSignal
    onInit?: (init: StreamMessageInitEvent) => void
    onTokenDelta?: (delta: string) => void
    onTokenReset?: () => void
  },
): Promise<ConversationMessageTurnResponse> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}/messages/${messageUuid}/stream`,
    idToken,
    {
      method: 'GET',
      signal: options?.signal,
      extraHeaders: { Accept: 'text/event-stream' },
      retryNetwork: true,
    },
  )
  return consumeChatSseResponse(
    res,
    onTraceStep,
    options?.onInit,
    options?.onTokenDelta,
    options?.onTokenReset,
  )
}

export async function cancelConversationMessageApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  messageUuid: string,
): Promise<{ cancelled: boolean; message_uuid: string; was_running?: boolean }> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}/messages/${messageUuid}/cancel`,
    {
      method: 'POST',
      headers: buildRuntimeHeaders(idToken),
    },
  )
  return readApiResponse<{ cancelled: boolean; message_uuid: string; was_running?: boolean }>(
    res,
    'Failed to stop response',
  )
}

export type ExportFormat = 'pdf' | 'docx'

export interface ExportedFile {
  blob: Blob
  filename: string
}

/** Download an answered agent message as a PDF or Word file rendered by the backend. */
export async function exportMessageApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
  messageUuid: string,
  format: ExportFormat,
): Promise<ExportedFile> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/conversations/${convoUuid}/messages/${messageUuid}/export?format=${format}`,
    { headers: buildRuntimeHeaders(idToken) },
  )
  if (!res.ok) {
    // Reuse the shared error parsing; it always throws for non-2xx responses.
    await readApiResponse<never>(res, `Failed to export answer as ${format.toUpperCase()}`)
  }
  const disposition = res.headers.get('Content-Disposition') ?? ''
  const match = /filename="([^"]+)"/.exec(disposition)
  return { blob: await res.blob(), filename: match?.[1] ?? `kc-answer.${format}` }
}

export async function fetchUsageSummaryApi(idToken: string): Promise<UsageSummaryRecord> {
  const res = await fetch(`${API_BASE_URL}/me/usage`, {
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse<UsageSummaryRecord>(res, 'Failed to load usage summary')
}

export async function updateSearchLimitsApi(
  idToken: string,
  limits: {
    serp_per_hour: number | null
    serp_per_day: number | null
    serp_per_month: number | null
  },
): Promise<{
  serp_per_hour: number | null
  serp_per_day: number | null
  serp_per_month: number | null
}> {
  const res = await fetch(`${API_BASE_URL}/usage/search-limits`, {
    method: 'PUT',
    headers: buildRuntimeHeaders(idToken, { json: true }),
    body: JSON.stringify(limits),
  })
  return readApiResponse<{
    serp_per_hour: number | null
    serp_per_day: number | null
    serp_per_month: number | null
  }>(res, 'Failed to save search rate limits')
}

export async function fetchProjectGraphApi(
  idToken: string,
  projectUuid: string,
): Promise<ProjectGraphRecord> {
  return fetchDedupedQuery(
    `q:graph:${projectUuid}`,
    async () => {
      const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/graph`, idToken)
      return readApiResponse<ProjectGraphRecord>(res, 'Failed to load project graph')
    },
    { staleMs: 25_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags: [`project:${projectUuid}`] },
  )
}

export async function fetchKnowledgeBaseStatsApi(
  idToken: string,
  projectUuid: string,
): Promise<KnowledgeBaseStatsRecord> {
  return fetchDedupedQuery(
    kbStatsQueryKey(projectUuid),
    async () => {
      const res = await apiFetch(
        `${API_BASE_URL}/projects/${projectUuid}/knowledge-base/stats`,
        idToken,
      )
      return readApiResponse<KnowledgeBaseStatsRecord>(res, 'Failed to load knowledge base stats')
    },
    { staleMs: 25_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags: [`project:${projectUuid}`] },
  )
}

export async function listResearchRunsApi(
  idToken: string,
  projectUuid: string,
  convoUuid?: string,
): Promise<ResearchRun[]> {
  const qs = convoUuid ? `?convo_uuid=${encodeURIComponent(convoUuid)}` : ''
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/research/runs${qs}`, {
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse<ResearchRun[]>(res, 'Failed to load research runs')
}

export async function fetchResearchRunApi(
  idToken: string,
  projectUuid: string,
  runUuid: string,
): Promise<ResearchRun> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/research/runs/${runUuid}`, {
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse<ResearchRun>(res, 'Failed to load research run')
}

export async function createResearchRunApi(
  idToken: string,
  projectUuid: string,
  payload: {
    question: string
    convo_uuid?: string
    model_set: ResearchModelSet
    mode?: 'managed' | 'byok'
    web_enabled?: boolean
    excluded_doc_uuids?: string[]
    model?: string
    base_url?: string
  },
  keys?: {
    byokKey?: string | null
    serpKey?: string | null
  },
): Promise<ResearchRun> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/research/runs`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken, {
      json: true,
      byokKey: keys?.byokKey,
      serpKey: keys?.serpKey,
    }),
    body: JSON.stringify({
      question: payload.question,
      convo_uuid: payload.convo_uuid,
      model_set: payload.model_set,
      mode: payload.mode ?? 'managed',
      web_enabled: payload.web_enabled ?? false,
      excluded_doc_uuids: payload.excluded_doc_uuids,
      model: payload.model,
      base_url: payload.base_url,
    }),
  })
  return readApiResponse<ResearchRun>(res, 'Failed to start deep research run')
}

export async function respondResearchRunApi(
  idToken: string,
  projectUuid: string,
  runUuid: string,
  payload: ResearchRespondPayload,
  keys?: {
    byokKey?: string | null
    serpKey?: string | null
  },
): Promise<ResearchRun> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/research/runs/${runUuid}/respond`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken, {
      json: true,
      byokKey: keys?.byokKey,
      serpKey: keys?.serpKey,
    }),
    body: JSON.stringify(payload),
  })
  return readApiResponse<ResearchRun>(res, 'Failed to submit research response')
}

export async function submitResearchKeysApi(
  idToken: string,
  projectUuid: string,
  runUuid: string,
  keys: {
    byokKey?: string | null
    serpKey?: string | null
    model?: string | null
    base_url?: string | null
  },
): Promise<ResearchRun> {
  const body: Record<string, string> = {}
  if (keys.model?.trim()) body.model = keys.model.trim()
  if (keys.base_url?.trim()) body.base_url = keys.base_url.trim()
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/research/runs/${runUuid}/keys`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken, {
      json: true,
      byokKey: keys.byokKey,
      serpKey: keys.serpKey,
    }),
    body: JSON.stringify(body),
  })
  return readApiResponse<ResearchRun>(res, 'Failed to resume deep research run with keys')
}

export async function stopResearchRunApi(
  idToken: string,
  projectUuid: string,
  runUuid: string,
): Promise<ResearchRun> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/research/runs/${runUuid}/stop`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse<ResearchRun>(res, 'Failed to stop deep research run')
}

export async function exportResearchRunApi(
  idToken: string,
  projectUuid: string,
  runUuid: string,
  format: ArtifactExportFormat,
  options?: ResearchExportOptions,
): Promise<ExportedFile> {
  const params = new URLSearchParams({ format })
  if (options?.variant) params.set('variant', options.variant)
  if (options?.includeReferences) params.set('include_references', 'true')
  if (options?.author?.trim()) params.set('author', options.author.trim())
  if (options?.organization?.trim()) params.set('organization', options.organization.trim())
  if (options?.version?.trim()) params.set('version', options.version.trim())
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/research/runs/${runUuid}/export?${params.toString()}`,
    { headers: buildRuntimeHeaders(idToken) },
  )
  if (!res.ok) {
    await readApiResponse<never>(
      res,
      `Failed to export deep research report as ${format.toUpperCase()}`,
    )
  }
  const disposition = res.headers.get('Content-Disposition') ?? ''
  const match = /filename="([^"]+)"/.exec(disposition)
  return { blob: await res.blob(), filename: match?.[1] ?? `document.${format}` }
}

const TERMINAL_RESEARCH_EVENT_KINDS = new Set(['run_finished', 'run_failed', 'run_cancelled'])
const TERMINAL_RESEARCH_RUN_STATUSES = new Set<ResearchRunStatus>([
  'completed',
  'failed',
  'cancelled',
])

function sleepWithSignal(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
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
}

export async function streamResearchEvents(
  idToken: string,
  projectUuid: string,
  runUuid: string,
  options: {
    after?: number
    onEvent: (event: ResearchEvent) => void
    onError?: (err: unknown) => void
    signal?: AbortSignal
  },
): Promise<void> {
  const { onEvent, onError, signal } = options
  let lastEventId = Math.max(0, options.after ?? 0)
  let reconnectDelayMs = 600
  let sawTerminalEvent = false

  while (!signal?.aborted && !sawTerminalEvent) {
    try {
      const headers: Record<string, string> = {
        ...buildRuntimeHeaders(idToken),
        Accept: 'text/event-stream',
      }
      if (lastEventId > 0) {
        headers['Last-Event-ID'] = String(lastEventId)
      }
      const qs = lastEventId > 0 ? `?after=${lastEventId}` : ''
      const res = await fetch(
        `${API_BASE_URL}/projects/${projectUuid}/research/runs/${runUuid}/events${qs}`,
        {
          method: 'GET',
          headers,
          signal,
        },
      )

      if (!res.ok) {
        if (res.status === 401 || res.status === 403 || res.status === 404) {
          await readApiResponse<unknown>(res, 'Failed to stream research events')
          return
        }
        throw new ApiError(`Research event stream failed (${res.status})`, res.status)
      }

      if (!res.body) {
        throw new Error('ReadableStream not available on research event stream response')
      }

      reconnectDelayMs = 600
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      const flushBlock = (rawBlock: string): void => {
        const lines = rawBlock.replace(/\r\n/g, '\n').split('\n')
        let frameId: number | null = null
        let frameEvent = ''
        const dataLines: string[] = []

        for (const line of lines) {
          if (!line || line.startsWith(':')) continue
          if (line.startsWith('id:')) {
            const parsed = Number.parseInt(line.slice(3).trim(), 10)
            if (Number.isFinite(parsed) && parsed > 0) frameId = parsed
          } else if (line.startsWith('event:')) {
            frameEvent = line.slice(6).trim()
          } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trimStart())
          }
        }

        if (dataLines.length === 0) return
        const rawData = dataLines.join('\n')
        try {
          const parsed = JSON.parse(rawData) as Partial<ResearchEvent>
          const eventId =
            typeof parsed.event_id === 'number' && parsed.event_id > 0
              ? parsed.event_id
              : frameId ?? lastEventId + 1
          const kind = typeof parsed.kind === 'string' && parsed.kind ? parsed.kind : frameEvent
          if (!kind) return
          if (eventId > lastEventId) {
            lastEventId = eventId
          }
          const ev: ResearchEvent = {
            event_id: eventId,
            created_at: typeof parsed.created_at === 'string' ? parsed.created_at : null,
            kind,
            payload:
              parsed.payload && typeof parsed.payload === 'object'
                ? (parsed.payload as Record<string, unknown>)
                : {},
          }
          onEvent(ev)
          if (TERMINAL_RESEARCH_EVENT_KINDS.has(ev.kind)) {
            sawTerminalEvent = true
          }
        } catch {
          // Ignore malformed SSE frames and keep stream alive
        }
      }

      while (!signal?.aborted) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        let boundaryIdx = buffer.search(/\r?\n\r?\n/)
        while (boundaryIdx !== -1) {
          const block = buffer.slice(0, boundaryIdx)
          const sepMatch = buffer.slice(boundaryIdx).match(/^\r?\n\r?\n/)
          const sepLen = sepMatch ? sepMatch[0].length : 2
          buffer = buffer.slice(boundaryIdx + sepLen)
          flushBlock(block)
          boundaryIdx = buffer.search(/\r?\n\r?\n/)
        }
      }
      if (buffer.trim()) {
        flushBlock(buffer)
      }

      if (sawTerminalEvent || signal?.aborted) {
        return
      }

      // Server closed stream cleanly; verify whether run reached a terminal status before reconnecting
      const latest = await fetchResearchRunApi(idToken, projectUuid, runUuid).catch(() => null)
      if (latest && TERMINAL_RESEARCH_RUN_STATUSES.has(latest.status)) {
        return
      }
    } catch (err) {
      if (signal?.aborted) return
      if (err instanceof DOMException && err.name === 'AbortError') return
      if (err instanceof ApiError && (err.status === 401 || err.status === 403 || err.status === 404)) {
        onError?.(err)
        return
      }
      onError?.(err)
    }

    await sleepWithSignal(reconnectDelayMs, signal)
    reconnectDelayMs = Math.min(reconnectDelayMs * 2, 5000)
  }
}

export async function fetchModelCatalogApi(idToken: string): Promise<ModelCatalogResponse> {
  const res = await apiFetch(`${API_BASE_URL}/models/catalog`, idToken)
  return readApiResponse<ModelCatalogResponse>(res, 'Failed to load model catalog')
}

export async function fetchModelSetsApi(idToken: string): Promise<ModelSetsResponse> {
  const res = await apiFetch(`${API_BASE_URL}/me/model-sets`, idToken)
  return readApiResponse<ModelSetsResponse>(res, 'Failed to load model tier settings')
}

export async function updateModelSetApi(
  idToken: string,
  setName: ResearchModelSet,
  tiers: Partial<ModelTierMap>,
): Promise<ModelTierMap> {
  const res = await apiFetch(`${API_BASE_URL}/me/model-sets/${encodeURIComponent(setName)}`, idToken, {
    method: 'PUT',
    json: true,
    body: JSON.stringify(tiers),
  })
  return readApiResponse<ModelTierMap>(res, 'Failed to save model tier settings')
}

export async function resetModelSetApi(
  idToken: string,
  setName: ResearchModelSet,
): Promise<{ deleted: boolean }> {
  const res = await apiFetch(`${API_BASE_URL}/me/model-sets/${encodeURIComponent(setName)}`, idToken, {
    method: 'DELETE',
  })
  return readApiResponse<{ deleted: boolean }>(res, 'Failed to reset model tier settings')
}

export interface AuthMeApiRecord {
  user_uuid: string
  email: string | null
  display_name: string | null
  plan: string
  created_at: string | null
}

export async function fetchAuthMeApi(idToken: string): Promise<AuthMeApiRecord> {
  const res = await apiFetch(`${API_BASE_URL}/auth/me`, idToken)
  return readApiResponse<AuthMeApiRecord>(res, 'Failed to load account info')
}

export async function fetchProfileApi(idToken: string): Promise<UserProfile> {
  const res = await apiFetch(`${API_BASE_URL}/me/profile`, idToken)
  return readApiResponse<UserProfile>(res, 'Failed to load user profile')
}

export async function updateProfileApi(
  idToken: string,
  profile: {
    name?: string | null
    profession?: string | null
    interests: string[]
    expertise: UserProfileExpertise[]
  },
): Promise<UserProfile> {
  const res = await apiFetch(`${API_BASE_URL}/me/profile`, idToken, {
    method: 'PUT',
    json: true,
    body: JSON.stringify(profile),
  })
  return readApiResponse<UserProfile>(res, 'Failed to save user profile')
}

export async function clearProfileApi(idToken: string): Promise<{ deleted: boolean }> {
  const res = await apiFetch(`${API_BASE_URL}/me/profile`, idToken, {
    method: 'DELETE',
  })
  return readApiResponse<{ deleted: boolean }>(res, 'Failed to clear user profile')
}

export interface BackgroundArtifactJobResponse {
  queued: boolean
  job_id: string | null
  status: string
  title: string
  type: string
  preferred_format?: ArtifactExportFormat
  format?: ArtifactExportFormat
}

export async function enqueueArtifactGenerationApi(
  idToken: string,
  projectUuid: string,
  payload: {
    prompt?: string
    format?: ArtifactExportFormat
    artifact_type?: string
    title?: string | null
    instructions?: string
    convo_uuid?: string
    artifact_uuid?: string
    mode: 'managed' | 'byok'
    model?: string
    byokKey?: string | null
  },
): Promise<BackgroundArtifactJobResponse> {
  const promptText = (payload.prompt ?? payload.instructions ?? '').trim()
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/artifacts`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken, {
      json: true,
      byokKey: payload.byokKey,
    }),
    body: JSON.stringify({
      prompt: promptText,
      format: payload.format ?? 'md',
      artifact_type: payload.artifact_type ?? 'document',
      title: payload.title?.trim() || undefined,
      instructions: payload.instructions ?? promptText,
      convo_uuid: payload.convo_uuid,
      artifact_uuid: payload.artifact_uuid,
      mode: payload.mode,
      model: payload.model,
      background: true,
    }),
  })
  return readApiResponse<BackgroundArtifactJobResponse>(res, 'Failed to queue artifact generation')
}

export async function fetchProjectArtifactsApi(
  idToken: string,
  projectUuid: string,
): Promise<ArtifactRecord[]> {
  return fetchDedupedQuery(
    projectArtifactsQueryKey(projectUuid),
    async () => {
      const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/artifacts`, idToken)
      return readApiResponse<ArtifactRecord[]>(res, 'Failed to load project artifacts')
    },
    { staleMs: 25_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags: [`project:${projectUuid}`] },
  )
}

export async function fetchArtifactDetailApi(
  idToken: string,
  projectUuid: string,
  artifactUuid: string,
): Promise<ArtifactDetailRecord> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/artifacts/${artifactUuid}`,
    {
      headers: buildRuntimeHeaders(idToken),
    },
  )
  return readApiResponse<ArtifactDetailRecord>(res, 'Failed to load artifact detail')
}

export async function deleteArtifactApi(
  idToken: string,
  projectUuid: string,
  artifactUuid: string,
): Promise<{ deleted: boolean; artifact_uuid: string }> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/artifacts/${artifactUuid}`,
    {
      method: 'DELETE',
      headers: buildRuntimeHeaders(idToken),
    },
  )
  return readApiResponse<{ deleted: boolean; artifact_uuid: string }>(
    res,
    'Failed to delete artifact',
  )
}

export type ArtifactExportFormat = 'txt' | 'md' | 'pdf' | 'docx'

export async function exportArtifactApi(
  idToken: string,
  projectUuid: string,
  artifactUuid: string,
  format: ArtifactExportFormat,
): Promise<ExportedFile> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/artifacts/${artifactUuid}/export?format=${format}`,
    { headers: buildRuntimeHeaders(idToken) },
  )
  if (!res.ok) {
    await readApiResponse<never>(res, `Failed to export artifact as ${format.toUpperCase()}`)
  }
  const disposition = res.headers.get('Content-Disposition') ?? ''
  const match = /filename="([^"]+)"/.exec(disposition)
  return { blob: await res.blob(), filename: match?.[1] ?? `kc-artifact.${format}` }
}

export async function addArtifactToKbApi(
  idToken: string,
  projectUuid: string,
  artifactUuid: string,
): Promise<ProjectDocumentRecord & { chunks_indexed?: number }> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/artifacts/${artifactUuid}/add-to-kb`,
    {
      method: 'POST',
      headers: buildRuntimeHeaders(idToken),
    },
  )
  return readApiResponse<ProjectDocumentRecord & { chunks_indexed?: number }>(
    res,
    'Failed to add artifact to Knowledge Base',
  )
}

// ---------------------------------------------------------------------------
// Project State Vault (Export, Import & Preset Generator Prompt — kc.vault.v1)
// ---------------------------------------------------------------------------

export interface VaultGeneratorPromptRecord {
  schema: string
  title: string
  prompt: string
}

export interface VaultExportResultRecord {
  filename: string
  size_bytes: number
  file_count: number
  ai_synthesized?: {
    implementation_brief?: boolean
    custom_agents_md?: boolean
    model?: string | null
  }
  stats?: {
    node_count?: number
    edge_count?: number
    lint_issue_count?: number
    document_count?: number
    diagram_count?: number
    artifact_count?: number
    research_count?: number
    conversation_count?: number
  }
  warnings?: string[]
}

export interface VaultExportJobStatus {
  job_id: string
  project_uuid?: string
  type?: 'vault_export'
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'dead' | 'cancelled'
  stage: string
  stage_label: string
  progress: number
  include_ai_synthesis?: boolean
  error?: string | null
  result?: VaultExportResultRecord | null
  created_at?: string | null
  started_at?: string | null
  finished_at?: string | null
}

export interface VaultImportResultRecord {
  vault_kind: 'kc_vault_v1' | 'markdown_vault'
  files_ingested: number
  files_skipped: number
  nodes_merged: number
  edges_merged: number
  artifacts_restored: number
  warnings?: string[]
}

export interface VaultImportJobStatus {
  job_id: string
  project_uuid?: string
  type?: 'vault_import'
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'dead' | 'cancelled'
  stage: string
  stage_label: string
  progress: number
  error?: string | null
  result?: VaultImportResultRecord | null
  created_at?: string | null
  started_at?: string | null
  finished_at?: string | null
}

export async function fetchVaultGeneratorPromptApi(
  idToken: string,
): Promise<VaultGeneratorPromptRecord> {
  const res = await fetch(`${API_BASE_URL}/vault/generator-prompt`, {
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse<VaultGeneratorPromptRecord>(
    res,
    'Failed to load vault generator prompt',
  )
}

export async function startProjectVaultExportApi(
  idToken: string,
  projectUuid: string,
  options: {
    include_ai_synthesis: boolean
    include_research: boolean
    include_conversations: boolean
    mode?: 'managed' | 'byok'
    model?: string | null
    base_url?: string | null
    byokKey?: string | null
  },
): Promise<VaultExportJobStatus> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/exports/vault`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken, {
      json: true,
      byokKey: options.byokKey,
    }),
    body: JSON.stringify({
      include_ai_synthesis: options.include_ai_synthesis,
      include_research: options.include_research,
      include_conversations: options.include_conversations,
      mode: options.mode ?? 'managed',
      model: options.model ?? undefined,
      base_url: options.base_url ?? undefined,
    }),
  })
  return readApiResponse<VaultExportJobStatus>(res, 'Failed to start project vault export')
}

export async function fetchProjectVaultExportStatusApi(
  idToken: string,
  projectUuid: string,
  jobId: string,
): Promise<VaultExportJobStatus> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/exports/vault/${jobId}`,
    {
      headers: buildRuntimeHeaders(idToken),
    },
  )
  return readApiResponse<VaultExportJobStatus>(res, 'Failed to check vault export status')
}

export async function downloadProjectVaultApi(
  idToken: string,
  projectUuid: string,
  jobId: string,
): Promise<ExportedFile> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/exports/vault/${jobId}/download`,
    {
      headers: buildRuntimeHeaders(idToken),
    },
  )
  if (!res.ok) {
    await readApiResponse<never>(res, 'Failed to download project vault archive')
  }
  const disposition = res.headers.get('Content-Disposition') ?? ''
  const match = /filename="([^"]+)"/.exec(disposition)
  return {
    blob: await res.blob(),
    filename: match?.[1] ?? 'project-vault.zip',
  }
}

export async function startProjectVaultImportApi(
  idToken: string,
  projectUuid: string,
  file: File,
  options?: {
    mode?: 'managed' | 'byok'
    model?: string | null
    base_url?: string | null
    byokKey?: string | null
  },
): Promise<VaultImportJobStatus> {
  const formData = new FormData()
  formData.append('file', file)
  if (options?.mode) formData.append('mode', options.mode)
  if (options?.model) formData.append('model', options.model)
  if (options?.base_url) formData.append('base_url', options.base_url)

  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/imports/vault`, {
    method: 'POST',
    headers: buildRuntimeHeaders(idToken, {
      byokKey: options?.byokKey,
    }),
    body: formData,
  })
  return readApiResponse<VaultImportJobStatus>(res, 'Failed to start project vault import')
}

export async function fetchProjectVaultImportStatusApi(
  idToken: string,
  projectUuid: string,
  jobId: string,
): Promise<VaultImportJobStatus> {
  const res = await fetch(
    `${API_BASE_URL}/projects/${projectUuid}/imports/vault/${jobId}`,
    {
      headers: buildRuntimeHeaders(idToken),
    },
  )
  return readApiResponse<VaultImportJobStatus>(res, 'Failed to check vault import status')
}

// ---------------------------------------------------------------------------
// Interactive Discovery Canvas & Graph Node Inspector APIs
// ---------------------------------------------------------------------------

export async function bootstrapDiscoveryCanvasApi(
  idToken: string,
  payload: { initial_prompt: string; title?: string },
): Promise<CanvasSessionPayload> {
  const res = await apiFetch(`${API_BASE_URL}/canvas/bootstrap`, idToken, {
    method: 'POST',
    json: true,
    body: JSON.stringify(payload),
    retryNetwork: true,
  })
  return readApiResponse<CanvasSessionPayload>(res, 'Failed to start discovery canvas')
}

export async function getProjectCanvasApi(
  idToken: string,
  projectUuid: string,
  opts?: {
    sessionUuid?: string | null
    convoUuid?: string | null
    lazy?: boolean
  },
): Promise<CanvasSessionPayload> {
  const params = new URLSearchParams()
  if (opts?.sessionUuid) params.set('session_uuid', opts.sessionUuid)
  if (opts?.convoUuid) params.set('convo_uuid', opts.convoUuid)
  if (opts?.lazy) params.set('lazy', 'true')
  const qs = params.toString() ? `?${params.toString()}` : ''
  return fetchDedupedQuery(
    projectCanvasQueryKey(projectUuid, opts),
    async () => {
      const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas${qs}`, idToken)
      return readApiResponse<CanvasSessionPayload>(res, 'Failed to load discovery canvas')
    },
    { staleMs: 25_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags: [`project:${projectUuid}`] },
  )
}

export async function listCanvasSessionsApi(
  idToken: string,
  projectUuid: string,
): Promise<import('../components/canvas/types').CanvasSessionSummary[]> {
  return fetchDedupedQuery(
    canvasSessionsQueryKey(projectUuid),
    async () => {
      const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/sessions`, idToken)
      return readApiResponse<import('../components/canvas/types').CanvasSessionSummary[]>(
        res,
        'Failed to load canvas sessions',
      )
    },
    { staleMs: 25_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags: [`project:${projectUuid}`] },
  )
}

export async function createCanvasSessionApi(
  idToken: string,
  projectUuid: string,
  payload?: {
    title?: string
    visibility?: 'shared' | 'private'
    template_id?: import('../components/canvas/types').BoardTemplateId
    board_title?: string
    diagram_kind?: DiagramKind
    carry_over_from_convo_uuid?: string
    byokKey?: string | null
  },
): Promise<CanvasSessionPayload> {
  const { byokKey, ...bodyPayload } = payload || {}
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/sessions`, idToken, {
    method: 'POST',
    json: true,
    byokKey: byokKey ?? null,
    body: JSON.stringify(bodyPayload),
  })
  return readApiResponse<CanvasSessionPayload>(res, 'Failed to create canvas session')
}

export async function listCanvasThreadsApi(
  idToken: string,
  projectUuid: string,
  sessionUuid: string,
  boardUuid?: string | null,
): Promise<import('../components/canvas/types').CanvasThreadSummary[]> {
  const params = new URLSearchParams({ session_uuid: sessionUuid })
  if (boardUuid) params.set('board_uuid', boardUuid)
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/threads?${params.toString()}`,
    idToken,
  )
  return readApiResponse<import('../components/canvas/types').CanvasThreadSummary[]>(
    res,
    'Failed to load canvas chat threads',
  )
}

export interface LightweightCanvasThreadResult {
  lightweight: true
  session_uuid: string
  project_uuid: string
  convo_uuid: string
  conversation_title: string
  thread_board_uuid: string | null
  active_board_uuid: string | null
  phase: CanvasPhase
  thread: import('../components/canvas/types').CanvasThreadSummary
  window: {
    summary?: string | null
    compacted_message_count: number
    compacted_at?: string | null
    message_count: number
    max_messages: number
    window_full: boolean
  }
}

export async function createCanvasThreadApi(
  idToken: string,
  projectUuid: string,
  payload?: {
    session_uuid?: string | null
    board_uuid?: string | null
    title?: string
    visibility?: 'shared' | 'private'
    carry_over_from_convo_uuid?: string
    byokKey?: string | null
  },
): Promise<CanvasSessionPayload> {
  const { byokKey, ...bodyPayload } = payload || {}
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/threads`, idToken, {
    method: 'POST',
    json: true,
    byokKey: byokKey ?? null,
    body: JSON.stringify(bodyPayload),
  })
  return readApiResponse<CanvasSessionPayload>(res, 'Failed to create canvas chat thread')
}

export async function createCanvasThreadLightweightApi(
  idToken: string,
  projectUuid: string,
  payload?: {
    session_uuid?: string | null
    board_uuid?: string | null
    title?: string
    visibility?: 'shared' | 'private'
    carry_over_from_convo_uuid?: string
    byokKey?: string | null
  },
): Promise<LightweightCanvasThreadResult | CanvasSessionPayload> {
  const { byokKey, ...bodyPayload } = payload || {}
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/threads?lightweight=true`,
    idToken,
    {
      method: 'POST',
      json: true,
      byokKey: byokKey ?? null,
      body: JSON.stringify(bodyPayload),
    },
  )
  return readApiResponse<LightweightCanvasThreadResult | CanvasSessionPayload>(
    res,
    'Failed to create canvas chat thread',
  )
}

export async function deleteCanvasThreadApi(
  idToken: string,
  projectUuid: string,
  convoUuid: string,
): Promise<{ deleted: boolean; convo_uuid: string; session_uuid: string; next_convo_uuid: string }> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/threads/${convoUuid}`,
    idToken,
    { method: 'DELETE' },
  )
  return readApiResponse(res, 'Failed to delete canvas chat thread')
}

export async function renameCanvasSessionApi(
  idToken: string,
  projectUuid: string,
  sessionUuid: string,
  title: string,
): Promise<{ session_uuid: string; project_uuid: string; title: string; updated_at?: string | null }> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/sessions/${sessionUuid}`,
    idToken,
    {
      method: 'PATCH',
      json: true,
      body: JSON.stringify({ title }),
    },
  )
  invalidateQueryTag(`project:${projectUuid}`)
  invalidateQueryTag('global:boards')
  invalidateQueryTag('canvas:conversations')
  return readApiResponse(res, 'Failed to rename canvas session')
}

export function canvasConversationsHubQueryKey(opts?: {
  projectUuid?: string | null
  sessionUuid?: string | null
  search?: string | null
}): string {
  return `canvas-convos:${opts?.projectUuid || 'all'}:${opts?.sessionUuid || 'all'}:${(opts?.search || '').trim().toLowerCase()}`
}

export async function listAllCanvasConversationsApi(
  idToken: string,
  opts?: {
    projectUuid?: string | null
    sessionUuid?: string | null
    search?: string | null
    limit?: number
  },
): Promise<import('../components/canvas/types').CanvasConversationsHubResponse> {
  const params = new URLSearchParams()
  if (opts?.projectUuid) params.set('project_uuid', opts.projectUuid)
  if (opts?.sessionUuid) params.set('session_uuid', opts.sessionUuid)
  if (opts?.search && opts.search.trim()) params.set('search', opts.search.trim())
  if (opts?.limit) params.set('limit', String(opts.limit))
  const qs = params.toString()
  const key = canvasConversationsHubQueryKey(opts)
  const tags = ['canvas:conversations']
  if (opts?.projectUuid) tags.push(`project:${opts.projectUuid}`)
  return fetchDedupedQuery(
    key,
    async () => {
      const res = await apiFetch(
        `${API_BASE_URL}/canvas/conversations${qs ? `?${qs}` : ''}`,
        idToken,
      )
      return readApiResponse<import('../components/canvas/types').CanvasConversationsHubResponse>(
        res,
        'Failed to load canvas conversations',
      )
    },
    { staleMs: 20_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags },
  )
}

export async function getCanvasBoardApi(
  idToken: string,
  projectUuid: string,
  boardUuid: string,
): Promise<CanvasBoardRecord> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/boards/${boardUuid}`,
    idToken,
  )
  return readApiResponse<CanvasBoardRecord>(res, 'Failed to load canvas board')
}

export async function createCanvasBoardApi(
  idToken: string,
  projectUuid: string,
  payload: {
    phase: CanvasPhase
    title: string
    diagram_kind: DiagramKind
    session_uuid?: string | null
    convo_uuid?: string | null
  },
): Promise<CanvasBoardRecord> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/boards`, idToken, {
    method: 'POST',
    json: true,
    body: JSON.stringify(payload),
  })
  return readApiResponse<CanvasBoardRecord>(res, 'Failed to create canvas board')
}

export async function createCanvasBoardsBatchApi(
  idToken: string,
  projectUuid: string,
  payload: {
    template_id?: import('../components/canvas/types').BoardTemplateId
    boards?: Array<{ phase: CanvasPhase; title: string; diagram_kind: DiagramKind }>
    session_uuid?: string | null
    convo_uuid?: string | null
  },
): Promise<{
  session_uuid: string
  convo_uuid: string
  active_board_uuid: string
  boards: CanvasBoardRecord[]
}> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/boards/batch`,
    idToken,
    {
      method: 'POST',
      json: true,
      body: JSON.stringify(payload),
    },
  )
  return readApiResponse(res, 'Failed to create starter boards')
}

export async function duplicateCanvasBoardApi(
  idToken: string,
  projectUuid: string,
  boardUuid: string,
  title?: string,
): Promise<CanvasBoardRecord> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/boards/${boardUuid}/duplicate`,
    idToken,
    {
      method: 'POST',
      json: true,
      body: JSON.stringify(title ? { title } : {}),
    },
  )
  return readApiResponse<CanvasBoardRecord>(res, 'Failed to duplicate canvas board')
}

export async function listBoardsDashboardApi(
  idToken: string,
  opts?: {
    projectUuid?: string | null
    sessionUuid?: string | null
    diagramKind?: DiagramKind | 'all' | null
    search?: string | null
    sort?: 'updated_desc' | 'created_desc' | 'title_asc'
    limit?: number
  },
): Promise<import('../components/canvas/types').BoardsDashboardResponse> {
  const params = new URLSearchParams()
  if (opts?.projectUuid) params.set('project_uuid', opts.projectUuid)
  if (opts?.sessionUuid) params.set('session_uuid', opts.sessionUuid)
  if (opts?.diagramKind && opts.diagramKind !== 'all') params.set('diagram_kind', opts.diagramKind)
  if (opts?.search?.trim()) params.set('search', opts.search.trim())
  if (opts?.sort) params.set('sort', opts.sort)
  if (opts?.limit) params.set('limit', String(opts.limit))
  const qs = params.toString() ? `?${params.toString()}` : ''
  const tags = ['global:boards']
  if (opts?.projectUuid) tags.push(`project:${opts.projectUuid}`)
  return fetchDedupedQuery(
    boardsDashboardQueryKey(opts),
    async () => {
      const res = await apiFetch(`${API_BASE_URL}/boards${qs}`, idToken)
      return readApiResponse<import('../components/canvas/types').BoardsDashboardResponse>(
        res,
        'Failed to load boards dashboard',
      )
    },
    { staleMs: 25_000, maxAgeMs: 5 * 60_000, allowFreshHit: true, tags },
  )
}

export async function saveCanvasBoardApi(
  idToken: string,
  projectUuid: string,
  boardUuid: string,
  payload: {
    title?: string
    scene_json?: Record<string, unknown>
    semantic_index_json?: Record<string, unknown>
    memory_summary?: string
    user_memory_notes?: string
    expected_revision?: number
    force?: boolean
  },
): Promise<CanvasBoardRecord> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/boards/${boardUuid}`, idToken, {
    method: 'PUT',
    json: true,
    body: JSON.stringify(payload),
  })
  return readApiResponse<CanvasBoardRecord>(res, 'Failed to save canvas board')
}

export async function deleteCanvasBoardApi(
  idToken: string,
  projectUuid: string,
  boardUuid: string,
): Promise<{ deleted: boolean; board_uuid: string; active_board_uuid: string | null }> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/boards/${boardUuid}`, idToken, {
    method: 'DELETE',
  })
  return readApiResponse<{ deleted: boolean; board_uuid: string; active_board_uuid: string | null }>(
    res,
    'Failed to delete canvas board',
  )
}

export interface CanvasVisualReviewResponse {
  status: 'pass' | 'repaired'
  issues: string[]
  patch: SemanticBoardPatch | null
}

export async function visualReviewCanvasBoardApi(
  idToken: string,
  projectUuid: string,
  boardUuid: string,
  payload: {
    snapshot_data_url: string
    last_user_prompt?: string
    mode?: 'managed' | 'byok'
    model?: string | null
    base_url?: string | null
    byokKey?: string | null
  },
): Promise<CanvasVisualReviewResponse> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/boards/${boardUuid}/visual-review`,
    idToken,
    {
      method: 'POST',
      json: true,
      byokKey: payload.byokKey ?? null,
      body: JSON.stringify({
        snapshot_data_url: payload.snapshot_data_url,
        last_user_prompt: payload.last_user_prompt || '',
        mode: payload.mode ?? 'managed',
        model: payload.model ?? undefined,
        base_url: payload.base_url ?? undefined,
      }),
    },
  )
  return readApiResponse<CanvasVisualReviewResponse>(res, 'Failed to visually inspect canvas board')
}

export interface CanvasRewindResponse {
  session: CanvasSessionPayload
  deleted_count: number
  deleted_message_uuids: string[]
  restored_prompt: string | null
  board_edits_reverted: boolean
}

export async function rewindCanvasApi(
  idToken: string,
  projectUuid: string,
  payload: {
    message_uuid: string
    session_uuid?: string | null
    convo_uuid?: string | null
    include_target?: boolean
  },
): Promise<CanvasRewindResponse> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/rewind`, idToken, {
    method: 'POST',
    json: true,
    body: JSON.stringify({
      message_uuid: payload.message_uuid,
      session_uuid: payload.session_uuid ?? null,
      convo_uuid: payload.convo_uuid ?? null,
      include_target: payload.include_target ?? true,
    }),
  })
  return readApiResponse<CanvasRewindResponse>(res, 'Failed to rewind canvas conversation')
}

export async function performCanvasActionApi(
  idToken: string,
  projectUuid: string,
  payload: {
    action:
    | 'switch_phase'
    | 'switch_board'
    | 'adopt_card'
    | 'skip_card'
    | 'update_feature_status'
    | 'dismiss_questions'
    phase?: CanvasPhase
    board_uuid?: string
    session_uuid?: string | null
    convo_uuid?: string | null
    card_id?: string
    option_id?: string
    feature_id?: string
    feature_status?: FeatureStatus
    question_ids?: string[]
  },
): Promise<{
  session: CanvasSessionPayload
  created_board?: CanvasBoardRecord | null
  graph_sync?: { total_nodes?: number; synced_nodes?: unknown[] } | null
}> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/actions`, idToken, {
    method: 'POST',
    json: true,
    body: JSON.stringify(payload),
    retryNetwork: true,
  })
  return readApiResponse(res, 'Failed to apply canvas action')
}

export interface CanvasTurnDonePayload {
  session_uuid: string
  convo_uuid?: string
  conversation_title?: string
  generated_title?: string | null
  project_uuid: string
  project_name: string
  ai_message_uuid: string
  answer: string
  phase: CanvasPhase
  active_board_uuid: string | null
  board_memory?: {
    board_uuid: string
    memory_summary: string
    memory_updated_at?: string | null
  } | null
  boards?: CanvasBoardRecord[]
  state: CanvasSessionPayload['state']
  cards: CanvasCard[]
  patches: SemanticBoardPatch[]
  questions?: DiscoveryQuestion[]
  graph_sync: {
    synced_nodes: Array<{ node_uuid: string; name: string; type: string; layer: string; status: string }>
    synced_edges: Array<{ edge_uuid: string; type: string }>
    total_nodes: number
    pending_nodes?: number
    pending_edges?: number
  }
  web_sources?: Array<{
    id: string
    type: string
    title: string
    url?: string
    excerpt?: string
  }>
  failed_urls?: Array<{
    url?: string
    error?: string
    error_kind?: string
    http_status?: number | null
    suggested_search_query?: string | null
    next_step?: string | null
  }>
  visited_resources?: VisitedResourceApiRecord[]
  doc_count?: number
  compaction?: {
    compacted: boolean
    convo_uuid?: string
    summary?: string | null
    newly_compacted_messages?: number
    compacted_message_count?: number
    remaining_recent_messages?: number
    compacted_at?: string | null
  } | null
  window?: {
    summary?: string | null
    compacted_through_created_at?: string | null
    compacted_message_count: number
    compacted_at?: string | null
    message_count: number
    max_messages: number
    window_full: boolean
  }
  metrics?: {
    llm_calls: number
    input_tokens: number
    output_tokens: number
    tool_calls_used?: number
    document_chunks_retrieved?: number
  }
}

export interface CanvasStreamHandlers {
  signal?: AbortSignal
  onReconnect?: (attempt: number) => void
  onInit?: (payload: {
    turn_id?: string
    session_uuid?: string
    project_name?: string
    human_message_uuid?: string
    ai_message_uuid?: string
    phase?: CanvasPhase
    active_board_uuid?: string | null
  }) => void
  onTrace?: (step: CanvasTraceStep) => void
  onBoardCreated?: (board: CanvasBoardRecord) => void
  onBoardSwitched?: (boardUuid: string) => void
  onPatch?: (patch: SemanticBoardPatch) => void
  onCard?: (card: CanvasCard) => void
  onChecklistUpdated?: (features: FeatureItem[]) => void
  onQuestions?: (questions: DiscoveryQuestion[]) => void
  onGraphSynced?: (info: { total_nodes: number; synced_nodes: unknown[] }) => void
  onGraphPending?: (info: { pending_nodes: number; pending_edges: number; total_nodes: number }) => void
  onToken?: (delta: string) => void
  onCancelled?: (message: string) => void
}

async function readCanvasSseStream(
  res: Response,
  handlers: CanvasStreamHandlers,
): Promise<CanvasTurnDonePayload | null> {
  const reader = res.body?.getReader()
  if (!reader) {
    throw new ApiError('Browser did not return a readable stream for canvas turn', 502)
  }

  const decoder = new TextDecoder()
  let buffer = ''
  let donePayload: CanvasTurnDonePayload | null = null
  let cancelled = false

  const processFrame = (rawFrame: string): void => {
    const trimmed = rawFrame.trim()
    if (!trimmed || trimmed.startsWith(':')) return
    let eventName = 'message'
    const dataLines: string[] = []
    for (const line of trimmed.split('\n')) {
      if (line.startsWith(':')) continue
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim()
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim())
      }
    }
    if (dataLines.length === 0) return
    const rawData = dataLines.join('\n')
    let parsed: Record<string, unknown>
    try {
      parsed = JSON.parse(rawData) as Record<string, unknown>
    } catch {
      return
    }

    if (eventName === 'init') {
      handlers.onInit?.(parsed as Parameters<NonNullable<CanvasStreamHandlers['onInit']>>[0])
    } else if (eventName === 'trace') {
      handlers.onTrace?.(parsed as unknown as CanvasTraceStep)
    } else if (eventName === 'board_created' && parsed.board) {
      handlers.onBoardCreated?.(parsed.board as CanvasBoardRecord)
    } else if (eventName === 'board_switched' && typeof parsed.board_uuid === 'string') {
      handlers.onBoardSwitched?.(parsed.board_uuid)
    } else if (eventName === 'canvas_patch') {
      handlers.onPatch?.(parsed as unknown as SemanticBoardPatch)
    } else if (eventName === 'card' && parsed.card) {
      handlers.onCard?.(parsed.card as CanvasCard)
    } else if (eventName === 'checklist_updated' && Array.isArray(parsed.features)) {
      handlers.onChecklistUpdated?.(parsed.features as FeatureItem[])
    } else if (eventName === 'questions' && Array.isArray(parsed.questions)) {
      handlers.onQuestions?.(parsed.questions as DiscoveryQuestion[])
    } else if (eventName === 'graph_synced') {
      handlers.onGraphSynced?.(parsed as { total_nodes: number; synced_nodes: unknown[] })
    } else if (eventName === 'graph_pending') {
      handlers.onGraphPending?.(
        parsed as { pending_nodes: number; pending_edges: number; total_nodes: number },
      )
    } else if (eventName === 'token' && typeof parsed.delta === 'string') {
      handlers.onToken?.(parsed.delta)
    } else if (eventName === 'done') {
      donePayload = parsed as unknown as CanvasTurnDonePayload
    } else if (eventName === 'cancelled') {
      cancelled = true
      handlers.onCancelled?.(
        typeof parsed.message === 'string' ? parsed.message : 'Response stopped by user.',
      )
    } else if (eventName === 'error') {
      const status = typeof parsed.status === 'number' ? parsed.status : 500
      const detail = parsed.detail
      const message =
        typeof detail === 'string'
          ? detail
          : detail && typeof detail === 'object' && 'message' in detail
            ? String((detail as { message?: string }).message || 'Canvas turn failed')
            : `Canvas turn failed (${status})`
      throw new ApiError(message, status, detail)
    }
  }

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let boundary = buffer.indexOf('\n\n')
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      processFrame(frame)
      boundary = buffer.indexOf('\n\n')
    }
  }
  buffer += decoder.decode().replace(/\r\n/g, '\n')
  if (buffer.trim()) {
    processFrame(buffer)
  }

  if (cancelled) {
    return null
  }
  if (!donePayload) {
    throw new ApiError('Discovery stream ended before completion', 502, {
      code: 'STREAM_TRUNCATED',
    })
  }
  return donePayload
}

async function pollCanvasTurnUntilFinished(
  idToken: string,
  projectUuid: string,
  turnId: string,
  handlers: CanvasStreamHandlers,
  scope?: { sessionUuid?: string | null; convoUuid?: string | null },
): Promise<CanvasTurnDonePayload | null> {
  const maxPolls = 48 // ~2 minutes at 2.5s interval
  for (let poll = 0; poll < maxPolls; poll += 1) {
    await sleepWithAbort(2500, handlers.signal)
    let snap: CanvasSessionPayload
    try {
      snap = await getProjectCanvasApi(idToken, projectUuid, {
        sessionUuid: scope?.sessionUuid ?? undefined,
        convoUuid: scope?.convoUuid ?? undefined,
      })
    } catch (pollErr) {
      if (isAbortError(pollErr)) throw pollErr
      if (isResumableStreamDropError(pollErr)) continue
      throw pollErr
    }
    const msg = snap.messages.find((m) => m.message_uuid === turnId)
    if (!msg) {
      if (!snap.active_turn_id) {
        throw new ApiError('Discovery turn could not be found after reconnect. Please retry.', 503)
      }
      continue
    }
    if (msg.status === 'cancelled') {
      handlers.onCancelled?.(msg.error || 'Response stopped by user.')
      return null
    }
    if (msg.status === 'failed') {
      throw new ApiError(msg.error || 'Discovery canvas turn failed.', 500)
    }
    if (msg.status === 'answered') {
      return {
        session_uuid: snap.session_uuid,
        project_uuid: snap.project_uuid,
        project_name: snap.project_name,
        ai_message_uuid: turnId,
        answer: msg.content || '',
        phase: snap.phase,
        active_board_uuid: snap.active_board_uuid,
        boards: snap.boards,
        state: snap.state,
        cards: [],
        patches: [],
        questions: snap.state.pending_questions || [],
        graph_sync: {
          synced_nodes: [],
          synced_edges: [],
          total_nodes: snap.graph_node_count,
        },
        doc_count: snap.doc_count,
        window: snap.window,
        metrics: {
          llm_calls: 1,
          input_tokens: msg.input_tokens || 0,
          output_tokens: msg.output_tokens || 0,
        },
      }
    }
  }
  throw new ApiError(
    'Connection dropped while waiting for the canvas turn to finish. Refresh to check the latest result.',
    503,
  )
}

export async function streamCanvasTurnApi(
  idToken: string,
  projectUuid: string,
  payload: {
    query: string
    session_uuid?: string | null
    convo_uuid?: string | null
    board_uuid?: string | null
    phase?: CanvasPhase
    digest?: CanvasDigest | null
    quoted_elements?: QuotedCanvasElement[]
    answered_question_ids?: string[]
    freehand_snapshot_data_url?: string | null
    ephemeral_attachments?: Array<{
      name: string
      size_bytes?: number
      content?: string
      image_data_url?: string
    }>
    mode: 'managed' | 'byok'
    model?: string
    effort?: 'low' | 'medium' | 'high'
    web_search?: boolean
    base_url?: string
    search_limits?: Record<string, number | null>
    byokKey?: string | null
    serpKey?: string | null
  },
  handlers: CanvasStreamHandlers,
): Promise<CanvasTurnDonePayload | null> {
  const { byokKey, serpKey, ...bodyPayload } = payload
  const captured = {
    turnId: null as string | null,
    sessionUuid: payload.session_uuid ?? null,
    convoUuid: payload.convo_uuid ?? null,
  }
  const wrappedHandlers: CanvasStreamHandlers = {
    ...handlers,
    onInit(init) {
      if (init.turn_id || init.ai_message_uuid) {
        captured.turnId = init.turn_id || init.ai_message_uuid || null
      }
      if (init.session_uuid) {
        captured.sessionUuid = init.session_uuid
      }
      handlers.onInit?.(init)
    },
  }

  try {
    const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/turns/stream`, idToken, {
      method: 'POST',
      signal: handlers.signal,
      json: true,
      byokKey,
      serpKey,
      extraHeaders: { Accept: 'text/event-stream' },
      body: JSON.stringify(bodyPayload),
      retryNetwork: false,
    })

    if (!res.ok) {
      await readApiResponse<never>(res, 'Failed to stream discovery canvas turn')
    }
    return await readCanvasSseStream(res, wrappedHandlers)
  } catch (err) {
    if (!isResumableStreamDropError(err)) {
      throw err
    }

    let resumeTurnId: string | null = captured.turnId
    if (!resumeTurnId) {
      // Stream dropped before `init` arrived: check whether the backend already accepted the turn
      await sleepWithAbort(1200, handlers.signal)
      try {
        const snap = await getProjectCanvasApi(idToken, projectUuid, {
          sessionUuid: captured.sessionUuid ?? undefined,
          convoUuid: captured.convoUuid ?? undefined,
        })
        if (snap.active_turn_id) {
          resumeTurnId = snap.active_turn_id
        }
      } catch (probeErr) {
        if (isAbortError(probeErr)) throw probeErr
      }
    }

    if (resumeTurnId) {
      handlers.onReconnect?.(1)
      return await resumeCanvasTurnStreamApi(idToken, projectUuid, resumeTurnId, wrappedHandlers, {
        sessionUuid: captured.sessionUuid,
        convoUuid: captured.convoUuid,
      })
    }
    throw new ApiError(
      'Connection dropped before the canvas turn could start. Please try again.',
      503,
    )
  }
}

export async function resumeCanvasTurnStreamApi(
  idToken: string,
  projectUuid: string,
  turnId: string,
  handlers: CanvasStreamHandlers,
  scope?: { sessionUuid?: string | null; convoUuid?: string | null },
): Promise<CanvasTurnDonePayload | null> {
  const maxReconnectAttempts = 6
  for (let attempt = 0; attempt < maxReconnectAttempts; attempt += 1) {
    if (attempt > 0) {
      await sleepWithAbort(Math.min(2500, 600 * attempt), handlers.signal)
      handlers.onReconnect?.(attempt + 1)
    }
    try {
      const res = await apiFetch(
        `${API_BASE_URL}/projects/${projectUuid}/canvas/turns/${turnId}/stream`,
        idToken,
        {
          method: 'GET',
          signal: handlers.signal,
          extraHeaders: { Accept: 'text/event-stream' },
          retryNetwork: true,
        },
      )
      if (!res.ok) {
        await readApiResponse<never>(res, 'Failed to reconnect to discovery canvas turn')
      }
      return await readCanvasSseStream(res, handlers)
    } catch (err) {
      if (!isResumableStreamDropError(err)) {
        throw err
      }
    }
  }
  return await pollCanvasTurnUntilFinished(idToken, projectUuid, turnId, handlers, scope)
}

export async function cancelCanvasTurnApi(
  idToken: string,
  projectUuid: string,
  turnId: string,
): Promise<{ turn_id: string; status: string }> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/canvas/turns/${turnId}/cancel`,
    idToken,
    { method: 'POST', retryNetwork: false },
  )
  return readApiResponse<{ turn_id: string; status: string }>(
    res,
    'Failed to stop discovery canvas turn',
  )
}

export async function updateGraphNodeApi(
  idToken: string,
  projectUuid: string,
  nodeUuid: string,
  payload: { name?: string; summary?: string; status?: string },
): Promise<{ node_uuid: string; name: string; summary: string; status: string }> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/graph/nodes/${nodeUuid}`, {
    method: 'PATCH',
    headers: buildRuntimeHeaders(idToken, { json: true }),
    body: JSON.stringify(payload),
  })
  return readApiResponse(res, 'Failed to update graph node')
}

export async function deleteGraphNodeApi(
  idToken: string,
  projectUuid: string,
  nodeUuid: string,
): Promise<{ deleted: boolean; node_uuid: string; deleted_edges: number }> {
  const res = await fetch(`${API_BASE_URL}/projects/${projectUuid}/graph/nodes/${nodeUuid}`, {
    method: 'DELETE',
    headers: buildRuntimeHeaders(idToken),
  })
  return readApiResponse(res, 'Failed to delete graph node')
}

export interface CanvasGraphSyncResponse {
  synced_nodes: Array<{ node_uuid: string; name: string; type: string; layer: string; status: string }>
  synced_edges: Array<{ edge_uuid: string; type: string }>
  total_nodes: number
  pending_nodes: number
  pending_edges: number
  warnings?: string[]
}

export async function syncCanvasGraphApi(
  idToken: string,
  projectUuid: string,
  opts?: { sessionUuid?: string | null; convoUuid?: string | null },
): Promise<CanvasGraphSyncResponse> {
  const params = new URLSearchParams()
  if (opts?.sessionUuid) params.set('session_uuid', opts.sessionUuid)
  if (opts?.convoUuid) params.set('convo_uuid', opts.convoUuid)
  const qs = params.toString() ? `?${params.toString()}` : ''
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/canvas/sync-graph${qs}`, idToken, {
    method: 'POST',
    retryNetwork: false,
  })
  return readApiResponse<CanvasGraphSyncResponse>(res, 'Failed to update Knowledge Graph from canvas')
}

export interface GraphProposalRecord {
  proposal_uuid: string
  project_uuid: string
  source_kind: string
  source_ref: string
  title: string
  summary: string
  payload: Record<string, unknown>
  status: 'pending' | 'approved' | 'dismissed'
  created_at?: string | null
  reviewed_at?: string | null
}

export async function fetchGraphProposalsApi(
  idToken: string,
  projectUuid: string,
  status: 'pending' | 'approved' | 'dismissed' | 'all' = 'pending',
): Promise<{ project_uuid: string; proposals: GraphProposalRecord[]; count: number }> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/graph/proposals?status=${encodeURIComponent(status)}`,
    idToken,
    { method: 'GET' },
  )
  return readApiResponse(res, 'Failed to load graph proposals')
}

export async function resolveGraphProposalApi(
  idToken: string,
  projectUuid: string,
  proposalUuid: string,
  decision: 'approve' | 'dismiss',
): Promise<{ proposal: GraphProposalRecord; commit_result?: Record<string, unknown> | null; already_resolved: boolean }> {
  const res = await apiFetch(
    `${API_BASE_URL}/projects/${projectUuid}/graph/proposals/${proposalUuid}/resolve`,
    idToken,
    {
      method: 'POST',
      json: true,
      body: JSON.stringify({ decision }),
      retryNetwork: false,
    },
  )
  return readApiResponse(res, 'Failed to resolve graph proposal')
}

export async function triggerGraphGardenApi(
  idToken: string,
  projectUuid: string,
  options?: { dry_run?: boolean; force?: boolean; inline?: boolean },
): Promise<Record<string, unknown>> {
  const res = await apiFetch(`${API_BASE_URL}/projects/${projectUuid}/graph/garden`, idToken, {
    method: 'POST',
    json: true,
    body: JSON.stringify({
      dry_run: options?.dry_run ?? null,
      force: options?.force ?? false,
      inline: options?.inline ?? false,
    }),
    retryNetwork: false,
  })
  return readApiResponse(res, 'Failed to trigger graph gardening sweep')
}



