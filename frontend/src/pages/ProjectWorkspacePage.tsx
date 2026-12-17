import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  ArrowLeftIcon,
  BookOpenIcon,
  ChevronDownIcon,
  CpuIcon,
  DatabaseIcon,
  DownloadIcon,
  EyeIcon,
  FileCodeIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
  FolderKanbanIcon,
  GlobeIcon,
  ImageIcon,
  LayersIcon,
  LockIcon,
  MessageSquarePlusIcon,
  MoonIcon,
  MoreHorizontalIcon,
  MoreVerticalIcon,
  PanelLeftCloseIcon,
  PanelLeftOpenIcon,
  PanelRightCloseIcon,
  PanelRightOpenIcon,
  PencilIcon,
  PlusIcon,
  SearchCheckIcon,
  SearchIcon,
  SettingsIcon,
  Share2Icon,
  SparklesIcon,
  SunIcon,
  Trash2Icon,
  TriangleAlertIcon,
  UploadIcon,
  UserPlusIcon,
  UsersIcon,
  XIcon,
} from 'lucide-react'
import { BrandGlyph } from '../components/patterns/GraphPatterns'
import { ConfirmDialog } from '../components/shared/ConfirmDialog'
import { CopyButton } from '../components/shared/CopyButton'
import { LastUpdatedBadge } from '../components/shared/LastUpdatedBadge'
import { ProjectVaultDialog } from '../components/vault/ProjectVaultDialog'
import { PasswordInput } from '../components/shared/PasswordInput'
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
import { ModelTiersSettings } from '../components/settings/ModelTiersSettings'
import { UserProfileSettings } from '../components/settings/UserProfileSettings'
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
  DialogTrigger,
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
  EmptyMedia,
  EmptyTitle,
} from '../components/ui/empty'
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from '../components/ui/field'
import {
  HoverCard,
  HoverCardContent,
  HoverCardTrigger,
} from '../components/ui/hover-card'
import { Input } from '../components/ui/input'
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
import { Progress } from '../components/ui/progress'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../components/ui/select'
import {
  Sheet,
  SheetContent,
  SheetTitle,
} from '../components/ui/sheet'
import { Spinner } from '../components/ui/spinner'
import { useMediaQuery } from '../hooks/use-media-query'
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '../components/ui/tabs'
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
  SUPPORTED_EXTENSIONS,
  addArtifactToKbApi,
  cancelConversationMessageApi,
  cancelJobApi,
  compactConversationApi,
  createConversationApi,
  createProjectInviteApi,
  createResearchRunApi,
  deleteArtifactApi,
  deleteConversationApi,
  deleteDocumentApi,
  deleteProjectApi,
  deleteProjectInviteApi,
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
  fetchResearchRunApi,
  fetchUsageSummaryApi,
  getEffectiveIdToken,
  listResearchRunsApi,
  respondResearchRunApi,
  resumeConversationMessageStreamApi,
  stopResearchRunApi,
  submitResearchKeysApi,
  updateConversationApi,
  updateExcludedSourcesApi,
  updateProjectApi,
  updateProjectDescriptionApi,
  updateSearchLimitsApi,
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
  loadSearchLimits,
  loadWorkspaceState,
  MANAGED_SEARCHES_PER_USER_PER_DAY,
  mapApiConversationToWorkspace,
  mapApiDocumentToWorkspace,
  mapApiMessageToWorkspace,
  queryWorkspaceAgent,
  removeProjectFromState,
  runThemeViewTransition,
  saveProjectLocalMeta,
  saveSearchLimits,
  saveWorkspaceState,
  setAppTheme,
  SERP_MAX_PER_HOUR,
  SERP_MAX_PER_MONTH,
  setLlmByokKey,
  setSerpApiKey,
  subscribeAppTheme,
  syncProjectsWithBackend,
  syncProjectWorkspaceData,
  validateSearchLimits,
  type AgentOrbStyle,
  type AgentQueryMode,
  type ConversationVisibility,
  type EffortLevel,
  type ExecutionMode,
  type InviteRole,
  type MessageCitation,
  type MessageTraceStep,
  type ResearchRunLiveState,
  type SearchLimits,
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

const WELCOME_GREETINGS = [
  (name: string) => `Hi${name ? `, ${name}` : ''} — I'm Rustin AI. What's on your mind?`,
  (name: string) => `Ready when you are${name ? `, ${name}` : ''}. Chat freely or explore your documents with Rustin AI.`,
  (name: string) => `Good to see you${name ? `, ${name}` : ''}. Want to think through an idea or dissect your sources?`,
  (name: string) => `Rustin AI is standing by${name ? `, ${name}` : ''}. Where shall we begin?`,
  () => `Ask anything, brainstorm freely, or trace connections across your workspace.`,
  (name: string) => `Welcome back${name ? `, ${name}` : ''}. Let's connect the dots together.`,
  (name: string) => `How can Rustin AI help you think, draft, or analyze today${name ? `, ${name}` : ''}?`,
  (name: string) => `Your workspace is ready${name ? `, ${name}` : ''}. Talk through a problem or dive into your files.`,
]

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

function ResponsiveSidePanel({
  side,
  isDesktop,
  desktopOpen,
  mobileOpen,
  onMobileOpenChange,
  title,
  theme,
  asideClassName,
  children,
}: {
  side: 'left' | 'right'
  isDesktop: boolean
  desktopOpen: boolean
  mobileOpen: boolean
  onMobileOpenChange: (open: boolean) => void
  title: string
  theme: 'dark' | 'light'
  asideClassName: string
  children: React.ReactNode
}): React.ReactElement | null {
  if (isDesktop) {
    if (!desktopOpen) return null
    return (
      <aside aria-label={title} className={asideClassName}>
        {children}
      </aside>
    )
  }
  return (
    <Sheet open={mobileOpen} onOpenChange={onMobileOpenChange}>
      <SheetContent
        side={side}
        data-workspace-theme={theme}
        className="flex w-[min(21rem,90dvw)] max-w-[90dvw] flex-col gap-0 border-border bg-sidebar p-0 text-sidebar-foreground"
      >
        <SheetTitle className="sr-only">{title}</SheetTitle>
        <div className="pb-safe flex min-h-0 flex-1 flex-col pt-10">
          {children}
        </div>
      </SheetContent>
    </Sheet>
  )
}

