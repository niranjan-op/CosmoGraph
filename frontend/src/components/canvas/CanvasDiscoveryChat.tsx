import React, { useRef, useState } from 'react'
import {
  ArrowUpIcon,
  CheckCircle2Icon,
  CheckIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  CircleDashedIcon,
  CompassIcon,
  CpuIcon,
  FileTextIcon,
  GlobeIcon,
  HelpCircleIcon,
  LayersIcon,
  ListChecksIcon,
  MessageSquareIcon,
  MessageSquarePlusIcon,
  NotebookTextIcon,
  PanelRightCloseIcon,
  PaperclipIcon,
  QuoteIcon,
  SlidersHorizontalIcon,
  SquareIcon,
  Trash2Icon,
  TriangleAlertIcon,
  WrenchIcon,
  XIcon,
} from 'lucide-react'
import { VisitedResourcesPane } from '../shared/VisitedResourcesPane'
import type { VisitedResourceItem } from '@/lib/workspaceStore'
import { AgentMarkdown } from '../chat/AgentMarkdown'
import { GraphLoader } from '../shared/GraphLoader'
import type { StagedAttachment } from '../chat/ChatComposer'
import {
  Attachment,
  AttachmentAction,
  AttachmentActions,
  AttachmentContent,
  AttachmentGroup,
  AttachmentMedia,
  AttachmentTitle,
} from '../ui/attachment'
import { Badge } from '../ui/badge'
import { Bubble, BubbleContent } from '../ui/bubble'
import { Button } from '../ui/button'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '../ui/collapsible'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/dialog'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '../ui/field'
import { Textarea } from '../ui/textarea'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu'
import { HoverCard, HoverCardContent, HoverCardTrigger } from '../ui/hover-card'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from '../ui/input-group'
import { Progress } from '../ui/progress'
import { Separator } from '../ui/separator'
import { Message, MessageContent } from '../ui/message'
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from '../ui/message-scroller'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../ui/select'
import { Spinner } from '../ui/spinner'
import { Trace, TraceIcon, TraceLine, TraceTitle } from '../ui/trace'
import { extractClipboardFiles } from '@/lib/clipboard'
import { EFFORTS, MODELS } from '@/lib/modelCatalog'
import type { EffortLevel } from '@/lib/workspaceStore'
import { CanvasCardView } from './CanvasCards'
import { OpenQuestionsPane } from './OpenQuestionsPane'
import {
  AnsweredQuestionsCard,
  parseAnsweredQuestionsMessage,
} from './QuestionDeckCard'
import type {
  CanvasCard,
  CanvasMessageRecord,
  CanvasPhase,
  CanvasThreadSummary,
  CanvasTraceStep,
  DiscoveryQuestion,
  FeatureItem,
  FeatureStatus,
  QuotedCanvasElement,
} from './types'

export interface CanvasDiscoveryChatProps {
  theme: 'light' | 'dark'
  phase: CanvasPhase
  messages: CanvasMessageRecord[]
  cards: CanvasCard[]
  features: FeatureItem[]
  pendingQuestions: DiscoveryQuestion[]
  streamingText: string
  streamingTraces: CanvasTraceStep[]
  sending: boolean
  promptInput: string
  onPromptInputChange: (val: string) => void
  stagedAttachments: StagedAttachment[]
  onUploadFiles: (files: FileList | File[] | null) => void
  onRemoveAttachment: (id: string) => void
  extractingAttachment: boolean
  quotedElements: QuotedCanvasElement[]
  onRemoveQuotedElement: (id: string) => void
  onClearQuotedElements: () => void
  onCollapseChat?: () => void
  selectedModel: string
  onSelectModel: (modelId: string) => void
  selectedEffort: EffortLevel
  onSelectEffort: (effort: EffortLevel) => void
  webSearchEnabled: boolean
  onToggleWebSearch: () => void
  hasSerpApiKey?: boolean
  onOpenKeysSettings?: () => void
  onSend: () => void
  onStop: () => void
  onSubmitQuestionAnswers: (formattedAnswer: string, answeredIds?: string[]) => void
  onSkipQuestions: () => void
  onDismissQuestions: (questionIds?: string[]) => void
  busyCardAction: boolean
  onAdoptCard: (cardId: string, optionId?: string) => void
  onSkipCard: (cardId: string) => void
  onSwitchPhase: (phase: CanvasPhase) => void
  onUpdateFeatureStatus: (featureId: string, status: FeatureStatus) => void
  onOpenVault: () => void
  visitedResources?: VisitedResourceItem[]
  isConvoWindowFull?: boolean
  convoMessageCount?: number
  maxConvoMessages?: number
  contextPercent?: number
  convoWindowPercent?: number
  totalConvoTokens?: number
  compactedMsgCount?: number
  compactingConvo?: boolean
  canCompactConvo?: boolean
  docCount?: number
  onCompactConversation?: () => void
  onStartFreshCanvasWithMemory?: () => void
  activeConvoUuid?: string | null
  activeThreadTitle?: string
  activeBoardUuid?: string | null
  activeBoardTitle?: string | null
  activeBoardMemory?: string
  activeBoardUserNotes?: string
  activeBoardMemoryUpdatedAt?: string | null
  onSaveBoardMemory?: (payload: {
    userMemoryNotes: string
    memorySummary: string
  }) => Promise<void>
  threads?: CanvasThreadSummary[]
  creatingThread?: boolean
  onSelectThread?: (thread: CanvasThreadSummary) => void
  onCreateThread?: (opts?: { boardUuid?: string | null }) => void
  onDeleteThread?: (convoUuid: string) => void
}

