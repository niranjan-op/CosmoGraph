import React, { Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { usePanelRef } from 'react-resizable-panels'
import {
  ArrowLeftIcon,
  BookOpenIcon,
  CpuIcon,
  DatabaseIcon,
  DownloadIcon,
  FileTextIcon,
  FolderKanbanIcon,
  GlobeIcon,
  LayersIcon,
  LockIcon,
  MessageSquareIcon,
  Minimize2Icon,
  MoonIcon,
  MoreHorizontalIcon,
  MoreVerticalIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  PanelRightCloseIcon,
  PanelRightOpenIcon,
  PencilIcon,
  RefreshCwIcon,
  RotateCcwIcon,
  SearchCheckIcon,
  SettingsIcon,
  Share2Icon,
  SparklesIcon,
  SunIcon,
  Trash2Icon,
  TriangleAlertIcon,
  UserIcon,
  UsersIcon,
  XIcon,
} from 'lucide-react'
import { BrandGlyph } from '../components/patterns/GraphPatterns'
import { ConfirmDialog } from '../components/shared/ConfirmDialog'
import { CopyButton } from '../components/shared/CopyButton'
import { LastUpdatedBadge } from '../components/shared/LastUpdatedBadge'
import { ProjectVaultDialog } from '../components/vault/ProjectVaultDialog'
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from '../components/ui/resizable'
import {
  WorkspaceLeftPane,
  type LeftPaneMode,
} from '../components/workspace/WorkspaceLeftPane'
import { WorkspaceModeNav } from '../components/workspace/WorkspaceModeNav'
import { WorkspaceProjectHub } from '../components/workspace/WorkspaceProjectHub'
import { WorkspaceRightPane, type RightSidebarTab } from '../components/workspace/WorkspaceRightPane'
import { collectWorkspaceVisitedResources } from '../lib/visitedResources'
import {
  getWorkspacePaneLayoutStorageKey,
  loadWorkspacePaneLayout,
  saveWorkspacePaneLayout,
} from '../components/workspace/workspaceHelpers'
import {
  Attachment,
  AttachmentGroup,
  AttachmentMedia,
  AttachmentTitle,
} from '../components/ui/attachment'
import { AuraBlob } from '../components/ui/aura-blob'
import { AgentMarkdown } from '../components/chat/AgentMarkdown'
import {
  ChatComposer,
  type StagedAttachment,
} from '../components/chat/ChatComposer'
import { DeepResearchPanel } from '../components/chat/DeepResearchPanel'
import { MessageActions } from '../components/chat/MessageActions'
import {
  WorkspaceSettingsDialog,
  type WorkspaceSettingsTab,
} from '../components/settings/WorkspaceSettingsDialog'
import { InviteNotificationsPopover } from '../components/sharing/InviteNotificationsPopover'
import { ManageAccessDialog } from '../components/sharing/ManageAccessDialog'
import { Orb } from '../components/ui/orb'
import { Badge } from '../components/ui/badge'
import { Bubble, BubbleContent } from '../components/ui/bubble'
import { Button } from '../components/ui/button'
import { Checkbox } from '../components/ui/checkbox'
import {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockCopyButton,
  CodeBlockHeader,
  CodeBlockTitle,
} from '../components/ui/code-block'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '../components/ui/dropdown-menu'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from '../components/ui/empty'
import {
  Field,
  FieldGroup,
  FieldLabel,
} from '../components/ui/field'
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from '../components/ui/hover-card'
import {
  Message,
  MessageAvatar,
  MessageContent,
} from '../components/ui/message'
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from '../components/ui/message-scroller'
import {
  Sheet,
  SheetContent,
  SheetTitle,
} from '../components/ui/sheet'
import { GraphLoader } from '../components/shared/GraphLoader'
import { Skeleton } from '../components/ui/skeleton'
import { Spinner } from '../components/ui/spinner'
import { useMediaQuery } from '../hooks/use-media-query'
import { Textarea } from '../components/ui/textarea'
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '../components/ui/trace'
import { useAuth } from '../lib/auth'
import {
  ApiError,
  addArtifactToKbApi,
  cancelConversationMessageApi,
  cancelJobApi,
  compactConversationApi,
  createCanvasSessionApi,
  createConversationApi,
  createResearchRunApi,
  deleteArtifactApi,
  deleteConversationApi,
  deleteDocumentApi,
  enqueueArtifactGenerationApi,
  exportArtifactApi,
  exportResearchRunApi,
  extractTemporaryFileApi,
  fetchArtifactDetailApi,
  fetchConversationDetailApi,
  fetchConversationsApi,
  fetchDocumentChunksApi,
  fetchModelSetsApi,
  fetchProjectArtifactsApi,
  fetchProjectDocumentsApi,
  fetchProjectJobsApi,
  fetchProjectSummaryApi,
  fetchResearchRunApi,
  fetchUsageSummaryApi,
  getEffectiveIdToken,
  listResearchRunsApi,
  refreshProjectSummaryApi,
  respondResearchRunApi,
  resumeConversationMessageStreamApi,
  rewindConversationApi,
  stopResearchRunApi,
  submitResearchKeysApi,
  updateConversationApi,
  updateExcludedSourcesApi,
  updateProjectApi,
  validateUploadFile,
  type ArtifactDetailRecord,
  type ArtifactExportFormat,
  type ArtifactRecord,
  type DocumentChunkRecord,
  type EphemeralAttachmentPayload,
  type JobStatusRecord,
  type ModelSetsResponse,
  type ResearchExportOptions,
  type ResearchModelSet,
  type ResearchRespondPayload,
  type ResearchRun,
  type UsageSummaryRecord,
} from '../lib/api'
import {
  createInitialResearchRunState,
  enqueueWorkspaceDocuments,
  formatResearchReportCitations,
  getLlmByokKey,
  getSerpApiKey,
  isResearchRunTerminal,
  setAgentOrbStyle,
  subscribeAgentOrbStyle,
  subscribeResearchRun,
  syncResearchRunSnapshot,
  loadWorkspaceState,
  mapApiConversationToWorkspace,
  mapApiDocumentToWorkspace,
  mapApiMessageToWorkspace,
  queryWorkspaceAgent,
  removeProjectFromState,
  runThemeViewTransition,
  saveSearchLimits,
  saveWorkspaceState,
  setAppTheme,
  setLlmByokKey,
  setSerpApiKey,
  subscribeAppTheme,
  syncProjectsWithBackend,
  syncProjectWorkspaceData,
  type AgentOrbStyle,
  type AgentQueryMode,
  type ConversationVisibility,
  type EffortLevel,
  type ExecutionMode,
  type MessageCitation,
  type MessageTraceStep,
  type ResearchRunLiveState,
  type WorkspaceConversation,
  type WorkspaceMessage,
} from '../lib/workspaceStore'
import {
  MODELS,
  getResearchSuiteById,
  modelSupportsVision,
  type ModelSuiteId,
} from '../lib/modelCatalog'
import { cn } from '../lib/utils'

interface AgentOrbProps {
  styleType: AgentOrbStyle
  variant: 'hero' | 'avatar' | 'mini'
  thinking?: boolean
  color: string
  midColor: string
  deepColor: string
  backgroundColor?: string
  cursorInteraction?: boolean
  className?: string
}

function AgentOrb({
  styleType,
  variant,
  thinking = false,
  color,
  midColor,
  deepColor,
  backgroundColor = 'transparent',
  cursorInteraction = true,
  className = 'size-full',
}: AgentOrbProps): React.ReactElement {
  if (styleType === 'ring') {
    return (
      <Orb
        variant={variant}
        thinking={thinking}
        colors={[color, midColor, deepColor]}
        backgroundColor={backgroundColor}
        rotateOnHover={cursorInteraction}
        followCursor={cursorInteraction}
        intro={false}
        className={className}
      />
    )
  }

  return (
    <AuraBlob
      variant={variant}
      thinking={thinking}
      color={color}
      midColor={midColor}
      deepColor={deepColor}
      backgroundColor={backgroundColor}
      cursorInteraction={cursorInteraction}
      className={className}
    />
  )
}

interface AgentResponseOrbAvatarProps {
  color: string
  midColor: string
  deepColor: string
  thinking: boolean
  orbStyle?: AgentOrbStyle
  originRectRef: React.MutableRefObject<DOMRect | null>
}

function AgentResponseOrbAvatar({
  color,
  midColor,
  deepColor,
  thinking,
  orbStyle = 'sphere',
  originRectRef,
}: AgentResponseOrbAvatarProps): React.ReactElement {
  const wrapperRef = useRef<HTMLDivElement | null>(null)

  useLayoutEffect(() => {
    const el = wrapperRef.current
    const fromRect = originRectRef.current
    if (!el || !fromRect) return
    originRectRef.current = null

    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (prefersReducedMotion) return

    const toRect = el.getBoundingClientRect()
    if (!toRect.width || !toRect.height) return

    const dx =
      fromRect.left + fromRect.width / 2 - (toRect.left + toRect.width / 2)
    const dy =
      fromRect.top + fromRect.height / 2 - (toRect.top + toRect.height / 2)
    const scale = Math.max(1, fromRect.width / toRect.width)

    el.style.zIndex = '40'
    const anim = el.animate(
      [
        {
          transform: `translate3d(${dx}px, ${dy}px, 0) scale(${scale})`,
        },
        {
          transform: 'translate3d(0px, 0px, 0) scale(1)',
        },
      ],
      {
        duration: 680,
        easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
      },
    )
    anim.onfinish = () => {
      el.style.zIndex = ''
    }
    anim.oncancel = () => {
      el.style.zIndex = ''
    }
  }, [originRectRef])

  return (
    <div
      ref={wrapperRef}
      className="relative size-8 will-change-transform"
      title={
        thinking
          ? 'Rustin AI is thinking...'
          : 'Rustin AI'
      }
      data-testid={thinking ? 'kc-agent-orb-thinking' : 'kc-agent-orb-avatar'}
      data-agent-state={thinking ? 'thinking' : 'idle'}
      data-orb-style={orbStyle}
    >
      <AgentOrb
        styleType={orbStyle}
        variant="avatar"
        thinking={thinking}
        color={color}
        midColor={midColor}
        deepColor={deepColor}
        backgroundColor="transparent"
        cursorInteraction
        className="size-full"
      />
    </div>
  )
}

const LazyKnowledgeGraphSection = React.lazy(
  () => import('../components/knowledge-graph/KnowledgeGraphSection'),
)

export function ProjectWorkspacePage(): React.ReactElement {
  const { projectId } = useParams<{ projectId: string }>()
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const { user } = useAuth()

  const activeWorkspaceView: 'workspace' | 'graph' =
    searchParams.get('view') === 'graph' ? 'graph' : 'workspace'
  const handleSelectWorkspaceView = useCallback(
    (view: 'workspace' | 'graph'): void => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          if (view === 'graph') {
            next.set('view', 'graph')
          } else {
            next.delete('view')
          }
          return next
        },
        { replace: true },
      )
    },
    [setSearchParams],
  )

  const [store, setStore] = useState(() => loadWorkspaceState())
  const [workspaceLoading, setWorkspaceLoading] = useState(true)
  const [workspaceError, setWorkspaceError] = useState<string | null>(null)
  const [rewindingChat, setRewindingChat] = useState(false)
  const [pendingRewind, setPendingRewind] = useState<{
    messageUuid: string
    preview: string
  } | null>(null)
  const lastSubmittedPromptRef = useRef<string>('')
  const [usageSummary, setUsageSummary] = useState<UsageSummaryRecord | null>(null)
  const [pendingTraceSteps, setPendingTraceSteps] = useState<MessageTraceStep[]>([])
  const [pendingStreamingText, setPendingStreamingText] = useState('')

  // Sidebar visibility states (resizable panes on >= 1280px, slide-over Sheets below 1280px)
  const isDesktopLayout = useMediaQuery('(min-width: 1280px)')
  const leftPanelRef = usePanelRef()
  const centerPanelRef = usePanelRef()
  const rightPanelRef = usePanelRef()
  const [leftSidebarOpen, setLeftSidebarOpen] = useState(true)
  const [centerChatOpen, setCenterChatOpen] = useState(true)
  const [rightSidebarOpen, setRightSidebarOpen] = useState(true)
  const [mobileLeftOpen, setMobileLeftOpen] = useState(false)
  const [mobileRightOpen, setMobileRightOpen] = useState(false)
  const [leftPaneMode, setLeftPaneMode] = useState<LeftPaneMode>('summary')
  const [refreshingSummary, setRefreshingSummary] = useState(false)
  const [rightSidebarTab, setRightSidebarTab] = useState<RightSidebarTab>('sources')
  const [graphRefreshNonce, setGraphRefreshNonce] = useState(0)
  const [graphStats, setGraphStats] = useState<{
    totalNodes: number
    totalEdges: number
  } | null>(null)

  const paneLayoutStorageKey = useMemo(
    () => getWorkspacePaneLayoutStorageKey(projectId),
    [projectId],
  )
  const savedPaneLayout = useMemo(
    () => loadWorkspacePaneLayout(paneLayoutStorageKey),
    [paneLayoutStorageKey],
  )

  const isLeftPanelOpen = isDesktopLayout ? leftSidebarOpen : mobileLeftOpen
  const isRightPanelOpen = isDesktopLayout ? rightSidebarOpen : mobileRightOpen
  const handleToggleLeftPanel = (): void => {
    if (isDesktopLayout) {
      const panel = leftPanelRef.current
      if (panel) {
        if (panel.isCollapsed()) {
          panel.expand()
          setLeftSidebarOpen(true)
        } else {
          panel.collapse()
          setLeftSidebarOpen(false)
        }
      } else {
        setLeftSidebarOpen((prev) => !prev)
      }
    } else {
      setMobileLeftOpen((prev) => !prev)
    }
  }
  const handleToggleRightPanel = (): void => {
    if (isDesktopLayout) {
      const panel = rightPanelRef.current
      if (panel) {
        if (panel.isCollapsed()) {
          panel.expand()
          setRightSidebarOpen(true)
        } else {
          panel.collapse()
          setRightSidebarOpen(false)
        }
      } else {
        setRightSidebarOpen((prev) => !prev)
      }
    } else {
      setMobileRightOpen((prev) => !prev)
    }
  }

  const handleOpenReferredPane = (): void => {
    setRightSidebarTab('referred')
    if (isDesktopLayout) {
      const panel = rightPanelRef.current
      if (panel && panel.isCollapsed()) {
        panel.expand()
      }
      setRightSidebarOpen(true)
    } else {
      setMobileRightOpen(true)
    }
  }
  const [projectArtifacts, setProjectArtifacts] = useState<ArtifactRecord[]>([])
  const [artifactBanner, setArtifactBanner] = useState<{
    kind: 'ok' | 'err'
    text: string
    artifact?: { uuid: string; title: string; format: ArtifactExportFormat }
  } | null>(null)
  const [createArtifactDialogOpen, setCreateArtifactDialogOpen] = useState(false)
  const [artifactPromptDraft, setArtifactPromptDraft] = useState('')
  const [artifactFormatDraft, setArtifactFormatDraft] =
    useState<ArtifactExportFormat>('md')
  const [generatingArtifact, setGeneratingArtifact] = useState(false)
  const [selectedArtifactDetail, setSelectedArtifactDetail] =
    useState<ArtifactDetailRecord | null>(null)
  const [artifactPreviewOpen, setArtifactPreviewOpen] = useState(false)
  const [loadingArtifactDetail, setLoadingArtifactDetail] = useState(false)
  const [promotingArtifactId, setPromotingArtifactId] = useState<string | null>(null)
  const [exportingArtifactKey, setExportingArtifactKey] = useState<string | null>(null)

  // Source Passage Inspector state (exact page & paragraph inspection)
  const [passageInspectorOpen, setPassageInspectorOpen] = useState(false)
  const [inspectedDocMeta, setInspectedDocMeta] = useState<{
    docUuid: string
    filename: string
    targetPage?: number
    targetPara?: number
    targetChunkId?: string
    highlightExcerpt?: string
  } | null>(null)
  const [inspectedChunks, setInspectedChunks] = useState<DocumentChunkRecord[]>([])
  const [loadingInspectedChunks, setLoadingInspectedChunks] = useState(false)

  // Current project lookup
  const project = useMemo(
    () => store.projects.find((p) => p.project_uuid === projectId),
    [store.projects, projectId],
  )

  // Persisted conversations in this project (unprompted new conversations stay in draft until first message)
  const projectConversations = useMemo(
    () =>
      store.conversations.filter(
        (c) => c.project_uuid === (project?.project_uuid || projectId),
      ),
    [store.conversations, project, projectId],
  )

  const [activeConvoUuid, setActiveConvoUuid] = useState<string>('draft')
  const [isDraftConvo, setIsDraftConvo] = useState<boolean>(true)

  const [draftExcludedDocUuids, setDraftExcludedDocUuids] = useState<string[]>([])
  const [newConvoVisibility] = useState<ConversationVisibility>('shared')
  const [convoSearchQuery, setConvoSearchQuery] = useState('')
  const [convoVisibilityFilter, setConvoVisibilityFilter] = useState<
    'all' | 'shared' | 'private'
  >('all')
  const [convoKindFilter, setConvoKindFilter] = useState<
    'all' | 'normal' | 'canvas'
  >('all')

  const filteredConversations = useMemo(() => {
    const q = convoSearchQuery.trim().toLowerCase()
    return projectConversations.filter((c) => {
      if (convoVisibilityFilter !== 'all' && c.visibility !== convoVisibilityFilter) {
        return false
      }
      const cKind = c.kind ?? 'normal'
      if (convoKindFilter !== 'all' && cKind !== convoKindFilter) {
        return false
      }
      if (!q) return true
      return c.title.toLowerCase().includes(q)
    })
  }, [projectConversations, convoSearchQuery, convoVisibilityFilter, convoKindFilter])

  // Ensure activeConvoUuid stays valid when switching projects
  const activeConversation: WorkspaceConversation | undefined = useMemo(() => {
    if (isDraftConvo || activeConvoUuid === 'draft') {
      return {
        convo_uuid: 'draft',
        project_uuid: project?.project_uuid || projectId || '',
        created_by: user?.uid || 'dev_user_1',
        title: 'New conversation',
        visibility: newConvoVisibility,
        excluded_doc_uuids: draftExcludedDocUuids,
        created_at: '',
        updated_at: '',
      }
    }
    const match = projectConversations.find(
      (c) => c.convo_uuid === activeConvoUuid,
    )
    if (!match && projectConversations.length > 0) {
      return projectConversations[0]
    }
    return match
  }, [
    projectConversations,
    activeConvoUuid,
    isDraftConvo,
    project?.project_uuid,
    projectId,
    user?.uid,
    newConvoVisibility,
    draftExcludedDocUuids,
  ])

  // Reset to Project Home whenever switching projects
  const prevProjectIdRef = useRef(projectId)
  useEffect(() => {
    if (prevProjectIdRef.current !== projectId) {
      prevProjectIdRef.current = projectId
      setActiveConvoUuid('draft')
      setIsDraftConvo(true)
      setLeftPaneMode('summary')
      setGraphStats(null)
      setDraftExcludedDocUuids([])
    }
  }, [projectId])

  // Documents in this project whose preprocessing & chunking completed end to end
  const projectDocuments = useMemo(
    () =>
      store.documents.filter(
        (d) =>
          d.project_uuid === (project?.project_uuid || projectId) &&
          d.status === 'ready',
      ),
    [store.documents, project, projectId],
  )

  const inFlightProjectDocuments = useMemo(
    () =>
      store.documents.filter(
        (d) =>
          d.project_uuid === (project?.project_uuid || projectId) &&
          ['pending', 'uploaded', 'processing'].includes(String(d.status)),
      ),
    [store.documents, project, projectId],
  )

  // Messages in active conversation
  const conversationMessages = useMemo(
    () =>
      store.messages.filter(
        (m) => m.convo_uuid === activeConversation?.convo_uuid,
      ),
    [store.messages, activeConversation],
  )

  // Active source scope (`conversation_excluded_sources`)
  const excludedDocUuids = useMemo(
    () => activeConversation?.excluded_doc_uuids || [],
    [activeConversation],
  )

  const includedDocuments = useMemo(
    () =>
      projectDocuments.filter(
        (doc) => !excludedDocUuids.includes(doc.doc_uuid),
      ),
    [projectDocuments, excludedDocUuids],
  )


  const TRAINING_NOTICE_DONT_ASK_KEY = 'kc_training_notice_dont_ask_again'

  const isTrainingNoticePermanentlyDismissed = (): boolean => {
    try {
      return window.localStorage.getItem(TRAINING_NOTICE_DONT_ASK_KEY) === '1'
    } catch {
      return false
    }
  }

  // Prompt composer & AI Elements controls
  const [promptInput, setPromptInput] = useState('')
  const [selectedModel, setSelectedModel] = useState<string>(MODELS[0].id)
  const [trainingWarningModel, setTrainingWarningModel] = useState<{
    id: string
    label: string
  } | null>(null)
  const [dontAskTrainingAgain, setDontAskTrainingAgain] = useState(false)
  const [selectedEffort, setSelectedEffort] = useState<EffortLevel>('medium')

  const openTrainingWarning = (target: { id: string; label: string }): void => {
    if (isTrainingNoticePermanentlyDismissed()) return
    setDontAskTrainingAgain(false)
    setTrainingWarningModel(target)
  }

  const dismissTrainingWarning = (): void => {
    if (trainingWarningModel) {
      try {
        window.sessionStorage.setItem(
          `kc_training_notice_ack:${trainingWarningModel.id}`,
          '1',
        )
        if (dontAskTrainingAgain) {
          window.localStorage.setItem(TRAINING_NOTICE_DONT_ASK_KEY, '1')
        }
      } catch {
        // ignore storage errors
      }
    }
    setDontAskTrainingAgain(false)
    setTrainingWarningModel(null)
  }

  const handleSelectModel = (modelId: string): void => {
    setSelectedModel(modelId)
    const meta = MODELS.find((m) => m.id === modelId)
    const usesTraining = meta?.usesDataForTraining ?? modelId.endsWith(':free')
    if (usesTraining && !isTrainingNoticePermanentlyDismissed()) {
      openTrainingWarning({
        id: modelId,
        label: meta?.label ?? modelId,
      })
    } else {
      setTrainingWarningModel(null)
    }
  }

  useEffect(() => {
    const meta = MODELS.find((m) => m.id === selectedModel)
    const usesTraining = meta?.usesDataForTraining ?? selectedModel.endsWith(':free')
    if (!usesTraining || isTrainingNoticePermanentlyDismissed()) return
    try {
      const ackKey = `kc_training_notice_ack:${selectedModel}`
      if (window.sessionStorage.getItem(ackKey)) return
      openTrainingWarning({
        id: selectedModel,
        label: meta?.label ?? selectedModel,
      })
    } catch {
      openTrainingWarning({
        id: selectedModel,
        label: meta?.label ?? selectedModel,
      })
    }
    // Only check once on initial workspace mount for the default configured model
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  const [executionMode, setExecutionMode] = useState<ExecutionMode>('managed')
  const [researchMode, setResearchMode] = useState<AgentQueryMode>('normal')
  // D029 §5: Deep Research has no pre-selected default model suite.
  const [selectedResearchSuite, setSelectedResearchSuite] =
    useState<ModelSuiteId | null>(null)
  const [deepResearchWebEnabled, setDeepResearchWebEnabled] = useState(false)
  const [modelSetOverrides, setModelSetOverrides] =
    useState<ModelSetsResponse | null>(null)
  const [stagedAttachments, setStagedAttachments] = useState<StagedAttachment[]>([])
  const [pendingChatFiles, setPendingChatFiles] = useState<File[]>([])
  const [extractingTempAttachments, setExtractingTempAttachments] = useState(false)
  const [sendingMessage, setSendingMessage] = useState(false)
  const [stoppingMessage, setStoppingMessage] = useState(false)
  const [compactingConvo, setCompactingConvo] = useState(false)
  const sendingMessageRef = useRef(false)
  const activeAbortControllerRef = useRef<AbortController | null>(null)
  const activeTurnRef = useRef<{
    convoUuid: string
    messageUuid: string | null
    researchRunUuid: string | null
  } | null>(null)
  const [researchRunsByUuid, setResearchRunsByUuid] = useState<
    Record<string, ResearchRunLiveState>
  >({})
  const visitedResources = useMemo(
    () => collectWorkspaceVisitedResources(conversationMessages, researchRunsByUuid),
    [conversationMessages, researchRunsByUuid],
  )
  const researchStreamsRef = useRef<Map<string, AbortController>>(new Map())
  const [activeJobs, setActiveJobs] = useState<JobStatusRecord[]>([])
  const prevArtifactJobCountRef = useRef(0)
  const [cancellingJobId, setCancellingJobId] = useState<string | null>(null)
  const [pendingAiMessageId, setPendingAiMessageId] = useState<string | null>(
    null,
  )
  const [streamingMessageUuid, setStreamingMessageUuid] = useState<string | null>(
    null,
  )
  const orbOriginRectRef = useRef<DOMRect | null>(null)

  useEffect(() => {
    setStreamingMessageUuid(null)
  }, [activeConvoUuid])

  // Right sidebar upload controls
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const composerFileInputRef = useRef<HTMLInputElement | null>(null)
  const [uploadingDoc, setUploadingDoc] = useState(false)
  const [uploadBanner, setUploadBanner] = useState<{
    kind: 'ok' | 'err'
    text: string
  } | null>(null)

  // Collaborators dialog state
  const [collabDialogOpen, setCollabDialogOpen] = useState(false)
  const [vaultDialogOpen, setVaultDialogOpen] = useState(false)

  // Editable workspace name state
  const [isEditingTitle, setIsEditingTitle] = useState(false)
  const [workspaceTitleDraft, setWorkspaceTitleDraft] = useState('')

  // Workspace Settings dialog state (General, Profile, Model Tiers, Quotas, Search & Keys)
  const [settingsDialogOpen, setSettingsDialogOpen] = useState(false)
  const [settingsTab, setSettingsTab] = useState<WorkspaceSettingsTab>('general')
  const [savedSerpKeyPresent, setSavedSerpKeyPresent] = useState(() =>
    Boolean(getSerpApiKey()),
  )

  const [pendingDelete, setPendingDelete] = useState<{
    kind: 'conversation' | 'document' | 'artifact' | 'invite'
    id: string
    label: string
  } | null>(null)
  const [confirmingDelete, setConfirmingDelete] = useState(false)

  const managedWebSearchEnabled = Boolean(
    usageSummary?.web_search_status?.vertex_enabled ||
      usageSummary?.web_search_status?.openrouter_enabled,
  )
  const webSearchConfigured =
    savedSerpKeyPresent ||
    (executionMode === 'managed'
      ? managedWebSearchEnabled
      : Boolean(getLlmByokKey()))

  const openSettingsDialog = (tab: WorkspaceSettingsTab = 'general'): void => {
    setSettingsTab(tab)
    setSettingsDialogOpen(true)
  }

  const updateStore = (updater: (prev: typeof store) => typeof store): void => {
    setStore((prev) => {
      const next = updater(prev)
      saveWorkspaceState(next)
      return next
    })
  }

  const hasInFlightDocs = inFlightProjectDocuments.length > 0
  const prevInFlightDocsRef = useRef(hasInFlightDocs)
  useEffect(() => {
    if (prevInFlightDocsRef.current && !hasInFlightDocs) {
      setGraphRefreshNonce((n) => n + 1)
    }
    prevInFlightDocsRef.current = hasInFlightDocs
  }, [hasInFlightDocs])

  // Hydrate project record, documents, conversations, and usage summary from backend
  useEffect(() => {
    if (!projectId) {
      setWorkspaceLoading(false)
      return
    }
    let cancelled = false
    setWorkspaceLoading(true)
    setWorkspaceError(null)
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      setWorkspaceLoading(false)
      return
    }

    const loadWorkspace = async (): Promise<void> => {
      try {
        let currentState = loadWorkspaceState()
        let hasProject = currentState.projects.some(
          (p) => p.project_uuid === projectId,
        )
        if (!hasProject) {
          const mergedProjects = await syncProjectsWithBackend(token, currentState)
          if (cancelled) return
          currentState = { ...currentState, projects: mergedProjects }
          updateStore((prev) => ({
            ...prev,
            projects: mergedProjects,
          }))
          hasProject = mergedProjects.some((p) => p.project_uuid === projectId)
        }
        if (!hasProject) {
          if (!cancelled) setWorkspaceLoading(false)
          return
        }

        const [
          { documents: mappedDocs, conversations: mappedConvos },
          usage,
          artifacts,
          jobs,
          modelSets,
        ] = await Promise.all([
          syncProjectWorkspaceData(token, projectId),
          fetchUsageSummaryApi(token).catch(() => null),
          fetchProjectArtifactsApi(token, projectId).catch(() => []),
          fetchProjectJobsApi(token, projectId, true).catch(() => []),
          fetchModelSetsApi(token).catch(() => null),
        ])
        if (cancelled) return

        setProjectArtifacts(artifacts)
        setActiveJobs(jobs)
        prevArtifactJobCountRef.current = jobs.filter((j) => j.type === 'artifact').length
        if (modelSets) {
          setModelSetOverrides(modelSets)
        }

        updateStore((prev) => ({
          ...prev,
          documents: [
            ...mappedDocs,
            ...prev.documents.filter((d) => d.project_uuid !== projectId),
          ],
          conversations: [
            ...mappedConvos,
            ...prev.conversations.filter((c) => c.project_uuid !== projectId),
          ],
        }))

        if (usage) {
          setUsageSummary(usage)
          if (usage.search_limits) {
            saveSearchLimits(usage.search_limits)
          }
        }

        setActiveConvoUuid((curr) => {
          if (curr === 'draft') {
            return 'draft'
          }
          if (mappedConvos.some((c) => c.convo_uuid === curr)) {
            return curr
          }
          setIsDraftConvo(true)
          return 'draft'
        })
      } catch (err) {
        if (!cancelled) {
          setWorkspaceError(
            err instanceof Error
              ? err.message
              : 'Unable to load workspace data from backend.',
          )
        }
      } finally {
        if (!cancelled) setWorkspaceLoading(false)
      }
    }

    void loadWorkspace()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, user?.idToken])

  // Hydrate full conversation messages + citations + exclusions when selecting a persisted conversation
  // Also auto-reattach to any in-flight streaming chat turn or running Deep Research job after a page refresh!
  useEffect(() => {
    if (
      !projectId ||
      isDraftConvo ||
      !activeConvoUuid ||
      activeConvoUuid === 'draft' ||
      sendingMessageRef.current
    ) {
      return
    }
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return

    let cancelled = false

    void Promise.all([
      fetchConversationDetailApi(token, projectId, activeConvoUuid),
      listResearchRunsApi(token, projectId, activeConvoUuid).catch(() => []),
    ])
      .then(([detail, researchRuns]) => {
        if (cancelled || sendingMessageRef.current) return
        const mappedMessages = (detail.messages || []).map(
          mapApiMessageToWorkspace,
        )
        const excluded = detail.excluded_doc_uuids || []
        const inFlightAi = [...mappedMessages]
          .reverse()
          .find(
            (m) =>
              m.type === 'ai' &&
              (m.status === 'streaming' || m.status === 'pending'),
          )
        const displayableMessages = inFlightAi
          ? mappedMessages.filter((m) => m.message_uuid !== inFlightAi.message_uuid)
          : mappedMessages

        // Merge persisted Deep Research v2 runs into conversation turns so reloads
        // immediately restore both active and completed research runs.
        const sortedRuns = [...researchRuns].sort((a, b) =>
          (a.created_at || '').localeCompare(b.created_at || ''),
        )
        const runTurnMessages: WorkspaceMessage[] = []
        const hydratedRunStates: Record<string, ResearchRunLiveState> = {}
        for (const run of sortedRuns) {
          hydratedRunStates[run.run_uuid] = createInitialResearchRunState(run)
          const humanId = `dr-human-${run.run_uuid}`
          const aiId = `dr-ai-${run.run_uuid}`
          const createdIso = run.created_at || new Date().toISOString()
          const hasHuman = displayableMessages.some((m) => m.message_uuid === humanId)
          if (!hasHuman) {
            runTurnMessages.push({
              message_uuid: humanId,
              local_only: true,
              convo_uuid: activeConvoUuid,
              user_uuid: run.user_uuid || user?.uid || 'dev_user_1',
              content: run.question,
              type: 'human',
              status: 'answered',
              mode: run.mode,
              model: run.model_set || selectedModel,
              effort: selectedEffort,
              research_mode: 'deep_research',
              input_tokens: Math.max(12, Math.ceil(run.question.length / 4)),
              output_tokens: 0,
              source_scope: run.source_scope || [],
              citations: [],
              trace_steps: [],
              created_at: createdIso,
            })
          }
          const hasAi = displayableMessages.some(
            (m) => m.message_uuid === aiId || m.research_run_uuid === run.run_uuid,
          )
          if (!hasAi) {
            const reportText = run.report?.markdown || ''
            runTurnMessages.push({
              message_uuid: aiId,
              local_only: true,
              research_run_uuid: run.run_uuid,
              convo_uuid: activeConvoUuid,
              user_uuid: null,
              content: reportText,
              type: 'ai',
              status:
                run.status === 'completed'
                  ? 'answered'
                  : run.status === 'cancelled'
                    ? 'cancelled'
                    : run.status === 'failed'
                      ? 'failed'
                      : 'streaming',
              mode: run.mode,
              model: run.model_set || selectedModel,
              effort: selectedEffort,
              research_mode: 'deep_research',
              input_tokens: 0,
              output_tokens: Math.ceil(reportText.length / 4),
              source_scope: run.source_scope || [],
              citations: formatResearchReportCitations(run.report, projectDocuments),
              trace_steps: [],
              created_at: run.updated_at || createdIso,
            })
          }
        }

        const combinedMessages = [...displayableMessages, ...runTurnMessages].sort((a, b) =>
          (a.created_at || '').localeCompare(b.created_at || ''),
        )

        setResearchRunsByUuid((prev) => ({
          ...prev,
          ...hydratedRunStates,
        }))

        updateStore((prev) => ({
          ...prev,
          conversations: prev.conversations.map((c) =>
            c.convo_uuid === activeConvoUuid
              ? {
                ...c,
                title: detail.title || c.title,
                visibility: detail.visibility || c.visibility,
                excluded_doc_uuids: excluded,
                summary: detail.summary ?? c.summary ?? null,
                compacted_message_count:
                  detail.compacted_message_count ?? c.compacted_message_count ?? 0,
                compacted_at: detail.compacted_at ?? c.compacted_at ?? null,
                message_count:
                  detail.message_count ?? mappedMessages.length ?? c.message_count ?? 0,
                max_messages: detail.max_messages ?? c.max_messages ?? 200,
                updated_at: detail.updated_at || c.updated_at,
              }
              : c,
          ),
          messages: [
            ...prev.messages.filter((m) => m.convo_uuid !== activeConvoUuid),
            ...combinedMessages,
          ],
        }))

        // Resume SSE streams for actively running Deep Research runs (runs already parked
        // on a pending_interrupt render immediately and resume streaming upon user reply,
        // avoiding HTTP/1.1 per-origin connection exhaustion when multiple runs exist).
        for (const run of sortedRuns) {
          if (!isResearchRunTerminal(run.status) && !run.pending_interrupt) {
            startOrResumeResearchStream(token, projectId, run)
          }
        }

        if (inFlightAi) {
          void reattachInFlightChatTurn(token, projectId, activeConvoUuid, inFlightAi)
          return
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setWorkspaceError(
            err instanceof Error
              ? err.message
              : 'Unable to load conversation messages.',
          )
        }
      })

    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, activeConvoUuid, isDraftConvo, user?.idToken])

  // Poll backend documents, active jobs, & active conversation turns while anything is in flight
  const hasActiveJobs = activeJobs.length > 0
  const hasActiveConvoTurns = projectConversations.some((c) => Boolean(c.has_active_turn))
  useEffect(() => {
    if (!projectId || (!hasInFlightDocs && !hasActiveJobs && !hasActiveConvoTurns)) {
      return undefined
    }
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return undefined

    let cancelled = false
    const pollMs = hasInFlightDocs ? 2000 : 4000
    const timer = window.setInterval(() => {
      if (document.hidden) return
      void Promise.all([
        hasInFlightDocs || hasActiveJobs
          ? fetchProjectDocumentsApi(token, projectId, { forceRefresh: true }).catch(() => null)
          : Promise.resolve(null),
        hasInFlightDocs || hasActiveJobs
          ? fetchProjectJobsApi(token, projectId, true, { forceRefresh: true }).catch(() => null)
          : Promise.resolve(null),
        hasActiveConvoTurns || hasActiveJobs
          ? fetchConversationsApi(token, projectId).catch(() => null)
          : Promise.resolve(null),
      ])
        .then(([apiDocs, jobs, apiConvos]) => {
          if (cancelled) return
          if (apiDocs !== null || apiConvos !== null) {
            updateStore((prev) => ({
              ...prev,
              ...(apiDocs !== null
                ? {
                  documents: [
                    ...apiDocs.map(mapApiDocumentToWorkspace),
                    ...prev.documents.filter((d) => d.project_uuid !== projectId),
                  ],
                }
                : {}),
              ...(apiConvos !== null
                ? {
                  conversations: [
                    ...apiConvos.map(mapApiConversationToWorkspace),
                    ...prev.conversations.filter((c) => c.project_uuid !== projectId),
                  ],
                }
                : {}),
            }))
          }
          if (jobs !== null) {
            const nextArtifactCount = jobs.filter((j) => j.type === 'artifact').length
            if (prevArtifactJobCountRef.current > nextArtifactCount) {
              void fetchProjectArtifactsApi(token, projectId)
                .then((arts) => {
                  if (!cancelled) {
                    setProjectArtifacts(arts)
                    const newest = arts[0]
                    if (newest) {
                      const fmt = (newest.preferred_format || newest.format || 'md') as ArtifactExportFormat
                      setArtifactBanner({
                        kind: 'ok',
                        text: `Document "${newest.title}" (.${fmt}) is ready.`,
                        artifact: {
                          uuid: newest.artifact_uuid,
                          title: newest.title,
                          format: fmt,
                        },
                      })
                    } else {
                      setArtifactBanner({
                        kind: 'ok',
                        text: 'Background document generation completed.',
                      })
                    }
                  }
                })
                .catch(() => { })
            }
            prevArtifactJobCountRef.current = nextArtifactCount
            setActiveJobs(jobs)
          }
        })
        .catch(() => {
          // Transient polling errors are retried automatically on the next tick
        })
    }, pollMs)

    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, hasInFlightDocs, hasActiveJobs, hasActiveConvoTurns, user?.idToken])

  useEffect(() => {
    return subscribeAppTheme((nextTheme) => {
      setStore((prev) =>
        prev.theme === nextTheme ? prev : { ...prev, theme: nextTheme },
      )
    })
  }, [])

  useEffect(() => {
    return subscribeAgentOrbStyle((nextStyle) => {
      setStore((prev) =>
        prev.agent_orb_style === nextStyle
          ? prev
          : { ...prev, agent_orb_style: nextStyle },
      )
    })
  }, [])

  const handleSelectOrbStyle = (style: AgentOrbStyle): void => {
    setAgentOrbStyle(style)
    setStore((prev) => ({ ...prev, agent_orb_style: style }))
  }

  const toggleTheme = (e: React.MouseEvent<HTMLButtonElement>): void => {
    void runThemeViewTransition(e, () => {
      const nextTheme: 'dark' | 'light' =
        store.theme === 'dark' ? 'light' : 'dark'
      const next = { ...store, theme: nextTheme }
      setStore(next)
      saveWorkspaceState(next)
      setAppTheme(nextTheme)
    })
  }

  const handleSaveWorkspaceTitle = async (): Promise<void> => {
    setIsEditingTitle(false)
    if (!project) return
    const clean = workspaceTitleDraft.trim()
    if (!clean || clean === project.name) return
    const previousName = project.name
    updateStore((prev) => ({
      ...prev,
      projects: prev.projects.map((p) =>
        p.project_uuid === project.project_uuid ? { ...p, name: clean } : p,
      ),
    }))
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to rename project.')
      await updateProjectApi(token, project.project_uuid, clean)
    } catch (err) {
      updateStore((prev) => ({
        ...prev,
        projects: prev.projects.map((p) =>
          p.project_uuid === project.project_uuid
            ? { ...p, name: previousName }
            : p,
        ),
      }))
      setWorkspaceError(
        err instanceof Error ? err.message : 'Failed to rename project.',
      )
    }
  }

  // Return to Project Home (unlogged draft state with Project Brief on left)
  const handleStartNewConversation = (): void => {
    setIsDraftConvo(true)
    setActiveConvoUuid('draft')
    setLeftPaneMode('summary')
    setDraftExcludedDocUuids([])
    setPromptInput('')
    setStagedAttachments([])
    if (!isDesktopLayout) setMobileLeftOpen(false)
  }

  const applySummaryUpdate = useCallback(
    (
      targetProjectId: string,
      summary: {
        summary_md?: string | null
        summary_updated_at?: string | null
        summary_status?: 'idle' | 'queued' | 'generating' | 'ready' | 'failed'
        summary_error?: string | null
        summary_source_count?: number
      },
    ) => {
      setStore((prev) => {
        const next = {
          ...prev,
          projects: prev.projects.map((p) =>
            p.project_uuid === targetProjectId
              ? {
                ...p,
                summary_md:
                  summary.summary_md !== undefined ? summary.summary_md : p.summary_md,
                summary_updated_at:
                  summary.summary_updated_at !== undefined
                    ? summary.summary_updated_at
                    : p.summary_updated_at,
                summary_status: summary.summary_status ?? p.summary_status,
                summary_error:
                  summary.summary_error !== undefined
                    ? summary.summary_error
                    : p.summary_error,
                summary_source_count:
                  summary.summary_source_count !== undefined
                    ? summary.summary_source_count
                    : p.summary_source_count,
              }
              : p,
          ),
        }
        saveWorkspaceState(next)
        return next
      })
    },
    [],
  )

  const handleRefreshProjectSummary = useCallback(async (): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    setRefreshingSummary(true)
    try {
      const updated = await refreshProjectSummaryApi(token, project.project_uuid)
      applySummaryUpdate(project.project_uuid, updated)
    } catch (err) {
      applySummaryUpdate(project.project_uuid, {
        summary_status: 'failed',
        summary_error:
          err instanceof Error ? err.message : 'Unable to refresh project brief.',
      })
    } finally {
      setRefreshingSummary(false)
    }
  }, [project, user?.idToken, applySummaryUpdate])

  const summaryStatus = project?.summary_status ?? 'idle'
  const hasActiveSummaryJob = activeJobs.some((j) => j.type === 'project_summary')
  useEffect(() => {
    if (!project) return
    if (
      summaryStatus !== 'queued' &&
      summaryStatus !== 'generating' &&
      !hasActiveSummaryJob
    ) {
      return
    }
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    let cancelled = false
    const poll = async () => {
      try {
        const fresh = await fetchProjectSummaryApi(token, project.project_uuid)
        if (!cancelled) {
          applySummaryUpdate(project.project_uuid, fresh)
        }
      } catch {
        // ignore transient polling errors
      }
    }
    const timer = window.setInterval(() => {
      void poll()
    }, 3000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [project, summaryStatus, hasActiveSummaryJob, user?.idToken, applySummaryUpdate])

  const handleSelectConversation = (convoUuid: string): void => {
    const target = projectConversations.find((c) => c.convo_uuid === convoUuid)
    if (target?.kind === 'canvas' && project) {
      if (!isDesktopLayout) setMobileLeftOpen(false)
      navigate(`/projects/${project.project_uuid}/canvas?convo=${encodeURIComponent(convoUuid)}`)
      return
    }
    setIsDraftConvo(false)
    setActiveConvoUuid(convoUuid)
    setLeftPaneMode('chats')
    if (!isDesktopLayout) setMobileLeftOpen(false)
  }

  const handleStartNewCanvas = async (): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      navigate(`/projects/${project.project_uuid}/canvas`)
      return
    }
    setWorkspaceError(null)
    try {
      const created = await createCanvasSessionApi(token, project.project_uuid, {
        title: `Canvas Idea — ${project.name}`,
        visibility: 'shared',
        template_id: 'blank',
      })
      navigate(
        `/projects/${project.project_uuid}/canvas?convo=${encodeURIComponent(created.convo_uuid)}`,
      )
    } catch (err) {
      setWorkspaceError(
        err instanceof Error ? err.message : 'Unable to start a new Canvas session.',
      )
    }
  }

  const handleCompactConversation = async (): Promise<void> => {
    if (
      !project ||
      !activeConversation ||
      isDraftConvo ||
      activeConversation.convo_uuid === 'draft' ||
      compactingConvo
    ) {
      return
    }
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      setWorkspaceError('Authentication required to compact conversation.')
      return
    }
    setWorkspaceError(null)
    setCompactingConvo(true)
    try {
      const res = await compactConversationApi(
        token,
        project.project_uuid,
        activeConversation.convo_uuid,
        {
          mode: executionMode,
          model: selectedModel,
          force: true,
          byokKey: executionMode === 'byok' ? getLlmByokKey() : undefined,
        },
      )
      updateStore((prev) => ({
        ...prev,
        conversations: prev.conversations.map((c) =>
          c.convo_uuid === activeConversation.convo_uuid
            ? {
              ...c,
              summary: res.summary ?? c.summary ?? null,
              compacted_message_count: res.compacted_message_count,
              compacted_at: res.compacted_at ?? c.compacted_at ?? null,
            }
            : c,
        ),
      }))
    } catch (err) {
      setWorkspaceError(
        err instanceof Error ? err.message : 'Unable to compact conversation.',
      )
    } finally {
      setCompactingConvo(false)
    }
  }

  const handleStartFreshChatWithMemory = async (): Promise<void> => {
    if (
      !project ||
      !activeConversation ||
      isDraftConvo ||
      activeConversation.convo_uuid === 'draft' ||
      compactingConvo
    ) {
      handleStartNewConversation()
      return
    }
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      setWorkspaceError('Authentication required to start a new conversation.')
      return
    }
    setWorkspaceError(null)
    setCompactingConvo(true)
    try {
      const created = await createConversationApi(token, project.project_uuid, {
        title: `${activeConversation.title} (cont.)`,
        visibility: activeConversation.visibility,
        carry_over_from_convo_uuid: activeConversation.convo_uuid,
        byokKey: executionMode === 'byok' ? getLlmByokKey() : undefined,
      })
      const mapped: WorkspaceConversation = {
        convo_uuid: created.convo_uuid,
        project_uuid: created.project_uuid || project.project_uuid,
        created_by: created.created_by || user?.uid || 'dev_user_1',
        title: created.title || `${activeConversation.title} (cont.)`,
        visibility: created.visibility || activeConversation.visibility,
        excluded_doc_uuids: [...(activeConversation.excluded_doc_uuids || [])],
        summary: created.summary ?? null,
        compacted_message_count: created.compacted_message_count ?? 0,
        compacted_at: created.compacted_at ?? null,
        message_count: 0,
        max_messages: created.max_messages ?? 200,
        created_at: created.created_at || new Date().toISOString(),
        updated_at: created.updated_at || new Date().toISOString(),
      }
      if (mapped.excluded_doc_uuids.length > 0) {
        await updateExcludedSourcesApi(
          token,
          project.project_uuid,
          mapped.convo_uuid,
          mapped.excluded_doc_uuids,
        ).catch(() => {
          // Non-fatal exclusion copy
        })
      }
      updateStore((prev) => ({
        ...prev,
        conversations: [mapped, ...prev.conversations],
      }))
      setIsDraftConvo(false)
      setActiveConvoUuid(mapped.convo_uuid)
      setLeftPaneMode('chats')
      setPromptInput('')
      setStagedAttachments([])
    } catch (err) {
      setWorkspaceError(
        err instanceof Error
          ? err.message
          : 'Unable to start fresh chat with summary.',
      )
    } finally {
      setCompactingConvo(false)
    }
  }

  const handleDeleteConversation = async (convoUuid: string): Promise<void> => {
    if (!project) return
    setWorkspaceError(null)
    try {
      if (convoUuid !== 'draft') {
        const token = getEffectiveIdToken(user?.idToken)
        if (!token) {
          throw new Error('Authentication required to delete conversation.')
        }
        await deleteConversationApi(token, project.project_uuid, convoUuid)
      }
      updateStore((prev) => ({
        ...prev,
        conversations: prev.conversations.filter(
          (c) => c.convo_uuid !== convoUuid,
        ),
        messages: prev.messages.filter((m) => m.convo_uuid !== convoUuid),
      }))
      if (activeConvoUuid === convoUuid) {
        const remainingInProject = projectConversations.filter(
          (c) => c.convo_uuid !== convoUuid,
        )
        if (remainingInProject.length > 0) {
          setActiveConvoUuid(remainingInProject[0].convo_uuid)
          setIsDraftConvo(false)
        } else {
          handleStartNewConversation()
        }
      }
    } catch (err) {
      setWorkspaceError(
        err instanceof Error ? err.message : 'Failed to delete conversation.',
      )
    }
  }

  const handleSetConversationVisibility = async (
    convo: WorkspaceConversation,
    nextVis: ConversationVisibility,
  ): Promise<void> => {
    if (!project || convo.visibility === nextVis) return
    const prevVis = convo.visibility
    updateStore((prev) => ({
      ...prev,
      conversations: prev.conversations.map((c) =>
        c.convo_uuid === convo.convo_uuid ? { ...c, visibility: nextVis } : c,
      ),
    }))
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) {
        throw new Error('Authentication required to update conversation.')
      }
      await updateConversationApi(token, project.project_uuid, convo.convo_uuid, {
        visibility: nextVis,
      })
    } catch (err) {
      updateStore((prev) => ({
        ...prev,
        conversations: prev.conversations.map((c) =>
          c.convo_uuid === convo.convo_uuid ? { ...c, visibility: prevVis } : c,
        ),
      }))
      setWorkspaceError(
        err instanceof Error
          ? err.message
          : 'Failed to update conversation visibility.',
      )
    }
  }

  const [isRenamingConvo, setIsRenamingConvo] = useState(false)
  const [renamingSidebarConvoUuid, setRenamingSidebarConvoUuid] = useState<string | null>(null)
  const [convoTitleDraft, setConvoTitleDraft] = useState('')

  const handleSaveConvoTitle = async (convoUuid: string): Promise<void> => {
    setIsRenamingConvo(false)
    setRenamingSidebarConvoUuid(null)
    if (!project) return
    const clean = convoTitleDraft.trim()
    if (!clean) return
    const existing = store.conversations.find((c) => c.convo_uuid === convoUuid)
    const prevTitle = existing?.title
    updateStore((prev) => ({
      ...prev,
      conversations: prev.conversations.map((c) =>
        c.convo_uuid === convoUuid ? { ...c, title: clean } : c,
      ),
    }))
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) {
        throw new Error('Authentication required to rename conversation.')
      }
      await updateConversationApi(token, project.project_uuid, convoUuid, {
        title: clean,
      })
    } catch (err) {
      if (prevTitle !== undefined) {
        updateStore((prev) => ({
          ...prev,
          conversations: prev.conversations.map((c) =>
            c.convo_uuid === convoUuid ? { ...c, title: prevTitle } : c,
          ),
        }))
      }
      setWorkspaceError(
        err instanceof Error ? err.message : 'Failed to rename conversation.',
      )
    }
  }

  const persistExcludedSources = async (
    convoUuid: string,
    nextExcluded: string[],
  ): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    try {
      await updateExcludedSourcesApi(
        token,
        project.project_uuid,
        convoUuid,
        nextExcluded,
      )
    } catch (err) {
      setWorkspaceError(
        err instanceof Error
          ? err.message
          : 'Failed to update conversation source filters.',
      )
    }
  }

  // Toggle document checkbox in Right Sources Sidebar (`conversation_excluded_sources`)
  const handleToggleSourceDocument = (
    docUuid: string,
    checked: boolean,
  ): void => {
    if (
      isDraftConvo ||
      activeConvoUuid === 'draft' ||
      !activeConversation ||
      activeConversation.convo_uuid === 'draft'
    ) {
      setDraftExcludedDocUuids((prev) => {
        const next = new Set(prev)
        if (checked) {
          next.delete(docUuid)
        } else {
          next.add(docUuid)
        }
        return Array.from(next)
      })
      return
    }

    const currentConvo = activeConversation
    const excludedSet = new Set(currentConvo.excluded_doc_uuids)
    if (checked) {
      excludedSet.delete(docUuid)
    } else {
      excludedSet.add(docUuid)
    }
    const nextExcluded = Array.from(excludedSet)

    updateStore((prev) => ({
      ...prev,
      conversations: prev.conversations.map((c) =>
        c.convo_uuid === currentConvo.convo_uuid
          ? {
            ...c,
            excluded_doc_uuids: nextExcluded,
            updated_at: new Date().toISOString(),
          }
          : c,
      ),
    }))
    void persistExcludedSources(currentConvo.convo_uuid, nextExcluded)
  }

  const handleSelectAllSources = (): void => {
    if (
      isDraftConvo ||
      activeConvoUuid === 'draft' ||
      !activeConversation ||
      activeConversation.convo_uuid === 'draft'
    ) {
      setDraftExcludedDocUuids([])
      return
    }
    updateStore((prev) => ({
      ...prev,
      conversations: prev.conversations.map((c) =>
        c.convo_uuid === activeConversation.convo_uuid
          ? { ...c, excluded_doc_uuids: [] }
          : c,
      ),
    }))
    void persistExcludedSources(activeConversation.convo_uuid, [])
  }

  const handleClearAllSources = (): void => {
    const allIds = projectDocuments.map((d) => d.doc_uuid)
    if (
      isDraftConvo ||
      activeConvoUuid === 'draft' ||
      !activeConversation ||
      activeConversation.convo_uuid === 'draft'
    ) {
      setDraftExcludedDocUuids(allIds)
      return
    }
    updateStore((prev) => ({
      ...prev,
      conversations: prev.conversations.map((c) =>
        c.convo_uuid === activeConversation.convo_uuid
          ? { ...c, excluded_doc_uuids: allIds }
          : c,
      ),
    }))
    void persistExcludedSources(activeConversation.convo_uuid, allIds)
  }

  // Upload documents (`POST /upload` enqueues ALL files immediately onto Postgres jobs queue so refresh never drops files)
  const handleUploadFiles = async (
    files: FileList | File[] | null,
    attachToComposer = false,
  ): Promise<void> => {
    const fileArr = files ? Array.from(files) : []
    if (fileArr.length === 0 || !project) return
    setUploadingDoc(true)
    setUploadBanner(null)

    try {
      const { uploaded, errors } = await enqueueWorkspaceDocuments(
        user?.idToken,
        project.project_uuid,
        fileArr,
        (statusText) => setUploadBanner({ kind: 'ok', text: statusText }),
      )

      const token = getEffectiveIdToken(user?.idToken)
      if (token) {
        const [allDocs, jobs] = await Promise.all([
          fetchProjectDocumentsApi(token, project.project_uuid, { forceRefresh: true }),
          fetchProjectJobsApi(token, project.project_uuid, true, { forceRefresh: true }).catch(() => []),
        ])
        setActiveJobs(jobs)
        updateStore((prev) => ({
          ...prev,
          documents: [
            ...allDocs.map(mapApiDocumentToWorkspace),
            ...prev.documents.filter((d) => d.project_uuid !== project.project_uuid),
          ],
        }))
      } else if (uploaded.length > 0) {
        updateStore((prev) => ({
          ...prev,
          documents: [
            ...uploaded,
            ...prev.documents.filter(
              (existing) => !uploaded.some((u) => u.doc_uuid === existing.doc_uuid),
            ),
          ],
        }))
      }

      if (attachToComposer && uploaded.length > 0) {
        setStagedAttachments((prev) => [
          ...prev,
          ...uploaded.map((d) => ({
            id: d.doc_uuid,
            name: d.filename,
            size_bytes: d.size_bytes,
          })),
        ])
      }

      if (errors.length > 0) {
        setUploadBanner({ kind: 'err', text: errors.join(' ') })
      } else if (uploaded.length > 0) {
        const allReady = uploaded.every((d) => d.status === 'ready')
        setUploadBanner({
          kind: 'ok',
          text: allReady
            ? `Uploaded ${uploaded.map((d) => d.filename).join(', ')}. Ready for retrieval.`
            : `Queued ${uploaded.length} file${uploaded.length === 1 ? '' : 's'} for background processing. Safe to refresh or navigate away.`,
        })
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Upload failed'
      setUploadBanner({ kind: 'err', text: msg })
    } finally {
      setUploadingDoc(false)
    }
  }

  // Prompt user before ingesting chat attachments (temporary chat-only vs permanent Knowledge Base ingest)
  const handlePromptChatAttachments = (files: FileList | null): void => {
    if (!files || files.length === 0 || !project) return
    const valid: File[] = []
    const errors: string[] = []
    for (const file of Array.from(files)) {
      const err = validateUploadFile(file)
      if (err) {
        errors.push(err)
      } else {
        valid.push(file)
      }
    }
    if (errors.length > 0) {
      setWorkspaceError(errors.join(' '))
    }
    if (valid.length > 0) {
      setPendingChatFiles(valid)
    }
  }

  const handleAttachTemporaryFiles = async (files: File[]): Promise<void> => {
    if (files.length === 0 || !project) return
    setPendingChatFiles([])
    setExtractingTempAttachments(true)
    setWorkspaceError(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      const staged: StagedAttachment[] = []
      const errors: string[] = []
      for (const file of files) {
        const ext = file.name.includes('.')
          ? `.${file.name.split('.').pop()?.toLowerCase() ?? ''}`
          : ''
        try {
          if (ext === '.txt' || ext === '.md' || ext === '.csv') {
            const rawText = (await file.text()).trim().slice(0, 16000)
            staged.push({
              id: `temp-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
              name: file.name,
              size_bytes: file.size,
              temporary: true,
              content: rawText || `[Empty text file: ${file.name}]`,
            })
          } else if (ext === '.png' || ext === '.jpg' || ext === '.jpeg') {
            const dataUrl = await new Promise<string>((resolve, reject) => {
              const reader = new FileReader()
              reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
              reader.onerror = () => reject(new Error(`Could not read image ${file.name}.`))
              reader.readAsDataURL(file)
            })
            if (!dataUrl.startsWith('data:image/')) {
              throw new Error(`Could not encode image ${file.name}.`)
            }
            staged.push({
              id: `temp-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
              name: file.name,
              size_bytes: file.size,
              temporary: true,
              image_data_url: dataUrl,
              raw_file: file,
            })
          } else {
            if (!token) {
              throw new Error('Authentication required to read attached file.')
            }
            const extracted = await extractTemporaryFileApi(token, project.project_uuid, file)
            staged.push({
              id: `temp-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
              name: extracted.name || file.name,
              size_bytes: extracted.size_bytes ?? file.size,
              temporary: true,
              content: extracted.content || `[No extractable text in ${file.name}]`,
            })
          }
        } catch (err) {
          errors.push(err instanceof Error ? err.message : `Could not read ${file.name}.`)
        }
      }
      if (staged.length > 0) {
        setStagedAttachments((prev) => [...prev, ...staged])
      }
      if (errors.length > 0) {
        setWorkspaceError(errors.join(' '))
      }
    } finally {
      setExtractingTempAttachments(false)
    }
  }

  const handleConfirmIngestChatFiles = (): void => {
    const filesToIngest = [...pendingChatFiles]
    setPendingChatFiles([])
    void handleUploadFiles(filesToIngest, true)
  }

  const handleCancelBackgroundJob = async (jobId: string): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    setCancellingJobId(jobId)
    try {
      await cancelJobApi(token, jobId)
      const [docs, jobs] = await Promise.all([
        fetchProjectDocumentsApi(token, project.project_uuid).catch(() => null),
        fetchProjectJobsApi(token, project.project_uuid, true).catch(() => []),
      ])
      setActiveJobs(jobs)
      if (docs) {
        updateStore((prev) => ({
          ...prev,
          documents: [
            ...docs.map(mapApiDocumentToWorkspace),
            ...prev.documents.filter((d) => d.project_uuid !== project.project_uuid),
          ],
        }))
      }
    } catch (err) {
      setWorkspaceError(
        err instanceof Error ? err.message : 'Unable to cancel background job.',
      )
    } finally {
      setCancellingJobId(null)
    }
  }

  const handleDeleteDocument = async (docUuid: string): Promise<void> => {
    if (!project) return
    setWorkspaceError(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) {
        throw new Error('Authentication required to delete document.')
      }
      await deleteDocumentApi(token, project.project_uuid, docUuid)
      updateStore((prev) => ({
        ...prev,
        documents: prev.documents.filter((d) => d.doc_uuid !== docUuid),
        conversations: prev.conversations.map((c) => ({
          ...c,
          excluded_doc_uuids: c.excluded_doc_uuids.filter((id) => id !== docUuid),
        })),
      }))
      setGraphRefreshNonce((n) => n + 1)
    } catch (err) {
      setWorkspaceError(
        err instanceof Error ? err.message : 'Failed to delete document.',
      )
    }
  }

  const handleStopResponse = async (): Promise<void> => {
    if (!sendingMessageRef.current || stoppingMessage || !project) return
    setStoppingMessage(true)
    const turn = activeTurnRef.current
    activeAbortControllerRef.current?.abort()
    const token = getEffectiveIdToken(user?.idToken)
    if (!token || !turn) {
      return
    }
    try {
      if (turn.researchRunUuid) {
        await stopResearchRunApi(token, project.project_uuid, turn.researchRunUuid)
      } else if (turn.messageUuid && turn.convoUuid && turn.convoUuid !== 'draft') {
        await cancelConversationMessageApi(
          token,
          project.project_uuid,
          turn.convoUuid,
          turn.messageUuid,
        )
      }
    } catch {
      // Best-effort server cancel; abort already stopped the client stream
    } finally {
      setStoppingMessage(false)
    }
  }

  const reattachInFlightChatTurn = async (
    token: string,
    targetProjectUuid: string,
    targetConvoUuid: string,
    inFlightMsg: WorkspaceMessage,
  ): Promise<void> => {
    if (sendingMessageRef.current) return
    sendingMessageRef.current = true
    setSendingMessage(true)
    setStoppingMessage(false)
    setPendingAiMessageId(inFlightMsg.message_uuid)
    setPendingTraceSteps([
      {
        id: 'tr-reattach',
        kind: 'reasoning',
        title: 'Reconnected to active response after refresh...',
        status: 'running',
      },
    ])
    const controller = new AbortController()
    activeAbortControllerRef.current = controller
    activeTurnRef.current = {
      convoUuid: targetConvoUuid,
      messageUuid: inFlightMsg.message_uuid,
      researchRunUuid: null,
    }

    let liveSteps: MessageTraceStep[] = []
    let hadLiveTokens = false
    setPendingStreamingText('')
    const onTrace = (step: MessageTraceStep) => {
      const idx = liveSteps.findIndex((s) => s.id === step.id)
      if (idx >= 0) {
        liveSteps = liveSteps.map((s, i) => (i === idx ? step : s))
      } else {
        liveSteps = [...liveSteps, step]
      }
      setPendingTraceSteps(liveSteps)
    }

    try {
      let data: Awaited<ReturnType<typeof resumeConversationMessageStreamApi>> | null = null
      try {
        data = await resumeConversationMessageStreamApi(
          token,
          targetProjectUuid,
          targetConvoUuid,
          inFlightMsg.message_uuid,
          onTrace,
          {
            signal: controller.signal,
            onTokenDelta: (delta) => {
              hadLiveTokens = true
              setPendingStreamingText((prev) => prev + delta)
            },
            onTokenReset: () => {
              hadLiveTokens = false
              setPendingStreamingText('')
            },
          },
        )
      } catch (streamErr) {
        if (streamErr instanceof DOMException && streamErr.name === 'AbortError') {
          throw streamErr
        }
        // Fallback to DB polling so transient SSE drops on page refresh never abandon an active server turn
        for (let attempt = 0; attempt < 90; attempt += 1) {
          if (controller.signal.aborted) {
            throw new DOMException('Aborted', 'AbortError')
          }
          await new Promise<void>((resolve) => {
            const t = window.setTimeout(resolve, 2000)
            controller.signal.addEventListener(
              'abort',
              () => {
                window.clearTimeout(t)
                resolve()
              },
              { once: true },
            )
          })
          if (controller.signal.aborted) {
            throw new DOMException('Aborted', 'AbortError')
          }
          const detail = await fetchConversationDetailApi(
            token,
            targetProjectUuid,
            targetConvoUuid,
          )
          const matched = (detail.messages || []).find(
            (m) => m.message_uuid === inFlightMsg.message_uuid,
          )
          if (!matched) break
          if (matched.status === 'answered') {
            const mappedMsg = mapApiMessageToWorkspace(matched)
            setStreamingMessageUuid(mappedMsg.message_uuid)
            updateStore((prev) => ({
              ...prev,
              messages: [
                ...prev.messages.filter((m) => m.message_uuid !== mappedMsg.message_uuid),
                mappedMsg,
              ],
            }))
            return
          }
          if (matched.status === 'cancelled') {
            const mappedMsg = mapApiMessageToWorkspace(matched)
            updateStore((prev) => ({
              ...prev,
              messages: [
                ...prev.messages.filter((m) => m.message_uuid !== mappedMsg.message_uuid),
                {
                  ...mappedMsg,
                  content: mappedMsg.content || 'Response stopped by user.',
                  status: 'cancelled',
                },
              ],
            }))
            return
          }
          if (matched.status === 'failed') {
            throw new Error(matched.error || 'Response generation failed.')
          }
        }
        throw streamErr
      }
      if (!data) return
      const citations = Array.isArray(data.citation_details)
        ? data.citation_details.map((cit, idx) => ({
          citation_id: cit.citation_id || `cit-${idx + 1}`,
          source_kind: (cit.source_kind === 'node' ? 'chunk' : cit.source_kind) as 'chunk' | 'url',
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
        }))
        : []
      const aiMsg: WorkspaceMessage = {
        ...inFlightMsg,
        content: data.answer || (data.cancelled ? 'Response stopped by user.' : 'No response returned.'),
        status: data.cancelled ? 'cancelled' : 'answered',
        citations,
        visited_resources: Array.isArray(data.visited_resources) ? data.visited_resources : undefined,
        trace_steps:
          Array.isArray(data.trace_steps) && data.trace_steps.length > 0
            ? data.trace_steps
            : liveSteps,
        input_tokens: data.metrics?.input_tokens ?? inFlightMsg.input_tokens,
        output_tokens: data.metrics?.output_tokens ?? inFlightMsg.output_tokens,
      }
      if (!data.cancelled && !hadLiveTokens) {
        setStreamingMessageUuid(aiMsg.message_uuid)
      }
      const nextGeneratedTitle =
        typeof data.conversation_title === 'string' && data.conversation_title.trim()
          ? data.conversation_title.trim()
          : null
      updateStore((prev) => ({
        ...prev,
        conversations: nextGeneratedTitle
          ? prev.conversations.map((c) =>
            c.convo_uuid === targetConvoUuid
              ? { ...c, title: nextGeneratedTitle, updated_at: new Date().toISOString() }
              : c,
          )
          : prev.conversations,
        messages: [
          ...prev.messages.filter((m) => m.message_uuid !== aiMsg.message_uuid),
          aiMsg,
        ],
      }))

      const turnArtifacts = [
        ...(data.created_artifacts || []),
        ...(data.artifacts || []),
      ]
      if (turnArtifacts.length > 0) {
        void fetchProjectArtifactsApi(token, targetProjectUuid)
          .then((fresh) => setProjectArtifacts(fresh))
          .catch(() => {
            setProjectArtifacts((prev) => {
              const newItems = turnArtifacts.filter(
                (a) => !prev.some((existing) => existing.artifact_uuid === a.artifact_uuid),
              )
              return [...newItems, ...prev]
            })
          })
        const firstArt = turnArtifacts[0]
        const fmt = (firstArt.preferred_format || firstArt.format || 'md') as ArtifactExportFormat
        setRightSidebarTab('artifacts')
        setArtifactBanner({
          kind: 'ok',
          text: `Created document: "${firstArt.title}"`,
          artifact: { uuid: firstArt.artifact_uuid, title: firstArt.title, format: fmt },
        })
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        updateStore((prev) => ({
          ...prev,
          messages: [
            ...prev.messages.filter((m) => m.message_uuid !== inFlightMsg.message_uuid),
            {
              ...inFlightMsg,
              content: 'Response stopped by user.',
              status: 'cancelled',
              trace_steps: liveSteps,
            },
          ],
        }))
      } else {
        setWorkspaceError(
          err instanceof Error ? err.message : 'Unable to reconnect to active response.',
        )
      }
    } finally {
      const finishedConvoUuid = activeTurnRef.current?.convoUuid
      if (finishedConvoUuid) {
        updateStore((prev) => ({
          ...prev,
          conversations: prev.conversations.map((c) =>
            c.convo_uuid === finishedConvoUuid ? { ...c, has_active_turn: false } : c,
          ),
        }))
      }
      activeAbortControllerRef.current = null
      activeTurnRef.current = null
      sendingMessageRef.current = false
      setSendingMessage(false)
      setStoppingMessage(false)
      setPendingAiMessageId(null)
      setPendingTraceSteps([])
      setPendingStreamingText('')
    }
  }

  // Abort any active Deep Research SSE streams when leaving the workspace
  useEffect(() => {
    const streams = researchStreamsRef.current
    return () => {
      for (const ctrl of streams.values()) {
        ctrl.abort()
      }
      streams.clear()
    }
  }, [projectId])

  const startOrResumeResearchStream = (
    token: string,
    targetProjectUuid: string,
    initialRun: ResearchRun,
  ): void => {
    const runUuid = initialRun.run_uuid
    const existing = researchStreamsRef.current.get(runUuid)
    if (existing) {
      existing.abort()
    }
    const controller = new AbortController()
    researchStreamsRef.current.set(runUuid, controller)

    setResearchRunsByUuid((prev) => ({
      ...prev,
      [runUuid]: prev[runUuid]
        ? syncResearchRunSnapshot(prev[runUuid], initialRun)
        : createInitialResearchRunState(initialRun),
    }))

    if (isResearchRunTerminal(initialRun.status)) {
      researchStreamsRef.current.delete(runUuid)
      return
    }

    void subscribeResearchRun({
      idToken: token,
      projectUuid: targetProjectUuid,
      runUuid,
      initialRun,
      signal: controller.signal,
      onStateChange: (nextState) => {
        setResearchRunsByUuid((prev) => ({
          ...prev,
          [runUuid]: nextState,
        }))
        const latest = nextState.run
        const reportText = latest.report?.markdown || ''
        updateStore((prev) => ({
          ...prev,
          messages: prev.messages.map((m) =>
            m.research_run_uuid === runUuid
              ? {
                ...m,
                content: reportText || m.content,
                status:
                  latest.status === 'completed'
                    ? 'answered'
                    : latest.status === 'cancelled'
                      ? 'cancelled'
                      : latest.status === 'failed'
                        ? 'failed'
                        : 'streaming',
                citations: latest.report
                  ? formatResearchReportCitations(latest.report, prev.documents)
                  : m.citations,
                trace_steps: nextState.traceSteps,
              }
              : m,
          ),
        }))
        if (isResearchRunTerminal(latest.status)) {
          void fetchUsageSummaryApi(token)
            .then((summary) => setUsageSummary(summary))
            .catch(() => {
              // Non-fatal usage refresh
            })
          if (latest.status === 'completed' && latest.report?.artifact_uuid) {
            void fetchProjectArtifactsApi(token, targetProjectUuid)
              .then((fresh) => setProjectArtifacts(fresh))
              .catch(() => {
                // Non-fatal artifact refresh
              })
          }
        }
      },
    })
      .catch((err) => {
        if (!(err instanceof DOMException && err.name === 'AbortError')) {
          setWorkspaceError(
            err instanceof Error ? err.message : 'Unable to stream deep research events.',
          )
        }
      })
      .finally(() => {
        if (researchStreamsRef.current.get(runUuid) === controller) {
          researchStreamsRef.current.delete(runUuid)
        }
      })
  }

  const handleSelectResearchSuite = (suite: ModelSuiteId): void => {
    setSelectedResearchSuite(suite)
    if (suite === 'nvidia' && !isTrainingNoticePermanentlyDismissed()) {
      const ackKey = 'kc_training_notice_ack:suite-nvidia'
      let acked = false
      try {
        acked = window.sessionStorage.getItem(ackKey) === '1'
      } catch {
        acked = false
      }
      if (!acked) {
        openTrainingWarning({
          id: 'suite-nvidia',
          label: 'NVIDIA Suite (Free OpenRouter models)',
        })
      }
    }
  }

  const handleRespondResearchRun = async (
    runUuid: string,
    payload: ResearchRespondPayload,
  ): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      throw new Error('Authentication required to respond to Deep Research.')
    }
    const existingState = researchRunsByUuid[runUuid]
    const isByok = existingState?.run.mode === 'byok'
    const byokKey = isByok ? getLlmByokKey() : null
    const serpKey = getSerpApiKey()
    const payloadWithModel: ResearchRespondPayload =
      isByok && !payload.model
        ? { ...payload, model: selectedModel }
        : payload

    const updated = await respondResearchRunApi(
      token,
      project.project_uuid,
      runUuid,
      payloadWithModel,
      { byokKey, serpKey },
    )
    setResearchRunsByUuid((prev) => ({
      ...prev,
      [runUuid]: prev[runUuid]
        ? syncResearchRunSnapshot(prev[runUuid], updated)
        : createInitialResearchRunState(updated),
    }))
    if (!isResearchRunTerminal(updated.status) && !researchStreamsRef.current.has(runUuid)) {
      startOrResumeResearchStream(token, project.project_uuid, updated)
    }
    if ('action' in payload && payload.action === 'approve') {
      void fetchUsageSummaryApi(token)
        .then((summary) => setUsageSummary(summary))
        .catch(() => {
          // Non-fatal usage refresh
        })
    }
  }

  const handleSubmitResearchKeys = async (
    runUuid: string,
    keys: {
      byokKey?: string | null
      serpKey?: string | null
      model?: string | null
      base_url?: string | null
    },
  ): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      throw new Error('Authentication required to resume Deep Research.')
    }
    // Keep re-entered keys in memory ONLY (never persisted to localStorage/sessionStorage)
    if (keys.byokKey?.trim()) {
      setLlmByokKey(keys.byokKey.trim())
    }
    if (keys.serpKey?.trim()) {
      setSerpApiKey(keys.serpKey.trim())
      setSavedSerpKeyPresent(true)
    }
    const updated = await submitResearchKeysApi(
      token,
      project.project_uuid,
      runUuid,
      keys,
    )
    setResearchRunsByUuid((prev) => ({
      ...prev,
      [runUuid]: prev[runUuid]
        ? syncResearchRunSnapshot(prev[runUuid], updated)
        : createInitialResearchRunState(updated),
    }))
    if (!isResearchRunTerminal(updated.status)) {
      startOrResumeResearchStream(token, project.project_uuid, updated)
    }
  }

  const handleStopResearchRun = async (runUuid: string): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    const ctrl = researchStreamsRef.current.get(runUuid)
    if (ctrl) {
      ctrl.abort()
      researchStreamsRef.current.delete(runUuid)
    }
    const stopped = await stopResearchRunApi(token, project.project_uuid, runUuid)
    setResearchRunsByUuid((prev) => ({
      ...prev,
      [runUuid]: {
        ...(prev[runUuid]
          ? syncResearchRunSnapshot(prev[runUuid], stopped)
          : createInitialResearchRunState(stopped)),
        streamConnected: false,
      },
    }))
    updateStore((prev) => ({
      ...prev,
      messages: prev.messages.map((m) =>
        m.research_run_uuid === runUuid
          ? { ...m, status: stopped.status === 'completed' ? 'answered' : 'cancelled' }
          : m,
      ),
    }))
  }

  const handleRefreshResearchRun = async (runUuid: string): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    const fresh = await fetchResearchRunApi(token, project.project_uuid, runUuid)
    setResearchRunsByUuid((prev) => ({
      ...prev,
      [runUuid]: prev[runUuid]
        ? syncResearchRunSnapshot(prev[runUuid], fresh)
        : createInitialResearchRunState(fresh),
    }))
  }

  const handleInspectResearchCitation = (cit: MessageCitation): void => {
    if (cit.doc_uuid) {
      void handleOpenPassageInspector({
        docUuid: cit.doc_uuid,
        filename: cit.filename,
        targetPage: cit.page_start,
        targetPara: cit.para_start,
        targetChunkId: cit.source_id,
        highlightExcerpt: cit.excerpt,
      })
    } else if (cit.source_kind === 'url' && cit.source_id.startsWith('http')) {
      window.open(cit.source_id, '_blank', 'noopener,noreferrer')
    }
  }

  const handleExportResearchReport = async (
    runUuid: string,
    format: ArtifactExportFormat,
    options?: ResearchExportOptions,
  ): Promise<void> => {
    if (!project) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      throw new Error('Authentication required to download Deep Research report.')
    }
    const { blob, filename } = await exportResearchRunApi(
      token,
      project.project_uuid,
      runUuid,
      format,
      options,
    )
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    a.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 0)
  }

  // Send message to agent
  const handleSendMessage = async (overridePrompt?: string): Promise<void> => {
    const text = (overridePrompt ?? promptInput).trim()
    if (!text || sendingMessage || !project) return
    lastSubmittedPromptRef.current = text
    if (text.length > 8000) {
      setWorkspaceError(
        `Message is too long (${text.length.toLocaleString()} / 8,000 characters). Please shorten it before sending.`,
      )
      return
    }
    if (isConvoWindowFull) {
      setWorkspaceError(
        `This conversation reached its ${maxConvoMessages}-message window limit. Start a new chat with your compacted summary to continue.`,
      )
      return
    }
    if (
      researchMode === 'deep_research' &&
      executionMode === 'managed' &&
      !selectedResearchSuite
    ) {
      setWorkspaceError(
        'Choose a model suite (NVIDIA Suite or Gemini Suite) before starting Deep Research.',
      )
      return
    }
    if (
      researchMode === 'deep_research' &&
      executionMode === 'byok' &&
      !getLlmByokKey()
    ) {
      setWorkspaceError(
        'Enter your personal LLM API key in Settings → Search & Keys (held in memory only) before starting BYOK Deep Research.',
      )
      return
    }

    const effectiveModel =
      researchMode === 'deep_research' && executionMode === 'managed'
        ? (getResearchSuiteById(selectedResearchSuite)?.primaryModelId ?? selectedModel)
        : selectedModel

    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      setWorkspaceError('Authentication required to message the agent.')
      return
    }

    setWorkspaceError(null)
    let activeConvoId = activeConvoUuid
    let targetConvoTitle = activeConversation?.title || 'New research conversation'
    const nowIso = new Date().toISOString()

    const isCurrentDraft =
      isDraftConvo ||
      activeConvoUuid === 'draft' ||
      !activeConversation ||
      activeConversation.convo_uuid === 'draft' ||
      !store.conversations.some((c) => c.convo_uuid === activeConvoUuid)

    sendingMessageRef.current = true
    setSendingMessage(true)
    setStoppingMessage(false)
    setPendingTraceSteps([])
    setPendingStreamingText('')
    const abortController = new AbortController()
    activeAbortControllerRef.current = abortController

    let draftConvoToSave: WorkspaceConversation | null = null
    try {
      if (isCurrentDraft) {
        const cleanTitle = text.length > 48 ? `${text.slice(0, 48).trim()}...` : text
        const createdConvo = await createConversationApi(token, project.project_uuid, {
          title: cleanTitle,
          visibility: newConvoVisibility,
        })
        if (draftExcludedDocUuids.length > 0) {
          await updateExcludedSourcesApi(
            token,
            project.project_uuid,
            createdConvo.convo_uuid,
            draftExcludedDocUuids,
          )
        }
        draftConvoToSave = {
          convo_uuid: createdConvo.convo_uuid,
          project_uuid: createdConvo.project_uuid || project.project_uuid,
          created_by: createdConvo.created_by || user?.uid || 'dev_user_1',
          title: createdConvo.title || cleanTitle,
          visibility: createdConvo.visibility || newConvoVisibility,
          excluded_doc_uuids: [...draftExcludedDocUuids],
          created_at: createdConvo.created_at || nowIso,
          updated_at: createdConvo.updated_at || nowIso,
        }
        activeConvoId = createdConvo.convo_uuid
        targetConvoTitle = draftConvoToSave.title
        setActiveConvoUuid(createdConvo.convo_uuid)
        setIsDraftConvo(false)
        setLeftPaneMode('chats')
        setDraftExcludedDocUuids([])
      }

      const currentAllowedDocUuids = includedDocuments.map((d) => d.doc_uuid)
      const nextAiMessageUuid = crypto.randomUUID()
      const optimisticHumanUuid = crypto.randomUUID()

      activeTurnRef.current = {
        convoUuid: activeConvoId,
        messageUuid: null,
        researchRunUuid: null,
      }

      const currentStaged = [...stagedAttachments]
      const ephemeralAttachments: EphemeralAttachmentPayload[] = currentStaged
        .filter(
          (a) =>
            a.temporary &&
            ((typeof a.content === 'string' && a.content.trim().length > 0) ||
              (typeof a.image_data_url === 'string' && a.image_data_url.startsWith('data:image/'))),
        )
        .map((a) => ({
          name: a.name,
          ...(a.content?.trim() ? { content: a.content.trim() } : {}),
          ...(a.image_data_url ? { image_data_url: a.image_data_url } : {}),
        }))
      const attachedDocNames: string[] = currentStaged
        .filter((a) => !a.temporary && a.name.trim().length > 0)
        .map((a) => a.name.trim())

      const humanMessage: WorkspaceMessage = {
        message_uuid: optimisticHumanUuid,
        convo_uuid: activeConvoId,
        user_uuid: user?.uid || 'dev_user_1',
        content: text,
        type: 'human',
        status: 'answered',
        mode: executionMode,
        model: effectiveModel,
        effort: selectedEffort,
        research_mode: researchMode,
        input_tokens: Math.max(12, Math.ceil(text.length / 4)),
        output_tokens: 0,
        source_scope: currentAllowedDocUuids,
        citations: [],
        trace_steps: [],
        attachments:
          currentStaged.length > 0
            ? currentStaged.map(({ id, name, size_bytes }) => ({ id, name, size_bytes }))
            : undefined,
        created_at: nowIso,
      }

      setPromptInput('')
      setStagedAttachments([])
      setPendingAiMessageId(nextAiMessageUuid)

      const shouldTemporaryRename =
        !draftConvoToSave &&
        conversationMessages.length === 0 &&
        (targetConvoTitle === 'New research conversation' ||
          targetConvoTitle === 'Architecture & document overview' ||
          targetConvoTitle === 'New conversation')
      const temporaryTitle = text.slice(0, 52)

      updateStore((prev) => {
        let nextConversations = prev.conversations
        if (draftConvoToSave) {
          nextConversations = [
            draftConvoToSave,
            ...prev.conversations.filter((c) => c.convo_uuid !== 'draft'),
          ]
        } else if (shouldTemporaryRename) {
          nextConversations = prev.conversations.map((c) =>
            c.convo_uuid === activeConvoId
              ? {
                ...c,
                title: temporaryTitle,
                updated_at: nowIso,
              }
              : c,
          )
        }

        return {
          ...prev,
          conversations: nextConversations,
          messages: [...prev.messages, humanMessage],
        }
      })

      if (researchMode === 'deep_research') {
        const modelSet: ResearchModelSet =
          executionMode === 'byok'
            ? (selectedModel.startsWith('gemini') ? 'gemini' : 'nvidia')
            : selectedResearchSuite!
        let researchQuestion = text
        if (ephemeralAttachments.length > 0) {
          const resolvedTempBlocks: string[] = []
          for (const item of currentStaged.filter((a) => a.temporary)) {
            if (item.content?.trim()) {
              resolvedTempBlocks.push(`--- ${item.name} ---\n${item.content.trim()}`)
            } else if (item.raw_file) {
              try {
                const extracted = await extractTemporaryFileApi(token, project.project_uuid, item.raw_file)
                if (extracted.content.trim()) {
                  resolvedTempBlocks.push(`--- ${item.name} ---\n${extracted.content.trim()}`)
                }
              } catch {
                // Non-fatal: continue with remaining context
              }
            }
          }
          const tempHeader = '\n\n[Temporary attached file context — not ingested to KB]\n'
          const budget = Math.max(0, 7900 - text.length - tempHeader.length)
          if (budget > 80 && resolvedTempBlocks.length > 0) {
            const tempBody = resolvedTempBlocks.join('\n\n').slice(0, budget)
            researchQuestion = `${text}${tempHeader}${tempBody}`
          }
        }
        const createdRun = await createResearchRunApi(
          token,
          project.project_uuid,
          {
            question: researchQuestion,
            convo_uuid: activeConvoId,
            model_set: modelSet,
            mode: executionMode,
            web_enabled: deepResearchWebEnabled,
            excluded_doc_uuids: excludedDocUuids,
            model: executionMode === 'byok' ? selectedModel : undefined,
          },
          {
            byokKey: executionMode === 'byok' ? getLlmByokKey() : null,
            serpKey: getSerpApiKey(),
          },
        )
        const drHumanId = `dr-human-${createdRun.run_uuid}`
        const drAiId = `dr-ai-${createdRun.run_uuid}`
        const drAiMessage: WorkspaceMessage = {
          message_uuid: drAiId,
          local_only: true,
          research_run_uuid: createdRun.run_uuid,
          convo_uuid: activeConvoId,
          user_uuid: null,
          content: '',
          type: 'ai',
          status: 'streaming',
          mode: createdRun.mode,
          model: createdRun.model_set || effectiveModel,
          effort: selectedEffort,
          research_mode: 'deep_research',
          input_tokens: 0,
          output_tokens: 0,
          source_scope: createdRun.source_scope || currentAllowedDocUuids,
          citations: [],
          trace_steps: [],
          created_at: createdRun.created_at || new Date().toISOString(),
        }
        updateStore((prev) => ({
          ...prev,
          messages: [
            ...prev.messages.map((m) =>
              m.message_uuid === optimisticHumanUuid
                ? { ...m, message_uuid: drHumanId, local_only: true }
                : m,
            ),
            drAiMessage,
          ],
        }))
        startOrResumeResearchStream(token, project.project_uuid, createdRun)
        return
      }

      let hadLiveTokens = false
      const response = await queryWorkspaceAgent({
        idToken: token,
        projectUuid: project.project_uuid,
        convoUuid: activeConvoId,
        query: text,
        includedDocs: includedDocuments,
        excludedDocUuids,
        mode: executionMode,
        model: effectiveModel,
        effort: selectedEffort,
        researchMode,
        ephemeralAttachments: ephemeralAttachments.length > 0 ? ephemeralAttachments : undefined,
        attachedDocNames: attachedDocNames.length > 0 ? attachedDocNames : undefined,
        signal: abortController.signal,
        onInit: (init) => {
          activeTurnRef.current = {
            convoUuid: activeConvoId,
            messageUuid: init.message_uuid ?? activeTurnRef.current?.messageUuid ?? null,
            researchRunUuid:
              init.research_run_uuid ?? activeTurnRef.current?.researchRunUuid ?? null,
          }
          if (init.message_uuid) {
            setPendingAiMessageId(init.message_uuid)
          }
        },
        onTraceUpdate: (steps) => setPendingTraceSteps(steps),
        onTokenDelta: (delta) => {
          hadLiveTokens = true
          setPendingStreamingText((prev) => prev + delta)
        },
        onTokenReset: () => {
          hadLiveTokens = false
          setPendingStreamingText('')
        },
      })

      const aiMessage: WorkspaceMessage = {
        message_uuid: response.aiMessageUuid || nextAiMessageUuid,
        // Without a server id the export endpoint cannot find this answer.
        local_only: !response.aiMessageUuid,
        convo_uuid: activeConvoId,
        user_uuid: null,
        content: response.content,
        type: 'ai',
        status: response.cancelled ? 'cancelled' : 'answered',
        mode: executionMode,
        model: effectiveModel,
        effort: selectedEffort,
        research_mode: researchMode,
        input_tokens: response.inputTokens,
        output_tokens: response.outputTokens,
        source_scope: currentAllowedDocUuids,
        citations: response.citations,
        visited_resources: response.visitedResources,
        trace_steps: response.traceSteps,
        created_at: new Date().toISOString(),
      }

      if (!response.cancelled && !hadLiveTokens) {
        setStreamingMessageUuid(aiMessage.message_uuid)
      }

      const generatedTitle =
        typeof response.conversationTitle === 'string' &&
          response.conversationTitle.trim()
          ? response.conversationTitle.trim()
          : null

      updateStore((prev) => ({
        ...prev,
        conversations: prev.conversations.map((c) =>
          c.convo_uuid === activeConvoId
            ? {
              ...c,
              title: generatedTitle || c.title,
              summary:
                response.compaction?.summary !== undefined
                  ? response.compaction.summary
                  : c.summary,
              compacted_message_count:
                response.window?.compacted_message_count ??
                response.compaction?.compacted_message_count ??
                c.compacted_message_count ??
                0,
              compacted_at:
                response.compaction?.compacted_at ?? c.compacted_at ?? null,
              message_count:
                response.window?.message_count ??
                (c.message_count ?? conversationMessages.length) + 2,
              max_messages:
                response.window?.max_messages ?? c.max_messages ?? 200,
              updated_at: new Date().toISOString(),
            }
            : c,
        ),
        messages: [
          ...prev.messages.map((m) =>
            m.message_uuid === optimisticHumanUuid && response.humanMessageUuid
              ? { ...m, message_uuid: response.humanMessageUuid }
              : m,
          ),
          aiMessage,
        ],
      }))

      if (response.artifacts && response.artifacts.length > 0) {
        const createdList = response.artifacts
        const firstArt = createdList[0]
        const fmt = (firstArt.preferred_format || firstArt.format || 'md') as ArtifactExportFormat
        setProjectArtifacts((prev) => {
          const newItems = createdList.filter(
            (a) => !prev.some((existing) => existing.artifact_uuid === a.artifact_uuid),
          )
          return [...newItems, ...prev]
        })
        void fetchProjectArtifactsApi(token, project.project_uuid)
          .then((fresh) => setProjectArtifacts(fresh))
          .catch(() => {
            // Keep optimistic list
          })
        setRightSidebarOpen(true)
        setRightSidebarTab('artifacts')
        setArtifactBanner({
          kind: 'ok',
          text:
            createdList.length === 1
              ? `Created document: "${firstArt.title}"`
              : `Created ${createdList.length} documents (latest: "${firstArt.title}")`,
          artifact: {
            uuid: firstArt.artifact_uuid,
            title: firstArt.title,
            format: fmt,
          },
        })
      }

      void fetchUsageSummaryApi(token)
        .then((summary) => setUsageSummary(summary))
        .catch(() => {
          // Non-fatal quota refresh
        })
    } catch (err) {
      let msg = err instanceof Error ? err.message : 'Unable to send message.'
      if (err instanceof ApiError && err.status === 402 && err.resetsAt) {
        const resetDate = new Date(err.resetsAt)
        const formattedReset = Number.isNaN(resetDate.getTime())
          ? err.resetsAt
          : resetDate.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
        msg = `${msg} Resets at ${formattedReset}.`
      }
      setWorkspaceError(msg)
      if (!isCurrentDraft || draftConvoToSave) {
        updateStore((prev) => ({
          ...prev,
          messages: [
            ...prev.messages,
            {
              message_uuid: crypto.randomUUID(),
              convo_uuid: activeConvoId,
              user_uuid: null,
              content: `Error: ${msg}`,
              type: 'ai',
              status: 'failed',
              mode: executionMode,
              model: effectiveModel,
              effort: selectedEffort,
              research_mode: researchMode,
              input_tokens: 0,
              output_tokens: 0,
              source_scope: [],
              citations: [],
              trace_steps: [],
              error: msg,
              created_at: new Date().toISOString(),
            },
          ],
        }))
      }
    } finally {
      const finishedConvoUuid = activeTurnRef.current?.convoUuid
      if (finishedConvoUuid) {
        updateStore((prev) => ({
          ...prev,
          conversations: prev.conversations.map((c) =>
            c.convo_uuid === finishedConvoUuid ? { ...c, has_active_turn: false } : c,
          ),
        }))
      }
      activeAbortControllerRef.current = null
      activeTurnRef.current = null
      sendingMessageRef.current = false
      setSendingMessage(false)
      setStoppingMessage(false)
      setPendingAiMessageId(null)
      setPendingTraceSteps([])
      setPendingStreamingText('')
    }
  }

  const handleRewindWorkspaceMessage = async (
    targetMessageUuid: string,
    opts?: { restoreToInput?: boolean },
  ): Promise<void> => {
    if (!project || !activeConvoUuid || activeConvoUuid === 'draft' || sendingMessage || rewindingChat) {
      return
    }
    const currentMsgs = store.messages.filter((m) => m.convo_uuid === activeConvoUuid)
    const targetIdx = currentMsgs.findIndex((m) => m.message_uuid === targetMessageUuid)
    if (targetIdx === -1) return
    const targetMsg = currentMsgs[targetIdx]

    setRewindingChat(true)
    setWorkspaceError(null)
    try {
      let deletedIds = currentMsgs.slice(targetIdx).map((m) => m.message_uuid)
      const token = getEffectiveIdToken(user?.idToken)
      if (token && !targetMsg.local_only && !targetMessageUuid.startsWith('local-')) {
        const res = await rewindConversationApi(token, project.project_uuid, activeConvoUuid, {
          message_uuid: targetMessageUuid,
          include_target: true,
        })
        if (res.deleted_message_uuids.length > 0) {
          deletedIds = Array.from(new Set([...deletedIds, ...res.deleted_message_uuids]))
        }
      }
      const deletedSet = new Set(deletedIds)
      setStore((prev) => {
        const nextMessages = prev.messages.filter(
          (m) => !(m.convo_uuid === activeConvoUuid && deletedSet.has(m.message_uuid)),
        )
        const remainingInConvo = nextMessages.filter((m) => m.convo_uuid === activeConvoUuid).length
        const next = {
          ...prev,
          messages: nextMessages,
          conversations: prev.conversations.map((c) =>
            c.convo_uuid === activeConvoUuid
              ? {
                  ...c,
                  message_count: remainingInConvo,
                  updated_at: new Date().toISOString(),
                }
              : c,
          ),
        }
        saveWorkspaceState(next)
        return next
      })
      if ((opts?.restoreToInput ?? true) && targetMsg.type === 'human' && targetMsg.content.trim()) {
        setPromptInput(targetMsg.content)
      }
    } catch (err) {
      setWorkspaceError(err instanceof Error ? err.message : 'Failed to rewind conversation.')
    } finally {
      setRewindingChat(false)
    }
  }

  const handleRetryWorkspaceTurn = async (
    humanMessageUuid: string | null,
    promptText: string,
  ): Promise<void> => {
    const clean = promptText.trim()
    if (!clean || !project || sendingMessage || rewindingChat) return
    setWorkspaceError(null)
    if (humanMessageUuid && activeConvoUuid && activeConvoUuid !== 'draft') {
      await handleRewindWorkspaceMessage(humanMessageUuid, { restoreToInput: false })
    }
    await handleSendMessage(clean)
  }

  // Open Source Passage Inspector at exact page & paragraph
  const handleOpenPassageInspector = async (opts: {
    docUuid: string
    filename: string
    targetPage?: number
    targetPara?: number
    targetChunkId?: string
    highlightExcerpt?: string
  }): Promise<void> => {
    if (!project) return
    setInspectedDocMeta(opts)
    setPassageInspectorOpen(true)
    setLoadingInspectedChunks(true)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to inspect document passages.')
      const chunks = await fetchDocumentChunksApi(token, project.project_uuid, opts.docUuid)
      setInspectedChunks(chunks)
    } catch (err) {
      setWorkspaceError(
        err instanceof Error ? err.message : 'Failed to load document passages.',
      )
      setInspectedChunks([])
    } finally {
      setLoadingInspectedChunks(false)
    }
  }

  const handleInspectGraphDocument = useCallback(
    (docUuid: string): void => {
      const targetDoc = projectDocuments.find((d) => d.doc_uuid === docUuid)
      void handleOpenPassageInspector({
        docUuid,
        filename: targetDoc?.filename || 'Source document',
      })
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [projectDocuments, project?.project_uuid, user?.idToken],
  )

  // Queue Project Artifact generation as a background task so the user can keep working uninterrupted
  const handleGenerateArtifact = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!project || generatingArtifact) return
    const cleanPrompt = artifactPromptDraft.trim()
    if (!cleanPrompt) return
    const chosenFormat = artifactFormatDraft
    setGeneratingArtifact(true)
    setArtifactBanner(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to generate document.')
      const queued = await enqueueArtifactGenerationApi(token, project.project_uuid, {
        prompt: cleanPrompt,
        format: chosenFormat,
        convo_uuid:
          !isDraftConvo && activeConversation && activeConversation.convo_uuid !== 'draft'
            ? activeConversation.convo_uuid
            : undefined,
        mode: executionMode,
        model: selectedModel,
        byokKey: executionMode === 'byok' ? getLlmByokKey() || null : null,
      })

      const optimisticJob: JobStatusRecord = {
        job_id: queued.job_id || crypto.randomUUID(),
        project_uuid: project.project_uuid,
        doc_uuid: null,
        type: 'artifact',
        status: queued.status === 'queued' ? 'queued' : 'running',
        stage: queued.status === 'queued' ? 'queued' : 'synthesizing',
        cancel_requested: false,
        attempts: 0,
        max_attempts: 3,
        error: null,
        payload: {
          title: queued.title,
          format: queued.preferred_format ?? queued.format ?? chosenFormat,
        },
        created_at: new Date().toISOString(),
        started_at: queued.status === 'queued' ? null : new Date().toISOString(),
        finished_at: null,
      }
      setActiveJobs((prev) => {
        const next = [
          optimisticJob,
          ...prev.filter((j) => j.job_id !== optimisticJob.job_id),
        ]
        prevArtifactJobCountRef.current = next.filter(
          (j) => j.type === 'artifact',
        ).length
        return next
      })

      setCreateArtifactDialogOpen(false)
      setArtifactPromptDraft('')
      setRightSidebarOpen(true)
      setRightSidebarTab('artifacts')
      setArtifactBanner({
        kind: 'ok',
        text: `Generating "${queued.title}" (.${chosenFormat}) in the background. You can keep chatting or switch tabs.`,
      })

      void fetchProjectJobsApi(token, project.project_uuid, true)
        .then((jobs) => {
          setActiveJobs(jobs)
          prevArtifactJobCountRef.current = jobs.filter(
            (j) => j.type === 'artifact',
          ).length
        })
        .catch(() => { })
    } catch (err) {
      setArtifactBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to start document generation.',
      })
    } finally {
      setGeneratingArtifact(false)
    }
  }

  const handlePreviewArtifact = async (artifactUuid: string): Promise<void> => {
    if (!project) return
    setArtifactPreviewOpen(true)
    setLoadingArtifactDetail(true)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to load artifact.')
      const detail = await fetchArtifactDetailApi(token, project.project_uuid, artifactUuid)
      setSelectedArtifactDetail(detail)
    } catch (err) {
      setArtifactBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to load artifact preview.',
      })
      setArtifactPreviewOpen(false)
    } finally {
      setLoadingArtifactDetail(false)
    }
  }

  const handleDownloadArtifact = async (
    artifactUuid: string,
    format: ArtifactExportFormat,
  ): Promise<void> => {
    if (!project) return
    const key = `${artifactUuid}:${format}`
    setExportingArtifactKey(key)
    setArtifactBanner(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to install artifact.')
      const { blob, filename } = await exportArtifactApi(
        token,
        project.project_uuid,
        artifactUuid,
        format,
      )
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      setArtifactBanner({
        kind: 'ok',
        text: `Installed ${filename} to your device.`,
      })
    } catch (err) {
      setArtifactBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to install artifact.',
      })
    } finally {
      setExportingArtifactKey(null)
    }
  }

  const handlePromoteArtifactToKb = async (artifact: ArtifactRecord): Promise<void> => {
    if (!project) return
    setPromotingArtifactId(artifact.artifact_uuid)
    setArtifactBanner(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to add artifact to knowledge base.')
      const docRecord = await addArtifactToKbApi(
        token,
        project.project_uuid,
        artifact.artifact_uuid,
      )
      const mappedDoc = mapApiDocumentToWorkspace(docRecord)
      updateStore((prev) => ({
        ...prev,
        documents: [
          mappedDoc,
          ...prev.documents.filter((d) => d.doc_uuid !== mappedDoc.doc_uuid),
        ],
      }))
      setGraphRefreshNonce((n) => n + 1)
      setArtifactBanner({
        kind: 'ok',
        text: `Added "${mappedDoc.filename}" to Project Knowledge Base.`,
      })
    } catch (err) {
      setArtifactBanner({
        kind: 'err',
        text:
          err instanceof Error
            ? err.message
            : 'Failed to add artifact to knowledge base.',
      })
    } finally {
      setPromotingArtifactId(null)
    }
  }

  const handleDeleteArtifact = async (artifactUuid: string): Promise<void> => {
    if (!project) return
    setArtifactBanner(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to delete artifact.')
      await deleteArtifactApi(token, project.project_uuid, artifactUuid)
      setProjectArtifacts((prev) =>
        prev.filter((a) => a.artifact_uuid !== artifactUuid),
      )
      if (selectedArtifactDetail?.artifact_uuid === artifactUuid) {
        setArtifactPreviewOpen(false)
        setSelectedArtifactDetail(null)
      }
      setArtifactBanner({
        kind: 'ok',
        text: 'Artifact removed from project.',
      })
    } catch (err) {
      setArtifactBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to delete artifact.',
      })
    }
  }

  const executePendingDelete = async (): Promise<void> => {
    if (!pendingDelete) return
    setConfirmingDelete(true)
    try {
      if (pendingDelete.kind === 'conversation') {
        await handleDeleteConversation(pendingDelete.id)
      } else if (pendingDelete.kind === 'document') {
        await handleDeleteDocument(pendingDelete.id)
      } else if (pendingDelete.kind === 'artifact') {
        await handleDeleteArtifact(pendingDelete.id)
      }
      setPendingDelete(null)
    } finally {
      setConfirmingDelete(false)
    }
  }

  // Context & chat-window estimate for `ai-elements/context` HoverCard
  const totalConvoTokens = useMemo(() => {
    return conversationMessages.reduce(
      (sum, m) => sum + (m.input_tokens || 0) + (m.output_tokens || 0),
      0,
    )
  }, [conversationMessages])
  const contextPercent = Math.min(
    100,
    Math.max(2, Math.round((totalConvoTokens / 128000) * 100)),
  )
  const maxConvoMessages = activeConversation?.max_messages || 200
  const convoMessageCount = Math.max(
    conversationMessages.length,
    activeConversation?.message_count || 0,
  )
  const compactedMsgCount = activeConversation?.compacted_message_count || 0
  const convoWindowPercent = Math.min(
    100,
    Math.round((convoMessageCount / maxConvoMessages) * 100),
  )
  const isConvoWindowFull =
    !isDraftConvo &&
    activeConversation?.convo_uuid !== 'draft' &&
    convoMessageCount >= maxConvoMessages

  if (!project) {
    if (workspaceLoading) {
      return (
        <div
          data-workspace-theme={store.theme}
          className="relative flex min-h-dvh flex-col items-center justify-center bg-background p-6 text-foreground"
        >
          <GraphLoader
            variant="bar"
            label="Loading project workspace"
            className="fixed inset-x-0 top-0 z-50"
          />
          <GraphLoader
            variant="stage"
            label="Opening project workspace…"
            sublabel="Hydrating sources, conversations, and knowledge graph"
          />
        </div>
      )
    }
    return (
      <div
        data-workspace-theme={store.theme}
        className="flex min-h-dvh flex-col items-center justify-center bg-background p-6 text-foreground"
      >
        <Empty className="max-w-md border border-border bg-card p-6 sm:p-8">
          <EmptyHeader>
            <EmptyTitle>Project workspace not found</EmptyTitle>
            <EmptyDescription>
              {workspaceError
                ? workspaceError
                : `No workspace matches UUID \`${projectId}\`. Return to your dashboard to select or create a workspace.`}
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Button onClick={() => navigate('/projects')}>
              <ArrowLeftIcon data-icon="inline-start" />
              Back to Workspaces
            </Button>
          </EmptyContent>
        </Empty>
      </div>
    )
  }

  const currentModelLabel =
    researchMode === 'deep_research'
      ? executionMode === 'byok'
        ? 'BYOK · All tiers'
        : (getResearchSuiteById(selectedResearchSuite)?.label ?? 'Deep Research')
      : (MODELS.find((m) => m.id === selectedModel)?.label ?? selectedModel)

  const auraPalette =
    store.theme === 'light'
      ? {
        color: '#6d28d9',
        midColor: '#0284c7',
        deepColor: '#4f46e5',
        bg: '#ffffff',
      }
      : {
        color: '#8b3dff',
        midColor: '#38bdf8',
        deepColor: '#2fd6ff',
        bg: '#111114',
      }

  const currentOrbStyle: AgentOrbStyle = store.agent_orb_style ?? 'sphere'

  const displayMessages: WorkspaceMessage[] =
    sendingMessage && pendingAiMessageId && activeConversation
      ? [
        ...conversationMessages,
        {
          message_uuid: pendingAiMessageId,
          convo_uuid: activeConversation.convo_uuid,
          user_uuid: null,
          type: 'ai',
          content: '',
          model: currentModelLabel,
          mode: executionMode,
          effort: selectedEffort,
          research_mode: researchMode,
          input_tokens: 0,
          output_tokens: 0,
          source_scope: includedDocuments.map((d) => d.doc_uuid),
          citations: [],
          trace_steps: [],
          status: 'streaming',
          created_at: activeConversation.updated_at,
        },
      ]
      : conversationMessages

  const isProjectHome = isDraftConvo && displayMessages.length === 0

  const isConversationWorking = (convoUuid: string): boolean =>
    (sendingMessage &&
      (activeTurnRef.current?.convoUuid === convoUuid ||
        activeConvoUuid === convoUuid)) ||
    Boolean(
      projectConversations.find((c) => c.convo_uuid === convoUuid)
        ?.has_active_turn,
    ) ||
    activeJobs.some(
      (j) =>
        (j.type === 'research' || j.type === 'artifact') &&
        j.payload?.convo_uuid === convoUuid,
    )

  const leftPanelToggleLabel =
    leftPaneMode === 'summary'
      ? isLeftPanelOpen
        ? 'Hide project brief panel'
        : 'Show project brief panel'
      : isLeftPanelOpen
        ? 'Hide conversations panel'
        : 'Show conversations panel'

  const leftPaneContent = (
    <WorkspaceLeftPane
      mode={leftPaneMode}
      onModeChange={setLeftPaneMode}
      isProjectHome={isProjectHome}
      onReturnToProjectHome={handleStartNewConversation}
      theme={store.theme}
      projectName={project.name}
      projectDescription={project.description}
      summaryMd={project.summary_md}
      summaryUpdatedAt={project.summary_updated_at}
      summaryStatus={project.summary_status ?? 'idle'}
      summaryError={project.summary_error}
      summarySourceCount={project.summary_source_count ?? 0}
      totalSourcesCount={projectDocuments.length}
      canRefreshSummary={project.role !== 'view'}
      refreshingSummary={refreshingSummary}
      onRefreshSummary={() => {
        void handleRefreshProjectSummary()
      }}
      onUploadSources={() => {
        setRightSidebarTab('sources')
        if (!isDesktopLayout) setMobileRightOpen(true)
        fileInputRef.current?.click()
      }}
      conversations={filteredConversations}
      activeConvoUuid={activeConversation?.convo_uuid ?? 'draft'}
      isDraftConvo={isDraftConvo}
      convoSearchQuery={convoSearchQuery}
      onConvoSearchQueryChange={setConvoSearchQuery}
      convoVisibilityFilter={convoVisibilityFilter}
      onConvoVisibilityFilterChange={setConvoVisibilityFilter}
      convoKindFilter={convoKindFilter}
      onConvoKindFilterChange={setConvoKindFilter}
      renamingConvoUuid={renamingSidebarConvoUuid}
      titleDraft={convoTitleDraft}
      onTitleDraftChange={setConvoTitleDraft}
      onStartRename={(convo) => {
        setConvoTitleDraft(convo.title)
        setRenamingSidebarConvoUuid(convo.convo_uuid)
      }}
      onSaveRename={(convoUuid) => {
        void handleSaveConvoTitle(convoUuid)
      }}
      onCancelRename={() => setRenamingSidebarConvoUuid(null)}
      onSelectConversation={handleSelectConversation}
      onChangeVisibility={(convo, visibility) => {
        void handleSetConversationVisibility(convo, visibility)
      }}
      onRequestDelete={(convo) =>
        setPendingDelete({
          kind: 'conversation',
          id: convo.convo_uuid,
          label: convo.title,
        })
      }
      isConversationWorking={isConversationWorking}
      onStartNewChat={handleStartNewConversation}
      onStartNewCanvas={() => {
        void handleStartNewCanvas()
      }}
    />
  )

  const rightPaneContent = (
    <WorkspaceRightPane
      projectUuid={project.project_uuid}
      maxDocs={project.max_docs}
      theme={store.theme}
      activeTab={rightSidebarTab}
      onTabChange={setRightSidebarTab}
      fileInputRef={fileInputRef}
      uploadingDoc={uploadingDoc}
      hasInFlightDocs={hasInFlightDocs}
      uploadBanner={uploadBanner}
      onDismissUploadBanner={() => setUploadBanner(null)}
      onUploadFiles={(files) => {
        void handleUploadFiles(files, false)
      }}
      projectDocuments={projectDocuments}
      inFlightProjectDocuments={inFlightProjectDocuments}
      includedDocuments={includedDocuments}
      excludedDocUuids={excludedDocUuids}
      onSelectAllSources={handleSelectAllSources}
      onClearAllSources={handleClearAllSources}
      onToggleSourceDocument={handleToggleSourceDocument}
      onInspectDocument={(doc) => {
        void handleOpenPassageInspector({
          docUuid: doc.doc_uuid,
          filename: doc.filename,
        })
      }}
      onRequestDeleteDocument={(doc) =>
        setPendingDelete({
          kind: 'document',
          id: doc.doc_uuid,
          label: doc.filename,
        })
      }
      activeJobs={activeJobs}
      cancellingJobId={cancellingJobId}
      onCancelBackgroundJob={(jobId) => {
        void handleCancelBackgroundJob(jobId)
      }}
      projectArtifacts={projectArtifacts}
      artifactBanner={artifactBanner}
      onDismissArtifactBanner={() => setArtifactBanner(null)}
      onOpenCreateArtifact={() => setCreateArtifactDialogOpen(true)}
      onPreviewArtifact={(artifactUuid) => {
        void handlePreviewArtifact(artifactUuid)
      }}
      onDownloadArtifact={(artifactUuid, format) => {
        void handleDownloadArtifact(artifactUuid, format)
      }}
      onPromoteArtifactToKb={(artifact) => {
        void handlePromoteArtifactToKb(artifact)
      }}
      onRequestDeleteArtifact={(artifact) =>
        setPendingDelete({
          kind: 'artifact',
          id: artifact.artifact_uuid,
          label: artifact.title,
        })
      }
      promotingArtifactId={promotingArtifactId}
      exportingArtifactKey={exportingArtifactKey}
      visitedResources={visitedResources}
      onInspectVisitedDocument={(res) => {
        if (!res.doc_uuid) return
        void handleOpenPassageInspector({
          docUuid: res.doc_uuid,
          filename: res.title,
          targetPage: res.page_start ?? undefined,
          targetPara: res.para_start ?? undefined,
          targetChunkId: res.id,
          highlightExcerpt: res.excerpt ?? undefined,
        })
      }}
    />
  )

  return (
    <div
      data-workspace-theme={store.theme}
      className="flex h-dvh w-full flex-col overflow-hidden bg-background text-foreground"
    >
      {/* Top Workspace Header Bar */}
      <header className="pt-safe relative flex min-h-13 shrink-0 items-center justify-between gap-2 border-b border-border/80 bg-card/95 px-2.5 sm:gap-3 sm:px-4">
        {(uploadingDoc || hasInFlightDocs || workspaceLoading) && (
          <GraphLoader
            variant="bar"
            label={
              uploadingDoc
                ? 'Uploading document'
                : hasInFlightDocs
                  ? 'Indexing documents'
                  : 'Syncing workspace'
            }
            className="absolute inset-x-0 bottom-0 z-30"
          />
        )}
        <div className="flex min-w-0 flex-1 items-center gap-1.5 sm:gap-2">
          {activeWorkspaceView === 'workspace' && (
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={handleToggleLeftPanel}
              aria-label={leftPanelToggleLabel}
              title={leftPanelToggleLabel}
              data-testid="kc-toggle-left-panel-btn"
            >
              {isLeftPanelOpen ? <PanelLeftCloseIcon /> : <PanelLeftOpenIcon />}
            </Button>
          )}

          <div className="flex min-w-0 flex-1 items-center gap-1.5">
            <Link
              to="/projects"
              className="flex shrink-0 items-center gap-1.5 text-muted-foreground transition-colors hover:text-foreground"
              title="Back to all workspaces"
              aria-label="Back to all workspaces"
            >
              <BrandGlyph size={20} />
              <span className="hidden text-sm font-medium xl:inline">Workspaces</span>
            </Link>

            <span className="hidden text-sm text-muted-foreground/60 select-none xl:inline">
              /
            </span>

            <input
              type="text"
              value={isEditingTitle ? workspaceTitleDraft : (project.name || '')}
              onFocus={() => {
                setWorkspaceTitleDraft(project.name)
                setIsEditingTitle(true)
              }}
              onChange={(e) => setWorkspaceTitleDraft(e.target.value)}
              onBlur={handleSaveWorkspaceTitle}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.currentTarget.blur()
                } else if (e.key === 'Escape') {
                  setWorkspaceTitleDraft(project.name)
                  setIsEditingTitle(false)
                  e.currentTarget.blur()
                }
              }}
              className="h-8 min-w-0 flex-1 truncate rounded border border-transparent bg-transparent px-1 text-sm font-semibold tracking-tight text-foreground transition-colors hover:border-border hover:bg-muted/30 focus:border-input focus:bg-background focus:outline-none focus:ring-1 focus:ring-ring sm:h-7 sm:flex-initial sm:field-sizing-content sm:max-w-xs sm:text-[15px] md:max-w-sm"
              title="Click to rename workspace"
              aria-label="Workspace Name"
            />
          </div>
        </div>

        {/* Center Workspace View Switcher: Workspace | Graph | Knowledge Base */}
        <WorkspaceModeNav
          projectId={project.project_uuid}
          activeView={activeWorkspaceView}
          sourcesCount={projectDocuments.length}
          graphNodesCount={graphStats?.totalNodes ?? null}
          onSelectWorkspaceView={handleSelectWorkspaceView}
        />

        {/* Right Header Controls: Project Vault, Manage Access Dialog, Workspace Settings Dialog, Theme Toggle, Sources Sidebar Toggle */}
        <div className="flex shrink-0 items-center justify-end gap-1.5 sm:gap-2 lg:flex-1">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setVaultDialogOpen(true)}
            title="Export or import compressed project state vault"
            data-testid="kc-open-vault-dialog-btn"
          >
            <DownloadIcon data-icon="inline-start" />
            <span className="hidden lg:inline">Vault</span>
          </Button>

          {project.role === 'view' && (
            <Badge
              variant="secondary"
              className="hidden items-center gap-1 px-2 py-0.5 text-xs font-medium text-foreground md:inline-flex"
            >
              Viewer · Read-only
            </Badge>
          )}

          {/* Manage Access / Collaborators Dialog (`invites` & `project_members`) */}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setCollabDialogOpen(true)}
            className="hidden md:inline-flex"
          >
            <UsersIcon data-icon="inline-start" />
            <span className="hidden lg:inline">Manage Access</span>
          </Button>
          <ManageAccessDialog
            open={collabDialogOpen}
            onOpenChange={setCollabDialogOpen}
            theme={store.theme}
            idToken={getEffectiveIdToken(user?.idToken) || null}
            projectId={project.project_uuid}
            projectName={project.name}
            fallbackRole={project.role}
            onAccessChanged={(accessData) => {
              updateStore((prev) => ({
                ...prev,
                projects: prev.projects.map((p) =>
                  p.project_uuid === project.project_uuid
                    ? {
                        ...p,
                        role: accessData.caller_role,
                        member_count: accessData.active_members_count,
                        pending_invite_count: accessData.pending_invites_count,
                        invites: accessData.invites.map((inv) => ({
                          invite_uuid: inv.invite_uuid,
                          project_uuid: inv.project_uuid,
                          email: inv.email,
                          role: inv.role,
                          invited_by: inv.invited_by,
                          expires_at:
                            inv.expires_at ||
                            new Date(Date.now() + 7 * 86400000).toISOString(),
                          accepted_at: inv.accepted_at,
                          created_at: inv.created_at || new Date().toISOString(),
                        })),
                      }
                    : p,
                ),
              }))
            }}
            onLeftProject={() => {
              updateStore((prev) => ({
                ...prev,
                projects: prev.projects.filter(
                  (p) => p.project_uuid !== project.project_uuid,
                ),
              }))
              navigate('/projects', { replace: true })
            }}
          />

          {/* Workspace Settings Dialog (Shared across Project Workspace & Discovery Canvas) */}
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-label="Workspace Settings"
            onClick={() => openSettingsDialog('general')}
            className="hidden md:inline-flex"
          >
            <SettingsIcon data-icon="inline-start" />
            <span className="hidden lg:inline">Settings</span>
          </Button>
          <WorkspaceSettingsDialog
            open={settingsDialogOpen}
            onOpenChange={setSettingsDialogOpen}
            tab={settingsTab}
            onTabChange={setSettingsTab}
            theme={store.theme}
            idToken={getEffectiveIdToken(user?.idToken) || null}
            projectId={project.project_uuid}
            projectName={project.name}
            projectDescription={project.description}
            projectMemory={project.memory || ''}
            projectMemoryEnabled={project.memory_enabled !== false}
            projectCapacity={{
              role: project.role,
              membersCount:
                (project.member_count ?? 1) +
                (project.pending_invite_count ?? project.invites.length),
              maxMembers: project.max_members,
              docsCount: projectDocuments.length,
              maxDocs: project.max_docs,
              conversationsCount: projectConversations.length,
              artifactsCount: projectArtifacts.length,
              dailyLlmCalls: project.daily_llm_calls,
              dailyUploads: project.daily_uploads,
            }}
            usageSummary={usageSummary}
            onUsageSummaryLoaded={setUsageSummary}
            executionMode={executionMode}
            onExecutionModeChange={setExecutionMode}
            onOpenManageAccess={() => setCollabDialogOpen(true)}
            onProjectDetailsSaved={(details) => {
              updateStore((prev) => ({
                ...prev,
                projects: prev.projects.map((proj) =>
                  proj.project_uuid === project.project_uuid
                    ? {
                        ...proj,
                        name: details.name,
                        description: details.description,
                        memory: details.memory,
                        memory_enabled: details.memory_enabled,
                      }
                    : proj,
                ),
              }))
            }}
            onDeletedProject={() => {
              const nextState = removeProjectFromState(store, project.project_uuid)
              setStore(nextState)
              saveWorkspaceState(nextState)
              navigate('/projects')
            }}
            onModelSetsUpdated={setModelSetOverrides}
            onKeysAndLimitsSaved={({ hasSerpKey }) => {
              setSavedSerpKeyPresent(hasSerpKey)
            }}
            onError={setWorkspaceError}
            appearanceSection={
              <div className="flex flex-col gap-4 border-t border-border pt-5">
                <div className="flex flex-col gap-0.5">
                  <h3 className="text-sm font-semibold text-foreground">Appearance</h3>
                  <p className="text-[13px] leading-relaxed text-foreground/75">
                    Customize workspace theme and the visual orb used for your assistant.
                  </p>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/25 px-3.5 py-3">
                  <div className="flex flex-col gap-0.5">
                    <span className="text-sm font-medium text-foreground">Color Theme</span>
                    <span className="text-xs text-foreground/75">
                      Currently using {store.theme === 'dark' ? 'Dark' : 'Light'} mode
                    </span>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={toggleTheme}
                    className="text-xs font-medium"
                  >
                    {store.theme === 'dark' ? (
                      <>
                        <SunIcon data-icon="inline-start" />
                        Switch to Light
                      </>
                    ) : (
                      <>
                        <MoonIcon data-icon="inline-start" />
                        Switch to Dark
                      </>
                    )}
                  </Button>
                </div>

                <div
                  className="grid grid-cols-1 gap-3 sm:grid-cols-2"
                  role="radiogroup"
                  aria-label="Agent Orb Style Selection"
                >
                  <button
                    type="button"
                    role="radio"
                    aria-checked={currentOrbStyle === 'sphere'}
                    onClick={() => handleSelectOrbStyle('sphere')}
                    className={cn(
                      'group relative flex flex-col items-start gap-3 rounded-xl border p-3.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      currentOrbStyle === 'sphere'
                        ? 'border-primary bg-primary/10 ring-1 ring-primary/40'
                        : 'border-border bg-muted/20 hover:border-foreground/30 hover:bg-muted/35',
                    )}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span
                          className={cn(
                            'flex size-4 items-center justify-center rounded-full border transition-colors',
                            currentOrbStyle === 'sphere'
                              ? 'border-primary bg-primary text-primary-foreground'
                              : 'border-foreground/40',
                          )}
                        >
                          {currentOrbStyle === 'sphere' && (
                            <span className="size-1.5 rounded-full bg-primary-foreground" />
                          )}
                        </span>
                        <span className="text-sm font-semibold text-foreground">
                          Celestial Sphere
                        </span>
                      </div>
                      {currentOrbStyle === 'sphere' && (
                        <Badge
                          variant="secondary"
                          className="px-2 py-0.5 text-xs font-medium text-primary"
                        >
                          Active
                        </Badge>
                      )}
                    </div>
                    <div className="relative mx-auto flex h-20 w-20 items-center justify-center">
                      <AuraBlob
                        variant="hero"
                        color={auraPalette.color}
                        midColor={auraPalette.midColor}
                        deepColor={auraPalette.deepColor}
                        backgroundColor="transparent"
                        cursorInteraction
                        className="size-full"
                      />
                    </div>
                    <p className="text-xs leading-relaxed text-foreground/75">
                      Soft glowing sphere.
                    </p>
                  </button>

                  <button
                    type="button"
                    role="radio"
                    aria-checked={currentOrbStyle === 'ring'}
                    onClick={() => handleSelectOrbStyle('ring')}
                    className={cn(
                      'group relative flex flex-col items-start gap-3 rounded-xl border p-3.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      currentOrbStyle === 'ring'
                        ? 'border-primary bg-primary/10 ring-1 ring-primary/40'
                        : 'border-border bg-muted/20 hover:border-foreground/30 hover:bg-muted/35',
                    )}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span
                          className={cn(
                            'flex size-4 items-center justify-center rounded-full border transition-colors',
                            currentOrbStyle === 'ring'
                              ? 'border-primary bg-primary text-primary-foreground'
                              : 'border-foreground/40',
                          )}
                        >
                          {currentOrbStyle === 'ring' && (
                            <span className="size-1.5 rounded-full bg-primary-foreground" />
                          )}
                        </span>
                        <span className="text-sm font-semibold text-foreground">Fluid Ring</span>
                      </div>
                      {currentOrbStyle === 'ring' && (
                        <Badge
                          variant="secondary"
                          className="px-2 py-0.5 text-xs font-medium text-primary"
                        >
                          Active
                        </Badge>
                      )}
                    </div>
                    <div className="relative mx-auto flex h-20 w-20 items-center justify-center">
                      <Orb
                        variant="hero"
                        colors={[
                          auraPalette.color,
                          auraPalette.midColor,
                          auraPalette.deepColor,
                        ]}
                        backgroundColor="transparent"
                        rotateOnHover
                        followCursor
                        intro={false}
                        className="size-full"
                      />
                    </div>
                    <p className="text-xs leading-relaxed text-foreground/75">
                      Rotating color ring.
                    </p>
                  </button>
                </div>
              </div>
            }
          />

          <InviteNotificationsPopover theme={store.theme} />

          <Button
            asChild
            variant="ghost"
            size="icon-sm"
            aria-label="Profile & Settings"
            title="Profile & Settings"
            data-testid="kc-workspace-profile-link"
          >
            <Link to="/profile">
              <UserIcon />
            </Link>
          </Button>

          {/* Dark / Light Surface Theme Toggle (desktop/tablet) */}
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={toggleTheme}
            aria-label={
              store.theme === 'dark'
                ? 'Switch workspace to light mode'
                : 'Switch workspace to dark mode'
            }
            title={
              store.theme === 'dark'
                ? 'Switch workspace to light mode'
                : 'Switch workspace to dark mode'
            }
            className="hidden md:inline-flex"
          >
            {store.theme === 'dark' ? <SunIcon /> : <MoonIcon />}
          </Button>

          {/* Mobile Overflow Actions Menu (< 768px) */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                className="md:hidden"
                aria-label="Workspace actions"
                title="Workspace actions"
                data-testid="kc-mobile-workspace-menu-btn"
              >
                <MoreVerticalIcon />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent
              data-workspace-theme={store.theme}
              align="end"
              className="w-56"
            >
              <DropdownMenuLabel className="font-mono text-[11px] text-muted-foreground">
                Workspace
              </DropdownMenuLabel>
              <DropdownMenuItem
                onSelect={() =>
                  navigate(`/projects/${project.project_uuid}/knowledge-base`)
                }
              >
                <DatabaseIcon className="mr-2 size-4" />
                <span>Knowledge Base ({projectDocuments.length})</span>
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setCollabDialogOpen(true)}>
                <UsersIcon className="mr-2 size-4" />
                <span>Manage Access</span>
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => openSettingsDialog('general')}>
                <SettingsIcon className="mr-2 size-4" />
                <span>Workspace Settings</span>
              </DropdownMenuItem>
              <DropdownMenuSeparator />
              <DropdownMenuItem
                onSelect={() => {
                  const nextTheme: 'dark' | 'light' =
                    store.theme === 'dark' ? 'light' : 'dark'
                  const next = { ...store, theme: nextTheme }
                  setStore(next)
                  saveWorkspaceState(next)
                  setAppTheme(nextTheme)
                }}
              >
                {store.theme === 'dark' ? (
                  <SunIcon className="mr-2 size-4" />
                ) : (
                  <MoonIcon className="mr-2 size-4" />
                )}
                <span>
                  {store.theme === 'dark'
                    ? 'Switch to Light Mode'
                    : 'Switch to Dark Mode'}
                </span>
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>

          {/* Toggle Right Sources & Upload Sidebar / Drawer */}
          {activeWorkspaceView === 'workspace' && (
            <Button
              type="button"
              variant={isRightPanelOpen ? 'secondary' : 'outline'}
              size="sm"
              onClick={handleToggleRightPanel}
              aria-label={
                isRightPanelOpen
                  ? 'Hide sources and artifacts sidebar'
                  : 'Show sources and artifacts sidebar'
              }
              title={
                isRightPanelOpen
                  ? 'Hide sources and artifacts sidebar'
                  : 'Show sources and artifacts sidebar'
              }
              className="gap-1.5 px-2 xl:size-8 xl:px-0"
              data-testid="kc-toggle-right-panel-btn"
            >
              {isRightPanelOpen ? (
                <PanelRightCloseIcon className="size-4" />
              ) : (
                <PanelRightOpenIcon className="size-4" />
              )}
              <span className="font-mono text-[11px] tabular-nums xl:hidden">
                {includedDocuments.length}
              </span>
            </Button>
          )}
        </div>
      </header>

      {workspaceError && (
        <div
          role="alert"
          className="flex shrink-0 items-center justify-between gap-3 border-b border-destructive/30 bg-destructive/10 px-4 py-2 text-xs text-destructive"
        >
          <span className="truncate">{workspaceError}</span>
          <div className="flex shrink-0 items-center gap-1.5">
            {project.role !== 'view' && !sendingMessage && lastSubmittedPromptRef.current && (
              <Button
                type="button"
                variant="outline"
                size="xs"
                disabled={rewindingChat}
                onClick={() => {
                  const lastHuman = [...displayMessages]
                    .reverse()
                    .find((m) => m.type === 'human')
                  void handleRetryWorkspaceTurn(
                    lastHuman?.message_uuid ?? null,
                    lastSubmittedPromptRef.current,
                  )
                }}
                data-testid="kc-workspace-error-retry-btn"
                className="h-6 gap-1 border-destructive/40 px-2 text-[11px] text-destructive hover:bg-background"
              >
                <RefreshCwIcon className="size-3" aria-hidden="true" />
                <span>Retry</span>
              </Button>
            )}
            <button
              type="button"
              onClick={() => setWorkspaceError(null)}
              className="shrink-0 rounded p-0.5 hover:bg-destructive/15"
              aria-label="Dismiss error"
            >
              <XIcon className="size-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* 3-Pane Resizable Workspace Body (inline panels on xl+, slide-over Sheets below xl) */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {(() => {
          const centerMainContent = (
            <main
              id="main-content"
              tabIndex={-1}
              aria-label={
                isProjectHome
                  ? 'Project Overview and Chat'
                  : 'Workspace Agent Chat'
              }
              className="relative flex h-full min-h-0 min-w-0 flex-1 flex-col bg-background outline-none"
            >
              {isProjectHome ? (
                <WorkspaceProjectHub
                  project={project}
                  totalSourcesCount={projectDocuments.length}
                  inFlightDocsCount={inFlightProjectDocuments.length}
                  totalChatsCount={projectConversations.length}
                  graphStats={graphStats}
                  theme={store.theme}
                  composerFileInputRef={composerFileInputRef}
                  promptInput={promptInput}
                  onPromptInputChange={setPromptInput}
                  stagedAttachments={stagedAttachments}
                  onRemoveStagedAttachment={(id) =>
                    setStagedAttachments((prev) =>
                      prev.filter((item) => item.id !== id),
                    )
                  }
                  onUploadFiles={(files) => {
                    handlePromptChatAttachments(files)
                  }}
                  extractingAttachment={extractingTempAttachments}
                  onSendMessage={() => {
                    void handleSendMessage()
                  }}
                  onStopResponse={() => {
                    void handleStopResponse()
                  }}
                  sendingMessage={sendingMessage}
                  stoppingMessage={stoppingMessage}
                  includedDocsCount={includedDocuments.length}
                  dailyLlmCalls={project.daily_llm_calls}
                  selectedModel={selectedModel}
                  onSelectModel={handleSelectModel}
                  selectedEffort={selectedEffort}
                  onSelectEffort={setSelectedEffort}
                  researchMode={researchMode}
                  onChangeResearchMode={setResearchMode}
                  selectedResearchSuite={selectedResearchSuite}
                  onSelectResearchSuite={handleSelectResearchSuite}
                  modelSetOverrides={modelSetOverrides}
                  deepResearchWebEnabled={deepResearchWebEnabled}
                  onToggleDeepResearchWeb={setDeepResearchWebEnabled}
                  executionMode={executionMode}
                  onChangeExecutionMode={setExecutionMode}
                  webSearchConfigured={webSearchConfigured}
                  onOpenKeysSettings={() => openSettingsDialog('keys')}
                  isConvoWindowFull={isConvoWindowFull}
                  convoMessageCount={convoMessageCount}
                  maxConvoMessages={maxConvoMessages}
                  contextPercent={contextPercent}
                  convoWindowPercent={convoWindowPercent}
                  totalConvoTokens={totalConvoTokens}
                  compactedMsgCount={compactedMsgCount}
                  compactingConvo={compactingConvo}
                  onCompactConversation={() => {
                    void handleCompactConversation()
                  }}
                  onStartFreshChatWithMemory={() => {
                    void handleStartFreshChatWithMemory()
                  }}
                  conversations={filteredConversations}
                  activeConvoUuid={activeConversation?.convo_uuid ?? 'draft'}
                  isDraftConvo={isDraftConvo}
                  convoSearchQuery={convoSearchQuery}
                  onConvoSearchQueryChange={setConvoSearchQuery}
                  convoVisibilityFilter={convoVisibilityFilter}
                  onConvoVisibilityFilterChange={setConvoVisibilityFilter}
                  convoKindFilter={convoKindFilter}
                  onConvoKindFilterChange={setConvoKindFilter}
                  onStartNewCanvas={() => {
                    void handleStartNewCanvas()
                  }}
                  renamingConvoUuid={renamingSidebarConvoUuid}
                  titleDraft={convoTitleDraft}
                  onTitleDraftChange={setConvoTitleDraft}
                  onStartRename={(convo) => {
                    setConvoTitleDraft(convo.title)
                    setRenamingSidebarConvoUuid(convo.convo_uuid)
                  }}
                  onSaveRename={(convoUuid) => {
                    void handleSaveConvoTitle(convoUuid)
                  }}
                  onCancelRename={() => setRenamingSidebarConvoUuid(null)}
                  onSelectConversation={handleSelectConversation}
                  onChangeVisibility={(convo, visibility) => {
                    void handleSetConversationVisibility(convo, visibility)
                  }}
                  onRequestDelete={(convo) =>
                    setPendingDelete({
                      kind: 'conversation',
                      id: convo.convo_uuid,
                      label: convo.title,
                    })
                  }
                  isConversationWorking={isConversationWorking}
                />
              ) : (
                <>
                  {/* Active Chat Header with Back to Project Home */}
                  {activeConversation && (
                    <div className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-border/50 px-3 sm:px-5">
                      <div className="flex min-w-0 items-center gap-2">
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          onClick={handleStartNewConversation}
                          className="h-7 shrink-0 px-2 text-xs text-muted-foreground hover:text-foreground"
                          title="Back to Project overview"
                        >
                          <ArrowLeftIcon data-icon="inline-start" aria-hidden="true" />
                          <span>Project</span>
                        </Button>
                        <span
                          className="text-xs text-border select-none"
                          aria-hidden="true"
                        >
                          /
                        </span>
                        {isRenamingConvo ? (
                          <input
                            type="text"
                            value={convoTitleDraft}
                            onChange={(e) => setConvoTitleDraft(e.target.value)}
                            onBlur={() =>
                              handleSaveConvoTitle(activeConversation.convo_uuid)
                            }
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') {
                                handleSaveConvoTitle(activeConversation.convo_uuid)
                              } else if (e.key === 'Escape') {
                                setIsRenamingConvo(false)
                              }
                            }}
                            autoFocus
                            className="h-8 w-full max-w-xs rounded border border-border bg-card px-2 text-base font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-ring sm:h-7 sm:w-80 sm:text-sm"
                          />
                        ) : (
                          <h2
                            className="truncate text-sm font-semibold tracking-tight text-foreground sm:text-[15px]"
                            title={activeConversation.title}
                          >
                            {activeConversation.title}
                          </h2>
                        )}
                      </div>

                      <div className="flex items-center gap-1">
                        {/* Conversation Options Menu (...) */}
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-xs"
                              className="text-foreground/75 hover:text-foreground"
                              aria-label="Conversation options"
                              title="More options"
                            >
                              <MoreHorizontalIcon className="size-4" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent
                            data-workspace-theme={store.theme}
                            align="end"
                            className="w-52 font-sans"
                          >
                            <DropdownMenuSub>
                              <DropdownMenuSubTrigger className="text-sm">
                                {activeConversation.visibility === 'private' ? (
                                  <LockIcon className="size-3.5 text-foreground/80" />
                                ) : (
                                  <Share2Icon className="size-3.5 text-foreground/80" />
                                )}
                                <span className="flex-1">Visibility</span>
                                <span className="text-xs font-medium capitalize text-foreground/70">
                                  {activeConversation.visibility}
                                </span>
                              </DropdownMenuSubTrigger>
                              <DropdownMenuSubContent
                                data-workspace-theme={store.theme}
                                className="w-48 font-sans"
                              >
                                <DropdownMenuRadioGroup
                                  value={activeConversation.visibility}
                                  onValueChange={(val) =>
                                    void handleSetConversationVisibility(
                                      activeConversation,
                                      val as ConversationVisibility,
                                    )
                                  }
                                >
                                  <DropdownMenuRadioItem value="shared" className="text-sm">
                                    <UsersIcon className="size-3.5 text-foreground/80" />
                                    <span>Shared</span>
                                  </DropdownMenuRadioItem>
                                  <DropdownMenuRadioItem value="private" className="text-sm">
                                    <LockIcon className="size-3.5 text-foreground/80" />
                                    <span>Private</span>
                                  </DropdownMenuRadioItem>
                                </DropdownMenuRadioGroup>
                              </DropdownMenuSubContent>
                            </DropdownMenuSub>

                            <DropdownMenuItem
                              disabled={compactingConvo || convoMessageCount < 2}
                              onClick={() => void handleCompactConversation()}
                              className="text-sm"
                            >
                              <LayersIcon className="size-3.5" />
                              {compactingConvo ? 'Compacting...' : 'Compact chat'}
                            </DropdownMenuItem>
                            <DropdownMenuItem
                              onClick={() => {
                                setConvoTitleDraft(activeConversation.title)
                                setIsRenamingConvo(true)
                              }}
                              className="text-sm"
                            >
                              <PencilIcon className="size-3.5" />
                              Rename
                            </DropdownMenuItem>
                            <DropdownMenuSeparator />
                            <DropdownMenuItem
                              onClick={() =>
                                setPendingDelete({
                                  kind: 'conversation',
                                  id: activeConversation.convo_uuid,
                                  label: activeConversation.title,
                                })
                              }
                              className="text-sm text-destructive focus:text-destructive"
                            >
                              <Trash2Icon className="size-3.5" />
                              Delete
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                        {isDesktopLayout && (
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            className="text-foreground/75 hover:text-foreground"
                            aria-label="Collapse chat window"
                            title="Collapse chat window"
                            data-testid="kc-workspace-collapse-chat-btn"
                            onClick={() => {
                              centerPanelRef.current?.collapse()
                              setCenterChatOpen(false)
                            }}
                          >
                            <Minimize2Icon className="size-3.5" />
                          </Button>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Message Scroller Thread (`@shadcn/message-scroller`) */}
                  <MessageScrollerProvider autoScroll>
                    <MessageScroller className="flex-1">
                      <MessageScrollerViewport className="px-3 py-2 sm:px-6">
                        <MessageScrollerContent
                          className={cn(
                            'mx-auto w-full max-w-3xl gap-4',
                            displayMessages.length === 0 && 'h-full justify-center',
                          )}
                        >
                          {displayMessages.length === 0 ? (
                            <MessageScrollerItem className="flex w-full flex-1 flex-col items-center justify-center py-8 text-center">
                              <p className="text-sm text-muted-foreground">
                                Send a message below to continue this conversation.
                              </p>
                            </MessageScrollerItem>
                          ) : (
                            displayMessages.map((msg, msgIdx) => {
                              if (msg.type === 'human') {
                                const isOrphanLastHuman =
                                  msgIdx === displayMessages.length - 1 &&
                                  !sendingMessage &&
                                  project.role !== 'view'
                                const canRewindHuman =
                                  project.role !== 'view' &&
                                  !sendingMessage &&
                                  !rewindingChat &&
                                  activeConvoUuid !== 'draft'
                                return (
                                  <MessageScrollerItem
                                    key={msg.message_uuid}
                                    scrollAnchor
                                  >
                                    <Message align="end">
                                      <MessageContent>
                                        {msg.attachments && msg.attachments.length > 0 && (
                                          <AttachmentGroup className="justify-end">
                                            {msg.attachments.map((att) => (
                                              <Attachment key={att.id} size="sm">
                                                <AttachmentMedia>
                                                  <FileTextIcon />
                                                </AttachmentMedia>
                                                <AttachmentTitle>{att.name}</AttachmentTitle>
                                              </Attachment>
                                            ))}
                                          </AttachmentGroup>
                                        )}
                                        <Bubble align="end" variant="secondary">
                                          <BubbleContent>{msg.content}</BubbleContent>
                                        </Bubble>
                                        <div className="flex items-center justify-end gap-1.5 self-end">
                                          <span className="font-mono text-[10px] text-muted-foreground">
                                            Scoped to {msg.source_scope.length} source
                                            {msg.source_scope.length === 1 ? '' : 's'} · {msg.mode.toUpperCase()}
                                          </span>
                                          {msg.content.trim() && (
                                            <CopyButton
                                              value={msg.content}
                                              label="Copy"
                                              copiedLabel="Copied"
                                              showLabel
                                              ariaLabel="Copy prompt"
                                              data-testid="kc-copy-user-prompt-btn"
                                              className="h-6 px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
                                            />
                                          )}
                                          {isOrphanLastHuman && msg.content.trim() && (
                                            <Button
                                              type="button"
                                              variant="ghost"
                                              size="xs"
                                              disabled={rewindingChat}
                                              onClick={() =>
                                                void handleRetryWorkspaceTurn(
                                                  msg.message_uuid,
                                                  msg.content,
                                                )
                                              }
                                              data-testid={`kc-workspace-retry-human-${msg.message_uuid}`}
                                              className="h-6 gap-1 px-1.5 text-[11px] text-primary hover:text-primary"
                                            >
                                              <RefreshCwIcon className="size-3" aria-hidden="true" />
                                              <span>Retry</span>
                                            </Button>
                                          )}
                                          {canRewindHuman && (
                                            <Button
                                              type="button"
                                              variant="ghost"
                                              size="xs"
                                              disabled={rewindingChat}
                                              onClick={() =>
                                                setPendingRewind({
                                                  messageUuid: msg.message_uuid,
                                                  preview: msg.content.slice(0, 120),
                                                })
                                              }
                                              data-testid={`kc-workspace-rewind-${msg.message_uuid}`}
                                              title="Rewind chat back to this message"
                                              className="h-6 gap-1 px-1.5 text-[11px] text-muted-foreground hover:text-foreground"
                                            >
                                              <RotateCcwIcon className="size-3" aria-hidden="true" />
                                              <span>Rewind</span>
                                            </Button>
                                          )}
                                        </div>
                                      </MessageContent>
                                    </Message>
                                  </MessageScrollerItem>
                                )
                              }

                              const prevHumanMsg = (() => {
                                for (let j = msgIdx - 1; j >= 0; j -= 1) {
                                  if (displayMessages[j].type === 'human') return displayMessages[j]
                                }
                                return null
                              })()

                              const linkedResearchState = msg.research_run_uuid
                                ? researchRunsByUuid[msg.research_run_uuid]
                                : undefined
                              const isThinkingMsg = !linkedResearchState && msg.status === 'streaming'
                              const isResearchActivelyRunning = Boolean(
                                linkedResearchState &&
                                !isResearchRunTerminal(linkedResearchState.run.status) &&
                                !linkedResearchState.run.pending_interrupt,
                              )
                              const isTokenStreaming = msg.message_uuid === streamingMessageUuid

                              return (
                                <MessageScrollerItem key={msg.message_uuid}>
                                  <Message align="start">
                                    <MessageAvatar className="hidden self-start overflow-visible bg-transparent sm:flex">
                                      <AgentResponseOrbAvatar
                                        color={auraPalette.color}
                                        midColor={auraPalette.midColor}
                                        deepColor={auraPalette.deepColor}
                                        thinking={
                                          isThinkingMsg ||
                                          isResearchActivelyRunning ||
                                          isTokenStreaming
                                        }
                                        orbStyle={currentOrbStyle}
                                        originRectRef={orbOriginRectRef}
                                      />
                                    </MessageAvatar>

                                    <MessageContent className="min-w-0 flex-1 gap-3">
                                      <div className="flex items-center gap-2 sm:hidden">
                                        <div className="size-6 shrink-0">
                                          <AgentOrb
                                            styleType={currentOrbStyle}
                                            variant="avatar"
                                            thinking={
                                              isThinkingMsg ||
                                              isResearchActivelyRunning ||
                                              isTokenStreaming
                                            }
                                            color={auraPalette.color}
                                            midColor={auraPalette.midColor}
                                            deepColor={auraPalette.deepColor}
                                            backgroundColor="transparent"
                                            cursorInteraction={false}
                                            className="size-full"
                                          />
                                        </div>
                                        <span className="font-sans text-xs font-medium text-foreground/80">
                                          Rustin AI
                                        </span>
                                      </div>
                                      {isThinkingMsg ? (
                                        <>
                                          {pendingTraceSteps.length > 0 ? (
                                            <Trace>
                                              {pendingTraceSteps.map((step) => {
                                                const isGraphHint =
                                                  step.kind === 'graph_query' ||
                                                  step.title.toLowerCase().includes('graph')
                                                const StepIcon =
                                                  step.kind === 'rag_hybrid'
                                                    ? SearchCheckIcon
                                                    : isGraphHint
                                                      ? DatabaseIcon
                                                      : step.kind === 'web_search'
                                                        ? GlobeIcon
                                                        : CpuIcon
                                                if (step.status !== 'running' && step.output) {
                                                  return (
                                                    <TraceCollapsible key={step.id}>
                                                      <TraceCollapsibleTrigger>
                                                        <TraceLine status={step.status}>
                                                          <TraceIcon>
                                                            <StepIcon />
                                                          </TraceIcon>
                                                          <TraceTitle>{step.title}</TraceTitle>
                                                          {step.description && (
                                                            <TraceDescription>
                                                              {step.description}
                                                            </TraceDescription>
                                                          )}
                                                        </TraceLine>
                                                      </TraceCollapsibleTrigger>
                                                      <TraceCollapsibleContent>
                                                        <CodeBlock size="sm" className="my-1">
                                                          <CodeBlockHeader>
                                                            <CodeBlockTitle>
                                                              {isGraphHint
                                                                ? 'Knowledge Graph Lookup'
                                                                : step.kind === 'rag_hybrid'
                                                                  ? 'Document Passage Search'
                                                                  : step.kind === 'web_search'
                                                                    ? 'Web Search Lookup'
                                                                    : 'Reasoning Step'}
                                                            </CodeBlockTitle>
                                                          </CodeBlockHeader>
                                                          <CodeBlockContent wrap>
                                                            {step.output}
                                                          </CodeBlockContent>
                                                        </CodeBlock>
                                                      </TraceCollapsibleContent>
                                                    </TraceCollapsible>
                                                  )
                                                }
                                                return (
                                                  <TraceLine key={step.id} status={step.status}>
                                                    <TraceIcon>
                                                      {step.status === 'running' ? (
                                                        <Spinner className="size-3.5" />
                                                      ) : (
                                                        <StepIcon />
                                                      )}
                                                    </TraceIcon>
                                                    <TraceTitle>{step.title}</TraceTitle>
                                                    {step.description && (
                                                      <TraceDescription>{step.description}</TraceDescription>
                                                    )}
                                                  </TraceLine>
                                                )
                                              })}
                                            </Trace>
                                          ) : (
                                            <Trace>
                                              <TraceLine status="running">
                                                <TraceIcon>
                                                  <Spinner className="size-3.5" />
                                                </TraceIcon>
                                                <TraceTitle>Preparing retrieval &amp; tools...</TraceTitle>
                                              </TraceLine>
                                            </Trace>
                                          )}
                                          {pendingStreamingText && (
                                            <AgentMarkdown
                                              content={pendingStreamingText}
                                              allowMermaid={false}
                                            />
                                          )}
                                        </>
                                      ) : msg.research_run_uuid &&
                                        researchRunsByUuid[msg.research_run_uuid] ? (
                                        <DeepResearchPanel
                                          theme={store.theme}
                                          liveState={researchRunsByUuid[msg.research_run_uuid]}
                                          documents={projectDocuments}
                                          excludedDocUuids={excludedDocUuids}
                                          defaultByokModel={selectedModel}
                                          onRespond={handleRespondResearchRun}
                                          onSubmitKeys={handleSubmitResearchKeys}
                                          onStop={handleStopResearchRun}
                                          onRefreshRun={handleRefreshResearchRun}
                                          onInspectCitation={handleInspectResearchCitation}
                                          onExportReport={handleExportResearchReport}
                                        />
                                      ) : (
                                        <>
                                          {/* 1. Agent Activity Trace (`@shadcn/trace` + `@shadcn/code-block`) */}
                                          {msg.trace_steps && msg.trace_steps.length > 0 && (
                                            <Trace>
                                              {msg.trace_steps.map((step) => {
                                                const StepIcon =
                                                  step.kind === 'rag_hybrid'
                                                    ? SearchCheckIcon
                                                    : step.kind === 'graph_query'
                                                      ? DatabaseIcon
                                                      : step.kind === 'web_search'
                                                        ? GlobeIcon
                                                        : CpuIcon

                                                if (!step.output) {
                                                  return (
                                                    <TraceLine key={step.id} status={step.status}>
                                                      <TraceIcon>
                                                        <StepIcon />
                                                      </TraceIcon>
                                                      <TraceTitle>{step.title}</TraceTitle>
                                                      {step.description && (
                                                        <TraceDescription>
                                                          {step.description}
                                                        </TraceDescription>
                                                      )}
                                                    </TraceLine>
                                                  )
                                                }

                                                return (
                                                  <TraceCollapsible key={step.id}>
                                                    <TraceCollapsibleTrigger>
                                                      <TraceLine status={step.status}>
                                                        <TraceIcon>
                                                          <StepIcon />
                                                        </TraceIcon>
                                                        <TraceTitle>{step.title}</TraceTitle>
                                                        {step.description && (
                                                          <TraceDescription>
                                                            {step.description}
                                                          </TraceDescription>
                                                        )}
                                                      </TraceLine>
                                                    </TraceCollapsibleTrigger>
                                                    <TraceCollapsibleContent>
                                                      <CodeBlock size="sm" className="my-1">
                                                        <CodeBlockHeader>
                                                          <CodeBlockTitle>
                                                            {step.kind === 'graph_query'
                                                              ? 'Knowledge Graph Lookup'
                                                              : step.kind === 'rag_hybrid'
                                                                ? 'Document Passage Search'
                                                                : step.kind === 'web_search'
                                                                  ? 'Web Search Lookup'
                                                                  : 'Reasoning Step'}
                                                          </CodeBlockTitle>
                                                          <CodeBlockActions>
                                                            <CodeBlockCopyButton
                                                              value={step.output}
                                                            />
                                                          </CodeBlockActions>
                                                        </CodeBlockHeader>
                                                        <CodeBlockContent wrap>
                                                          {step.output}
                                                        </CodeBlockContent>
                                                      </CodeBlock>
                                                    </TraceCollapsibleContent>
                                                  </TraceCollapsible>
                                                )
                                              })}
                                            </Trace>
                                          )}

                                          {/* 2. Sources Used Collapsible (`ai-elements/sources` pattern) */}
                                          {msg.citations && msg.citations.length > 0 && (
                                            <Trace>
                                              <TraceCollapsible>
                                                <TraceCollapsibleTrigger>
                                                  <TraceLine>
                                                    <TraceIcon>
                                                      <BookOpenIcon />
                                                    </TraceIcon>
                                                    <TraceTitle>
                                                      Used {msg.citations.length} cited source
                                                      {msg.citations.length === 1 ? '' : 's'}
                                                    </TraceTitle>
                                                    <TraceDescription>
                                                      {msg.model} · {msg.effort} effort
                                                    </TraceDescription>
                                                  </TraceLine>
                                                </TraceCollapsibleTrigger>
                                                <TraceCollapsibleContent className="flex flex-col gap-1.5">
                                                  {msg.citations.map((cit) => {
                                                    const isCurrentlyExcluded =
                                                      cit.doc_uuid &&
                                                      excludedDocUuids.includes(cit.doc_uuid)
                                                    const kindBadge =
                                                      cit.source_kind === 'url' ? 'web' : 'document'
                                                    return (
                                                      <div
                                                        key={cit.citation_id}
                                                        className="flex flex-wrap items-center gap-2 text-xs"
                                                      >
                                                        <Badge
                                                          variant="secondary"
                                                          className="font-mono text-[10px] tabular-nums"
                                                        >
                                                          [{cit.rank}] {kindBadge}
                                                        </Badge>
                                                        {cit.doc_uuid ? (
                                                          <button
                                                            type="button"
                                                            onClick={() =>
                                                              void handleOpenPassageInspector({
                                                                docUuid: cit.doc_uuid!,
                                                                filename: cit.filename,
                                                                targetPage: cit.page_start,
                                                                targetPara: cit.para_start,
                                                                targetChunkId: cit.source_id,
                                                                highlightExcerpt: cit.excerpt,
                                                              })
                                                            }
                                                            className="font-medium text-foreground underline-offset-2 hover:text-primary hover:underline"
                                                          >
                                                            {cit.filename}
                                                          </button>
                                                        ) : (
                                                          <span className="font-medium text-foreground">
                                                            {cit.filename}
                                                          </span>
                                                        )}
                                                        <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                                                          ({cit.heading_path} · {cit.page_label})
                                                        </span>
                                                        {isCurrentlyExcluded && (
                                                          <Badge
                                                            variant="outline"
                                                            className="border-destructive/40 text-[10px] text-destructive"
                                                          >
                                                            Unticked now
                                                          </Badge>
                                                        )}
                                                      </div>
                                                    )
                                                  })}
                                                </TraceCollapsibleContent>
                                              </TraceCollapsible>
                                            </Trace>
                                          )}

                                          {/* 3. Formatted Answer Text */}
                                          {(msg.status === 'cancelled' || msg.status === 'failed') && (
                                            <div className="flex flex-wrap items-center gap-2">
                                              <Badge
                                                variant="outline"
                                                className={
                                                  msg.status === 'failed'
                                                    ? 'border-destructive/40 bg-destructive/10 font-mono text-[10px] uppercase text-destructive'
                                                    : 'border-amber-500/40 bg-amber-500/10 font-mono text-[10px] uppercase text-amber-700 dark:text-amber-300'
                                                }
                                              >
                                                {msg.status === 'failed' ? 'Failed' : 'Stopped'}
                                              </Badge>
                                              {project.role !== 'view' &&
                                                !sendingMessage &&
                                                prevHumanMsg?.content.trim() && (
                                                  <Button
                                                    type="button"
                                                    variant="outline"
                                                    size="xs"
                                                    disabled={rewindingChat}
                                                    onClick={() =>
                                                      void handleRetryWorkspaceTurn(
                                                        prevHumanMsg.message_uuid,
                                                        prevHumanMsg.content,
                                                      )
                                                    }
                                                    data-testid={`kc-workspace-retry-btn-${msg.message_uuid}`}
                                                    className="h-6 gap-1 px-2 text-[11px]"
                                                  >
                                                    <RefreshCwIcon className="size-3" aria-hidden="true" />
                                                    <span>Retry response</span>
                                                  </Button>
                                                )}
                                            </div>
                                          )}
                                          <AgentMarkdown
                                            content={msg.content || msg.error || ''}
                                            animateTokens={isTokenStreaming}
                                            allowMermaid={false}
                                            onStreamComplete={() =>
                                              setStreamingMessageUuid((curr) =>
                                                curr === msg.message_uuid ? null : curr,
                                              )
                                            }
                                          />

                                          {/* 4. Inline Citations (`ai-elements/inline-citation` HoverCard pattern) */}
                                          {!isTokenStreaming && msg.citations && msg.citations.length > 0 && (
                                            <div className="flex flex-wrap items-center gap-1.5 pt-1">
                                              {msg.citations.map((cit) => {
                                                const isCurrentlyExcluded =
                                                  cit.doc_uuid &&
                                                  excludedDocUuids.includes(cit.doc_uuid)

                                                return (
                                                  <HoverCard
                                                    key={cit.citation_id}
                                                    openDelay={150}
                                                    closeDelay={100}
                                                  >
                                                    <HoverCardTrigger asChild>
                                                      <Button
                                                        type="button"
                                                        variant="secondary"
                                                        size="xs"
                                                        onClick={() => {
                                                          if (cit.doc_uuid) {
                                                            void handleOpenPassageInspector({
                                                              docUuid: cit.doc_uuid,
                                                              filename: cit.filename,
                                                              targetPage: cit.page_start,
                                                              targetPara: cit.para_start,
                                                              targetChunkId: cit.source_id,
                                                              highlightExcerpt: cit.excerpt,
                                                            })
                                                          } else if (
                                                            cit.source_kind === 'url' &&
                                                            cit.source_id.startsWith('http')
                                                          ) {
                                                            window.open(
                                                              cit.source_id,
                                                              '_blank',
                                                              'noopener,noreferrer',
                                                            )
                                                          }
                                                        }}
                                                        className="font-mono text-[11px] tabular-nums"
                                                        title={
                                                          cit.doc_uuid
                                                            ? `Inspect ${cit.filename} at ${cit.page_label}`
                                                            : cit.filename
                                                        }
                                                      >
                                                        [{cit.rank}] {cit.filename} · {cit.page_label}
                                                      </Button>
                                                    </HoverCardTrigger>
                                                    <HoverCardContent
                                                      data-workspace-theme={store.theme}
                                                      align="start"
                                                      className="flex w-80 flex-col gap-2 text-xs"
                                                    >
                                                      <div className="flex items-center justify-between gap-2">
                                                        <span className="truncate font-semibold text-foreground">
                                                          {cit.filename}
                                                        </span>
                                                        <Badge
                                                          variant="outline"
                                                          className="font-mono text-[10px] tabular-nums"
                                                        >
                                                          {cit.page_label}
                                                        </Badge>
                                                      </div>
                                                      <div className="font-mono text-[11px] text-muted-foreground">
                                                        {cit.heading_path}
                                                      </div>
                                                      <blockquote className="border-l-2 border-primary/50 pl-2.5 italic text-muted-foreground">
                                                        &ldquo;{cit.excerpt}&rdquo;
                                                      </blockquote>
                                                      {cit.doc_uuid && (
                                                        <Button
                                                          type="button"
                                                          variant="outline"
                                                          size="xs"
                                                          onClick={() =>
                                                            void handleOpenPassageInspector({
                                                              docUuid: cit.doc_uuid!,
                                                              filename: cit.filename,
                                                              targetPage: cit.page_start,
                                                              targetPara: cit.para_start,
                                                              targetChunkId: cit.source_id,
                                                              highlightExcerpt: cit.excerpt,
                                                            })
                                                          }
                                                          className="mt-0.5 w-full justify-center font-mono text-[11px]"
                                                        >
                                                          <BookOpenIcon data-icon="inline-start" />
                                                          Inspect passage ({cit.page_label})
                                                        </Button>
                                                      )}
                                                      {isCurrentlyExcluded && (
                                                        <p className="font-mono text-[11px] text-destructive">
                                                          Note: This source is currently unticked in the right sidebar.
                                                        </p>
                                                      )}
                                                    </HoverCardContent>
                                                  </HoverCard>
                                                )
                                              })}
                                              <Button
                                                type="button"
                                                variant="ghost"
                                                size="xs"
                                                onClick={handleOpenReferredPane}
                                                data-testid="kc-open-referred-from-citations"
                                                className="h-6 px-2 text-[11px] font-medium text-primary"
                                              >
                                                View all in Referred pane
                                              </Button>
                                            </div>
                                          )}

                                          {/* 5. Copy + PDF/DOCX export, only for answers saved on the server */}
                                          {!isTokenStreaming &&
                                            msg.status === 'answered' &&
                                            !msg.local_only &&
                                            msg.convo_uuid !== 'draft' &&
                                            project && (
                                              <MessageActions
                                                content={msg.content}
                                                getToken={() => getEffectiveIdToken(user?.idToken)}
                                                projectUuid={project.project_uuid}
                                                convoUuid={msg.convo_uuid}
                                                messageUuid={msg.message_uuid}
                                                theme={store.theme}
                                                onError={setWorkspaceError}
                                              />
                                            )}
                                        </>
                                      )}
                                    </MessageContent>
                                  </Message>
                                </MessageScrollerItem>
                              )
                            })
                          )}
                        </MessageScrollerContent>
                      </MessageScrollerViewport>
                      <MessageScrollerButton />
                    </MessageScroller>
                  </MessageScrollerProvider>

                  {/* Bottom Prompt Composer (hidden for Read-Only Viewers) */}
                  {project.role === 'view' ? (
                    <div
                      role="status"
                      className="mx-auto mb-3 w-full max-w-3xl rounded-xl border border-border bg-muted/30 px-4 py-3 text-center text-xs text-foreground/80"
                    >
                      You have <strong className="font-semibold text-foreground">Viewer (read-only)</strong> access to this workspace. You can read conversations, inspect sources &amp; graph, and export files. Ask the workspace Owner for Editor access to send messages or upload documents.
                    </div>
                  ) : (
                  <ChatComposer
                    variant="docked"
                    theme={store.theme}
                    composerFileInputRef={composerFileInputRef}
                    promptInput={promptInput}
                    onPromptInputChange={setPromptInput}
                    stagedAttachments={stagedAttachments}
                    onRemoveStagedAttachment={(id) =>
                      setStagedAttachments((prev) => prev.filter((item) => item.id !== id))
                    }
                    onUploadFiles={(files) => {
                      handlePromptChatAttachments(files)
                    }}
                    extractingAttachment={extractingTempAttachments}
                    onSendMessage={() => {
                      void handleSendMessage()
                    }}
                    onStopResponse={() => {
                      void handleStopResponse()
                    }}
                    sendingMessage={sendingMessage}
                    stoppingMessage={stoppingMessage}
                    includedDocsCount={includedDocuments.length}
                    totalDocsCount={projectDocuments.length}
                    dailyLlmCalls={project.daily_llm_calls}
                    selectedModel={selectedModel}
                    onSelectModel={handleSelectModel}
                    selectedEffort={selectedEffort}
                    onSelectEffort={setSelectedEffort}
                    researchMode={researchMode}
                    onChangeResearchMode={setResearchMode}
                    selectedResearchSuite={selectedResearchSuite}
                    onSelectResearchSuite={handleSelectResearchSuite}
                    modelSetOverrides={modelSetOverrides}
                    deepResearchWebEnabled={deepResearchWebEnabled}
                    onToggleDeepResearchWeb={setDeepResearchWebEnabled}
                    executionMode={executionMode}
                    onChangeExecutionMode={setExecutionMode}
                    webSearchConfigured={webSearchConfigured}
                    onOpenKeysSettings={() => openSettingsDialog('keys')}
                    isConvoWindowFull={isConvoWindowFull}
                    convoMessageCount={convoMessageCount}
                    maxConvoMessages={maxConvoMessages}
                    contextPercent={contextPercent}
                    convoWindowPercent={convoWindowPercent}
                    totalConvoTokens={totalConvoTokens}
                    compactedMsgCount={compactedMsgCount}
                    compactingConvo={compactingConvo}
                    canCompactConvo={
                      !isDraftConvo && activeConversation?.convo_uuid !== 'draft'
                    }
                    onCompactConversation={() => {
                      void handleCompactConversation()
                    }}
                    onStartFreshChatWithMemory={() => {
                      void handleStartFreshChatWithMemory()
                    }}
                  />
                  )}
                </>
              )}
            </main>
          )

          if (activeWorkspaceView === 'graph') {
            return (
              <main
                id="main-content"
                tabIndex={-1}
                aria-label="Project Knowledge Graph"
                data-testid="kc-workspace-graph-view"
                className="flex min-h-0 flex-1 flex-col overflow-y-auto bg-background p-4 outline-none sm:p-6"
              >
                <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col">
                  <Suspense
                    fallback={
                      <div className="flex flex-1 flex-col gap-3">
                        <Skeleton className="h-10 w-full rounded-lg" />
                        <Skeleton className="min-h-[460px] flex-1 rounded-xl" />
                      </div>
                    }
                  >
                    <LazyKnowledgeGraphSection
                      variant="standalone"
                      projectId={project.project_uuid}
                      idToken={user?.idToken}
                      theme={store.theme}
                      refreshNonce={graphRefreshNonce}
                      expanded
                      onExpandedChange={() => { }}
                      onInspectDocument={handleInspectGraphDocument}
                      onStatsChange={setGraphStats}
                    />
                  </Suspense>
                </div>
              </main>
            )
          }

          if (isDesktopLayout) {
            return (
              <ResizablePanelGroup
                key={project.project_uuid}
                orientation="horizontal"
                defaultLayout={{
                  left: savedPaneLayout[0],
                  center: savedPaneLayout[1],
                  right: savedPaneLayout[2],
                }}
                onLayoutChanged={(layout, meta) => {
                  if (
                    meta.isUserInteraction &&
                    typeof layout.left === 'number' &&
                    typeof layout.center === 'number' &&
                    typeof layout.right === 'number' &&
                    layout.left > 0 &&
                    layout.right > 0
                  ) {
                    saveWorkspacePaneLayout(paneLayoutStorageKey, [
                      layout.left,
                      layout.center,
                      layout.right,
                    ])
                  }
                }}
                className="min-h-0 flex-1"
              >
                <ResizablePanel
                  id="left"
                  panelRef={leftPanelRef}
                  collapsible
                  collapsedSize="0%"
                  minSize="20%"
                  maxSize="48%"
                  onResize={(panelSize) => {
                    const open = panelSize.asPercentage > 0.5
                    setLeftSidebarOpen((prev) => (prev === open ? prev : open))
                  }}
                  className="flex min-h-0 flex-col overflow-hidden"
                >
                  <aside
                    aria-label={
                      leftPaneMode === 'summary'
                        ? 'Project Brief'
                        : 'Project Conversations'
                    }
                    className="flex h-full min-h-0 w-full flex-col overflow-hidden"
                  >
                    {leftPaneContent}
                  </aside>
                </ResizablePanel>

                <ResizableHandle
                  withHandle={leftSidebarOpen}
                  aria-label="Resize left panel"
                  className={cn(!leftSidebarOpen && 'w-0 overflow-hidden border-0')}
                />

                <ResizablePanel
                  id="center"
                  panelRef={centerPanelRef}
                  collapsible
                  collapsedSize="0%"
                  minSize="32%"
                  onResize={(panelSize) => {
                    const open = panelSize.asPercentage > 0.5
                    setCenterChatOpen((prev) => (prev === open ? prev : open))
                  }}
                  className="flex min-h-0 min-w-0 flex-col overflow-hidden"
                >
                  {centerMainContent}
                </ResizablePanel>

                {!centerChatOpen && (
                  <div className="flex shrink-0 flex-col items-center justify-center border-x border-border/60 bg-card/60 px-1.5">
                    <Button
                      type="button"
                      variant="ghost"
                      size="xs"
                      onClick={() => {
                        centerPanelRef.current?.expand()
                        setCenterChatOpen(true)
                      }}
                      data-testid="kc-workspace-expand-chat-btn"
                      aria-label="Show chat window"
                      title="Show chat window"
                      className="flex h-auto flex-col gap-1.5 px-1.5 py-3 text-muted-foreground hover:text-foreground"
                    >
                      <MessageSquareIcon className="size-4" />
                      <span className="text-[11px] font-medium [writing-mode:vertical-rl]">
                        Chat
                      </span>
                    </Button>
                  </div>
                )}

                <ResizableHandle
                  withHandle={rightSidebarOpen}
                  aria-label="Resize right panel"
                  className={cn(!rightSidebarOpen && 'w-0 overflow-hidden border-0')}
                />

                <ResizablePanel
                  id="right"
                  panelRef={rightPanelRef}
                  collapsible
                  collapsedSize="0%"
                  minSize="20%"
                  maxSize="42%"
                  onResize={(panelSize) => {
                    const open = panelSize.asPercentage > 0.5
                    setRightSidebarOpen((prev) => (prev === open ? prev : open))
                  }}
                  className="flex min-h-0 flex-col overflow-hidden"
                >
                  <aside
                    aria-label="Project Sources and Artifacts"
                    className="flex h-full min-h-0 w-full flex-col overflow-hidden"
                  >
                    {rightPaneContent}
                  </aside>
                </ResizablePanel>
              </ResizablePanelGroup>
            )
          }

          return (
            <>
              <Sheet open={mobileLeftOpen} onOpenChange={setMobileLeftOpen}>
                <SheetContent
                  side="left"
                  data-workspace-theme={store.theme}
                  className="flex w-[min(22rem,92dvw)] max-w-[92dvw] flex-col gap-0 border-border bg-sidebar p-0 text-sidebar-foreground"
                >
                  <SheetTitle className="sr-only">
                    {leftPaneMode === 'summary'
                      ? 'Project Brief'
                      : 'Project Conversations'}
                  </SheetTitle>
                  <div className="pb-safe flex min-h-0 flex-1 flex-col pt-10">
                    {leftPaneContent}
                  </div>
                </SheetContent>
              </Sheet>

              {centerMainContent}

              <Sheet open={mobileRightOpen} onOpenChange={setMobileRightOpen}>
                <SheetContent
                  side="right"
                  data-workspace-theme={store.theme}
                  className="flex w-[min(22rem,92dvw)] max-w-[92dvw] flex-col gap-0 border-border bg-sidebar p-0 text-sidebar-foreground"
                >
                  <SheetTitle className="sr-only">
                    Project Sources and Artifacts
                  </SheetTitle>
                  <div className="pb-safe flex min-h-0 flex-1 flex-col pt-10">
                    {rightPaneContent}
                  </div>
                </SheetContent>
              </Sheet>
            </>
          )
        })()}
      </div>

      {/* DIALOG 1: Streamlined Generate Artifact (Prompt + Output Format only) */}
      <Dialog
        open={createArtifactDialogOpen}
        onOpenChange={setCreateArtifactDialogOpen}
      >
        <DialogContent
          data-workspace-theme={store.theme}
          className="max-h-[90dvh] w-[calc(100vw-1.5rem)] overflow-y-auto border-border bg-card font-sans text-foreground sm:max-w-lg"
        >
          <DialogHeader className="gap-1.5">
            <DialogTitle className="text-lg font-semibold tracking-tight text-foreground">
              Generate artifact
            </DialogTitle>
            <DialogDescription className="text-sm leading-relaxed text-foreground/80">
              Describe the document you want to generate and pick a file format. It runs in the background so you can keep chatting or browsing while it builds.
            </DialogDescription>
          </DialogHeader>

          <form onSubmit={handleGenerateArtifact} className="flex flex-col gap-5">
            <FieldGroup className="gap-4">
              <Field className="gap-2">
                <FieldLabel
                  htmlFor="artifact-prompt-input"
                  className="text-sm font-medium text-foreground"
                >
                  What should be generated?
                </FieldLabel>
                <Textarea
                  id="artifact-prompt-input"
                  required
                  rows={4}
                  placeholder="e.g., Write an executive summary of the architecture decisions, key risks, and next steps from the uploaded documents..."
                  value={artifactPromptDraft}
                  onChange={(e) => setArtifactPromptDraft(e.target.value)}
                  className="text-sm text-foreground placeholder:text-foreground/50"
                />
              </Field>

              <Field className="gap-2">
                <FieldLabel className="text-sm font-medium text-foreground">
                  Output Format
                </FieldLabel>
                <div
                  role="radiogroup"
                  aria-label="Output format"
                  className="grid grid-cols-2 gap-2.5 sm:grid-cols-4"
                >
                  {(
                    [
                      { id: 'txt', label: '.TXT', desc: 'Plain text' },
                      { id: 'md', label: '.MD', desc: 'Markdown' },
                      { id: 'pdf', label: '.PDF', desc: 'PDF document' },
                      { id: 'docx', label: '.DOCX', desc: 'Word doc' },
                    ] as const
                  ).map((fmt) => {
                    const isSelected = artifactFormatDraft === fmt.id
                    return (
                      <button
                        key={fmt.id}
                        type="button"
                        role="radio"
                        aria-checked={isSelected}
                        data-testid={`kc-artifact-format-${fmt.id}`}
                        onClick={() => setArtifactFormatDraft(fmt.id)}
                        className={cn(
                          'flex flex-col items-center justify-center gap-0.5 rounded-lg border px-3 py-2.5 text-center transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                          isSelected
                            ? 'border-primary bg-primary/10 text-foreground ring-1 ring-primary/40'
                            : 'border-border bg-muted/20 text-foreground/80 hover:border-foreground/30 hover:bg-muted/40',
                        )}
                      >
                        <span className="text-sm font-semibold text-foreground">
                          {fmt.label}
                        </span>
                        <span className="text-xs text-foreground/70">
                          {fmt.desc}
                        </span>
                      </button>
                    )
                  })}
                </div>
              </Field>
            </FieldGroup>

            <DialogFooter className="gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setCreateArtifactDialogOpen(false)}
                className="text-sm font-medium"
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={generatingArtifact || !artifactPromptDraft.trim()}
                className="text-sm font-medium"
              >
                {generatingArtifact ? (
                  <>
                    <Spinner className="size-3.5" />
                    Starting...
                  </>
                ) : (
                  <>
                    <SparklesIcon data-icon="inline-start" />
                    Generate .{artifactFormatDraft.toUpperCase()}
                  </>
                )}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* DIALOG 2: Artifact Preview, Install & Add to Knowledge Base */}
      <Dialog open={artifactPreviewOpen} onOpenChange={setArtifactPreviewOpen}>
        <DialogContent
          data-workspace-theme={store.theme}
          className="flex max-h-[90dvh] w-[calc(100vw-1rem)] flex-col border-border bg-card font-sans text-foreground sm:max-w-3xl"
        >
          <DialogHeader className="gap-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2 pr-6">
              <DialogTitle className="text-lg font-semibold text-foreground">
                {selectedArtifactDetail?.title || 'Artifact Preview'}
              </DialogTitle>
              {selectedArtifactDetail && (
                <div className="flex items-center gap-1.5">
                  <Badge variant="secondary" className="px-2 py-0.5 text-xs font-medium uppercase">
                    .{(selectedArtifactDetail.preferred_format || selectedArtifactDetail.format || 'md').toUpperCase()}
                  </Badge>
                  <Badge variant="outline" className="px-2 py-0.5 text-xs font-medium tabular-nums">
                    v{selectedArtifactDetail.current_version}
                  </Badge>
                </div>
              )}
            </div>
            <DialogDescription className="text-sm text-foreground/80">
              Download this document as Plain Text, Markdown, PDF, or Word DOCX, or add it to the project Knowledge Base.
            </DialogDescription>
            {selectedArtifactDetail?.updated_at && (
              <LastUpdatedBadge date={selectedArtifactDetail.updated_at} />
            )}
          </DialogHeader>

          <div className="min-h-0 flex-1 overflow-y-auto rounded-lg border border-border bg-card/50 p-4">
            {loadingArtifactDetail ? (
              <div className="flex flex-col gap-3 py-6">
                <GraphLoader variant="inline" label="Loading artifact content…" />
                <Skeleton className="h-4 w-2/3" />
                <Skeleton className="h-24 w-full rounded-lg" />
                <Skeleton className="h-4 w-1/2" />
              </div>
            ) : selectedArtifactDetail &&
              selectedArtifactDetail.versions &&
              selectedArtifactDetail.versions.length > 0 ? (
              <AgentMarkdown
                content={
                  selectedArtifactDetail.versions[
                    selectedArtifactDetail.versions.length - 1
                  ].content
                }
              />
            ) : (
              <p className="text-sm text-foreground/75">
                No content available for this artifact.
              </p>
            )}
          </div>

          <DialogFooter className="flex flex-wrap items-center justify-between gap-2 sm:justify-between">
            {selectedArtifactDetail && (
              <div className="flex flex-wrap items-center gap-1.5">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    void handleDownloadArtifact(
                      selectedArtifactDetail.artifact_uuid,
                      'txt',
                    )
                  }
                >
                  <DownloadIcon data-icon="inline-start" />
                  Install .TXT
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    void handleDownloadArtifact(
                      selectedArtifactDetail.artifact_uuid,
                      'md',
                    )
                  }
                >
                  <DownloadIcon data-icon="inline-start" />
                  Install .MD
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    void handleDownloadArtifact(
                      selectedArtifactDetail.artifact_uuid,
                      'pdf',
                    )
                  }
                >
                  <DownloadIcon data-icon="inline-start" />
                  Install .PDF
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    void handleDownloadArtifact(
                      selectedArtifactDetail.artifact_uuid,
                      'docx',
                    )
                  }
                >
                  <DownloadIcon data-icon="inline-start" />
                  Install .DOCX
                </Button>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  disabled={
                    promotingArtifactId === selectedArtifactDetail.artifact_uuid
                  }
                  onClick={() =>
                    void handlePromoteArtifactToKb(selectedArtifactDetail)
                  }
                >
                  <DatabaseIcon data-icon="inline-start" />
                  Add to Knowledge Base
                </Button>
              </div>
            )}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setArtifactPreviewOpen(false)}
            >
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* DIALOG 3: Source Passage Inspector (Exact Page & Paragraph Verification) */}
      <Dialog open={passageInspectorOpen} onOpenChange={setPassageInspectorOpen}>
        <DialogContent
          data-workspace-theme={store.theme}
          className="flex max-h-[90dvh] w-[calc(100vw-1rem)] flex-col sm:max-w-3xl"
        >
          <DialogHeader>
            <DialogTitle className="flex flex-wrap items-center gap-2 text-base font-semibold text-foreground">
              <BookOpenIcon className="size-4 text-primary" />
              <span className="truncate">
                {inspectedDocMeta?.filename || 'Source Document Passages'}
              </span>
              {inspectedDocMeta?.targetPage && (
                <Badge
                  variant="secondary"
                  className="font-mono text-[11px] tabular-nums"
                >
                  p. {inspectedDocMeta.targetPage}
                  {inspectedDocMeta.targetPara
                    ? `, ¶ ${inspectedDocMeta.targetPara}`
                    : ''}
                </Badge>
              )}
            </DialogTitle>
            <DialogDescription className="text-xs text-muted-foreground">
              Indexed document passages with exact page and paragraph coordinates used for grounded retrieval.
            </DialogDescription>
          </DialogHeader>

          <div className="min-h-0 flex-1 overflow-y-auto rounded-lg border border-border bg-card/40 p-3.5">
            {loadingInspectedChunks ? (
              <div className="flex flex-col gap-3 py-4">
                <GraphLoader variant="inline" label="Loading indexed passages…" />
                <Skeleton className="h-16 w-full rounded-lg" />
                <Skeleton className="h-16 w-full rounded-lg" />
                <Skeleton className="h-16 w-5/6 rounded-lg" />
              </div>
            ) : inspectedChunks.length === 0 ? (
              <p className="py-8 text-center text-xs text-muted-foreground">
                No indexed passages found for this document.
              </p>
            ) : (
              <div className="flex flex-col gap-2.5">
                {inspectedChunks.map((chunk) => {
                  const isTarget =
                    (inspectedDocMeta?.targetChunkId &&
                      chunk.chunk_id === inspectedDocMeta.targetChunkId) ||
                    (inspectedDocMeta?.targetPage !== undefined &&
                      chunk.page_start === inspectedDocMeta.targetPage &&
                      (inspectedDocMeta?.targetPara === undefined ||
                        chunk.para_start === inspectedDocMeta.targetPara))

                  return (
                    <div
                      key={chunk.chunk_id}
                      className={cn(
                        'flex flex-col gap-1.5 rounded-lg border p-3 text-xs transition-colors',
                        isTarget
                          ? 'border-primary bg-primary/10 ring-1 ring-primary/40'
                          : 'border-border/80 bg-card',
                      )}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 font-mono text-[11px]">
                          <Badge
                            variant={isTarget ? 'default' : 'secondary'}
                            className="font-mono text-[10px] tabular-nums"
                          >
                            {chunk.page_label}
                          </Badge>
                          <span className="text-muted-foreground">
                            {chunk.heading_path || 'Document Root'}
                          </span>
                        </div>
                        <span className="font-mono text-[10px] text-muted-foreground tabular-nums">
                          Passage #{chunk.ordinal + 1} · {chunk.kind}
                        </span>
                      </div>
                      <p className="whitespace-pre-wrap leading-relaxed text-foreground">
                        {chunk.text}
                      </p>
                    </div>
                  )
                })}
              </div>
            )}
          </div>

          <DialogFooter className="flex items-center justify-between gap-2 sm:justify-between">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => {
                setPassageInspectorOpen(false)
                navigate(`/projects/${project.project_uuid}/knowledge-base`)
              }}
              className="font-mono text-xs text-primary"
            >
              <FolderKanbanIcon data-icon="inline-start" />
              Open Full Knowledge Base Manager
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setPassageInspectorOpen(false)}
            >
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* DIALOG: Model Data-Training Notice */}
      <Dialog
        open={Boolean(trainingWarningModel)}
        onOpenChange={(open) => {
          if (!open) {
            dismissTrainingWarning()
          }
        }}
      >
        <DialogContent
          data-workspace-theme={store.theme}
          className="w-[calc(100vw-1.5rem)] sm:max-w-md"
        >
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base font-semibold text-foreground">
              <TriangleAlertIcon className="size-4 shrink-0 text-amber-500" />
              <span>Data training notice</span>
            </DialogTitle>
            <DialogDescription className="pt-1 text-sm leading-relaxed text-foreground/80">
              <strong className="font-semibold text-foreground">
                {trainingWarningModel?.label}
              </strong>{' '}
              will use your prompts and uploaded data for model training. Avoid
              sharing sensitive, proprietary, or confidential information while
              this model is configured.
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-center gap-2 pt-1">
            <Checkbox
              id="kc-training-dont-ask-again"
              data-testid="kc-training-dont-ask-checkbox"
              checked={dontAskTrainingAgain}
              onCheckedChange={(checked) => setDontAskTrainingAgain(checked === true)}
            />
            <label
              htmlFor="kc-training-dont-ask-again"
              className="cursor-pointer select-none text-xs text-muted-foreground hover:text-foreground"
            >
              Don&apos;t ask again when switching to free models
            </label>
          </div>
          <DialogFooter className="gap-2 sm:justify-end">
            <Button
              type="button"
              size="sm"
              onClick={dismissTrainingWarning}
            >
              I Understand
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Chat Attachment Ingest vs Temporary Prompt */}
      <Dialog
        open={pendingChatFiles.length > 0}
        onOpenChange={(open) => {
          if (!open) setPendingChatFiles([])
        }}
      >
        <DialogContent
          data-workspace-theme={store.theme}
          data-testid="kc-chat-attachment-choice-dialog"
          className="sm:max-w-md"
        >
          <DialogHeader>
            <DialogTitle>Ingest attached file{pendingChatFiles.length === 1 ? '' : 's'}?</DialogTitle>
            <DialogDescription>
              Choose whether to use {pendingChatFiles.length === 1 ? 'this file' : 'these files'} temporarily for this chat message only, or permanently ingest and index {pendingChatFiles.length === 1 ? 'it' : 'them'} into the workspace Knowledge Base.
            </DialogDescription>
          </DialogHeader>

          <ul className="flex max-h-40 flex-col gap-1.5 overflow-y-auto rounded-lg border border-border bg-muted/30 p-2.5 text-xs">
            {pendingChatFiles.map((file, idx) => (
              <li
                key={`${file.name}-${file.size}-${idx}`}
                className="flex items-center justify-between gap-2 text-foreground"
              >
                <span className="truncate font-medium">{file.name}</span>
                <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                  {file.size >= 1024 * 1024
                    ? `${(file.size / (1024 * 1024)).toFixed(1)} MB`
                    : `${Math.max(1, Math.round(file.size / 1024))} KB`}
                </span>
              </li>
            ))}
          </ul>

          {researchMode !== 'deep_research' &&
            pendingChatFiles.some((f) => /\.(png|jpe?g|webp)$/i.test(f.name)) &&
            !modelSupportsVision(selectedModel) && (
              <div
                role="alert"
                data-testid="kc-attach-modal-non-vision-warning"
                className="flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-foreground"
              >
                <TriangleAlertIcon
                  aria-hidden="true"
                  className="mt-0.5 size-3.5 shrink-0 text-amber-600 dark:text-amber-400"
                />
                <span>
                  Your selected model (
                  <strong className="font-semibold">
                    {MODELS.find((m) => m.id === selectedModel)?.label ?? selectedModel}
                  </strong>
                  ) cannot read images directly. Switch to a vision model (such as{' '}
                  <strong className="font-semibold">Nemotron 3.5 Super VL</strong> or{' '}
                  <strong className="font-semibold">Gemini 3.8 Flash</strong>) so the LLM can inspect this image.
                </span>
              </div>
            )}

          <DialogFooter className="flex-col gap-2 sm:flex-row sm:justify-end">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              data-testid="kc-attach-cancel-btn"
              onClick={() => setPendingChatFiles([])}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid="kc-attach-ingest-btn"
              onClick={handleConfirmIngestChatFiles}
            >
              Ingest to Knowledge Base
            </Button>
            <Button
              type="button"
              size="sm"
              data-testid="kc-attach-temp-btn"
              onClick={() => void handleAttachTemporaryFiles([...pendingChatFiles])}
            >
              Use temporarily (chat only)
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ProjectVaultDialog
        open={vaultDialogOpen}
        onOpenChange={setVaultDialogOpen}
        projectUuid={project.project_uuid}
        projectName={project.name}
        initialTab="export"
        canImport={project.role !== 'view'}
        executionMode={executionMode}
        selectedModel={selectedModel}
        byokApiKey={executionMode === 'byok' ? getLlmByokKey() : null}
        theme={store.theme}
        onImported={async () => {
          const token = getEffectiveIdToken(user?.idToken)
          if (!token) return
          const synced = await syncProjectWorkspaceData(token, project.project_uuid)
          if (!synced) return
          setStore((prev) => {
            const next = {
              ...prev,
              documents: [
                ...synced.documents,
                ...prev.documents.filter((d) => d.project_uuid !== project.project_uuid),
              ],
            }
            saveWorkspaceState(next)
            return next
          })
        }}
      />

      <ConfirmDialog
        open={Boolean(pendingDelete)}
        onOpenChange={(open) => {
          if (!open) setPendingDelete(null)
        }}
        title={
          pendingDelete?.kind === 'conversation'
            ? 'Delete conversation'
            : pendingDelete?.kind === 'document'
              ? 'Delete document'
              : pendingDelete?.kind === 'artifact'
                ? 'Delete artifact'
                : 'Remove invite'
        }
        description={
          pendingDelete?.kind === 'document' ? (
            <>
              Deleting <strong>{pendingDelete.label}</strong> permanently removes its indexed passages and prunes orphaned entities from the Knowledge Graph.
            </>
          ) : (
            <>
              Are you sure you want to permanently remove <strong>{pendingDelete?.label}</strong>? This action cannot be undone.
            </>
          )
        }
        confirmLabel={
          pendingDelete?.kind === 'invite' ? 'Remove invite' : 'Delete'
        }
        variant="destructive"
        loading={confirmingDelete}
        theme={store.theme}
        onConfirm={executePendingDelete}
      />

      <ConfirmDialog
        open={Boolean(pendingRewind)}
        onOpenChange={(open) => {
          if (!open) setPendingRewind(null)
        }}
        title="Rewind chat?"
        description={
          pendingRewind
            ? `Travel back to "${pendingRewind.preview}${pendingRewind.preview.length >= 120 ? '…' : ''}"? This removes this message and any later turns, and places your prompt back in the composer so you can edit and resend.`
            : ''
        }
        confirmLabel={rewindingChat ? 'Rewinding…' : 'Rewind'}
        variant="destructive"
        loading={rewindingChat}
        theme={store.theme}
        onConfirm={() => {
          if (!pendingRewind) return
          const targetId = pendingRewind.messageUuid
          setPendingRewind(null)
          void handleRewindWorkspaceMessage(targetId, { restoreToInput: true })
        }}
      />
    </div>
  )
}

export default ProjectWorkspacePage