function formatCompactNumber(value: number): string {
  if (!Number.isFinite(value)) return '0'
  if (Math.abs(value) >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1)}M`
  }
  if (Math.abs(value) >= 10_000) {
    return `${(value / 1_000).toFixed(1)}k`
  }
  return value.toLocaleString()
}

function formatByteSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let val = bytes
  let idx = 0
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024
    idx += 1
  }
  return `${val >= 10 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`
}

function formatUsageWindowLabel(windowName: string): string {
  switch (windowName) {
    case 'daily':
      return 'Daily'
    case 'hourly':
      return 'Hourly'
    case 'monthly':
      return 'Monthly'
    case 'concurrent':
      return 'Active'
    case 'total':
      return 'All-time'
    default:
      return windowName
  }
}

export function ProjectWorkspacePage(): React.ReactElement {
  const { projectId } = useParams<{ projectId: string }>()
  const navigate = useNavigate()
  const { user } = useAuth()

  const [store, setStore] = useState(() => loadWorkspaceState())
  const [workspaceLoading, setWorkspaceLoading] = useState(true)
  const [workspaceError, setWorkspaceError] = useState<string | null>(null)
  const [usageSummary, setUsageSummary] = useState<UsageSummaryRecord | null>(null)
  const [pendingTraceSteps, setPendingTraceSteps] = useState<MessageTraceStep[]>([])

  // Sidebar visibility states (inline rails on >= 1280px, slide-over Sheets below 1280px)
  const isDesktopLayout = useMediaQuery('(min-width: 1280px)')
  const [leftSidebarOpen, setLeftSidebarOpen] = useState(true)
  const [rightSidebarOpen, setRightSidebarOpen] = useState(true)
  const [mobileLeftOpen, setMobileLeftOpen] = useState(false)
  const [mobileRightOpen, setMobileRightOpen] = useState(false)
  const [rightSidebarTab, setRightSidebarTab] = useState<'sources' | 'artifacts'>('sources')

  const isLeftPanelOpen = isDesktopLayout ? leftSidebarOpen : mobileLeftOpen
  const isRightPanelOpen = isDesktopLayout ? rightSidebarOpen : mobileRightOpen
  const handleToggleLeftPanel = (): void => {
    if (isDesktopLayout) {
      setLeftSidebarOpen((prev) => !prev)
    } else {
      setMobileLeftOpen((prev) => !prev)
    }
  }
  const handleToggleRightPanel = (): void => {
    if (isDesktopLayout) {
      setRightSidebarOpen((prev) => !prev)
    } else {
      setMobileRightOpen((prev) => !prev)
    }
  }

  // Artifacts state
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
  const [welcomeGreetingIndex, setWelcomeGreetingIndex] = useState(() =>
    Math.floor(Math.random() * WELCOME_GREETINGS.length),
  )

  const userGreetingName = useMemo(() => {
    const raw = user?.displayName?.trim() || user?.email?.split('@')[0]?.trim() || ''
    if (!raw || raw.toLowerCase().startsWith('dev_user')) {
      return ''
    }
    const firstWord = raw.split(/\s+/)[0] || raw
    return firstWord.charAt(0).toUpperCase() + firstWord.slice(1)
  }, [user?.displayName, user?.email])

  const currentWelcomeGreeting = useMemo(() => {
    const template =
      WELCOME_GREETINGS[welcomeGreetingIndex % WELCOME_GREETINGS.length]
    return template(userGreetingName)
  }, [welcomeGreetingIndex, userGreetingName])

  const filteredConversations = useMemo(() => {
    const q = convoSearchQuery.trim().toLowerCase()
    return projectConversations.filter((c) => {
      if (convoVisibilityFilter !== 'all' && c.visibility !== convoVisibilityFilter) {
        return false
      }
      if (!q) return true
      return c.title.toLowerCase().includes(q)
    })
  }, [projectConversations, convoSearchQuery, convoVisibilityFilter])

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

  // Reset to a fresh new chat whenever switching projects
  const prevProjectIdRef = useRef(projectId)
  useEffect(() => {
    if (prevProjectIdRef.current !== projectId) {
      prevProjectIdRef.current = projectId
      setActiveConvoUuid('draft')
      setIsDraftConvo(true)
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
  const emptyOrbRef = useRef<HTMLDivElement | null>(null)
  const orbOriginRectRef = useRef<DOMRect | null>(null)

  useEffect(() => {
    setStreamingMessageUuid(null)
  }, [activeConvoUuid])

  // Rotate welcome greeting gently on the empty chat landing screen (respecting prefers-reduced-motion)
  const isEmptyLandingVisible =
    !sendingMessage && conversationMessages.length === 0
  const isTypingOnLanding = isEmptyLandingVisible && promptInput.length > 0
  const [listeningDotTick, setListeningDotTick] = useState(0)

  useEffect(() => {
    if (!isEmptyLandingVisible || promptInput.length > 0) {
      return undefined
    }
    if (
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    ) {
      return undefined
    }
    const timer = window.setInterval(() => {
      setWelcomeGreetingIndex((prev) => (prev + 1) % WELCOME_GREETINGS.length)
    }, 9000)
    return () => window.clearInterval(timer)
  }, [isEmptyLandingVisible, promptInput])

  // Progress "Listening..." dots smoothly as the user types (and gently cycle while composing)
  useEffect(() => {
    if (!isTypingOnLanding) {
      setListeningDotTick(0)
      return undefined
    }
    if (
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    ) {
      setListeningDotTick(2)
      return undefined
    }
    const timer = window.setInterval(() => {
      setListeningDotTick((prev) => (prev + 1) % 3)
    }, 550)
    return () => window.clearInterval(timer)
  }, [isTypingOnLanding])

  const listeningDotCount = isTypingOnLanding
    ? ((promptInput.length + listeningDotTick) % 3) + 1
    : 3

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
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState<InviteRole>('edit')
  const [inviteError, setInviteError] = useState<string | null>(null)

  // Editable workspace name state
  const [isEditingTitle, setIsEditingTitle] = useState(false)
  const [workspaceTitleDraft, setWorkspaceTitleDraft] = useState('')

  // Workspace Settings dialog state (General, Profile, Model Tiers, Quotas, Search & Keys)
  const [settingsDialogOpen, setSettingsDialogOpen] = useState(false)
  const [settingsTab, setSettingsTab] = useState<
    'general' | 'profile' | 'models' | 'quotas' | 'keys'
  >('general')
  const [settingsNameDraft, setSettingsNameDraft] = useState('')
  const [settingsDescDraft, setSettingsDescDraft] = useState('')
  const [settingsMemoryDraft, setSettingsMemoryDraft] = useState('')
  const [settingsMemoryEnabled, setSettingsMemoryEnabled] = useState(true)
  const [generalSavedNote, setGeneralSavedNote] = useState<string | null>(null)

  const [serpKeyDraft, setSerpKeyDraft] = useState(() => getSerpApiKey() || '')
  const [savedSerpKeyPresent, setSavedSerpKeyPresent] = useState(() =>
    Boolean(getSerpApiKey()),
  )
  const [llmByokKeyDraft, setLlmByokKeyDraft] = useState(() => getLlmByokKey() || '')
  const [searchLimitsDraft, setSearchLimitsDraft] = useState<SearchLimits>(() =>
    loadSearchLimits(),
  )
  const [searchSettingsMessage, setSearchSettingsMessage] = useState<{
    kind: 'ok' | 'err'
    text: string
  } | null>(null)

  const [deleteConfirmInput, setDeleteConfirmInput] = useState('')
  const [pendingDelete, setPendingDelete] = useState<{
    kind: 'conversation' | 'document' | 'artifact' | 'invite'
    id: string
    label: string
  } | null>(null)
  const [confirmingDelete, setConfirmingDelete] = useState(false)

  const vertexSearchEnabled = Boolean(
    usageSummary?.web_search_status?.vertex_enabled,
  )
  const webSearchConfigured = savedSerpKeyPresent || vertexSearchEnabled

  const openSettingsDialog = (
    tab: 'general' | 'profile' | 'models' | 'quotas' | 'keys' = 'general',
  ): void => {
    setSettingsTab(tab)
    handleOpenSettingsDialog(true)
  }

  const handleOpenSettingsDialog = (open: boolean): void => {
    setSettingsDialogOpen(open)
    if (!open) {
      setSettingsTab('general')
      return
    }
    if (open && project) {
      setSettingsNameDraft(project.name)
      setSettingsDescDraft(project.description)
      setSettingsMemoryDraft(project.memory || '')
      setSettingsMemoryEnabled(project.memory_enabled !== false)
      setGeneralSavedNote(null)
      const activeSerp = getSerpApiKey() || ''
      setSerpKeyDraft(activeSerp)
      setSavedSerpKeyPresent(Boolean(activeSerp))
      setLlmByokKeyDraft(getLlmByokKey() || '')
      setSearchLimitsDraft(loadSearchLimits())
      setSearchSettingsMessage(null)
      setDeleteConfirmInput('')
      const token = getEffectiveIdToken(user?.idToken)
      if (token) {
        void fetchUsageSummaryApi(token)
          .then((summary) => {
            setUsageSummary(summary)
            if (summary.search_limits) {
              saveSearchLimits(summary.search_limits)
              setSearchLimitsDraft(summary.search_limits)
            }
          })
          .catch(() => {
            // Usage summary fetch failures are non-blocking for opening Settings
          })
      }
    }
  }

  const handleSaveGeneralAndMemory = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!project) return
    const cleanName = settingsNameDraft.trim()
    if (!cleanName) return
    const cleanDesc = settingsDescDraft.trim()
    if (cleanDesc.length > 2000) {
      setWorkspaceError('Project description must be at most 2,000 characters.')
      return
    }
    const cleanMemory = settingsMemoryDraft.trim()

    setWorkspaceError(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) {
        throw new Error('Authentication required to update project details.')
      }
      if (cleanName !== project.name) {
        await updateProjectApi(token, project.project_uuid, cleanName)
      }
      if (cleanDesc !== (project.description || '').trim()) {
        await updateProjectDescriptionApi(
          token,
          project.project_uuid,
          cleanDesc || null,
        )
      }
      saveProjectLocalMeta(project.project_uuid, {
        description: cleanDesc,
        memory: cleanMemory,
        memory_enabled: settingsMemoryEnabled,
      })

      updateStore((prev) => ({
        ...prev,
        projects: prev.projects.map((p) =>
          p.project_uuid === project.project_uuid
            ? {
              ...p,
              name: cleanName,
              description: cleanDesc,
              memory: cleanMemory,
              memory_enabled: settingsMemoryEnabled,
            }
            : p,
        ),
      }))
      setGeneralSavedNote('Project details and description saved.')
    } catch (err) {
      setGeneralSavedNote(null)
      setWorkspaceError(
        err instanceof Error ? err.message : 'Failed to save project settings.',
      )
    }
  }

  const handleSaveSearchAndApiSettings = async (
    e: React.FormEvent,
  ): Promise<void> => {
    e.preventDefault()
    const validationErr = validateSearchLimits(searchLimitsDraft)
    if (validationErr) {
      setSearchSettingsMessage({ kind: 'err', text: validationErr })
      return
    }
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) {
        throw new Error('Authentication required to save search limits.')
      }
      setSerpApiKey(serpKeyDraft)
      setSavedSerpKeyPresent(Boolean(serpKeyDraft.trim()))
      setSerpKeyDraft(serpKeyDraft.trim())
      setLlmByokKey(llmByokKeyDraft)
      if (llmByokKeyDraft.trim()) {
        setExecutionMode('byok')
      }
      const savedLimits = await updateSearchLimitsApi(token, {
        serp_per_hour: searchLimitsDraft.serp_per_hour,
        serp_per_day: searchLimitsDraft.serp_per_day,
        serp_per_month: searchLimitsDraft.serp_per_month,
      })
      saveSearchLimits(savedLimits)
      setSearchLimitsDraft(savedLimits)
      setSearchSettingsMessage({
        kind: 'ok',
        text: serpKeyDraft.trim()
          ? 'SerpApi key kept in memory for this session only and rate limits synced to backend.'
          : 'Search rate limits synced to backend; no personal SerpApi key held in memory.',
      })
    } catch (err) {
      setSearchSettingsMessage({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to save search limits.',
      })
    }
  }

  const isDeleteConfirmMatch = Boolean(
    project &&
    (deleteConfirmInput.trim() === project.name ||
      deleteConfirmInput.trim() === `"${project.name}"`),
  )

  const handleDeleteProjectWorkspace = async (): Promise<void> => {
    if (!project || !isDeleteConfirmMatch) return
    setWorkspaceError(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) {
        throw new Error('Authentication required to delete project workspace.')
      }
      await deleteProjectApi(token, project.project_uuid)
      const nextState = removeProjectFromState(store, project.project_uuid)
      setStore(nextState)
      saveWorkspaceState(nextState)
      setSettingsDialogOpen(false)
      navigate('/projects')
    } catch (err) {
      setWorkspaceError(
        err instanceof Error ? err.message : 'Failed to delete project workspace.',
      )
    }
  }

  const updateStore = (updater: (prev: typeof store) => typeof store): void => {
    setStore((prev) => {
      const next = updater(prev)
      saveWorkspaceState(next)
      return next
    })
  }

  const hasInFlightDocs = inFlightProjectDocuments.length > 0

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
            setSearchLimitsDraft(usage.search_limits)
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
    const timer = window.setInterval(() => {
      if (document.hidden) return
      void Promise.all([
        hasInFlightDocs || hasActiveJobs
          ? fetchProjectDocumentsApi(token, projectId).catch(() => null)
          : Promise.resolve(null),
        hasInFlightDocs || hasActiveJobs
          ? fetchProjectJobsApi(token, projectId, true).catch(() => null)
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
    }, 4000)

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

  // Start a new unlogged draft conversation in the workspace
  const handleStartNewConversation = (): void => {
    setWelcomeGreetingIndex((prev) => (prev + 1) % WELCOME_GREETINGS.length)
    setIsDraftConvo(true)
    setActiveConvoUuid('draft')
    setDraftExcludedDocUuids([])
    setPromptInput('')
    setStagedAttachments([])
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
          fetchProjectDocumentsApi(token, project.project_uuid),
          fetchProjectJobsApi(token, project.project_uuid, true).catch(() => []),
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
            ? `Uploaded ${uploaded.map((d) => d.filename).join(', ')} — ready for retrieval.`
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
          { signal: controller.signal },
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
        trace_steps:
          Array.isArray(data.trace_steps) && data.trace_steps.length > 0
            ? data.trace_steps
            : liveSteps,
        input_tokens: data.metrics?.input_tokens ?? inFlightMsg.input_tokens,
        output_tokens: data.metrics?.output_tokens ?? inFlightMsg.output_tokens,
      }
      if (!data.cancelled) {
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

      if (emptyOrbRef.current) {
        orbOriginRectRef.current = emptyOrbRef.current.getBoundingClientRect()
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
        trace_steps: response.traceSteps,
        created_at: new Date().toISOString(),
      }

      if (!response.cancelled) {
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
    }
  }

  // Add Collaborator in project header modal
  const handleInviteCollaborator = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!project) return
    setInviteError(null)
    const cleanEmail = inviteEmail.trim().toLowerCase()
    if (!cleanEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      setInviteError('Enter a valid email address.')
      return
    }
    const maxAdditional = Math.max(0, project.max_members - 1)
    if (project.invites.length >= maxAdditional) {
      setInviteError(
        `Project member limit reached (${project.max_members} members max).`,
      )
      return
    }
    if (project.invites.some((i) => i.email === cleanEmail)) {
      setInviteError('This collaborator is already invited.')
      return
    }

    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) {
        throw new Error('Authentication required to invite collaborators.')
      }
      const created = await createProjectInviteApi(
        token,
        project.project_uuid,
        cleanEmail,
        inviteRole,
      )
      const nowIso = new Date().toISOString()
      const newInvite = {
        invite_uuid: created.invite_uuid,
        project_uuid: created.project_uuid || project.project_uuid,
        email: created.email || cleanEmail,
        role: created.role || inviteRole,
        invited_by: created.invited_by || user?.uid || 'dev_user_1',
        expires_at:
          created.expires_at ||
          new Date(Date.now() + 7 * 86400000).toISOString(),
        accepted_at: created.accepted_at ?? null,
        created_at: created.created_at || nowIso,
      }

      updateStore((prev) => ({
        ...prev,
        projects: prev.projects.map((p) =>
          p.project_uuid === project.project_uuid
            ? { ...p, invites: [...p.invites, newInvite] }
            : p,
        ),
      }))
      setInviteEmail('')
    } catch (err) {
      setInviteError(
        err instanceof Error ? err.message : 'Failed to invite collaborator.',
      )
    }
  }

  const handleRemoveInvite = async (inviteUuid: string): Promise<void> => {
    if (!project) return
    setInviteError(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) {
        throw new Error('Authentication required to remove invite.')
      }
      await deleteProjectInviteApi(token, project.project_uuid, inviteUuid)
      updateStore((prev) => ({
        ...prev,
        projects: prev.projects.map((p) =>
          p.project_uuid === project.project_uuid
            ? {
              ...p,
              invites: p.invites.filter((i) => i.invite_uuid !== inviteUuid),
            }
            : p,
        ),
      }))
    } catch (err) {
      setInviteError(
        err instanceof Error ? err.message : 'Failed to remove invite.',
      )
    }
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
        text: `Generating "${queued.title}" (.${chosenFormat}) in the background — you can continue chatting or switch tabs.`,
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
      } else if (pendingDelete.kind === 'invite') {
        await handleRemoveInvite(pendingDelete.id)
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
          className="flex min-h-dvh flex-col items-center justify-center gap-3 bg-background p-6 text-foreground"
        >
          <Spinner className="size-6 text-primary" />
          <p className="text-xs font-medium text-muted-foreground">
            Loading project workspace...
          </p>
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

  return (
    <div
      data-workspace-theme={store.theme}
      className="flex h-dvh w-full flex-col overflow-hidden bg-background text-foreground"
    >
      {/* Top Workspace Header Bar */}
      <header className="pt-safe flex min-h-14 shrink-0 items-center justify-between gap-2 border-b border-border bg-gradient-to-r from-card via-card/95 to-card px-2.5 shadow-2xs backdrop-blur-sm sm:gap-3 sm:px-4">
        <div className="flex min-w-0 flex-1 items-center gap-1.5 sm:gap-2.5">
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={handleToggleLeftPanel}
            aria-label={
              isLeftPanelOpen
                ? 'Hide conversations panel'
                : 'Show conversations panel'
            }
            title={
              isLeftPanelOpen
                ? 'Hide conversations panel'
                : 'Show conversations panel'
            }
          >
            {isLeftPanelOpen ? <PanelLeftCloseIcon /> : <PanelLeftOpenIcon />}
          </Button>

          <div className="flex min-w-0 flex-1 items-center gap-1.5">
            <Link
              to="/projects"
              className="flex shrink-0 items-center gap-1.5 text-muted-foreground transition-colors hover:text-foreground"
              title="Back to all workspaces"
              aria-label="Back to all workspaces"
            >
              <BrandGlyph size={20} />
              <span className="hidden text-sm font-medium md:inline">Workspaces</span>
            </Link>

            <span className="hidden text-sm text-muted-foreground/60 select-none md:inline">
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
              className="h-8 min-w-0 flex-1 truncate rounded border border-transparent bg-transparent px-1 text-base font-semibold tracking-tight text-foreground transition-colors hover:border-border hover:bg-muted/30 focus:border-input focus:bg-background focus:outline-none focus:ring-1 focus:ring-ring sm:h-7 sm:flex-initial sm:field-sizing-content sm:max-w-md sm:text-base md:max-w-xl"
              title="Click to rename workspace"
              aria-label="Workspace Name"
            />
            <Badge variant="secondary" className="hidden shrink-0 font-mono text-[10px] uppercase lg:inline-flex">
              {project.role}
            </Badge>
          </div>
        </div>

        {/* Right Header Controls: Project Vault, Knowledge Base, Manage Access Dialog, Workspace Settings Dialog, Theme Toggle, Sources Sidebar Toggle */}
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-2.5">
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

          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => navigate(`/projects/${project.project_uuid}/knowledge-base`)}
            title="Open dedicated Knowledge Base manager"
            data-testid="kc-open-kb-page-btn"
            className="hidden md:inline-flex"
          >
            <DatabaseIcon data-icon="inline-start" />
            <span className="hidden lg:inline">Knowledge Base</span>
            <Badge
              variant="secondary"
              className="ml-0.5 px-1.5 py-0 font-mono text-[10px] tabular-nums"
            >
              {projectDocuments.length}
            </Badge>
          </Button>

          {/* Manage Access / Collaborators Dialog (`invites` & `project_members`) */}
          <Dialog open={collabDialogOpen} onOpenChange={setCollabDialogOpen}>
            <DialogTrigger asChild>
              <Button variant="outline" size="sm" className="hidden md:inline-flex">
                <UsersIcon data-icon="inline-start" />
                <span className="hidden lg:inline">Manage Access</span>
              </Button>
            </DialogTrigger>
            <DialogContent
              data-workspace-theme={store.theme}
              className="max-h-[90dvh] w-[calc(100vw-1.5rem)] overflow-y-auto border-border bg-card font-sans text-foreground sm:max-w-lg"
            >
              <DialogHeader className="gap-1.5">
                <DialogTitle className="text-lg font-semibold tracking-tight text-foreground">
                  Manage Access
                </DialogTitle>
                <DialogDescription className="text-sm leading-relaxed text-foreground/80">
                  Manage workspace creators, team members, and pending invites for{' '}
                  <strong className="font-semibold text-foreground">{project.name}</strong>{' '}
                  (up to {project.max_members} members).
                </DialogDescription>
              </DialogHeader>

              <form onSubmit={handleInviteCollaborator} className="flex flex-col gap-5">
                <FieldGroup>
                  <Field className="gap-2">
                    <FieldLabel
                      htmlFor="workspace-invite-email"
                      className="text-sm font-medium text-foreground"
                    >
                      Invite Collaborator by Email
                    </FieldLabel>
                    <div className="flex flex-col gap-2.5 sm:flex-row">
                      <Input
                        id="workspace-invite-email"
                        type="email"
                        placeholder="teammate@company.com"
                        value={inviteEmail}
                        onChange={(e) => setInviteEmail(e.target.value)}
                        className="h-9 flex-1 text-sm text-foreground placeholder:text-foreground/50"
                      />
                      <div className="flex items-center gap-2">
                        <Select
                          value={inviteRole}
                          onValueChange={(v) => setInviteRole(v as InviteRole)}
                        >
                          <SelectTrigger
                            className="h-9 w-full text-sm font-medium text-foreground sm:w-28"
                            aria-label="Role"
                          >
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent data-workspace-theme={store.theme}>
                            <SelectGroup>
                              <SelectItem value="edit">Editor</SelectItem>
                              <SelectItem value="view">Viewer</SelectItem>
                            </SelectGroup>
                          </SelectContent>
                        </Select>
                        <Button type="submit" size="sm" className="h-9 shrink-0 px-3.5 text-sm font-medium">
                          <UserPlusIcon data-icon="inline-start" />
                          Invite
                        </Button>
                      </div>
                    </div>
                    {inviteError && (
                      <p className="text-sm font-medium text-destructive">{inviteError}</p>
                    )}
                  </Field>
                </FieldGroup>

                <div className="flex flex-col gap-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold uppercase tracking-wider text-foreground/80">
                      Workspace Creators &amp; Members
                    </span>
                    <span className="text-xs font-medium text-foreground/75 tabular-nums">
                      {1 + project.invites.length} of {project.max_members} seats
                    </span>
                  </div>
                  <div className="flex flex-col gap-2 rounded-xl border border-border bg-muted/25 p-2.5">
                    <div className="flex items-center justify-between gap-3 rounded-lg border border-border/70 bg-card px-3.5 py-2.5">
                      <div className="flex min-w-0 flex-col gap-0.5">
                        <span className="truncate text-sm font-medium text-foreground">
                          {user?.email || 'dev_user_1@kc.local'}
                        </span>
                        <span className="text-xs text-foreground/70">
                          Workspace creator (You)
                        </span>
                      </div>
                      <Badge
                        variant="secondary"
                        className="shrink-0 px-2.5 py-0.5 text-xs font-medium capitalize text-foreground"
                      >
                        Owner
                      </Badge>
                    </div>
                    {project.invites.map((inv) => (
                      <div
                        key={inv.invite_uuid}
                        className="flex items-center justify-between gap-3 rounded-lg border border-border/70 bg-card px-3.5 py-2.5"
                      >
                        <div className="flex min-w-0 flex-col gap-0.5">
                          <span className="truncate text-sm font-medium text-foreground">
                            {inv.email}
                          </span>
                          <span className="text-xs text-foreground/70">
                            {inv.accepted_at ? 'Active member' : 'Pending invite'}
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-2">
                          <Badge
                            variant="outline"
                            className="border-border px-2.5 py-0.5 text-xs font-medium capitalize text-foreground"
                          >
                            {inv.role === 'edit' ? 'Editor' : 'Viewer'}
                          </Badge>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            className="text-foreground/75 hover:text-destructive"
                            onClick={() =>
                              setPendingDelete({
                                kind: 'invite',
                                id: inv.invite_uuid,
                                label: inv.email,
                              })
                            }
                            aria-label={`Remove ${inv.email}`}
                          >
                            <Trash2Icon />
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>

                <DialogFooter>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => setCollabDialogOpen(false)}
                    className="text-sm font-medium"
                  >
                    Done
                  </Button>
                </DialogFooter>
              </form>
            </DialogContent>
          </Dialog>

          {/* Workspace Settings Dialog (General + Appearance + Delete, Quotas, Search & Keys) */}
          <Dialog open={settingsDialogOpen} onOpenChange={handleOpenSettingsDialog}>
            <DialogTrigger asChild>
              <Button
                variant="outline"
                size="sm"
                aria-label="Workspace Settings"
                className="hidden md:inline-flex"
              >
                <SettingsIcon data-icon="inline-start" />
                <span className="hidden lg:inline">Settings</span>
              </Button>
            </DialogTrigger>
            <DialogContent
              data-workspace-theme={store.theme}
              className="max-h-[90dvh] w-[calc(100vw-1.5rem)] overflow-y-auto border-border bg-card font-sans text-foreground sm:max-w-2xl"
            >
              <DialogHeader className="gap-1.5">
                <DialogTitle className="text-xl font-semibold tracking-tight text-foreground">
                  Workspace Settings
                </DialogTitle>
                <DialogDescription className="text-sm leading-relaxed text-foreground/80">
                  Manage workspace details, sharing, appearance, live usage quotas, and API keys.
                </DialogDescription>
              </DialogHeader>

              <Tabs
                value={settingsTab}
                onValueChange={(val) =>
                  setSettingsTab(
                    val as 'general' | 'profile' | 'models' | 'quotas' | 'keys',
                  )
                }
                className="w-full"
              >
                <TabsList className="flex h-auto w-full flex-wrap gap-1 bg-muted/60 p-1 sm:grid sm:grid-cols-5">
                  <TabsTrigger
                    value="general"
                    data-testid="kc-settings-tab-general"
                    className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
                  >
                    General
                  </TabsTrigger>
                  <TabsTrigger
                    value="profile"
                    data-testid="kc-settings-tab-profile"
                    className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
                  >
                    Profile
                  </TabsTrigger>
                  <TabsTrigger
                    value="models"
                    data-testid="kc-settings-tab-models"
                    className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
                  >
                    Model Tiers
                  </TabsTrigger>
                  <TabsTrigger
                    value="quotas"
                    data-testid="kc-settings-tab-quotas"
                    className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
                  >
                    Quotas
                  </TabsTrigger>
                  <TabsTrigger
                    value="keys"
                    data-testid="kc-settings-tab-keys"
                    className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
                  >
                    Search &amp; Keys
                  </TabsTrigger>
                </TabsList>

                {/* TAB 1: General (Details, Sharing, Appearance, Delete Workspace) */}
                <TabsContent value="general" className="mt-5 flex flex-col gap-6">
                  {/* Section 1: Workspace Details */}
                  <form
                    onSubmit={handleSaveGeneralAndMemory}
                    className="flex flex-col gap-4"
                  >
                    <FieldGroup className="gap-4">
                      <Field className="gap-1.5">
                        <FieldLabel
                          htmlFor="settings-project-name"
                          className="text-sm font-medium text-foreground"
                        >
                          Workspace Name
                        </FieldLabel>
                        <Input
                          id="settings-project-name"
                          required
                          value={settingsNameDraft}
                          onChange={(e) => {
                            setSettingsNameDraft(e.target.value)
                            setGeneralSavedNote(null)
                          }}
                          className="text-sm text-foreground"
                        />
                      </Field>

                      <Field className="gap-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <FieldLabel
                            htmlFor="settings-project-desc"
                            className="text-sm font-medium text-foreground"
                          >
                            Project Description
                          </FieldLabel>
                          <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                            {settingsDescDraft.length.toLocaleString()}/2,000
                          </span>
                        </div>
                        <Textarea
                          id="settings-project-desc"
                          data-testid="kc-settings-project-desc"
                          rows={3}
                          maxLength={2000}
                          placeholder="Describe this project's domain, goals, or scope (injected into agent context)..."
                          value={settingsDescDraft}
                          onChange={(e) => {
                            setSettingsDescDraft(e.target.value)
                            setGeneralSavedNote(null)
                          }}
                          className="text-sm text-foreground"
                        />
                      </Field>

                      <Field className="gap-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <FieldLabel
                            htmlFor="settings-project-memory"
                            className="text-sm font-medium text-foreground"
                          >
                            Workspace Notes
                          </FieldLabel>
                          <div className="flex items-center gap-2">
                            <Checkbox
                              id="settings-memory-enabled"
                              checked={settingsMemoryEnabled}
                              onCheckedChange={(checked) => {
                                setSettingsMemoryEnabled(checked === true)
                                setGeneralSavedNote(null)
                              }}
                            />
                            <FieldLabel
                              htmlFor="settings-memory-enabled"
                              className="cursor-pointer text-xs font-medium text-foreground/80"
                            >
                              Enabled
                            </FieldLabel>
                          </div>
                        </div>
                        <Textarea
                          id="settings-project-memory"
                          rows={3}
                          disabled={!settingsMemoryEnabled}
                          placeholder="Standing notes, domain terminology, or conventions for this workspace..."
                          value={settingsMemoryDraft}
                          onChange={(e) => {
                            setSettingsMemoryDraft(e.target.value)
                            setGeneralSavedNote(null)
                          }}
                          className="text-sm text-foreground"
                        />
                      </Field>
                    </FieldGroup>

                    <div className="flex flex-wrap items-center justify-between gap-3">
                      {generalSavedNote ? (
                        <p className="text-sm font-medium text-primary">
                          {generalSavedNote}
                        </p>
                      ) : (
                        <span />
                      )}
                      <Button type="submit" size="sm" className="text-sm font-medium">
                        Save Changes
                      </Button>
                    </div>
                  </form>

                  {/* Section 2: Sharing (Workspace ID removed — clean sharing controls only) */}
                  <div className="flex flex-col gap-3 border-t border-border pt-5">
                    <div className="flex flex-col gap-0.5">
                      <h3 className="text-sm font-semibold text-foreground">
                        Sharing
                      </h3>
                      <p className="text-[13px] leading-relaxed text-foreground/75">
                        Share this workspace link or invite collaborators ({1 + project.invites.length} of {project.max_members} seats used).
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/25 px-3.5 py-3">
                      <div className="flex items-center gap-2.5">
                        <Share2Icon className="size-4 shrink-0 text-primary" />
                        <span className="text-sm font-medium text-foreground">
                          Workspace link &amp; collaborators
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <CopyButton
                          value={
                            typeof window !== 'undefined'
                              ? `${window.location.origin}/projects/${project.project_uuid}`
                              : `/projects/${project.project_uuid}`
                          }
                          label="Copy share link"
                          copiedLabel="Link copied"
                          showLabel
                        />
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => {
                            setSettingsDialogOpen(false)
                            setCollabDialogOpen(true)
                          }}
                          className="text-xs font-medium"
                        >
                          <UsersIcon data-icon="inline-start" />
                          Manage Access
                        </Button>
                      </div>
                    </div>
                  </div>

                  {/* Section 3: Appearance (Integrated Theme + Agent Orb Style) */}
                  <div className="flex flex-col gap-4 border-t border-border pt-5">
                    <div className="flex flex-col gap-0.5">
                      <h3 className="text-sm font-semibold text-foreground">
                        Appearance
                      </h3>
                      <p className="text-[13px] leading-relaxed text-foreground/75">
                        Customize workspace theme and the visual orb used for your assistant.
                      </p>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/25 px-3.5 py-3">
                      <div className="flex flex-col gap-0.5">
                        <span className="text-sm font-medium text-foreground">
                          Color Theme
                        </span>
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
                          Luminous gaseous sphere with subtle ambient glow.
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
                            <span className="text-sm font-semibold text-foreground">
                              Fluid Ring
                            </span>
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
                          Organic chromatic ring with kinetic light trails.
                        </p>
                      </button>
                    </div>
                  </div>

                  {/* Section 4: Delete Workspace (Integrated into General) */}
                  <div className="flex flex-col gap-3.5 border-t border-border pt-5">
                    <div className="flex flex-col gap-4 rounded-xl border border-destructive/45 bg-destructive/8 p-4">
                      <div className="flex flex-col gap-1">
                        <h3 className="text-sm font-semibold text-destructive">
                          Delete Workspace
                        </h3>
                        <p className="text-[13px] leading-relaxed text-foreground/80">
                          Deleting <strong className="font-semibold text-foreground">&quot;{project.name}&quot;</strong> permanently removes its uploaded documents, indexed passages, knowledge graph entities, and conversation history.
                        </p>
                      </div>

                      <Field className="gap-1.5">
                        <FieldLabel
                          htmlFor="delete-project-confirm-input"
                          className="text-sm font-medium text-foreground"
                        >
                          Type <span className="font-semibold text-foreground">&quot;{project.name}&quot;</span> to confirm deletion
                        </FieldLabel>
                        <Input
                          id="delete-project-confirm-input"
                          type="text"
                          placeholder={project.name}
                          value={deleteConfirmInput}
                          onChange={(e) => setDeleteConfirmInput(e.target.value)}
                          className="text-sm text-foreground placeholder:text-foreground/45"
                        />
                      </Field>

                      <div className="flex justify-end">
                        <Button
                          type="button"
                          variant="destructive"
                          size="sm"
                          disabled={!isDeleteConfirmMatch}
                          onClick={handleDeleteProjectWorkspace}
                          className="text-sm font-medium"
                        >
                          <Trash2Icon data-icon="inline-start" />
                          Delete Workspace
                        </Button>
                      </div>
                    </div>
                  </div>
                </TabsContent>

                {/* TAB 2: User Profile */}
                <TabsContent value="profile" className="mt-5">
                  <UserProfileSettings
                    theme={store.theme}
                    idToken={getEffectiveIdToken(user?.idToken) || null}
                    active={settingsDialogOpen && settingsTab === 'profile'}
                  />
                </TabsContent>

                {/* TAB 3: Deep Research Model Tiers */}
                <TabsContent value="models" className="mt-5">
                  <ModelTiersSettings
                    theme={store.theme}
                    idToken={getEffectiveIdToken(user?.idToken) || null}
                    active={settingsDialogOpen && settingsTab === 'models'}
                    onModelSetsUpdated={setModelSetOverrides}
                  />
                </TabsContent>

                {/* TAB 4: Live Usage & Quotas */}
                <TabsContent value="quotas" className="mt-5 flex flex-col gap-5">
                  {/* Top Summary Header */}
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-col gap-0.5">
                      <h3 className="text-base font-semibold tracking-tight text-foreground">
                        Your Usage &amp; Limits
                      </h3>
                      <p className="text-[13px] text-foreground/75">
                        Live tracked consumption across AI queries, tokens, search, research, and storage.
                      </p>
                    </div>
                    <Badge
                      variant="secondary"
                      className="px-2.5 py-1 text-xs font-medium text-foreground"
                    >
                      {usageSummary?.day ? `UTC ${usageSummary.day}` : 'Daily UTC Reset'}
                    </Badge>
                  </div>

                  {/* Key Totals Overview Grid */}
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                      <span className="text-xs font-medium text-foreground/75">
                        LLM Calls Today
                      </span>
                      <span className="text-lg font-semibold tabular-nums text-foreground">
                        {(usageSummary?.daily_used.llm_call ?? 0).toLocaleString()}
                        <span className="text-xs font-normal text-foreground/65">
                          {' '}/ {(usageSummary?.daily_limits.llm_call ?? project.daily_llm_calls).toLocaleString()}
                        </span>
                      </span>
                      <span className="text-xs text-foreground/65 tabular-nums">
                        Total: {formatCompactNumber(usageSummary?.totals?.llm_calls ?? usageSummary?.daily_used.llm_call ?? 0)}
                      </span>
                    </div>

                    <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                      <span className="text-xs font-medium text-foreground/75">
                        LLM Tokens
                      </span>
                      <span className="text-lg font-semibold tabular-nums text-foreground">
                        {formatCompactNumber(
                          usageSummary?.totals?.llm_total_tokens ??
                          usageSummary?.daily_used.llm_total_tokens ??
                          0,
                        )}
                      </span>
                      <span className="text-xs text-foreground/65 tabular-nums">
                        Today: {formatCompactNumber(usageSummary?.daily_used.llm_total_tokens ?? 0)}
                      </span>
                    </div>

                    <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                      <span className="text-xs font-medium text-foreground/75">
                        Web Searches
                      </span>
                      <span className="text-lg font-semibold tabular-nums text-foreground">
                        {(
                          (usageSummary?.daily_used.web_search ?? 0) +
                          (usageSummary?.daily_used.serp_search ?? 0)
                        ).toLocaleString()}
                        <span className="text-xs font-normal text-foreground/65">
                          {' '}/ {(
                            (usageSummary?.daily_limits.web_search ?? MANAGED_SEARCHES_PER_USER_PER_DAY) +
                            (usageSummary?.daily_limits.serp_search ?? searchLimitsDraft.serp_per_day)
                          ).toLocaleString()}
                        </span>
                      </span>
                      <span className="text-xs text-foreground/65 tabular-nums">
                        Total: {formatCompactNumber(
                          (usageSummary?.totals?.web_searches ?? 0) +
                          (usageSummary?.totals?.serp_searches ?? 0),
                        )}
                      </span>
                    </div>

                    {(() => {
                      const drRes = usageSummary?.resources?.find(
                        (r) => r.key === 'deep_research',
                      )
                      const monthlyUsed = drRes?.used ?? 0
                      const monthlyLimit = drRes?.limit ?? 1
                      const drWindowLabel = formatUsageWindowLabel(
                        drRes?.window ?? 'monthly',
                      )
                      return (
                        <div
                          data-testid="kc-usage-deep-research-card"
                          className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5"
                        >
                          <div className="flex items-center justify-between gap-1">
                            <span className="text-xs font-medium text-foreground/75">
                              Deep Research
                            </span>
                            <span className="rounded border border-border bg-card px-1 py-0.5 text-[10px] font-medium text-foreground/70">
                              {drWindowLabel}
                            </span>
                          </div>
                          <span className="text-lg font-semibold tabular-nums text-foreground">
                            {monthlyUsed.toLocaleString()}
                            <span className="text-xs font-normal text-foreground/65">
                              {' '}/ {monthlyLimit.toLocaleString()}
                            </span>
                          </span>
                          <span className="text-xs text-foreground/65 tabular-nums">
                            Active: {drRes?.active_used ?? usageSummary?.totals?.active_research_runs ?? 0} · Total: {drRes?.total_used ?? usageSummary?.totals?.deep_research_runs ?? 0}
                          </span>
                        </div>
                      )
                    })()}
                  </div>

                  {/* Detailed Per-Resource Tracked Usage & Limits */}
                  <div className="flex flex-col gap-3 rounded-xl border border-border bg-muted/20 p-4">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-foreground">
                        Account Usage Breakdown
                      </span>
                      <span className="text-xs font-medium text-foreground/70">
                        Actual usage vs. limit
                      </span>
                    </div>

                    {usageSummary?.resources && usageSummary.resources.length > 0 ? (
                      <div className="flex flex-col gap-3.5">
                        {usageSummary.resources.map((res) => {
                          const isBytes = res.unit === 'bytes'
                          const usedText = isBytes
                            ? formatByteSize(res.used)
                            : res.used.toLocaleString()
                          const limitText =
                            res.limit !== null && res.limit !== undefined
                              ? isBytes
                                ? formatByteSize(res.limit)
                                : res.limit.toLocaleString()
                              : null
                          const pct =
                            res.limit && res.limit > 0
                              ? Math.min(100, Math.round((res.used / res.limit) * 100))
                              : null
                          const secondaryBits: string[] = []
                          if (res.total_used !== undefined && res.window !== 'total') {
                            secondaryBits.push(
                              `All-time: ${isBytes ? formatByteSize(res.total_used) : res.total_used.toLocaleString()}`,
                            )
                          }
                          if (
                            res.input_used !== undefined &&
                            res.output_used !== undefined &&
                            (res.input_used > 0 || res.output_used > 0)
                          ) {
                            secondaryBits.push(
                              `In ${formatCompactNumber(res.input_used)} · Out ${formatCompactNumber(res.output_used)}`,
                            )
                          } else if (
                            res.total_input_used !== undefined &&
                            res.total_output_used !== undefined &&
                            (res.total_input_used > 0 || res.total_output_used > 0)
                          ) {
                            secondaryBits.push(
                              `In ${formatCompactNumber(res.total_input_used)} · Out ${formatCompactNumber(res.total_output_used)}`,
                            )
                          }
                          if (res.active_used !== undefined && res.active_used > 0) {
                            secondaryBits.push(`Active now: ${res.active_used.toLocaleString()}`)
                          }
                          if (res.today_used !== undefined && res.window === 'total') {
                            secondaryBits.push(`Today: ${res.today_used.toLocaleString()}`)
                          }
                          if (res.max_file_bytes) {
                            secondaryBits.push(`Max ${formatByteSize(res.max_file_bytes)}/file`)
                          }
                          if (res.max_per_conversation) {
                            secondaryBits.push(`Max ${res.max_per_conversation}/chat`)
                          }

                          return (
                            <div key={res.key} className="flex flex-col gap-1.5">
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex items-center gap-2">
                                  <span className="text-[13px] font-medium text-foreground">
                                    {res.label}
                                  </span>
                                  <span className="rounded-md border border-border bg-card px-1.5 py-0.5 text-[11px] font-medium text-foreground/75">
                                    {formatUsageWindowLabel(res.window)}
                                  </span>
                                </div>
                                <span className="text-[13px] font-semibold tabular-nums text-foreground">
                                  {usedText}
                                  {limitText !== null ? (
                                    <span className="font-normal text-foreground/70">
                                      {' '}/ {limitText}
                                      {!isBytes && res.unit ? ` ${res.unit}` : ''}
                                    </span>
                                  ) : (
                                    !isBytes && res.unit ? (
                                      <span className="font-normal text-foreground/70">
                                        {' '}{res.unit}
                                      </span>
                                    ) : null
                                  )}
                                </span>
                              </div>
                              {pct !== null && <Progress value={pct} />}
                              {secondaryBits.length > 0 && (
                                <span className="text-xs text-foreground/65 tabular-nums">
                                  {secondaryBits.join(' · ')}
                                </span>
                              )}
                            </div>
                          )
                        })}
                      </div>
                    ) : (
                      <div className="flex flex-col gap-3.5">
                        {[
                          {
                            label: 'Daily AI Queries',
                            used: usageSummary?.daily_used.llm_call ?? 0,
                            limit: usageSummary?.daily_limits.llm_call ?? project.daily_llm_calls,
                            unit: 'calls',
                          },
                          {
                            label: 'Daily Document Uploads',
                            used: usageSummary?.daily_used.doc_upload ?? 0,
                            limit: usageSummary?.daily_limits.doc_upload ?? project.daily_uploads,
                            unit: 'uploads',
                          },
                          {
                            label: 'Managed Web Searches',
                            used: usageSummary?.daily_used.web_search ?? 0,
                            limit: usageSummary?.daily_limits.web_search ?? MANAGED_SEARCHES_PER_USER_PER_DAY,
                            unit: 'searches',
                          },
                          {
                            label: 'SerpApi Searches (Daily)',
                            used: usageSummary?.daily_used.serp_search ?? 0,
                            limit: usageSummary?.daily_limits.serp_search ?? searchLimitsDraft.serp_per_day,
                            unit: 'searches',
                          },
                          {
                            label: 'Deep Research Runs (Monthly)',
                            used: 0,
                            limit: 1,
                            unit: 'runs',
                          },
                        ].map((row) => (
                          <div key={row.label} className="flex flex-col gap-1.5">
                            <div className="flex items-center justify-between text-[13px]">
                              <span className="font-medium text-foreground">{row.label}</span>
                              <span className="font-semibold tabular-nums text-foreground">
                                {row.used.toLocaleString()}{' '}
                                <span className="font-normal text-foreground/70">
                                  / {row.limit.toLocaleString()} {row.unit}
                                </span>
                              </span>
                            </div>
                            <Progress
                              value={Math.min(
                                100,
                                Math.round((row.used / Math.max(1, row.limit)) * 100),
                              )}
                            />
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Current Workspace Capacity */}
                  <div className="flex flex-col gap-3 rounded-xl border border-border bg-muted/20 p-4">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-foreground">
                        This Workspace
                      </span>
                      <Badge
                        variant="secondary"
                        className="px-2 py-0.5 text-xs font-medium capitalize text-foreground"
                      >
                        {project.role}
                      </Badge>
                    </div>

                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      <div className="flex flex-col gap-1.5">
                        <div className="flex justify-between text-[13px]">
                          <span className="font-medium text-foreground/85">Team Members</span>
                          <span className="font-semibold tabular-nums text-foreground">
                            {1 + project.invites.length} / {project.max_members}
                          </span>
                        </div>
                        <Progress
                          value={Math.min(
                            100,
                            Math.round(
                              ((1 + project.invites.length) / Math.max(1, project.max_members)) * 100,
                            ),
                          )}
                        />
                      </div>

                      <div className="flex flex-col gap-1.5">
                        <div className="flex justify-between text-[13px]">
                          <span className="font-medium text-foreground/85">Workspace Documents</span>
                          <span className="font-semibold tabular-nums text-foreground">
                            {projectDocuments.length} / {project.max_docs}
                          </span>
                        </div>
                        <Progress
                          value={Math.min(
                            100,
                            Math.round((projectDocuments.length / Math.max(1, project.max_docs)) * 100),
                          )}
                        />
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-4 border-t border-border/70 pt-2.5 text-xs font-medium text-foreground/75 tabular-nums">
                      <span>{projectConversations.length} conversations</span>
                      <span>{projectArtifacts.length} artifacts saved</span>
                      {usageSummary?.totals?.storage_bytes !== undefined && (
                        <span>{formatByteSize(usageSummary.totals.storage_bytes)} total uploaded</span>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-col gap-2 rounded-xl border border-border bg-muted/20 p-4 text-[13px] leading-relaxed text-foreground/80">
                    <span className="text-sm font-semibold text-foreground">
                      Quota Rules
                    </span>
                    <ul className="flex list-disc flex-col gap-1.5 pl-4">
                      <li>
                        Metered actions check your personal allowance first, then workspace limits.
                      </li>
                      <li>
                        {savedSerpKeyPresent
                          ? 'Your personal SerpApi key held in memory for this session powers Web Search and Deep Research.'
                          : vertexSearchEnabled
                            ? `Managed web search includes up to ${MANAGED_SEARCHES_PER_USER_PER_DAY} grounded searches per user per day. Add a personal SerpApi key in Search & Keys (memory only) to use your own quota.`
                            : 'Add a personal SerpApi key in Search & Keys (held in memory only, cleared on reload) to enable live Web Search.'}
                      </li>
                      <li>
                        Deep Research managed quota is <strong className="font-semibold text-foreground">1 run per month</strong>, consumed when you approve a plan and refunded automatically if a run fails before producing a report.
                      </li>
                      <li>
                        Switch to <strong className="font-semibold text-foreground">BYOK</strong> with your own API key (memory only) for unlimited interactive chat and BYOK Deep Research runs.
                      </li>
                    </ul>
                  </div>
                </TabsContent>

                {/* TAB 3: Web Search (SerpApi) & BYOK LLM Keys */}
                <TabsContent value="keys" className="mt-5">
                  <form
                    onSubmit={handleSaveSearchAndApiSettings}
                    className="flex flex-col gap-5"
                  >
                    <FieldGroup className="gap-4">
                      <Field className="gap-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <FieldLabel
                            htmlFor="settings-serp-key"
                            className="text-sm font-medium text-foreground"
                          >
                            SerpApi Web Search Key
                          </FieldLabel>
                          <Badge
                            variant={
                              serpKeyDraft.trim() !== (getSerpApiKey() || '')
                                ? 'secondary'
                                : savedSerpKeyPresent
                                  ? 'default'
                                  : 'outline'
                            }
                            className="px-2 py-0.5 text-xs font-medium"
                          >
                            {serpKeyDraft.trim() !== (getSerpApiKey() || '')
                              ? 'Unsaved — Click Save'
                              : savedSerpKeyPresent
                                ? 'In Memory (Session)'
                                : 'Not Set'}
                          </Badge>
                        </div>
                        <PasswordInput
                          id="settings-serp-key"
                          autoComplete="off"
                          showLabel="Show SerpApi key"
                          hideLabel="Hide SerpApi key"
                          placeholder="Paste your SerpApi key..."
                          value={serpKeyDraft}
                          onChange={(e) => {
                            setSerpKeyDraft(e.target.value)
                            setSearchSettingsMessage(null)
                          }}
                        />
                        <FieldDescription className="text-xs leading-relaxed text-foreground/75">
                          Used in both Managed and BYOK chat modes for Web Search &amp; Deep Research. Held in memory only for this tab session — never saved to localStorage, sessionStorage, or the database.
                        </FieldDescription>
                      </Field>

                      <Field className="gap-2">
                        <FieldLabel className="text-sm font-medium text-foreground">
                          SerpApi Per-User Rate Limits
                        </FieldLabel>
                        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                          <div className="flex flex-col gap-1.5">
                            <FieldLabel
                              htmlFor="serp-limit-hour"
                              className="text-xs font-medium text-foreground/80"
                            >
                              Per Hour (max {SERP_MAX_PER_HOUR})
                            </FieldLabel>
                            <Input
                              id="serp-limit-hour"
                              type="number"
                              min={0}
                              max={SERP_MAX_PER_HOUR}
                              aria-invalid={
                                searchSettingsMessage?.kind === 'err'
                                  ? 'true'
                                  : 'false'
                              }
                              value={searchLimitsDraft.serp_per_hour}
                              onChange={(e) => {
                                setSearchLimitsDraft((prev) => ({
                                  ...prev,
                                  serp_per_hour: Number(e.target.value) || 0,
                                }))
                                setSearchSettingsMessage(null)
                              }}
                              className="text-sm text-foreground"
                            />
                          </div>

                          <div className="flex flex-col gap-1.5">
                            <FieldLabel
                              htmlFor="serp-limit-day"
                              className="text-xs font-medium text-foreground/80"
                            >
                              Per Day
                            </FieldLabel>
                            <Input
                              id="serp-limit-day"
                              type="number"
                              min={0}
                              max={SERP_MAX_PER_MONTH}
                              aria-invalid={
                                searchSettingsMessage?.kind === 'err'
                                  ? 'true'
                                  : 'false'
                              }
                              value={searchLimitsDraft.serp_per_day}
                              onChange={(e) => {
                                setSearchLimitsDraft((prev) => ({
                                  ...prev,
                                  serp_per_day: Number(e.target.value) || 0,
                                }))
                                setSearchSettingsMessage(null)
                              }}
                              className="text-sm text-foreground"
                            />
                          </div>

                          <div className="flex flex-col gap-1.5">
                            <FieldLabel
                              htmlFor="serp-limit-month"
                              className="text-xs font-medium text-foreground/80"
                            >
                              Per Month (max {SERP_MAX_PER_MONTH})
                            </FieldLabel>
                            <Input
                              id="serp-limit-month"
                              type="number"
                              min={0}
                              max={SERP_MAX_PER_MONTH}
                              aria-invalid={
                                searchSettingsMessage?.kind === 'err'
                                  ? 'true'
                                  : 'false'
                              }
                              value={searchLimitsDraft.serp_per_month}
                              onChange={(e) => {
                                setSearchLimitsDraft((prev) => ({
                                  ...prev,
                                  serp_per_month: Number(e.target.value) || 0,
                                }))
                                setSearchSettingsMessage(null)
                              }}
                              className="text-sm text-foreground"
                            />
                          </div>
                        </div>
                        <FieldDescription className="text-xs leading-relaxed text-foreground/75">
                          Set your hourly, daily, and monthly search caps (up to {SERP_MAX_PER_HOUR}/hr and {SERP_MAX_PER_MONTH}/mo). Repeated queries are cached for 24 hours.
                        </FieldDescription>
                      </Field>

                      <Field className="gap-1.5">
                        <div className="flex items-center justify-between gap-2">
                          <FieldLabel
                            htmlFor="settings-byok-key"
                            className="text-sm font-medium text-foreground"
                          >
                            Personal LLM API Key (BYOK)
                          </FieldLabel>
                          <Badge
                            variant="outline"
                            className="px-2 py-0.5 text-xs font-medium text-foreground/80"
                          >
                            Memory Only
                          </Badge>
                        </div>
                        <PasswordInput
                          id="settings-byok-key"
                          autoComplete="off"
                          showLabel="Show API key"
                          hideLabel="Hide API key"
                          placeholder="Paste your LLM API key (memory only)..."
                          value={llmByokKeyDraft}
                          onChange={(e) => {
                            setLlmByokKeyDraft(e.target.value)
                            setSearchSettingsMessage(null)
                          }}
                        />
                        <FieldDescription className="text-xs leading-relaxed text-foreground/75">
                          Held in memory only for this tab session (never written to localStorage, sessionStorage, or the database). Used whenever BYOK mode is active.
                        </FieldDescription>
                      </Field>
                    </FieldGroup>

                    {searchSettingsMessage && (
                      <p
                        className={cn(
                          'text-sm font-medium',
                          searchSettingsMessage.kind === 'ok'
                            ? 'text-primary'
                            : 'text-destructive',
                        )}
                      >
                        {searchSettingsMessage.text}
                      </p>
                    )}

                    <DialogFooter>
                      <Button type="submit" size="sm" className="text-sm font-medium">
                        Save Search &amp; API Settings
                      </Button>
                    </DialogFooter>
                  </form>
                </TabsContent>
              </Tabs>
            </DialogContent>
          </Dialog>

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
        </div>
      </header>

      {workspaceError && (
        <div
          role="alert"
          className="flex shrink-0 items-center justify-between gap-3 border-b border-destructive/30 bg-destructive/10 px-4 py-2 text-xs text-destructive"
        >
          <span className="truncate">{workspaceError}</span>
          <button
            type="button"
            onClick={() => setWorkspaceError(null)}
            className="shrink-0 rounded p-0.5 hover:bg-destructive/15"
            aria-label="Dismiss error"
          >
            <XIcon className="size-3.5" />
          </button>
        </div>
      )}

      {/* 3-Pane Workspace Body (inline sidebars on xl+, slide-over Sheets below xl) */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* LEFT PANEL: Conversations Sidebar (`conversations` table) */}
        <ResponsiveSidePanel
          side="left"
          isDesktop={isDesktopLayout}
          desktopOpen={leftSidebarOpen}
          mobileOpen={mobileLeftOpen}
          onMobileOpenChange={setMobileLeftOpen}
          title="Project Conversations"
          theme={store.theme}
          asideClassName="flex w-72 shrink-0 flex-col border-r border-border bg-gradient-to-b from-sidebar via-sidebar to-sidebar/95 text-sidebar-foreground shadow-2xs"
        >
          <div className="flex flex-col gap-2 border-b border-border bg-muted/30 p-3">
            {/* Search Bar with Search Icon */}
            <div className="relative">
              <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                type="text"
                placeholder="Search conversations..."
                value={convoSearchQuery}
                onChange={(e) => setConvoSearchQuery(e.target.value)}
                className="h-9 pl-8 pr-7 text-base sm:h-8 sm:text-xs bg-card/70 border-border/80 text-foreground placeholder:text-muted-foreground/70 focus-visible:bg-card focus-visible:border-primary/50"
              />
              {convoSearchQuery && (
                <button
                  type="button"
                  onClick={() => setConvoSearchQuery('')}
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                  aria-label="Clear search"
                >
                  <XIcon className="size-3" />
                </button>
              )}
            </div>

            {/* Visibility Filter (All / Shared / Private) */}
            <div
              role="tablist"
              aria-label="Filter conversations by visibility"
              className="grid grid-cols-3 gap-0.5 rounded-lg border border-border/80 bg-card/50 p-0.5"
            >
              {(
                [
                  { id: 'all', label: 'All' },
                  { id: 'shared', label: 'Shared' },
                  { id: 'private', label: 'Private' },
                ] as const
              ).map((tab) => {
                const isActive = convoVisibilityFilter === tab.id
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    data-compact-target="true"
                    data-testid={`kc-convo-filter-${tab.id}`}
                    onClick={() => setConvoVisibilityFilter(tab.id)}
                    className={cn(
                      'rounded-md px-2 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
                      isActive
                        ? 'bg-secondary text-foreground shadow-2xs'
                        : 'text-muted-foreground hover:text-foreground',
                    )}
                  >
                    {tab.label}
                  </button>
                )
              })}
            </div>

            {/* New chat button */}
            <button
              type="button"
              onClick={() => {
                handleStartNewConversation()
                if (!isDesktopLayout) setMobileLeftOpen(false)
              }}
              className="flex w-full items-center gap-2.5 rounded-lg border border-border/90 bg-card/80 px-3 py-2 text-left font-sans text-[13.5px] font-medium text-foreground transition-colors hover:border-primary/50 hover:bg-sidebar-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              aria-label="New chat"
              title="New chat"
              data-testid="kc-new-chat-btn"
            >
              <MessageSquarePlusIcon className="size-4 shrink-0 text-primary" />
              <span>New chat</span>
            </button>
          </div>

          {/* Conversation Thread List */}
          <div className="min-w-0 flex-1 overflow-x-hidden overflow-y-auto p-2">
            {filteredConversations.length === 0 ? (
              <div className="px-3 py-8 text-center text-xs text-muted-foreground">
                {convoSearchQuery.trim()
                  ? `No conversations match "${convoSearchQuery}".`
                  : convoVisibilityFilter === 'private'
                    ? 'No private conversations yet.'
                    : convoVisibilityFilter === 'shared'
                      ? 'No shared conversations yet.'
                      : 'No conversations yet. Start a new chat above.'}
              </div>
            ) : (
              <div className="flex flex-col gap-0.5">
                {filteredConversations.map((convo) => {
                  const isSelected =
                    !isDraftConvo && convo.convo_uuid === activeConversation?.convo_uuid
                  const isRenamingRow = renamingSidebarConvoUuid === convo.convo_uuid
                  const isWorking =
                    (sendingMessage &&
                      (activeTurnRef.current?.convoUuid === convo.convo_uuid ||
                        activeConvoUuid === convo.convo_uuid)) ||
                    Boolean(convo.has_active_turn) ||
                    activeJobs.some(
                      (j) =>
                        (j.type === 'research' || j.type === 'artifact') &&
                        j.payload?.convo_uuid === convo.convo_uuid,
                    )

                  return (
                    <div
                      key={convo.convo_uuid}
                      data-working={isWorking ? 'true' : undefined}
                      className={cn(
                        'group relative flex items-center rounded-lg border px-2.5 py-2 text-left transition-colors',
                        isSelected
                          ? 'border-primary/50 bg-secondary text-foreground shadow-xs'
                          : 'border-transparent hover:bg-sidebar-accent/70 text-muted-foreground hover:text-foreground',
                      )}
                    >
                      {isRenamingRow ? (
                        <input
                          type="text"
                          value={convoTitleDraft}
                          onChange={(e) => setConvoTitleDraft(e.target.value)}
                          onBlur={() => void handleSaveConvoTitle(convo.convo_uuid)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              void handleSaveConvoTitle(convo.convo_uuid)
                            } else if (e.key === 'Escape') {
                              setRenamingSidebarConvoUuid(null)
                            }
                          }}
                          autoFocus
                          aria-label="Rename conversation"
                          className="h-7 min-w-0 flex-1 rounded border border-border bg-card px-2 font-sans text-[13px] font-medium text-foreground focus:outline-none focus:ring-1 focus:ring-ring"
                        />
                      ) : (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              setIsDraftConvo(false)
                              setActiveConvoUuid(convo.convo_uuid)
                              if (!isDesktopLayout) setMobileLeftOpen(false)
                            }}
                            className="flex min-w-0 flex-1 items-center gap-2 pr-8 text-left focus-visible:outline-none"
                          >
                            {isWorking ? (
                              <Spinner
                                className="size-3.5 shrink-0 text-primary"
                                aria-label="Generating response"
                              />
                            ) : convo.visibility === 'private' ? (
                              <LockIcon
                                className="size-3.5 shrink-0 text-foreground/65"
                                aria-label="Private conversation"
                              />
                            ) : null}
                            <span className="flex min-w-0 flex-1 flex-col">
                              <span className="truncate font-sans text-[13px] font-medium leading-snug text-foreground">
                                {convo.title}
                              </span>
                              {isWorking && (
                                <span className="text-[11px] leading-tight text-primary">
                                  Generating…
                                </span>
                              )}
                            </span>
                          </button>

                          <div className="absolute right-1.5 top-1/2 flex -translate-y-1/2 items-center opacity-100 transition-opacity focus-within:opacity-100 [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:group-hover:opacity-100">
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="icon-xs"
                                  aria-label={`Options for ${convo.title}`}
                                  title="More options"
                                  data-testid={`kc-convo-menu-${convo.convo_uuid}`}
                                  className="text-foreground/75 hover:bg-card hover:text-foreground"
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
                                    {convo.visibility === 'private' ? (
                                      <LockIcon className="size-3.5 text-foreground/80" />
                                    ) : (
                                      <Share2Icon className="size-3.5 text-foreground/80" />
                                    )}
                                    <span className="flex-1">Visibility</span>
                                    <span className="text-xs font-medium capitalize text-foreground/70">
                                      {convo.visibility}
                                    </span>
                                  </DropdownMenuSubTrigger>
                                  <DropdownMenuSubContent
                                    data-workspace-theme={store.theme}
                                    className="w-48 font-sans"
                                  >
                                    <DropdownMenuRadioGroup
                                      value={convo.visibility}
                                      onValueChange={(val) =>
                                        void handleSetConversationVisibility(
                                          convo,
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
                                  onSelect={() => {
                                    setConvoTitleDraft(convo.title)
                                    setRenamingSidebarConvoUuid(convo.convo_uuid)
                                  }}
                                  className="text-sm"
                                >
                                  <PencilIcon className="size-3.5" />
                                  <span>Rename</span>
                                </DropdownMenuItem>
                                <DropdownMenuSeparator />
                                <DropdownMenuItem
                                  onSelect={() =>
                                    setPendingDelete({
                                      kind: 'conversation',
                                      id: convo.convo_uuid,
                                      label: convo.title,
                                    })
                                  }
                                  className="text-sm text-destructive focus:text-destructive"
                                >
                                  <Trash2Icon className="size-3.5" />
                                  <span>Delete</span>
                                </DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>
                          </div>
                        </>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </ResponsiveSidePanel>

        {/* CENTER PANEL: Agent Chatbot (shadcn AI Elements, zero Aurora UI) */}
        <main
          id="main-content"
          tabIndex={-1}
          aria-label="Workspace Agent Chat"
          className="relative flex min-w-0 flex-1 flex-col bg-background outline-none"
        >
          {/* Top Chat Header (matching Image 1 / ChatGPT clean style) */}
          {activeConversation && !isDraftConvo && displayMessages.length > 0 && (
            <div className="flex h-12 shrink-0 items-center justify-between border-b border-border/40 px-4 sm:px-6">
              <div className="flex min-w-0 items-center gap-2">
                {isRenamingConvo ? (
                  <input
                    type="text"
                    value={convoTitleDraft}
                    onChange={(e) => setConvoTitleDraft(e.target.value)}
                    onBlur={() => handleSaveConvoTitle(activeConversation.convo_uuid)}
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
                  <DropdownMenuContent data-workspace-theme={store.theme} align="end" className="w-52 font-sans">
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
                    <MessageScrollerItem className="flex w-full flex-1 flex-col items-center justify-center py-6">
                      <div className="flex flex-col items-center justify-center text-center">
                        <div
                          ref={emptyOrbRef}
                          className="relative mx-auto mb-5 size-40 sm:mb-6 sm:size-52 md:size-60"
                          data-testid="kc-chat-empty-orb"
                        >
                          <AgentOrb
                            styleType={currentOrbStyle}
                            variant="hero"
                            color={auraPalette.color}
                            midColor={auraPalette.midColor}
                            deepColor={auraPalette.deepColor}
                            backgroundColor="transparent"
                            cursorInteraction
                            className="size-full"
                          />
                        </div>
                        <h1
                          key={isTypingOnLanding ? 'listening' : welcomeGreetingIndex}
                          data-testid="kc-chat-welcome-greeting"
                          aria-live="polite"
                          className="max-w-xl px-4 text-center font-sans text-xl font-medium tracking-tight text-foreground sm:text-2xl motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 motion-safe:duration-300"
                        >
                          {isTypingOnLanding ? (
                            <span className="inline-flex items-baseline justify-center text-foreground/95">
                              <span>Listening</span>
                              <span
                                className="inline-flex w-[1.6ch] justify-start text-left text-primary"
                                aria-hidden="true"
                              >
                                <span
                                  className={cn(
                                    'transition-opacity duration-150',
                                    listeningDotCount >= 1
                                      ? 'opacity-100'
                                      : 'opacity-20',
                                  )}
                                >
                                  .
                                </span>
                                <span
                                  className={cn(
                                    'transition-opacity duration-150',
                                    listeningDotCount >= 2
                                      ? 'opacity-100'
                                      : 'opacity-20',
                                  )}
                                >
                                  .
                                </span>
                                <span
                                  className={cn(
                                    'transition-opacity duration-150',
                                    listeningDotCount >= 3
                                      ? 'opacity-100'
                                      : 'opacity-20',
                                  )}
                                >
                                  .
                                </span>
                              </span>
                            </span>
                          ) : (
                            currentWelcomeGreeting
                          )}
                        </h1>
                      </div>
                    </MessageScrollerItem>
                  ) : (
                    displayMessages.map((msg) => {
                      if (msg.type === 'human') {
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
                                <div className="flex items-center justify-end gap-2 self-end">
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
                                </div>
                              </MessageContent>
                            </Message>
                          </MessageScrollerItem>
                        )
                      }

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
                                pendingTraceSteps.length > 0 ? (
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
                                )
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
                                  {msg.status === 'cancelled' && (
                                    <div className="flex items-center gap-1.5">
                                      <Badge
                                        variant="outline"
                                        className="border-amber-500/40 bg-amber-500/10 font-mono text-[10px] uppercase text-amber-700 dark:text-amber-300"
                                      >
                                        Stopped
                                      </Badge>
                                    </div>
                                  )}
                                  <AgentMarkdown
                                    content={msg.content}
                                    animateTokens={isTokenStreaming}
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

          {/* Bottom Prompt Composer (Gemini/ChatGPT-style Tools menu + Deep Research suite selector) */}
          <ChatComposer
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
        </main>

        {/* RIGHT PANEL: Collapsible Sources & Artifacts Sidebar / Mobile Sheet */}
        <ResponsiveSidePanel
          side="right"
          isDesktop={isDesktopLayout}
          desktopOpen={rightSidebarOpen}
          mobileOpen={mobileRightOpen}
          onMobileOpenChange={setMobileRightOpen}
          title="Project Sources and Artifacts"
          theme={store.theme}
          asideClassName="flex w-80 shrink-0 flex-col border-l border-border bg-gradient-to-b from-sidebar via-sidebar to-sidebar/95 text-sidebar-foreground shadow-2xs sm:w-88"
        >
          {/* Sidebar Segmented Toggle Header (`Sources | Artifacts`) */}
          <div className="flex flex-col gap-2.5 border-b border-border bg-muted/25 px-3.5 py-3">
            <div
              role="tablist"
              aria-label="Right sidebar mode"
              className="grid grid-cols-2 gap-1 rounded-lg border border-border bg-card/80 p-1"
            >
              <button
                type="button"
                role="tab"
                aria-selected={rightSidebarTab === 'sources'}
                data-testid="kc-sidebar-tab-sources"
                onClick={() => setRightSidebarTab('sources')}
                className={cn(
                  'flex items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  rightSidebarTab === 'sources'
                    ? 'bg-primary text-primary-foreground shadow-2xs'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <DatabaseIcon className="size-3.5" />
                <span>Sources</span>
                <span
                  className={cn(
                    'rounded px-1.5 py-0.2 text-[11px] font-medium tabular-nums',
                    rightSidebarTab === 'sources'
                      ? 'bg-primary-foreground/20 text-primary-foreground'
                      : 'bg-muted text-foreground/80',
                  )}
                >
                  {projectDocuments.length}
                </span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={rightSidebarTab === 'artifacts'}
                data-testid="kc-sidebar-tab-artifacts"
                onClick={() => setRightSidebarTab('artifacts')}
                className={cn(
                  'flex items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-[13px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  rightSidebarTab === 'artifacts'
                    ? 'bg-primary text-primary-foreground shadow-2xs'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {activeJobs.some((j) => j.type === 'artifact') ? (
                  <Spinner className="size-3.5 shrink-0" />
                ) : (
                  <LayersIcon className="size-3.5" />
                )}
                <span>Artifacts</span>
                <span
                  className={cn(
                    'rounded px-1.5 py-0.2 text-[11px] font-medium tabular-nums',
                    rightSidebarTab === 'artifacts'
                      ? 'bg-primary-foreground/20 text-primary-foreground'
                      : 'bg-muted text-foreground/80',
                  )}
                >
                  {projectArtifacts.length}
                </span>
              </button>
            </div>

            {rightSidebarTab === 'artifacts' && (
              <div className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate text-xs text-foreground/75">
                  Generated workspace documents
                </span>
                <Button
                  type="button"
                  variant="secondary"
                  size="xs"
                  data-testid="kc-open-create-artifact-btn"
                  onClick={() => setCreateArtifactDialogOpen(true)}
                  className="h-7 shrink-0 px-2.5 text-xs font-medium"
                >
                  <PlusIcon data-icon="inline-start" />
                  New Artifact
                </Button>
              </div>
            )}
          </div>

          {rightSidebarTab === 'sources' ? (
            <>
              {/* Upload Documents Dropzone (`POST /upload`) */}
              <div className="border-b border-border p-3.5">
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  className="sr-only"
                  onChange={(e) => {
                    void handleUploadFiles(e.target.files, false)
                    e.target.value = ''
                  }}
                />

                <div
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault()
                    void handleUploadFiles(e.dataTransfer.files, false)
                  }}
                  className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-card/80 px-3.5 py-4 text-center transition-colors hover:border-primary/60 hover:bg-card"
                >
                  <div className="flex size-8 items-center justify-center rounded-md bg-muted text-primary">
                    {uploadingDoc || hasInFlightDocs ? (
                      <Spinner className="size-4" />
                    ) : (
                      <UploadIcon className="size-4" />
                    )}
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="text-[13.5px] font-semibold text-foreground">
                      Upload Source Documents
                    </span>
                    <span className="text-xs leading-relaxed text-foreground/75">
                      {SUPPORTED_EXTENSIONS.join(', ')}
                    </span>
                    <span className="text-xs font-medium text-foreground/65">
                      Max 5 MB
                    </span>
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    disabled={uploadingDoc}
                    onClick={() => fileInputRef.current?.click()}
                    className="mt-1 h-8 px-3 text-xs font-medium"
                  >
                    <PlusIcon data-icon="inline-start" />
                    {uploadingDoc || hasInFlightDocs
                      ? 'Preprocessing & chunking...'
                      : 'Select Files'}
                  </Button>
                </div>

                {uploadBanner && (
                  <div
                    role="status"
                    className={cn(
                      'mt-2 flex items-center justify-between gap-2 rounded-md border px-2.5 py-2 text-xs leading-snug',
                      uploadBanner.kind === 'ok'
                        ? 'border-primary/30 bg-primary/10 text-foreground'
                        : 'border-destructive/40 bg-destructive/10 text-destructive',
                    )}
                  >
                    <span className="line-clamp-2 min-w-0 [overflow-wrap:anywhere]">{uploadBanner.text}</span>
                    <button
                      type="button"
                      onClick={() => setUploadBanner(null)}
                      className="shrink-0 text-muted-foreground hover:text-foreground"
                      aria-label="Dismiss upload message"
                    >
                      <XIcon className="size-3.5" />
                    </button>
                  </div>
                )}
              </div>

              {/* Source Selection Controls Header (`conversation_excluded_sources`) */}
              <div className="flex items-center justify-between border-b border-border bg-muted/25 px-3.5 py-2">
                <span className="text-xs font-medium text-foreground tabular-nums">
                  Included: {includedDocuments.length} of {projectDocuments.length}
                </span>
                <div className="flex items-center gap-1">
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    onClick={handleSelectAllSources}
                    disabled={excludedDocUuids.length === 0}
                    className="h-7 px-2 text-xs font-medium text-foreground/85 hover:text-foreground disabled:text-muted-foreground/50"
                  >
                    All
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    onClick={handleClearAllSources}
                    disabled={includedDocuments.length === 0}
                    className="h-7 px-2 text-xs font-medium text-foreground/85 hover:text-foreground disabled:text-muted-foreground/50"
                  >
                    None
                  </Button>
                </div>
              </div>

              {/* Uploaded Documents List with Checkboxes */}
              <div className="flex min-w-0 flex-1 flex-col gap-2.5 overflow-x-hidden overflow-y-auto p-3">
                {inFlightProjectDocuments.length > 0 && (
                  <div
                    data-testid="kc-sources-processing-queue"
                    className="flex min-w-0 flex-col gap-1.5 rounded-lg border border-primary/30 bg-primary/5 p-2.5"
                  >
                    <div className="flex items-center justify-between text-xs font-medium text-primary">
                      <span className="flex items-center gap-1.5">
                        <Spinner className="size-3.5" />
                        Processing ({inFlightProjectDocuments.length})
                      </span>
                      <span className="text-[11px] text-foreground/70">Background</span>
                    </div>
                    <div className="flex min-w-0 flex-col gap-1.5">
                      {inFlightProjectDocuments.map((doc) => {
                        const matchingJob = activeJobs.find(
                          (j) =>
                            j.type === 'ingest' &&
                            (j.doc_uuid === doc.doc_uuid ||
                              j.payload?.doc_uuid === doc.doc_uuid),
                        )
                        const stageLabel =
                          matchingJob?.stage ||
                          matchingJob?.status ||
                          doc.status
                        const isCancelling = Boolean(
                          matchingJob &&
                          (cancellingJobId === matchingJob.job_id ||
                            matchingJob.cancel_requested),
                        )
                        return (
                          <div
                            key={doc.doc_uuid}
                            className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-border bg-card px-2.5 py-2 text-xs"
                          >
                            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                              <span
                                title={doc.filename}
                                className="truncate font-medium text-foreground"
                              >
                                {doc.filename}
                              </span>
                              <span className="text-[11px] capitalize text-foreground/70">
                                {isCancelling
                                  ? 'Cancelling...'
                                  : stageLabel.replace(/_/g, ' ')}
                              </span>
                            </div>
                            {matchingJob && (
                              <Button
                                type="button"
                                variant="ghost"
                                size="xs"
                                disabled={isCancelling}
                                onClick={() =>
                                  void handleCancelBackgroundJob(
                                    matchingJob.job_id,
                                  )
                                }
                                className="h-7 shrink-0 px-2 text-xs font-medium text-destructive hover:bg-destructive/10 hover:text-destructive"
                              >
                                Cancel
                              </Button>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )}

                {projectDocuments.length === 0 &&
                  inFlightProjectDocuments.length === 0 ? (
                  <Empty className="border border-dashed border-border bg-card/30 py-8">
                    <EmptyHeader>
                      <EmptyMedia variant="icon">
                        <FileTextIcon />
                      </EmptyMedia>
                      <EmptyTitle className="text-sm">No sources uploaded</EmptyTitle>
                      <EmptyDescription className="text-xs">
                        Upload PDFs, Markdown notes, tables, or architecture diagrams above to ground agent answers.
                      </EmptyDescription>
                    </EmptyHeader>
                  </Empty>
                ) : projectDocuments.length === 0 ? null : (
                  <div
                    role="group"
                    aria-label="Uploaded source documents"
                    className="flex min-w-0 flex-col gap-1.5"
                  >
                    {projectDocuments.map((doc) => {
                      const isIncluded = !excludedDocUuids.includes(doc.doc_uuid)
                      const checkboxId = `source-check-${doc.doc_uuid}`
                      const DocIcon =
                        doc.doc_kind === 'architecture_diagram' ||
                          doc.doc_kind === 'photo' ||
                          doc.doc_kind === 'screenshot'
                          ? ImageIcon
                          : doc.doc_kind === 'table'
                            ? FileSpreadsheetIcon
                            : FileTextIcon

                      return (
                        <div
                          key={doc.doc_uuid}
                          className={cn(
                            'group relative flex w-full min-w-0 items-center gap-2 rounded-md border px-2.5 py-2 transition-colors',
                            isIncluded
                              ? 'border-border/80 bg-card text-foreground hover:border-primary/50'
                              : 'border-border/40 bg-muted/20 text-muted-foreground opacity-65 hover:opacity-95',
                          )}
                        >
                          <Checkbox
                            id={checkboxId}
                            checked={isIncluded}
                            onCheckedChange={(checked) =>
                              handleToggleSourceDocument(
                                doc.doc_uuid,
                                checked === true,
                              )
                            }
                            className="shrink-0"
                          />
                          <label
                            htmlFor={checkboxId}
                            title={doc.filename}
                            className="flex min-w-0 flex-1 cursor-pointer items-center gap-1.5 text-[13px] font-medium leading-snug text-foreground"
                          >
                            <DocIcon className="size-3.5 shrink-0 text-primary" />
                            <span className="truncate">{doc.filename}</span>
                          </label>

                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-xs"
                            onClick={() =>
                              setPendingDelete({
                                kind: 'document',
                                id: doc.doc_uuid,
                                label: doc.filename,
                              })
                            }
                            aria-label={`Remove ${doc.filename}`}
                            title="Delete document from Knowledge Base & Knowledge Graph"
                            className="shrink-0 opacity-100 transition-opacity focus-visible:opacity-100 hover:text-destructive [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:group-hover:opacity-100"
                          >
                            <Trash2Icon />
                          </Button>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>

              {/* Sidebar Footer Quota Summary */}
              <div className="border-t border-border bg-card/70 px-3.5 py-2.5 text-xs text-foreground/80">
                <div className="flex items-center justify-between tabular-nums">
                  <span>Project Document Quota</span>
                  <span className="font-medium text-foreground">
                    {projectDocuments.length} / {project.max_docs} docs
                  </span>
                </div>
              </div>
            </>
          ) : (
            /* ARTIFACTS TAB PANEL */
            <>
              <div className="border-b border-border p-3.5">
                <div className="flex flex-col gap-2.5 rounded-lg border border-border bg-card/80 p-3.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex flex-col gap-1">
                      <span className="text-[13.5px] font-semibold text-foreground">
                        Project Artifacts
                      </span>
                      <span className="text-xs leading-relaxed text-foreground/75">
                        Generate grounded documents in .txt, .md, .pdf, or .docx format. Download locally or add to your Knowledge Base.
                      </span>
                    </div>
                    <FileCodeIcon className="size-4 shrink-0 text-primary" />
                  </div>
                  <Button
                    type="button"
                    variant="default"
                    size="sm"
                    onClick={() => setCreateArtifactDialogOpen(true)}
                    className="mt-0.5 h-8 w-full justify-center text-xs font-medium"
                  >
                    <SparklesIcon data-icon="inline-start" />
                    Generate Artifact
                  </Button>
                </div>

                {artifactBanner && (
                  <div
                    role="status"
                    className={cn(
                      'mt-2 flex flex-col gap-2 rounded-md border px-2.5 py-2 text-xs leading-snug',
                      artifactBanner.kind === 'ok'
                        ? 'border-primary/30 bg-primary/10 text-foreground'
                        : 'border-destructive/40 bg-destructive/10 text-destructive',
                    )}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="line-clamp-2 min-w-0 [overflow-wrap:anywhere]">
                        {artifactBanner.text}
                      </span>
                      <button
                        type="button"
                        onClick={() => setArtifactBanner(null)}
                        className="shrink-0 text-muted-foreground hover:text-foreground"
                        aria-label="Dismiss artifact message"
                      >
                        <XIcon className="size-3.5" />
                      </button>
                    </div>
                    {artifactBanner.artifact && (
                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          onClick={() =>
                            void handleDownloadArtifact(
                              artifactBanner.artifact!.uuid,
                              artifactBanner.artifact!.format,
                            )
                          }
                          className="h-7 px-2 text-xs font-medium"
                        >
                          <DownloadIcon data-icon="inline-start" />
                          Download .{artifactBanner.artifact.format.toUpperCase()}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          onClick={() =>
                            void handlePreviewArtifact(artifactBanner.artifact!.uuid)
                          }
                          className="h-7 px-2 text-xs font-medium"
                        >
                          <EyeIcon data-icon="inline-start" />
                          Preview
                        </Button>
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="flex min-w-0 flex-1 flex-col gap-2.5 overflow-x-hidden overflow-y-auto p-3">
                {activeJobs.filter((j) => j.type === 'artifact').length > 0 && (
                  <div
                    data-testid="kc-artifacts-processing-queue"
                    className="flex min-w-0 flex-col gap-1.5 rounded-lg border border-primary/30 bg-primary/5 p-2.5"
                  >
                    <div className="flex items-center justify-between text-xs font-medium text-primary">
                      <span className="flex items-center gap-1.5">
                        <Spinner className="size-3.5" />
                        Synthesizing Artifacts
                      </span>
                      <span className="text-[11px] text-foreground/70">Background</span>
                    </div>
                    <div className="flex min-w-0 flex-col gap-1.5">
                      {activeJobs
                        .filter((j) => j.type === 'artifact')
                        .map((job) => {
                          const title =
                            typeof job.payload?.title === 'string' &&
                              job.payload.title
                              ? job.payload.title
                              : 'Project Artifact'
                          const jobFormat =
                            typeof job.payload?.format === 'string' && job.payload.format
                              ? job.payload.format
                              : typeof job.payload?.preferred_format === 'string' &&
                                job.payload.preferred_format
                                ? job.payload.preferred_format
                                : null
                          const isCancelling =
                            cancellingJobId === job.job_id ||
                            job.cancel_requested
                          return (
                            <div
                              key={job.job_id}
                              className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-border bg-card px-2.5 py-2 text-xs"
                            >
                              <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                                <span
                                  title={title}
                                  className="truncate font-medium text-foreground"
                                >
                                  {title}
                                </span>
                                <span className="text-[11px] text-foreground/70">
                                  <span className="capitalize">
                                    {isCancelling
                                      ? 'Cancelling...'
                                      : (job.stage || job.status).replace(
                                        /_/g,
                                        ' ',
                                      )}
                                  </span>
                                  {jobFormat && (
                                    <span className="uppercase">
                                      {' '}
                                      · .{jobFormat}
                                    </span>
                                  )}
                                </span>
                              </div>
                              <Button
                                type="button"
                                variant="ghost"
                                size="xs"
                                disabled={isCancelling}
                                onClick={() =>
                                  void handleCancelBackgroundJob(job.job_id)
                                }
                                className="h-7 shrink-0 px-2 text-xs font-medium text-destructive hover:bg-destructive/10 hover:text-destructive"
                              >
                                Cancel
                              </Button>
                            </div>
                          )
                        })}
                    </div>
                  </div>
                )}

                {projectArtifacts.length === 0 &&
                  activeJobs.filter((j) => j.type === 'artifact').length === 0 ? (
                  <Empty className="border border-dashed border-border bg-card/30 py-8">
                    <EmptyHeader>
                      <EmptyMedia variant="icon">
                        <LayersIcon />
                      </EmptyMedia>
                      <EmptyTitle className="text-sm">No artifacts yet</EmptyTitle>
                      <EmptyDescription className="text-xs">
                        Ask the agent in chat to create a document, or click &ldquo;Generate Artifact&rdquo; above.
                      </EmptyDescription>
                    </EmptyHeader>
                  </Empty>
                ) : projectArtifacts.length === 0 ? null : (
                  <div className="flex min-w-0 flex-col gap-2.5">
                    {projectArtifacts.map((art) => {
                      const isPromoting = promotingArtifactId === art.artifact_uuid
                      const preferredFmt = (
                        art.preferred_format ||
                        art.format ||
                        'md'
                      ).toUpperCase()
                      return (
                        <div
                          key={art.artifact_uuid}
                          className="flex min-w-0 flex-col gap-2.5 rounded-lg border border-border bg-card p-3 transition-colors hover:border-primary/50"
                        >
                          <div className="flex min-w-0 items-start justify-between gap-2">
                            <button
                              type="button"
                              onClick={() => void handlePreviewArtifact(art.artifact_uuid)}
                              className="flex min-w-0 flex-1 flex-col gap-1 text-left"
                            >
                              <span
                                title={art.title}
                                className="line-clamp-2 text-[13.5px] font-semibold leading-snug text-foreground hover:text-primary [overflow-wrap:anywhere]"
                              >
                                {art.title}
                              </span>
                              <div className="flex flex-wrap items-center gap-1.5 text-xs text-foreground/75 tabular-nums">
                                <Badge
                                  variant="secondary"
                                  className="border border-border/80 px-1.5 py-0.5 text-[11px] font-medium uppercase text-foreground/90"
                                >
                                  .{preferredFmt}
                                </Badge>
                                <span>v{art.current_version}</span>
                              </div>
                            </button>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-xs"
                              onClick={() =>
                                setPendingDelete({
                                  kind: 'artifact',
                                  id: art.artifact_uuid,
                                  label: art.title,
                                })
                              }
                              aria-label={`Delete ${art.title}`}
                              title="Delete artifact"
                              className="shrink-0 text-muted-foreground hover:text-destructive"
                            >
                              <Trash2Icon />
                            </Button>
                          </div>

                          <div className="flex flex-wrap items-center gap-1.5 border-t border-border/70 pt-2.5">
                            <Button
                              type="button"
                              variant="outline"
                              size="xs"
                              onClick={() => void handlePreviewArtifact(art.artifact_uuid)}
                              className="h-7 px-2.5 text-xs font-medium"
                            >
                              <EyeIcon data-icon="inline-start" />
                              Preview
                            </Button>

                            {/* Install / Download Dropdown (TXT / MD / PDF / DOCX) */}
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="xs"
                                  className="h-7 px-2.5 text-xs font-medium"
                                  disabled={
                                    exportingArtifactKey !== null &&
                                    exportingArtifactKey.startsWith(art.artifact_uuid)
                                  }
                                >
                                  <DownloadIcon data-icon="inline-start" />
                                  Install
                                  <ChevronDownIcon data-icon="inline-end" />
                                </Button>
                              </DropdownMenuTrigger>
                              <DropdownMenuContent
                                data-workspace-theme={store.theme}
                                align="start"
                                className="w-48 font-sans"
                              >
                                <DropdownMenuLabel className="text-xs text-foreground/75">
                                  Download Format
                                </DropdownMenuLabel>
                                <DropdownMenuItem
                                  onClick={() =>
                                    void handleDownloadArtifact(art.artifact_uuid, 'txt')
                                  }
                                >
                                  Plain Text (.txt)
                                </DropdownMenuItem>
                                <DropdownMenuItem
                                  onClick={() =>
                                    void handleDownloadArtifact(art.artifact_uuid, 'md')
                                  }
                                >
                                  Markdown (.md)
                                </DropdownMenuItem>
                                <DropdownMenuItem
                                  onClick={() =>
                                    void handleDownloadArtifact(art.artifact_uuid, 'pdf')
                                  }
                                >
                                  PDF Document (.pdf)
                                </DropdownMenuItem>
                                <DropdownMenuItem
                                  onClick={() =>
                                    void handleDownloadArtifact(art.artifact_uuid, 'docx')
                                  }
                                >
                                  Word Document (.docx)
                                </DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>

                            {/* Add to Knowledge Base button */}
                            <Button
                              type="button"
                              variant="secondary"
                              size="xs"
                              disabled={isPromoting}
                              onClick={() => void handlePromoteArtifactToKb(art)}
                              className="h-7 px-2.5 text-xs font-medium"
                              title="Index this artifact into the project Knowledge Base"
                            >
                              {isPromoting ? (
                                <Spinner className="size-3" />
                              ) : (
                                <DatabaseIcon data-icon="inline-start" />
                              )}
                              Add to KB
                            </Button>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>

              <div className="border-t border-border bg-card/70 px-3.5 py-2.5 text-xs text-foreground/80">
                <div className="flex items-center justify-between tabular-nums">
                  <span>Project Artifacts</span>
                  <span className="font-medium text-foreground">{projectArtifacts.length} saved</span>
                </div>
              </div>
            </>
          )}
        </ResponsiveSidePanel>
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
              Generate Artifact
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
              <div className="flex items-center justify-center gap-2 py-12 text-sm text-foreground/75">
                <Spinner className="size-4 text-primary" />
                <span>Loading artifact content...</span>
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
              <div className="flex items-center justify-center gap-2 py-12 text-xs text-muted-foreground">
                <Spinner className="size-4 text-primary" />
                <span>Loading indexed passages...</span>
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
              <span>Data Training Notice</span>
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
    </div>
  )
}

export default ProjectWorkspacePage

