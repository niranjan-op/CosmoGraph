export type CanvasPhase = 'inception' | 'system_design'

export type DiagramKind =
  | 'flowchart'
  | 'dfd'
  | 'uml'
  | 'architecture'
  | 'deployment'
  | 'freeform'

export type SemanticNodeKind =
  | 'process'
  | 'actor'
  | 'store'
  | 'decision'
  | 'module'
  | 'external'
  | 'runtime'
  | 'note'

export type FeatureStatus = 'open' | 'agreed' | 'deferred' | 'rejected'

export type CardKind =
  | 'analogy'
  | 'tradeoff'
  | 'inspiration'
  | 'phase_transition'
  | 'vault_ready'

export type CardStatus = 'proposed' | 'adopted' | 'skipped'

export interface SemanticNode {
  id: string
  label: string
  kind: SemanticNodeKind
  description?: string
  group_id?: string | null
  graph_node_uuid?: string | null
}

export interface SemanticEdge {
  id: string
  source: string
  target: string
  label?: string
  style?: 'solid' | 'dashed'
}

export interface SemanticFrame {
  id: string
  label: string
}

export interface SemanticIndex {
  direction: 'LR' | 'TB'
  frames: SemanticFrame[]
  nodes: SemanticNode[]
  edges: SemanticEdge[]
  mermaid?: string
}

export interface SemanticBoardPatch {
  board_uuid: string
  direction: 'LR' | 'TB'
  upsert_frames: SemanticFrame[]
  upsert_nodes: SemanticNode[]
  upsert_edges: SemanticEdge[]
  remove_ids: string[]
  summary?: string
  semantic_index?: SemanticIndex
  revision?: number
}

export interface CanvasUserDelta {
  added: string[]
  renamed: string[]
  deleted: string[]
  moved_count: number
}

export interface CanvasDigest {
  board_uuid: string | null
  nodes: SemanticNode[]
  edges: SemanticEdge[]
  frames: SemanticFrame[]
  direction: 'LR' | 'TB'
  has_unlabeled_freehand: boolean
  user_delta: CanvasUserDelta
}

export interface FeatureItem {
  id: string
  title: string
  description: string
  status: FeatureStatus
}

export interface AnalogyOption {
  id: string
  label: string
  reference_product: string
  description: string
  recommended?: boolean
}

export interface TradeoffOption {
  id: string
  name: string
  pros: string[]
  cons: string[]
  cost_tier: string
  recommended: boolean
}

export interface QuestionOption {
  id: string
  label: string
  description?: string
  recommended?: boolean
}

export interface DiscoveryQuestion {
  id: string
  prompt: string
  multi_select: boolean
  allow_other: boolean
  other_placeholder?: string
  options: QuestionOption[]
  board_uuid?: string | null
  board_title?: string | null
  message_uuid?: string | null
  asked_at?: string | null
}

export interface CanvasCard {
  card_id: string
  kind: CardKind
  title: string
  summary: string
  phase: CanvasPhase
  status: CardStatus
  chosen_option_id?: string | null
  message_uuid?: string | null
  reference_product?: string | null
  analogy_options?: AnalogyOption[]
  category?: string | null
  tradeoff_options?: TradeoffOption[]
  source_library?: string | null
  url?: string | null
  why_it_fits?: string | null
  target_phase?: CanvasPhase | null
  highlights?: string[]
}

export type BoardTemplateId = 'blank' | 'product_starter' | 'system_blueprint'

export interface CanvasBoardRecord {
  board_uuid: string
  session_uuid: string
  project_uuid: string
  phase: CanvasPhase
  title: string
  diagram_kind: DiagramKind
  ordinal: number
  scene_json: {
    elements: ExcalidrawLikeElement[]
    appState?: Record<string, unknown>
  }
  scene_loaded?: boolean
  semantic_index_json: SemanticIndex
  thumbnail_svg?: string | null
  memory_summary?: string
  user_memory_notes?: string
  memory_updated_at?: string | null
  node_count?: number
  edge_count?: number
  frame_count?: number
  revision: number
  created_at?: string | null
  updated_at?: string | null
}

export interface CanvasBoardLimits {
  session_count?: number
  max_per_session: number
  project_count?: number
  max_per_project: number
  max_batch: number
}

export interface CanvasSessionSummary {
  session_uuid: string
  project_uuid: string
  convo_uuid: string
  title: string
  visibility: 'shared' | 'private'
  phase: CanvasPhase
  active_board_uuid: string | null
  board_count: number
  thread_count?: number
  message_count: number
  created_at?: string | null
  updated_at?: string | null
}

export interface CanvasThreadSummary {
  convo_uuid: string
  session_uuid: string
  board_uuid: string | null
  board_title?: string | null
  title: string
  visibility: 'shared' | 'private'
  message_count: number
  is_primary: boolean
  created_at?: string | null
  updated_at?: string | null
}