export function CanvasDiscoveryChat({
  theme,
  phase,
  messages,
  cards,
  features,
  pendingQuestions,
  streamingText,
  streamingTraces,
  sending,
  promptInput,
  onPromptInputChange,
  stagedAttachments,
  onUploadFiles,
  onRemoveAttachment,
  extractingAttachment,
  quotedElements,
  onRemoveQuotedElement,
  onClearQuotedElements,
  onCollapseChat,
  selectedModel,
  onSelectModel,
  selectedEffort,
  onSelectEffort,
  webSearchEnabled,
  onToggleWebSearch,
  hasSerpApiKey = true,
  onOpenKeysSettings,
  onSend,
  onStop,
  onSubmitQuestionAnswers,
  onSkipQuestions,
  onDismissQuestions,
  busyCardAction,
  onAdoptCard,
  onSkipCard,
  onSwitchPhase,
  onUpdateFeatureStatus,
  onOpenVault,
  visitedResources = [],
  isConvoWindowFull = false,
  convoMessageCount = 0,
  maxConvoMessages = 200,
  contextPercent = 2,
  convoWindowPercent = 0,
  totalConvoTokens = 0,
  compactedMsgCount = 0,
  compactingConvo = false,
  canCompactConvo = false,
  docCount = 0,
  onCompactConversation,
  onStartFreshCanvasWithMemory,
  activeConvoUuid = null,
  activeThreadTitle,
  activeBoardUuid = null,
  activeBoardTitle = null,
  activeBoardMemory = '',
  activeBoardUserNotes = '',
  activeBoardMemoryUpdatedAt = null,
  onSaveBoardMemory,
  threads = [],
  creatingThread = false,
  onSelectThread,
  onCreateThread,
  onDeleteThread,
}: CanvasDiscoveryChatProps): React.ReactElement {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [checklistOpen, setChecklistOpen] = useState(false)
  const [rightView, setRightView] = useState<'chat' | 'questions' | 'referred'>('chat')
  const [boardMemoryOpen, setBoardMemoryOpen] = useState(false)
  const [userNotesDraft, setUserNotesDraft] = useState('')
  const [boardMemoryDraft, setBoardMemoryDraft] = useState('')
  const [savingBoardMemory, setSavingBoardMemory] = useState(false)

  const agreedCount = features.filter((f) => f.status === 'agreed').length
  const openCount = features.filter((f) => f.status === 'open').length

  const latestAnsweredAiId = (() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const m = messages[i]
      if (m.type === 'ai' && m.status === 'answered') return m.message_uuid
    }
    return null
  })()
  const lastMessageIsHuman = messages.length > 0 && messages[messages.length - 1].type === 'human'

  const cardsByMessage = new Map<string, CanvasCard[]>()
  const unattachedCards: CanvasCard[] = []
  for (const c of cards) {
    if (c.kind === 'phase_transition' || c.status === 'skipped') continue
    if (
      (c.kind === 'analogy' || c.kind === 'tradeoff') &&
      c.status === 'proposed' &&
      (sending ||
        lastMessageIsHuman ||
        (c.message_uuid && latestAnsweredAiId && c.message_uuid !== latestAnsweredAiId))
    ) {
      continue
    }
    if (c.message_uuid) {
      const list = cardsByMessage.get(c.message_uuid) || []
      list.push(c)
      cardsByMessage.set(c.message_uuid, list)
    } else {
      unattachedCards.push(c)
    }
  }

  const currentModelLabel =
    MODELS.find((m) => m.id === selectedModel)?.label || selectedModel || 'Auto'

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>): void => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if (!sending && !isConvoWindowFull && (promptInput.trim() || stagedAttachments.length > 0)) {
        onSend()
      }
    }
  }

  const openQuestionCount = pendingQuestions.length
  const hasPendingQuestions = openQuestionCount > 0 && !sending
  const hasBoardMemoryContent = Boolean(
    activeBoardUserNotes.trim() || activeBoardMemory.trim(),
  )
  const activeThread =
    threads.find((t) => t.convo_uuid === activeConvoUuid) || threads[0] || null
  const boardScopedThreads = activeBoardUuid
    ? threads.filter((t) => t.board_uuid === activeBoardUuid)
    : []
  const otherThreads = activeBoardUuid
    ? threads.filter((t) => t.board_uuid !== activeBoardUuid)
    : threads
  const displayedThreadTitle =
    activeThread?.title || activeThreadTitle || (activeBoardTitle ? `${activeBoardTitle} Chat` : 'Canvas Chat')
  const isCurrentThreadBoardScoped = Boolean(activeThread?.board_uuid)

  return (
    <div className="flex h-full min-h-0 flex-col bg-card/95 text-foreground">
      {/* Phase & Collapsible Feature Checklist Header */}
      <Collapsible
        open={checklistOpen}
        onOpenChange={setChecklistOpen}
        className="shrink-0 border-b border-border/80 bg-sidebar px-3.5 py-2.5 text-sidebar-foreground"
      >
        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 flex-wrap items-center gap-1.5">
              <Badge variant="outline" className="h-auto px-2 py-0.5 text-[13px] font-medium">
                {phase === 'inception' ? 'Phase 1 · Inception' : 'Phase 2 · System Design'}
              </Badge>
              {features.length > 0 && rightView === 'chat' && (
                <CollapsibleTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-7 gap-1 px-2 text-[13px] font-medium"
                  >
                    <ListChecksIcon data-icon="inline-start" />
                    <span>
                      {agreedCount}/{features.length} agreed
                      {openCount > 0 ? ` · ${openCount} open` : ''}
                    </span>
                    {checklistOpen ? (
                      <ChevronDownIcon data-icon="inline-end" />
                    ) : (
                      <ChevronRightIcon data-icon="inline-end" />
                    )}
                  </Button>
                </CollapsibleTrigger>
              )}
            </div>

            {onCollapseChat && (
              <Button
                type="button"
                variant="outline"
                size="icon"
                onClick={onCollapseChat}
                aria-label="Collapse chat panel"
                title="Collapse chat panel"
                data-testid="kc-canvas-collapse-chat-btn"
                className="size-8 shrink-0 text-muted-foreground hover:text-foreground"
              >
                <PanelRightCloseIcon className="size-4" aria-hidden="true" />
              </Button>
            )}
          </div>

          <div className="flex items-center">
            <div
              role="tablist"
              aria-label="Discovery side pane view"
              className="inline-flex max-w-full items-center gap-0.5 overflow-x-auto rounded-lg border border-border/80 bg-muted/60 p-0.5"
            >
              <button
                type="button"
                role="tab"
                aria-selected={rightView === 'chat'}
                data-testid="kc-canvas-pane-tab-chat"
                onClick={() => setRightView('chat')}
                className={
                  rightView === 'chat'
                    ? 'inline-flex h-7 items-center gap-1.5 rounded-md bg-background px-2.5 text-[13px] font-medium text-foreground shadow-2xs ring-1 ring-border/70'
                    : 'inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[13px] font-medium text-muted-foreground hover:text-foreground'
                }
              >
                <MessageSquareIcon className="size-3.5 shrink-0" aria-hidden="true" />
                <span>Chat</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={rightView === 'questions'}
                aria-label={
                  openQuestionCount > 0
                    ? `Questions (${openQuestionCount} open)`
                    : 'Questions'
                }
                data-testid="kc-canvas-pane-tab-questions"
                onClick={() => setRightView('questions')}
                className={
                  rightView === 'questions'
                    ? 'inline-flex h-7 items-center gap-1.5 rounded-md bg-background px-2.5 text-[13px] font-medium text-foreground shadow-2xs ring-1 ring-border/70'
                    : 'inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[13px] font-medium text-muted-foreground hover:text-foreground'
                }
              >
                <HelpCircleIcon className="size-3.5 shrink-0" aria-hidden="true" />
                <span>Questions</span>
                {openQuestionCount > 0 ? (
                  <span
                    data-testid="kc-canvas-questions-badge"
                    className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 font-mono text-[10px] font-semibold text-primary-foreground tabular-nums"
                  >
                    {openQuestionCount}
                  </span>
                ) : (
                  <span className="text-xs opacity-65 tabular-nums">0</span>
                )}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={rightView === 'referred'}
                data-testid="kc-canvas-pane-tab-referred"
                onClick={() => setRightView('referred')}
                className={
                  rightView === 'referred'
                    ? 'inline-flex h-7 items-center gap-1.5 rounded-md bg-background px-2.5 text-[13px] font-medium text-foreground shadow-2xs ring-1 ring-border/70'
                    : 'inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[13px] font-medium text-muted-foreground hover:text-foreground'
                }
              >
                <CompassIcon className="size-3.5 shrink-0" aria-hidden="true" />
                <span>Referred</span>
                <span className="text-xs opacity-75 tabular-nums">
                  {visitedResources.length}
                </span>
              </button>
            </div>
          </div>
        </div>

        {/* Board Chat Thread Switcher & 1-Click New Chat Row */}
        {rightView === 'chat' && (onSelectThread || onCreateThread) && (
          <>
            <Separator className="my-2 opacity-70" />
            <div className="flex items-center justify-between gap-2">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    disabled={sending || creatingThread}
                    data-testid="kc-canvas-thread-switcher"
                    aria-label={`Switch chat thread (${displayedThreadTitle})`}
                    className="h-7 min-w-0 flex-1 justify-between gap-1.5 px-2 text-xs font-medium"
                  >
                    <span className="flex min-w-0 items-center gap-1.5">
                      <MessageSquareIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
                      <span className="truncate text-foreground">{displayedThreadTitle}</span>
                      <Badge
                        variant="secondary"
                        className="h-4 shrink-0 px-1.5 text-[10px] font-normal tabular-nums"
                      >
                        {isCurrentThreadBoardScoped ? 'Board' : 'Session'}
                        {threads.length > 1 ? ` · ${threads.length}` : ''}
                      </Badge>
                    </span>
                    <ChevronDownIcon className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent
                  data-workspace-theme={theme}
                  align="start"
                  className="w-72"
                >
                  {boardScopedThreads.length > 0 && (
                    <>
                      <DropdownMenuLabel className="text-xs font-medium text-muted-foreground">
                        On {activeBoardTitle || 'this board'} ({boardScopedThreads.length})
                      </DropdownMenuLabel>
                      <DropdownMenuGroup className="max-h-44 overflow-y-auto">
                        {boardScopedThreads.map((t) => {
                          const isActive = t.convo_uuid === activeConvoUuid
                          return (
                            <DropdownMenuItem
                              key={t.convo_uuid}
                              onClick={() => onSelectThread?.(t)}
                              className="flex items-center justify-between gap-2 text-xs"
                            >
                              <span className="flex min-w-0 items-center gap-1.5">
                                {isActive ? (
                                  <CheckIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
                                ) : (
                                  <span className="size-3.5 shrink-0" aria-hidden="true" />
                                )}
                                <span className={isActive ? 'truncate font-semibold text-primary' : 'truncate'}>
                                  {t.title}
                                </span>
                              </span>
                              <Badge variant="secondary" className="h-4 shrink-0 px-1.5 font-mono text-[10px] tabular-nums">
                                {t.message_count}
                              </Badge>
                            </DropdownMenuItem>
                          )
                        })}
                      </DropdownMenuGroup>
                      <DropdownMenuSeparator />
                    </>
                  )}
                  {otherThreads.length > 0 && (
                    <>
                      <DropdownMenuLabel className="text-xs font-medium text-muted-foreground">
                        {boardScopedThreads.length > 0 ? 'Session & other boards' : `Session threads (${otherThreads.length})`}
                      </DropdownMenuLabel>
                      <DropdownMenuGroup className="max-h-44 overflow-y-auto">
                        {otherThreads.map((t) => {
                          const isActive = t.convo_uuid === activeConvoUuid
                          return (
                            <DropdownMenuItem
                              key={t.convo_uuid}
                              onClick={() => onSelectThread?.(t)}
                              className="flex items-center justify-between gap-2 text-xs"
                            >
                              <span className="flex min-w-0 flex-1 items-center gap-1.5">
                                {isActive ? (
                                  <CheckIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
                                ) : (
                                  <span className="size-3.5 shrink-0" aria-hidden="true" />
                                )}
                                <span className="flex min-w-0 flex-col">
                                  <span className={isActive ? 'truncate font-semibold text-primary' : 'truncate'}>
                                    {t.title}
                                  </span>
                                  <span className="truncate text-[10px] text-muted-foreground">
                                    {t.board_title ? `Board: ${t.board_title}` : 'All boards in session'}
                                  </span>
                                </span>
                              </span>
                              <Badge variant="secondary" className="h-4 shrink-0 px-1.5 font-mono text-[10px] tabular-nums">
                                {t.message_count}
                              </Badge>
                            </DropdownMenuItem>
                          )
                        })}
                      </DropdownMenuGroup>
                    </>
                  )}
                  {onCreateThread && (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuGroup>
                        {activeBoardUuid && (
                          <DropdownMenuItem
                            data-testid="kc-canvas-menu-new-board-thread"
                            onClick={() => onCreateThread({ boardUuid: activeBoardUuid })}
                            className="gap-2 text-xs font-medium text-primary"
                          >
                            <MessageSquarePlusIcon className="size-3.5" aria-hidden="true" />
                            <span>New chat on {activeBoardTitle || 'this board'}</span>
                          </DropdownMenuItem>
                        )}
                        <DropdownMenuItem
                          data-testid="kc-canvas-menu-new-session-thread"
                          onClick={() => onCreateThread({ boardUuid: null })}
                          className="gap-2 text-xs"
                        >
                          <LayersIcon className="size-3.5" aria-hidden="true" />
                          <span>New chat across all boards</span>
                        </DropdownMenuItem>
                      </DropdownMenuGroup>
                    </>
                  )}
                  {onDeleteThread && activeConvoUuid && threads.length > 1 && (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuGroup>
                        <DropdownMenuItem
                          data-testid="kc-canvas-menu-delete-thread"
                          onClick={() => onDeleteThread(activeConvoUuid)}
                          className="gap-2 text-xs text-destructive focus:text-destructive"
                        >
                          <Trash2Icon className="size-3.5" aria-hidden="true" />
                          <span>Delete current chat thread</span>
                        </DropdownMenuItem>
                      </DropdownMenuGroup>
                    </>
                  )}
                </DropdownMenuContent>
              </DropdownMenu>

              {onSaveBoardMemory && activeBoardUuid && (
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  disabled={sending}
                  onClick={() => {
                    setUserNotesDraft(activeBoardUserNotes || '')
                    setBoardMemoryDraft(activeBoardMemory || '')
                    setBoardMemoryOpen(true)
                  }}
                  data-testid="kc-canvas-board-memory-btn"
                  aria-label={`View or edit board memory for ${activeBoardTitle || 'current board'}`}
                  title={
                    hasBoardMemoryContent
                      ? `Board memory active for ${activeBoardTitle || 'this board'} — click to view or edit`
                      : `Add persistent context for ${activeBoardTitle || 'this board'}`
                  }
                  className="relative h-7 shrink-0 px-2 text-xs font-medium text-muted-foreground hover:text-foreground"
                >
                  <NotebookTextIcon data-icon="inline-start" />
                  <span className="hidden sm:inline">Memory</span>
                  {hasBoardMemoryContent && (
                    <span
                      aria-hidden="true"
                      className="size-1.5 rounded-full bg-primary"
                    />
                  )}
                </Button>
              )}

              {onCreateThread && (
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  disabled={sending || creatingThread}
                  onClick={() => onCreateThread({ boardUuid: activeBoardUuid })}
                  data-testid="kc-canvas-new-thread-btn"
                  aria-label={
                    activeBoardTitle
                      ? `New chat on ${activeBoardTitle}`
                      : 'New chat on current board'
                  }
                  className="h-7 shrink-0 px-2.5 text-xs font-medium"
                >
                  {creatingThread ? (
                    <Spinner data-icon="inline-start" />
                  ) : (
                    <MessageSquarePlusIcon data-icon="inline-start" />
                  )}
                  <span>New chat</span>
                </Button>
              )}
            </div>
          </>
        )}

        <Dialog open={boardMemoryOpen} onOpenChange={setBoardMemoryOpen}>
          <DialogContent data-workspace-theme={theme} className="sm:max-w-xl">
            <DialogHeader>
              <DialogTitle>
                Board Memory — {activeBoardTitle || 'Active Board'}
              </DialogTitle>
              <DialogDescription>
                Co-authored by you and the agent for this board, shared across all chat threads on it alongside your workspace documents (Vector RAG) and Knowledge Graph.
              </DialogDescription>
            </DialogHeader>
            <form
              onSubmit={(e) => {
                e.preventDefault()
                if (!onSaveBoardMemory) return
                setSavingBoardMemory(true)
                void onSaveBoardMemory({
                  userMemoryNotes: userNotesDraft.trim(),
                  memorySummary: boardMemoryDraft.trim(),
                })
                  .then(() => setBoardMemoryOpen(false))
                  .finally(() => setSavingBoardMemory(false))
              }}
              className="flex flex-col gap-4"
            >
              <FieldGroup>
                <Field>
                  <FieldLabel htmlFor="kc-board-user-notes-textarea">
                    Your Notes &amp; Pinned Context
                  </FieldLabel>
                  <Textarea
                    id="kc-board-user-notes-textarea"
                    rows={4}
                    maxLength={2000}
                    value={userNotesDraft}
                    onChange={(e) => setUserNotesDraft(e.target.value)}
                    placeholder="Record decisions made offline, hard constraints, or context the agent must always remember for this board…"
                    className="resize-y font-sans text-xs leading-relaxed"
                  />
                  <FieldDescription className="flex items-center justify-between text-[11px] tabular-nums">
                    <span>Always honored by the model and never overwritten automatically.</span>
                    <span>{userNotesDraft.length}/2000</span>
                  </FieldDescription>
                </Field>

                <Field>
                  <FieldLabel htmlFor="kc-board-memory-textarea">
                    Agent Rolling Memory
                  </FieldLabel>
                  <Textarea
                    id="kc-board-memory-textarea"
                    rows={5}
                    maxLength={2000}
                    value={boardMemoryDraft}
                    onChange={(e) => setBoardMemoryDraft(e.target.value)}
                    placeholder="- Goal of this board&#10;- Key decisions, constraints, and rejected options&#10;- Links to already-implemented Graph/RAG components"
                    className="resize-y font-sans text-xs leading-relaxed"
                  />
                  <FieldDescription className="flex items-center justify-between text-[11px] tabular-nums">
                    <span>
                      {activeBoardMemoryUpdatedAt
                        ? `Last updated ${new Date(activeBoardMemoryUpdatedAt).toLocaleString()}`
                        : 'Auto-updated after agent turns — you can refine or correct it anytime.'}
                    </span>
                    <span>{boardMemoryDraft.length}/2000</span>
                  </FieldDescription>
                </Field>
              </FieldGroup>
              <DialogFooter className="gap-2">
                {Boolean(userNotesDraft.trim() || boardMemoryDraft.trim()) && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={savingBoardMemory}
                    onClick={() => {
                      setUserNotesDraft('')
                      setBoardMemoryDraft('')
                    }}
                    className="mr-auto text-xs text-muted-foreground"
                  >
                    Clear both
                  </Button>
                )}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setBoardMemoryOpen(false)}
                >
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={savingBoardMemory}>
                  {savingBoardMemory ? (
                    <>
                      <Spinner data-icon="inline-start" />
                      <span>Saving…</span>
                    </>
                  ) : (
                    <span>Save Board Memory</span>
                  )}
                </Button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>

        <CollapsibleContent>
          <div className="mt-2 flex max-h-48 flex-col gap-1.5 overflow-y-auto border-t border-border/70 pt-2">
            {features.map((feat) => (
              <div
                key={feat.id}
                className="flex items-start justify-between gap-2 rounded-lg border border-border bg-card px-2.5 py-2 text-xs"
              >
                <div className="flex min-w-0 flex-col gap-0.5">
                  <div className="flex items-center gap-1.5 font-medium text-foreground">
                    {feat.status === 'agreed' ? (
                      <CheckCircle2Icon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
                    ) : (
                      <CircleDashedIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                    )}
                    <span className="truncate">{feat.title}</span>
                  </div>
                  {feat.description && (
                    <p className="pl-5 text-[11px] text-muted-foreground">{feat.description}</p>
                  )}
                </div>

                <Select
                  value={feat.status}
                  onValueChange={(val) => onUpdateFeatureStatus(feat.id, val as FeatureStatus)}
                >
                  <SelectTrigger size="sm" aria-label={`Status for ${feat.title}`} className="w-24 text-xs">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent data-workspace-theme={theme}>
                    <SelectGroup>
                      <SelectItem value="open">Open</SelectItem>
                      <SelectItem value="agreed">Agreed</SelectItem>
                      <SelectItem value="deferred">Deferred</SelectItem>
                      <SelectItem value="rejected">Rejected</SelectItem>
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </div>
            ))}
          </div>
        </CollapsibleContent>
      </Collapsible>

      {rightView === 'questions' ? (
        <OpenQuestionsPane
          questions={pendingQuestions}
          activeBoardUuid={activeBoardUuid}
          activeBoardTitle={activeBoardTitle}
          disabled={sending}
          onAnswerQuestions={(formattedAnswer, answeredIds) => {
            onSubmitQuestionAnswers(formattedAnswer, answeredIds)
          }}
          onDismissQuestion={(questionId) => onDismissQuestions([questionId])}
          onDismissAll={() => onDismissQuestions()}
        />
      ) : rightView === 'referred' ? (
        <VisitedResourcesPane
          resources={visitedResources}
          emptyDescription="Web pages, blocked links, and project sources checked by the Discovery agent will appear here."
        />
      ) : (
        <>
      {/* Scrollable Thread via MessageScroller + Message + Bubble + Trace */}
      <MessageScrollerProvider autoScroll>
        <MessageScroller className="min-h-0 flex-1">
          <MessageScrollerViewport className="px-3.5 py-3">
            <MessageScrollerContent className="gap-4">
              {messages.map((msg) => {
                const isHuman = msg.type === 'human'
                const attachedCards = cardsByMessage.get(msg.message_uuid) || []
                if (!isHuman && msg.status === 'streaming' && !msg.content) {
                  return null
                }
                return (
                  <MessageScrollerItem
                    key={msg.message_uuid}
                    messageId={msg.message_uuid}
                    scrollAnchor={isHuman}
                    className="flex flex-col gap-2"
                  >
                    <Message align={isHuman ? 'end' : 'start'}>
                      <MessageContent>
                        {isHuman ? (
                          (() => {
                            const parsed = parseAnsweredQuestionsMessage(msg.content)
                            const hasQa = parsed.answeredQuestions.length > 0
                            return (
                              <div className="flex flex-col items-end gap-1.5">
                                {parsed.quotedLabels.length > 0 && (
                                  <div className="flex flex-wrap justify-end gap-1">
                                    {parsed.quotedLabels.map((lbl, qIdx) => (
                                      <Badge
                                        key={`${lbl}-${qIdx}`}
                                        variant="outline"
                                        className="gap-1 bg-background/80 text-[11px] font-medium text-muted-foreground"
                                      >
                                        <QuoteIcon className="size-3 text-primary" aria-hidden="true" />
                                        <span className="max-w-44 truncate">{lbl}</span>
                                      </Badge>
                                    ))}
                                  </div>
                                )}
                                {hasQa ? (
                                  <AnsweredQuestionsCard
                                    items={parsed.answeredQuestions}
                                    note={parsed.userNote}
                                    extraText={parsed.plainBody}
                                  />
                                ) : (
                                  <Bubble variant="secondary" align="end">
                                    <BubbleContent className="text-sm">
                                      <p className="whitespace-pre-wrap leading-relaxed">
                                        {parsed.plainBody || msg.content}
                                      </p>
                                    </BubbleContent>
                                  </Bubble>
                                )}
                              </div>
                            )
                          })()
                        ) : (
                          <Bubble variant="ghost" align="start">
                            <BubbleContent className="text-sm">
                              <AgentMarkdown content={msg.content || msg.error || ''} allowMermaid={false} />
                            </BubbleContent>
                          </Bubble>
                        )}
                      </MessageContent>
                    </Message>

                    {attachedCards.length > 0 && (
                      <div className="flex flex-col gap-2">
                        {attachedCards.map((card) => (
                          <CanvasCardView
                            key={card.card_id}
                            card={card}
                            busy={busyCardAction}
                            onAdopt={onAdoptCard}
                            onSkip={onSkipCard}
                            onSwitchPhase={onSwitchPhase}
                            onOpenVault={onOpenVault}
                          />
                        ))}
                      </div>
                    )}
                  </MessageScrollerItem>
                )
              })}

              {unattachedCards.map((card) => (
                <MessageScrollerItem key={card.card_id} messageId={card.card_id}>
                  <CanvasCardView
                    card={card}
                    busy={busyCardAction}
                    onAdopt={onAdoptCard}
                    onSkip={onSkipCard}
                    onSwitchPhase={onSwitchPhase}
                    onOpenVault={onOpenVault}
                  />
                </MessageScrollerItem>
              ))}

              {sending && (
                <MessageScrollerItem messageId="canvas-streaming-turn">
                  <Message align="start">
                    <MessageContent>
                      {streamingTraces.length > 0 ? (
                        <Trace>
                          {streamingTraces.map((tr) => (
                            <TraceLine
                              key={tr.id}
                              status={
                                tr.status === 'running'
                                  ? 'running'
                                  : tr.status === 'error'
                                    ? 'error'
                                    : undefined
                              }
                            >
                              <TraceIcon>
                                {tr.kind === 'rag_hybrid' ? (
                                  <FileTextIcon />
                                ) : tr.kind === 'memory' || tr.id === 'tr-compact' ? (
                                  <LayersIcon />
                                ) : tr.kind === 'web_search' || tr.kind === 'tool' ? (
                                  <GlobeIcon />
                                ) : (
                                  <WrenchIcon />
                                )}
                              </TraceIcon>
                              <TraceTitle>{tr.title}</TraceTitle>
                            </TraceLine>
                          ))}
                        </Trace>
                      ) : (
                        !streamingText && (
                          <div className="kc-fade-in-smooth rounded-lg border border-border/70 bg-card/60 px-3 py-2">
                            <GraphLoader variant="inline" label="Thinking and sketching…" />
                          </div>
                        )
                      )}

                      {streamingText && (
                        <Bubble variant="ghost" align="start">
                          <BubbleContent className="text-sm">
                            <AgentMarkdown content={streamingText} allowMermaid={false} />
                          </BubbleContent>
                        </Bubble>
                      )}
                    </MessageContent>
                  </Message>
                </MessageScrollerItem>
              )}
            </MessageScrollerContent>
          </MessageScrollerViewport>
          <MessageScrollerButton />
        </MessageScroller>
      </MessageScrollerProvider>

      {/* Non-intrusive open-questions notification bar (replaces modal/docked pop-up) */}
      {hasPendingQuestions && (
        <div
          role="status"
          data-testid="kc-canvas-open-questions-notice"
          className="flex shrink-0 items-center justify-between gap-2 border-t border-border/70 bg-muted/40 px-3.5 py-1.5 text-xs"
        >
          <div className="flex min-w-0 items-center gap-2 text-muted-foreground">
            <HelpCircleIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
            <span className="truncate font-medium text-foreground tabular-nums">
              {openQuestionCount} open {openQuestionCount === 1 ? 'question' : 'questions'} waiting
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <Button
              type="button"
              variant="secondary"
              size="xs"
              onClick={() => setRightView('questions')}
              data-testid="kc-canvas-open-questions-review-btn"
              className="h-6 px-2.5 text-[11px] font-medium"
            >
              Answer in Questions
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={onSkipQuestions}
              className="h-6 px-2 text-[11px] text-muted-foreground"
            >
              Use defaults
            </Button>
          </div>
        </div>
      )}

      {/* Bottom Prompt Composer (always available for freeform suggestions & quoted diagram elements) */}
      <div className="shrink-0 border-t border-border/80 bg-card/80 p-3">
        {isConvoWindowFull && (
          <div
            role="status"
            data-testid="kc-canvas-window-full-banner"
            className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-1.5 text-xs text-foreground"
          >
            <div className="flex items-start gap-2">
              <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
              <span>
                This canvas conversation reached its {maxConvoMessages}-message window limit.
                {compactedMsgCount > 0 ? ` (${compactedMsgCount} earlier messages compacted.)` : ''}
              </span>
            </div>
            {onStartFreshCanvasWithMemory && (
              <Button
                type="button"
                size="xs"
                variant="secondary"
                disabled={compactingConvo}
                onClick={onStartFreshCanvasWithMemory}
                className="h-6 px-2 text-[11px]"
              >
                {compactingConvo ? 'Carrying over…' : 'Carry over to new Canvas'}
              </Button>
            )}
          </div>
        )}
        {webSearchEnabled && !hasSerpApiKey && (
          <div
            role="status"
            data-testid="kc-canvas-serp-warning"
            className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-1.5 text-xs text-foreground"
          >
            <span>Add a SerpApi key to run live web research.</span>
            {onOpenKeysSettings && (
              <Button
                type="button"
                variant="link"
                size="xs"
                onClick={onOpenKeysSettings}
                className="h-auto shrink-0 px-0 py-0 text-xs font-medium text-primary"
              >
                Set SerpApi Key
              </Button>
            )}
          </div>
        )}
        <input
          ref={fileInputRef}
          type="file"
          multiple
          tabIndex={-1}
          aria-hidden="true"
          className="sr-only"
          onChange={(e) => {
            onUploadFiles(e.target.files)
            e.target.value = ''
          }}
        />

        {quotedElements.length > 0 && (
          <div
            data-testid="kc-canvas-quoted-tray"
            className="mb-2 flex flex-wrap items-center gap-1.5 rounded-lg border border-primary/30 bg-primary/5 px-2.5 py-1.5"
          >
            <QuoteIcon className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
            {quotedElements.map((el) => (
              <Badge
                key={el.id}
                variant="secondary"
                className="gap-1 bg-background/90 pr-1 text-xs font-medium text-foreground"
              >
                <span className="max-w-36 truncate">{el.label}</span>
                <button
                  type="button"
                  onClick={() => onRemoveQuotedElement(el.id)}
                  aria-label={`Remove quote ${el.label}`}
                  className="rounded-sm p-0.5 text-muted-foreground hover:text-foreground"
                >
                  <XIcon className="size-3" />
                </button>
              </Badge>
            ))}
            {quotedElements.length > 1 && (
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={onClearQuotedElements}
                className="ml-auto h-5 px-1.5 text-[11px] text-muted-foreground"
              >
                Clear
              </Button>
            )}
          </div>
        )}

        {stagedAttachments.length > 0 && (
          <AttachmentGroup className="mb-2">
            {stagedAttachments.map((att) => (
              <Attachment
                key={att.id}
                size="xs"
                state={extractingAttachment ? 'processing' : 'done'}
              >
                <AttachmentMedia variant={att.image_data_url ? 'image' : 'icon'}>
                  {att.image_data_url ? (
                    <img src={att.image_data_url} alt={att.name} />
                  ) : (
                    <FileTextIcon />
                  )}
                </AttachmentMedia>
                <AttachmentContent>
                  <AttachmentTitle className="max-w-36 truncate">{att.name}</AttachmentTitle>
                </AttachmentContent>
                <AttachmentActions>
                  <AttachmentAction
                    aria-label={`Remove ${att.name}`}
                    onClick={() => onRemoveAttachment(att.id)}
                  >
                    <XIcon />
                  </AttachmentAction>
                </AttachmentActions>
              </Attachment>
            ))}
          </AttachmentGroup>
        )}

        <InputGroup className="bg-background">
          <InputGroupTextarea
            value={promptInput}
            onChange={(e) => onPromptInputChange(e.target.value)}
            onKeyDown={handleKeyDown}
            onPaste={(e) => {
              e.stopPropagation()
              const pastedFiles = extractClipboardFiles(e.clipboardData)
              if (pastedFiles.length > 0) {
                e.preventDefault()
                onUploadFiles(pastedFiles)
              }
            }}
            placeholder={
              quotedElements.length > 0
                ? 'Ask to change, explain, or expand the quoted diagram elements…'
                : phase === 'inception'
                  ? 'Share your own idea, override defaults, or ask to edit the diagram…'
                  : 'Share budget/scale constraints, paste a UI link, or refine architecture…'
            }
            rows={2}
            disabled={sending || isConvoWindowFull}
          />
          <InputGroupAddon align="block-end" className="justify-between">
            <div className="flex items-center gap-1">
              <InputGroupButton
                type="button"
                variant="ghost"
                size="icon-xs"
                onClick={() => fileInputRef.current?.click()}
                disabled={sending || extractingAttachment}
                title="Attach screenshots, docs, or wireframes"
                aria-label="Attach files"
              >
                {extractingAttachment ? <Spinner /> : <PaperclipIcon />}
              </InputGroupButton>

              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button type="button" variant="ghost" size="xs" className="text-muted-foreground">
                    <CpuIcon data-icon="inline-start" />
                    <span className="max-w-24 truncate">{currentModelLabel}</span>
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent data-workspace-theme={theme} align="start" className="w-56">
                  <DropdownMenuLabel>Model</DropdownMenuLabel>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuRadioGroup value={selectedModel} onValueChange={onSelectModel}>
                      {MODELS.filter((m) => m.family === 'nvidia').map((m) => (
                        <DropdownMenuRadioItem key={m.id} value={m.id}>
                          {m.label}
                        </DropdownMenuRadioItem>
                      ))}
                    </DropdownMenuRadioGroup>
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>

              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button type="button" variant="ghost" size="xs" className="text-muted-foreground">
                    <SlidersHorizontalIcon data-icon="inline-start" />
                    <span className="capitalize">{selectedEffort}</span>
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent data-workspace-theme={theme} align="start" className="w-40">
                  <DropdownMenuLabel>Depth</DropdownMenuLabel>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuRadioGroup
                      value={selectedEffort}
                      onValueChange={(v) => onSelectEffort(v as EffortLevel)}
                    >
                      {EFFORTS.map((ef) => (
                        <DropdownMenuRadioItem key={ef.id} value={ef.id}>
                          {ef.label}
                        </DropdownMenuRadioItem>
                      ))}
                    </DropdownMenuRadioGroup>
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>

              <Button
                type="button"
                variant={webSearchEnabled ? 'secondary' : 'ghost'}
                size="xs"
                onClick={onToggleWebSearch}
                aria-pressed={webSearchEnabled}
                data-testid="kc-canvas-web-search-toggle"
                title={
                  webSearchEnabled
                    ? 'Web search is on. The agent can look up live docs, pricing, and benchmarks.'
                    : 'Turn on web search for live docs, pricing, and current tech benchmarks'
                }
                className={
                  webSearchEnabled
                    ? 'border border-cyan-500/40 bg-cyan-500/15 text-cyan-700 hover:bg-cyan-500/20 dark:text-cyan-300'
                    : 'text-muted-foreground'
                }
              >
                <GlobeIcon data-icon="inline-start" />
                <span>Web</span>
              </Button>
            </div>

            <div className="flex items-center gap-1">
              {/* Chat Window & Memory HoverCard (same pattern as workspace chats) */}
              <HoverCard openDelay={150} closeDelay={100}>
                <HoverCardTrigger asChild>
                  <InputGroupButton
                    type="button"
                    variant="ghost"
                    size="xs"
                    data-testid="kc-canvas-window-trigger"
                    aria-label={`Canvas window and memory: ${convoMessageCount} of ${maxConvoMessages} messages, ${contextPercent}% context used`}
                    className="h-7 shrink-0 whitespace-nowrap rounded-full px-2 text-[11px] font-medium tabular-nums text-muted-foreground hover:bg-accent hover:text-foreground"
                  >
                    {convoMessageCount}/{maxConvoMessages} · {contextPercent}%
                  </InputGroupButton>
                </HoverCardTrigger>
                <HoverCardContent
                  data-workspace-theme={theme}
                  align="end"
                  side="top"
                  sideOffset={8}
                  className="flex w-72 flex-col gap-2.5 p-3 text-xs"
                >
                  <div className="flex items-center justify-between font-medium">
                    <span>Chat Window &amp; Memory</span>
                    <span className="font-mono tabular-nums">
                      {convoMessageCount} / {maxConvoMessages} msgs
                    </span>
                  </div>
                  <Progress value={Math.max(contextPercent, convoWindowPercent)} />
                  <Separator />
                  <div className="flex flex-col gap-1 font-mono text-[11px] tabular-nums text-muted-foreground">
                    <div className="flex justify-between">
                      <span>Tokens used</span>
                      <span>{totalConvoTokens.toLocaleString()} / 128k tok</span>
                    </div>
                    <div className="flex justify-between">
                      <span>Compacted memory</span>
                      <span>
                        {compactedMsgCount > 0 ? `${compactedMsgCount} msgs` : 'None yet'}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span>Project documents</span>
                      <span>{docCount} indexed</span>
                    </div>
                  </div>
                  {canCompactConvo && onCompactConversation && (
                    <>
                      <Separator />
                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          size="xs"
                          variant="outline"
                          data-testid="kc-canvas-compact-btn"
                          disabled={compactingConvo || sending || convoMessageCount < 2}
                          onClick={onCompactConversation}
                          className="h-7 flex-1 text-[11px]"
                        >
                          {compactingConvo ? 'Compacting...' : 'Compact now'}
                        </Button>
                        {onStartFreshCanvasWithMemory && (convoWindowPercent >= 80 || isConvoWindowFull) && (
                          <Button
                            type="button"
                            size="xs"
                            variant="secondary"
                            data-testid="kc-canvas-carry-over-btn"
                            disabled={compactingConvo || sending}
                            onClick={onStartFreshCanvasWithMemory}
                            className="h-7 flex-1 text-[11px]"
                          >
                            Carry over
                          </Button>
                        )}
                      </div>
                    </>
                  )}
                </HoverCardContent>
              </HoverCard>

              {sending ? (
                <Button
                  type="button"
                  variant="destructive"
                  size="icon-sm"
                  onClick={onStop}
                  aria-label="Stop response"
                >
                  <SquareIcon />
                </Button>
              ) : (
                <Button
                  type="button"
                  size="icon-sm"
                  disabled={
                    isConvoWindowFull ||
                    (!promptInput.trim() && stagedAttachments.length === 0 && quotedElements.length === 0)
                  }
                  onClick={onSend}
                  aria-label="Send message"
                  data-testid="kc-canvas-send-btn"
                >
                  <ArrowUpIcon />
                </Button>
              )}
            </div>
          </InputGroupAddon>
        </InputGroup>
      </div>
        </>
      )}
    </div>
  )
}
