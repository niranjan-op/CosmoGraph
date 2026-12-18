import React, { useRef, useState } from 'react'
import {
  ArrowUpIcon,
  CheckCircle2Icon,
  ChevronDownIcon,
  ChevronRightIcon,
  CircleDashedIcon,
  CompassIcon,
  CpuIcon,
  FileTextIcon,
  GlobeIcon,
  HelpCircleIcon,
  ListChecksIcon,
  MessageSquareIcon,
  PanelRightCloseIcon,
  PaperclipIcon,
  QuoteIcon,
  SlidersHorizontalIcon,
  SquareIcon,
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
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from '../ui/input-group'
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
import {
  AnsweredQuestionsCard,
  parseAnsweredQuestionsMessage,
  QuestionDeckCard,
} from './QuestionDeckCard'
import type {
  CanvasCard,
  CanvasMessageRecord,
  CanvasPhase,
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
  onSubmitQuestionAnswers: (formattedAnswer: string) => void
  onSkipQuestions: () => void
  onDismissQuestions: () => void
  busyCardAction: boolean
  onAdoptCard: (cardId: string, optionId?: string) => void
  onSkipCard: (cardId: string) => void
  onSwitchPhase: (phase: CanvasPhase) => void
  onUpdateFeatureStatus: (featureId: string, status: FeatureStatus) => void
  onOpenVault: () => void
  visitedResources?: VisitedResourceItem[]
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
}: CanvasDiscoveryChatProps): React.ReactElement {
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [checklistOpen, setChecklistOpen] = useState(false)
  const [rightView, setRightView] = useState<'chat' | 'referred'>('chat')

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
      if (!sending && (promptInput.trim() || stagedAttachments.length > 0)) {
        onSend()
      }
    }
  }

  const hasPendingQuestions = pendingQuestions.length > 0 && !sending

  return (
    <div className="flex h-full min-h-0 flex-col bg-card/95 text-foreground">
      {/* Phase & Collapsible Feature Checklist Header */}
      <Collapsible
        open={checklistOpen}
        onOpenChange={setChecklistOpen}
        className="shrink-0 border-b border-border/80 bg-sidebar px-3.5 py-2 text-sidebar-foreground"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <Badge variant="outline" className="h-auto px-2 py-0.5 text-[13px] font-medium">
              {phase === 'inception' ? 'Phase 1 · Inception' : 'Phase 2 · System Design'}
            </Badge>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            <div
              role="tablist"
              aria-label="Discovery side pane view"
              className="inline-flex items-center gap-0.5 rounded-lg border border-border/80 bg-muted/60 p-0.5"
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
            {features.length > 0 && rightView === 'chat' && (
              <CollapsibleTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="h-7 gap-1 px-2 text-[13px] font-medium"
                >
                  <ListChecksIcon data-icon="inline-start" className="size-3.5" />
                  <span>
                    {agreedCount}/{features.length} agreed
                    {openCount > 0 ? ` · ${openCount} open` : ''}
                  </span>
                  {checklistOpen ? (
                    <ChevronDownIcon data-icon="inline-end" className="size-3.5" />
                  ) : (
                    <ChevronRightIcon data-icon="inline-end" className="size-3.5" />
                  )}
                </Button>
              </CollapsibleTrigger>
            )}
            {onCollapseChat && (
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                onClick={onCollapseChat}
                aria-label="Collapse chat panel"
                title="Collapse chat panel"
                data-testid="kc-canvas-collapse-chat-btn"
                className="size-7"
              >
                <PanelRightCloseIcon className="size-3.5" />
              </Button>
            )}
          </div>
        </div>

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

      {rightView === 'referred' ? (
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
                                {tr.kind === 'tool' ? <GlobeIcon /> : <WrenchIcon />}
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
              {hasPendingQuestions && (
                <MessageScrollerItem messageId="canvas-waiting-for-answers">
                  <div className="kc-fade-in-smooth flex items-center pt-1">
                    <Badge
                      variant="secondary"
                      className="gap-1.5 rounded-full border border-border/80 bg-muted/80 px-2.5 py-1 text-xs font-medium text-muted-foreground"
                    >
                      <HelpCircleIcon className="size-3.5 text-primary" aria-hidden="true" />
                      <span>Waiting for answers</span>
                    </Badge>
                  </div>
                </MessageScrollerItem>
              )}
            </MessageScrollerContent>
          </MessageScrollerViewport>
          <MessageScrollerButton />
        </MessageScroller>
      </MessageScrollerProvider>

      {/* Interactive Question Deck (docked above composer so user can ALWAYS write freely too) */}
      {hasPendingQuestions && (
        <div className="max-h-[46%] shrink-0 overflow-y-auto border-t border-border/70 bg-card/90 p-3 pb-1.5">
          <QuestionDeckCard
            key={pendingQuestions.map((q) => q.id).join('|')}
            questions={pendingQuestions}
            disabled={sending}
            onSubmitAnswers={onSubmitQuestionAnswers}
            onSkipAll={onSkipQuestions}
            onDismiss={onDismissQuestions}
          />
        </div>
      )}

      {/* Bottom Prompt Composer (always available for freeform suggestions & quoted diagram elements) */}
      <div className="shrink-0 border-t border-border/80 bg-card/80 p-3">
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
            disabled={sending}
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
                disabled={!promptInput.trim() && stagedAttachments.length === 0 && quotedElements.length === 0}
                onClick={onSend}
                aria-label="Send message"
                data-testid="kc-canvas-send-btn"
              >
                <ArrowUpIcon />
              </Button>
            )}
          </InputGroupAddon>
        </InputGroup>
      </div>
        </>
      )}
    </div>
  )
}