export interface BoardDashboardItem {
  board_uuid: string
  session_uuid: string
  project_uuid: string
  project_name: string
  convo_uuid: string
  conversation_title: string
  session_title?: string
  project_role: 'owner' | 'edit' | 'view'
  phase: CanvasPhase
  title: string
  diagram_kind: DiagramKind
  ordinal: number
  revision: number
  node_count: number
  edge_count: number
  frame_count: number
  thread_count?: number
  thumbnail_svg: string
  created_at?: string | null
  updated_at?: string | null
}

export interface BoardsDashboardResponse {
  boards: BoardDashboardItem[]
  total: number
  limits: CanvasBoardLimits
}

export interface CanvasConversationHubItem {
  convo_uuid: string
  project_uuid: string
  project_name: string
  project_role: 'owner' | 'edit' | 'view'
  session_uuid: string
  session_title: string
  board_uuid: string | null
  board_title: string | null
  board_diagram_kind?: DiagramKind | null
  board_count: number
  title: string
  visibility: 'shared' | 'private'
  is_primary: boolean
  message_count: number
  has_active_turn: boolean
  last_message_preview?: string | null
  created_at?: string | null
  updated_at?: string | null
}

export interface CanvasConversationSessionGroup {
  session_uuid: string
  project_uuid: string
  project_name: string
  project_role: 'owner' | 'edit' | 'view'
  primary_convo_uuid: string
  title: string
  board_count: number
  thread_count: number
  message_count: number
  updated_at?: string | null
}

export interface CanvasConversationsHubResponse {
  conversations: CanvasConversationHubItem[]
  sessions: CanvasConversationSessionGroup[]
  total: number
}

export interface CanvasMessageRecord {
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
  error?: string | null
  created_at?: string | null
}

export interface CanvasVisitedResource {
  id: string
  kind: 'web' | 'document' | 'graph'
  title: string
  url?: string | null
  doc_uuid?: string | null
  subtitle?: string | null
  excerpt?: string | null
  status?: string
  http_status?: number | null
  error?: string | null
  message_uuid?: string | null
}

export interface CanvasSessionState {
  features: FeatureItem[]
  cards: CanvasCard[]
  pending_questions?: DiscoveryQuestion[]
  visited_resources?: CanvasVisitedResource[]
  checkpoint_message_uuids?: string[]
  pending_graph_updates?: {
    nodes?: Array<Record<string, unknown>>
    edges?: Array<Record<string, unknown>>
    last_message_uuid?: string | null
  }
  phase_ready: boolean
  vault_ready: boolean
}

export interface QuotedCanvasElement {
  id: string
  label: string
  kind: string
  description?: string
  group_label?: string
  neighbors?: string[]
}

export interface CanvasWindowState {
  summary?: string | null
  compacted_through_created_at?: string | null
  compacted_message_count: number
  compacted_at?: string | null
  message_count: number
  max_messages: number
  window_full: boolean
}

export interface CanvasSessionPayload {
  session_uuid: string
  project_uuid: string
  project_name: string
  convo_uuid: string
  session_title?: string
  conversation_title?: string
  thread_board_uuid?: string | null
  threads?: CanvasThreadSummary[]
  phase: CanvasPhase
  active_board_uuid: string | null
  active_turn_id?: string | null
  state: CanvasSessionState
  boards: CanvasBoardRecord[]
  board_limits?: CanvasBoardLimits
  messages: CanvasMessageRecord[]
  window?: CanvasWindowState
  graph_node_count: number
  doc_count?: number
  created_at?: string | null
  updated_at?: string | null
}

export interface CanvasCustomData {
  semanticId: string
  kind: SemanticNodeKind | 'edge' | 'frame' | 'label' | 'decor'
  source: 'agent' | 'user'
  userMoved?: boolean
  groupId?: string | null
  graphNodeUuid?: string | null
  description?: string
}

export interface ExcalidrawLikeElement {
  id: string
  type: string
  x: number
  y: number
  width: number
  height: number
  angle?: number
  strokeColor?: string
  backgroundColor?: string
  fillStyle?: string
  strokeWidth?: number
  strokeStyle?: string
  roughness?: number
  opacity?: number
  roundness?: { type: number; value?: number } | null
  isDeleted?: boolean
  groupIds?: string[]
  frameId?: string | null
  boundElements?: Array<{ id: string; type: 'text' | 'arrow' }> | null
  containerId?: string | null
  text?: string
  fontSize?: number
  fontFamily?: number
  textAlign?: string
  verticalAlign?: string
  baseline?: number
  originalText?: string
  lineHeight?: number
  points?: number[][]
  startBinding?: { elementId: string; focus: number; gap: number } | null
  endBinding?: { elementId: string; focus: number; gap: number } | null
  startArrowhead?: string | null
  endArrowhead?: string | null
  version?: number
  versionNonce?: number
  seed?: number
  updated?: number
  customData?: CanvasCustomData | Record<string, unknown> | null
  [key: string]: unknown
}

export interface CanvasTraceStep {
  id: string
  kind: string
  status: 'running' | 'done' | 'error'
  title: string
  detail?: string
}
