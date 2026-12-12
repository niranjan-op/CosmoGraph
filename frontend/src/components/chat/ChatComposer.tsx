import React from 'react'
import {
  ArrowUpIcon,
  CheckIcon,
  ChevronDownIcon,
  CpuIcon,
  FileTextIcon,
  GlobeIcon,
  InfoIcon,
  KeyRoundIcon,
  LayersIcon,
  MessageSquareIcon,
  PlusIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  SquareIcon,
  TriangleAlertIcon,
  XIcon,
} from 'lucide-react'
import {
  Attachment,
  AttachmentAction,
  AttachmentGroup,
  AttachmentMedia,
  AttachmentTitle,
} from '../ui/attachment'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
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
import {
  EFFORTS,
  MODELS,
  RESEARCH_MODEL_SUITES,
  getResearchSuiteById,
  modelSupportsVision,
  type ModelSuiteId,
} from '../../lib/modelCatalog'
import type { ModelSetsResponse } from '../../lib/api'
import type {
  AgentQueryMode,
  EffortLevel,
  ExecutionMode,
} from '../../lib/workspaceStore'
import { cn } from '../../lib/utils'

export interface StagedAttachment {
  id: string
  name: string
  size_bytes: number
  temporary?: boolean
  content?: string
  image_data_url?: string
  raw_file?: File
}

export interface ChatComposerProps {
  theme: 'light' | 'dark'
  composerFileInputRef: React.RefObject<HTMLInputElement | null>
  promptInput: string
  onPromptInputChange: (value: string) => void
  stagedAttachments: StagedAttachment[]
  onRemoveStagedAttachment: (id: string) => void
  onUploadFiles: (files: FileList | null) => void
  extractingAttachment?: boolean
  onSendMessage: () => void
  onStopResponse: () => void
  sendingMessage: boolean
  stoppingMessage: boolean
  includedDocsCount: number
  totalDocsCount: number
  dailyLlmCalls: number
  selectedModel: string
  onSelectModel: (modelId: string) => void
  selectedEffort: EffortLevel
  onSelectEffort: (effort: EffortLevel) => void
  researchMode: AgentQueryMode
  onChangeResearchMode: (mode: AgentQueryMode) => void
  selectedResearchSuite: ModelSuiteId | null
  onSelectResearchSuite: (suite: ModelSuiteId) => void
  modelSetOverrides?: ModelSetsResponse | null
  deepResearchWebEnabled: boolean
  onToggleDeepResearchWeb: (enabled: boolean) => void
  executionMode: ExecutionMode
  onChangeExecutionMode: (mode: ExecutionMode) => void
  webSearchConfigured: boolean
  onOpenKeysSettings: () => void
  isConvoWindowFull: boolean
  convoMessageCount: number
  maxConvoMessages: number
  contextPercent: number
  convoWindowPercent: number
  totalConvoTokens: number
  compactedMsgCount: number
  compactingConvo: boolean
  canCompactConvo: boolean
  onCompactConversation: () => void
  onStartFreshChatWithMemory: () => void
}

const NVIDIA_MODELS = MODELS.filter((m) => m.family === 'nvidia')
const GEMINI_MODELS = MODELS.filter((m) => m.family === 'gemini')

export function ChatComposer({
  theme,
  composerFileInputRef,
  promptInput,
  onPromptInputChange,
  stagedAttachments,
  onRemoveStagedAttachment,
  onUploadFiles,
  extractingAttachment = false,
  onSendMessage,
  onStopResponse,
  sendingMessage,
  stoppingMessage,
  includedDocsCount,
  totalDocsCount,
  dailyLlmCalls,
  selectedModel,
  onSelectModel,
  selectedEffort,
  onSelectEffort,
  researchMode,
  onChangeResearchMode,
  selectedResearchSuite,
  onSelectResearchSuite,
  modelSetOverrides,
  deepResearchWebEnabled,
  onToggleDeepResearchWeb,
  executionMode,
  onChangeExecutionMode,
  webSearchConfigured,
  onOpenKeysSettings,
  isConvoWindowFull,
  convoMessageCount,
  maxConvoMessages,
  contextPercent,
  convoWindowPercent,
  totalConvoTokens,
  compactedMsgCount,
  compactingConvo,
  canCompactConvo,
  onCompactConversation,
  onStartFreshChatWithMemory,
}: ChatComposerProps) {
  const isDeepResearch = researchMode === 'deep_research'
  const isWebMode = researchMode === 'web'
  const activeSuite = getResearchSuiteById(selectedResearchSuite)
  const needsSuiteChoice =
    isDeepResearch && executionMode === 'managed' && activeSuite === null

  const selectedModelMeta = MODELS.find((m) => m.id === selectedModel)
  const currentModelLabel = selectedModelMeta?.label ?? selectedModel
  const currentEffortLabel =
    EFFORTS.find((e) => e.id === selectedEffort)?.label ?? selectedEffort

  const hasAttachedImage = stagedAttachments.some(
    (att) =>
      Boolean(att.image_data_url) ||
      /\.(png|jpe?g|webp)$/i.test(att.name.trim()),
  )
  const showNonVisionImageWarning =
    !isDeepResearch && hasAttachedImage && !modelSupportsVision(selectedModel)
  const recommendedVisionModelId =
    selectedModelMeta?.family === 'gemini'
      ? 'gemini-3.8-flash'
      : 'nvidia/nemotron-3.5-super-vl:free'
  const recommendedVisionLabel =
    MODELS.find((m) => m.id === recommendedVisionModelId)?.label ??
    'Nemotron 3.5 Super VL'

  const hasNonDefaultMode = researchMode !== 'normal' || executionMode === 'byok'
  const activeModeCount =
    (researchMode !== 'normal' ? 1 : 0) + (executionMode === 'byok' ? 1 : 0)

  const textareaPlaceholder = isDeepResearch
    ? 'Describe a topic for multi-wave Deep Research...'
    : isWebMode
      ? 'Ask anything with live web search...'
      : includedDocsCount > 0
        ? `Ask across ${includedDocsCount} ticked document${includedDocsCount === 1 ? '' : 's'}...`
        : 'Ask Rustin AI anything across this workspace...'

  const formatTierLabel = (modelId: string, fallback: string): string => {
    if (!modelId) return fallback
    return MODELS.find((m) => m.id === modelId)?.label ?? modelId
  }

  const resolvedSuites = RESEARCH_MODEL_SUITES.map((suite) => {
    const override = modelSetOverrides?.[suite.id]
    if (!override) return suite
    return {
      ...suite,
      tiers: {
        light: formatTierLabel(override.light, suite.tiers.light),
        medium: formatTierLabel(override.medium, suite.tiers.medium),
        reasoning: formatTierLabel(override.reasoning, suite.tiers.reasoning),
      },
    }
  })

  const submitDisabled =
    !promptInput.trim() ||
    isConvoWindowFull ||
    promptInput.length > 8000 ||
    needsSuiteChoice ||
    extractingAttachment

  return (
    <div className="shrink-0 bg-background px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-2 sm:px-6 sm:pb-4">
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!submitDisabled) {
            onSendMessage()
          }
        }}
        className="mx-auto flex w-full max-w-3xl flex-col gap-2"
      >
        <input
          ref={composerFileInputRef}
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

        {isConvoWindowFull && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-foreground"
          >
            <span>
              Chat window full ({convoMessageCount}/{maxConvoMessages} messages).
              Start a fresh chat carrying your compacted summary to continue
              seamlessly.
            </span>
            <Button
              type="button"
              variant="secondary"
              size="xs"
              disabled={compactingConvo}
              onClick={onStartFreshChatWithMemory}
              className="h-7 shrink-0 text-[11px]"
            >
              {compactingConvo ? 'Compacting...' : 'New chat with summary'}
            </Button>
          </div>
        )}

        {needsSuiteChoice && (
          <section
            aria-label="Choose a Deep Research model suite"
            data-testid="kc-deep-research-suite-prompt"
            className="flex flex-col gap-2 rounded-xl border border-primary/35 bg-card px-3.5 py-3 text-xs text-foreground shadow-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 font-medium text-foreground">
                <LayersIcon aria-hidden="true" className="size-3.5 shrink-0 text-primary" />
                <span>Choose a model suite for Deep Research</span>
              </div>
              <span className="text-[11px] text-muted-foreground">
                Individual models are locked · no mixing within a run
              </span>
            </div>
            <div
              role="group"
              aria-label="Available Deep Research model suites"
              className="grid grid-cols-1 gap-2 sm:grid-cols-2"
            >
              {resolvedSuites.map((suite) => (
                <button
                  key={suite.id}
                  type="button"
                  data-testid={`kc-inline-suite-${suite.id}`}
                  aria-pressed={selectedResearchSuite === suite.id}
                  onClick={() => onSelectResearchSuite(suite.id)}
                  className="flex flex-col gap-1.5 rounded-lg border border-border bg-background px-3 py-2.5 text-left transition-colors hover:border-primary/60 hover:bg-accent/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-foreground">
                      {suite.label}
                    </span>
                    <Badge variant="outline" className="font-mono text-[10px] tabular-nums">
                      {suite.costBadge}
                    </Badge>
                  </div>
                  <div className="text-[11px] text-muted-foreground">
                    {suite.tiers.light} · {suite.tiers.medium} · {suite.tiers.reasoning}
                  </div>
                  <p className="text-[11px] leading-snug text-muted-foreground">
                    {suite.warning}
                  </p>
                </button>
              ))}
            </div>
          </section>
        )}

        {showNonVisionImageWarning && (
          <div
            role="alert"
            data-testid="kc-non-vision-image-warning"
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-foreground"
          >
            <div className="flex items-start gap-2">
              <TriangleAlertIcon
                aria-hidden="true"
                className="mt-0.5 size-3.5 shrink-0 text-amber-600 dark:text-amber-400"
              />
              <span>
                <strong className="font-semibold">{currentModelLabel}</strong> cannot read images directly.
                {executionMode === 'managed'
                  ? ` Switch to a vision model (e.g. ${recommendedVisionLabel}), or this message will automatically use the vision tier.`
                  : ' Switch to a vision-capable model before sending so the LLM can read your attached image.'}
              </span>
            </div>
            {executionMode === 'managed' && (
              <Button
                type="button"
                variant="outline"
                size="xs"
                data-testid="kc-switch-vision-model-btn"
                onClick={() => onSelectModel(recommendedVisionModelId)}
                className="h-7 shrink-0 text-[11px]"
              >
                Switch to {recommendedVisionLabel}
              </Button>
            )}
          </div>
        )}

        {(isWebMode || (isDeepResearch && deepResearchWebEnabled)) && !webSearchConfigured && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-foreground"
          >
            <span>
              No SerpApi key entered for this session. Web search will not run until you add one in memory.
            </span>
            <Button
              type="button"
              variant="link"
              size="xs"
              onClick={onOpenKeysSettings}
              className="h-auto shrink-0 px-0 py-0 text-xs font-medium text-primary"
            >
              Configure SerpApi key
            </Button>
          </div>
        )}

        <InputGroup
          focusRing={false}
          data-testid="kc-chat-composer"
          className={cn(
            '@container/composer rounded-2xl border bg-card shadow-sm transition-[border-color,box-shadow] duration-150 focus-within:border-ring/70 focus-within:ring-2 focus-within:ring-ring/20',
            isDeepResearch
              ? 'border-primary/50'
              : isWebMode
                ? 'border-sky-500/45'
                : 'border-border',
          )}
        >
          {stagedAttachments.length > 0 && (
            <InputGroupAddon align="block-start">
              <AttachmentGroup>
                {stagedAttachments.map((file) => (
                  <Attachment
                    key={file.id}
                    size="sm"
                    data-testid={file.temporary ? 'kc-staged-temp-attachment' : 'kc-staged-indexed-attachment'}
                  >
                    <AttachmentMedia>
                      {file.image_data_url ? (
                        <img
                          src={file.image_data_url}
                          alt={file.name}
                          className="size-4 rounded object-cover"
                        />
                      ) : (
                        <FileTextIcon aria-hidden="true" />
                      )}
                    </AttachmentMedia>
                    <AttachmentTitle>{file.name}</AttachmentTitle>
                    {file.temporary && (
                      <Badge
                        variant="outline"
                        className="h-4 border-amber-500/40 bg-amber-500/10 px-1 font-mono text-[9px] text-amber-700 dark:text-amber-300"
                      >
                        Temp
                      </Badge>
                    )}
                    <AttachmentAction
                      aria-label={`Remove ${file.name}`}
                      onClick={() => onRemoveStagedAttachment(file.id)}
                    >
                      <XIcon aria-hidden="true" />
                    </AttachmentAction>
                  </Attachment>
                ))}
              </AttachmentGroup>
            </InputGroupAddon>
          )}

          <InputGroupTextarea
            aria-label="Message Rustin AI"
            placeholder={textareaPlaceholder}
            value={promptInput}
            onChange={(e) => onPromptInputChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                if (!submitDisabled) {
                  onSendMessage()
                }
              }
            }}
            rows={1}
            className="max-h-36 min-h-13 px-4 py-3.5 text-left text-base leading-6 text-foreground placeholder:text-muted-foreground sm:text-sm"
          />

          <InputGroupAddon
            align="block-end"
            className="flex w-full flex-nowrap items-center justify-between gap-1.5 px-2.5 pb-2 pt-0.5"
          >
            {/* LEFT CLUSTER: Attach (+), Unified Tools/Modes Button, Active Mode Chips */}
            <div className="flex min-w-0 flex-1 flex-nowrap items-center gap-1">
              <InputGroupButton
                type="button"
                size="icon-sm"
                variant="ghost"
                data-testid="kc-composer-attach-btn"
                className="shrink-0 rounded-full text-muted-foreground hover:bg-accent hover:text-foreground"
                aria-label="Attach file to chat"
                title="Attach file to chat (temporary or ingest to Knowledge Base)"
                disabled={extractingAttachment}
                onClick={() => composerFileInputRef.current?.click()}
              >
                <PlusIcon aria-hidden="true" />
              </InputGroupButton>

              {/* Unified Gemini / ChatGPT-style Tools & Modes button */}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <InputGroupButton
                    type="button"
                    variant="ghost"
                    size="xs"
                    data-testid="kc-tools-menu-btn"
                    aria-label={
                      activeModeCount > 0
                        ? `Tools and modes (${activeModeCount} active)`
                        : 'Tools and modes'
                    }
                    className={cn(
                      'h-8 shrink-0 rounded-full px-2.5 text-xs font-medium transition-colors',
                      hasNonDefaultMode
                        ? 'bg-accent/70 text-foreground hover:bg-accent'
                        : 'text-muted-foreground hover:bg-accent hover:text-foreground',
                    )}
                  >
                    <SlidersHorizontalIcon data-icon="inline-start" aria-hidden="true" />
                    <span>Tools</span>
                    {hasNonDefaultMode && (
                      <span
                        aria-hidden="true"
                        className="ml-0.5 inline-block size-1.5 rounded-full bg-primary"
                      />
                    )}
                  </InputGroupButton>
                </DropdownMenuTrigger>
                <DropdownMenuContent
                  data-workspace-theme={theme}
                  align="start"
                  side="top"
                  sideOffset={8}
                  className="w-80 max-w-[calc(100vw-1.5rem)] p-1.5"
                >
                  <DropdownMenuGroup>
                    <DropdownMenuLabel className="px-2 py-1 text-[11px] font-medium text-muted-foreground">
                      Mode
                    </DropdownMenuLabel>

                    <DropdownMenuItem
                      data-testid="kc-mode-option-normal"
                      onSelect={() => onChangeResearchMode('normal')}
                      className="flex items-start gap-2.5 rounded-lg px-2 py-2"
                    >
                      <MessageSquareIcon
                        aria-hidden="true"
                        className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium text-foreground">
                          Standard Chat
                        </div>
                        <div className="text-[11px] leading-snug text-muted-foreground">
                          Grounded Q&amp;A across ticked workspace sources
                        </div>
                      </div>
                      {researchMode === 'normal' && (
                        <CheckIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0 text-primary" />
                      )}
                    </DropdownMenuItem>

                    <DropdownMenuItem
                      data-testid="kc-mode-option-web"
                      onSelect={() =>
                        onChangeResearchMode(researchMode === 'web' ? 'normal' : 'web')
                      }
                      className="flex items-start gap-2.5 rounded-lg px-2 py-2"
                    >
                      <GlobeIcon
                        aria-hidden="true"
                        className="mt-0.5 size-4 shrink-0 text-sky-600 dark:text-sky-400"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 text-xs font-medium text-foreground">
                          <span>Web Search</span>
                          {!webSearchConfigured && (
                            <Badge
                              variant="outline"
                              className="h-4 border-amber-500/40 bg-amber-500/10 px-1.5 font-mono text-[10px] font-normal text-amber-700 dark:text-amber-300"
                            >
                              Key needed
                            </Badge>
                          )}
                        </div>
                        <div className="text-[11px] leading-snug text-muted-foreground">
                          Augment single-turn answers with live web results
                        </div>
                      </div>
                      {researchMode === 'web' && (
                        <CheckIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0 text-primary" />
                      )}
                    </DropdownMenuItem>

                    <DropdownMenuItem
                      data-testid="kc-mode-option-deep_research"
                      onSelect={() =>
                        onChangeResearchMode(
                          researchMode === 'deep_research' ? 'normal' : 'deep_research',
                        )
                      }
                      className="flex items-start gap-2.5 rounded-lg px-2 py-2"
                    >
                      <SparklesIcon
                        aria-hidden="true"
                        className="mt-0.5 size-4 shrink-0 text-primary"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5 text-xs font-medium text-foreground">
                          <span>Deep Research</span>
                          <Badge
                            variant="outline"
                            className="h-4 border-primary/40 bg-primary/10 px-1.5 font-mono text-[10px] font-normal text-primary"
                          >
                            Suite only
                          </Badge>
                        </div>
                        <div className="text-[11px] leading-snug text-muted-foreground">
                          Multi-wave research agent using a full model suite
                        </div>
                      </div>
                      {researchMode === 'deep_research' && (
                        <CheckIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0 text-primary" />
                      )}
                    </DropdownMenuItem>
                  </DropdownMenuGroup>

                  <DropdownMenuSeparator className="my-1.5" />

                  <DropdownMenuGroup>
                    <DropdownMenuLabel className="px-2 py-1 text-[11px] font-medium text-muted-foreground">
                      API Key &amp; Quota
                    </DropdownMenuLabel>

                    <DropdownMenuItem
                      data-testid="kc-exec-option-managed"
                      onSelect={() => onChangeExecutionMode('managed')}
                      className="flex items-start gap-2.5 rounded-lg px-2 py-1.5"
                    >
                      <CpuIcon
                        aria-hidden="true"
                        className="mt-0.5 size-3.5 shrink-0 text-muted-foreground"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium text-foreground">
                          Managed Quota
                        </div>
                        <div className="text-[11px] text-muted-foreground">
                          Uses workspace daily &amp; monthly limits
                        </div>
                      </div>
                      {executionMode === 'managed' && (
                        <CheckIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0 text-primary" />
                      )}
                    </DropdownMenuItem>

                    <DropdownMenuItem
                      data-testid="kc-exec-option-byok"
                      onSelect={() => onChangeExecutionMode('byok')}
                      className="flex items-start gap-2.5 rounded-lg px-2 py-1.5"
                    >
                      <KeyRoundIcon
                        aria-hidden="true"
                        className="mt-0.5 size-3.5 shrink-0 text-violet-600 dark:text-violet-400"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium text-foreground">
                          Bring Your Own Key (BYOK)
                        </div>
                        <div className="text-[11px] text-muted-foreground">
                          Runs on your personal API key (memory only)
                        </div>
                      </div>
                      {executionMode === 'byok' && (
                        <CheckIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0 text-primary" />
                      )}
                    </DropdownMenuItem>
                  </DropdownMenuGroup>

                  <DropdownMenuSeparator className="my-1.5 md:hidden" />

                  <DropdownMenuGroup className="md:hidden">
                    <DropdownMenuLabel className="flex items-center justify-between px-2 py-1 font-mono text-[11px] font-normal tabular-nums text-muted-foreground">
                      <span>Context</span>
                      <span>
                        {convoMessageCount}/{maxConvoMessages} msgs · {contextPercent}%
                      </span>
                    </DropdownMenuLabel>
                    {canCompactConvo && (
                      <DropdownMenuItem
                        disabled={compactingConvo || convoMessageCount < 2}
                        onSelect={onCompactConversation}
                        className="rounded-lg px-2 py-1.5 text-xs"
                      >
                        <LayersIcon aria-hidden="true" className="mr-2 size-3.5" />
                        <span>
                          {compactingConvo ? 'Compacting...' : 'Compact chat memory'}
                        </span>
                      </DropdownMenuItem>
                    )}
                  </DropdownMenuGroup>
                </DropdownMenuContent>
              </DropdownMenu>

              {/* Active Mode Removable Pill Chips (Gemini / ChatGPT style) */}
              {isWebMode && (
                <div
                  data-testid="kc-active-mode-chip-web"
                  className="inline-flex h-7 shrink-0 items-center gap-1 rounded-full border border-sky-500/35 bg-sky-500/10 pl-2.5 pr-1 text-xs font-medium text-sky-700 dark:border-sky-400/35 dark:bg-sky-400/10 dark:text-sky-300"
                >
                  <GlobeIcon aria-hidden="true" className="size-3 shrink-0" />
                  <span className="hidden @[26rem]/composer:inline">Web Search</span>
                  <button
                    type="button"
                    aria-label="Turn off Web Search"
                    onClick={() => onChangeResearchMode('normal')}
                    className="inline-flex size-5 items-center justify-center rounded-full transition-colors hover:bg-sky-500/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <XIcon aria-hidden="true" className="size-3" />
                  </button>
                </div>
              )}

              {isDeepResearch && (
                <>
                  <div
                    data-testid="kc-active-mode-chip-deep_research"
                    className="inline-flex h-7 shrink-0 items-center gap-1 rounded-full border border-primary/40 bg-primary/10 pl-2.5 pr-1 text-xs font-medium text-primary"
                  >
                    <SparklesIcon aria-hidden="true" className="size-3 shrink-0" />
                    <span className="hidden @[26rem]/composer:inline">Deep Research</span>
                    <button
                      type="button"
                      aria-label="Turn off Deep Research"
                      onClick={() => onChangeResearchMode('normal')}
                      className="inline-flex size-5 items-center justify-center rounded-full transition-colors hover:bg-primary/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      <XIcon aria-hidden="true" className="size-3" />
                    </button>
                  </div>
                  <button
                    type="button"
                    data-testid="kc-deep-research-web-toggle"
                    aria-pressed={deepResearchWebEnabled}
                    onClick={() => onToggleDeepResearchWeb(!deepResearchWebEnabled)}
                    title={
                      deepResearchWebEnabled
                        ? 'Web search enabled for Deep Research (click to disable)'
                        : 'Enable web search tools for Deep Research'
                    }
                    className={cn(
                      'inline-flex h-7 shrink-0 items-center gap-1 rounded-full border px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                      deepResearchWebEnabled
                        ? 'border-sky-500/40 bg-sky-500/10 text-sky-700 dark:border-sky-400/35 dark:bg-sky-400/10 dark:text-sky-300'
                        : 'border-border bg-background/60 text-muted-foreground hover:bg-accent hover:text-foreground',
                    )}
                  >
                    <GlobeIcon aria-hidden="true" className="size-3 shrink-0" />
                    <span className="hidden @[34rem]/composer:inline">
                      {deepResearchWebEnabled ? 'Web on' : 'Web off'}
                    </span>
                  </button>
                </>
              )}

              {executionMode === 'byok' && (
                <div
                  data-testid="kc-active-mode-chip-byok"
                  className="inline-flex h-7 shrink-0 items-center gap-1 rounded-full border border-violet-500/35 bg-violet-500/10 pl-2.5 pr-1 text-xs font-medium text-violet-700 dark:border-violet-400/35 dark:bg-violet-400/10 dark:text-violet-300"
                >
                  <KeyRoundIcon aria-hidden="true" className="size-3 shrink-0" />
                  <span className="hidden @[32rem]/composer:inline">BYOK</span>
                  <button
                    type="button"
                    aria-label="Switch back to Managed Quota"
                    onClick={() => onChangeExecutionMode('managed')}
                    className="inline-flex size-5 items-center justify-center rounded-full transition-colors hover:bg-violet-500/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <XIcon aria-hidden="true" className="size-3" />
                  </button>
                </div>
              )}
            </div>

            {/* RIGHT CLUSTER: Model Selector (Standard/Web) OR Suite-Only Selector (Deep Research), Context, Send */}
            <div className="ml-auto flex shrink-0 items-center gap-1">
              {isDeepResearch ? (
                executionMode === 'byok' ? (
                  <Badge
                    variant="outline"
                    data-testid="kc-byok-suite-badge"
                    title="In BYOK mode, every Deep Research tier runs on your personal API key."
                    className="h-7 shrink-0 gap-1.5 border-violet-500/35 bg-violet-500/10 px-2.5 text-xs font-medium text-violet-700 dark:border-violet-400/35 dark:text-violet-300"
                  >
                    <KeyRoundIcon data-icon="inline-start" aria-hidden="true" />
                    <span className="truncate">BYOK · All tiers</span>
                  </Badge>
                ) : (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <InputGroupButton
                        type="button"
                        variant="ghost"
                        size="xs"
                        data-testid="kc-suite-selector"
                        aria-label={
                          activeSuite
                            ? `Deep Research model suite: ${activeSuite.label}`
                            : 'Select Deep Research model suite'
                        }
                        className={cn(
                          'h-8 min-w-0 max-w-[11rem] rounded-full px-2.5 text-xs font-medium transition-colors @[40rem]/composer:max-w-[14rem]',
                          activeSuite === null
                            ? 'border border-amber-500/45 bg-amber-500/10 text-amber-800 hover:bg-amber-500/20 dark:border-amber-400/40 dark:text-amber-200'
                            : 'text-foreground hover:bg-accent',
                        )}
                      >
                        <LayersIcon data-icon="inline-start" aria-hidden="true" />
                        <span className="truncate">
                          {activeSuite ? activeSuite.label : 'Choose suite'}
                        </span>
                        <ChevronDownIcon data-icon="inline-end" aria-hidden="true" />
                      </InputGroupButton>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent
                      data-workspace-theme={theme}
                      align="end"
                      side="top"
                      sideOffset={8}
                      className="w-80 max-w-[calc(100vw-1.5rem)] p-1.5"
                    >
                      <DropdownMenuGroup>
                        <DropdownMenuLabel className="px-2 py-1 text-[11px] font-medium text-muted-foreground">
                          Deep Research Model Suite
                        </DropdownMenuLabel>
                        <p className="px-2 pb-2 text-[11px] leading-snug text-muted-foreground">
                          Individual models are locked during Deep Research. Policy
                          assigns Light, Medium, and Reasoning tiers automatically
                          within one family.
                        </p>
                        <DropdownMenuRadioGroup
                          value={selectedResearchSuite ?? ''}
                          onValueChange={(v) => onSelectResearchSuite(v as ModelSuiteId)}
                        >
                          {resolvedSuites.map((suite) => (
                            <DropdownMenuRadioItem
                              key={suite.id}
                              value={suite.id}
                              data-testid={`kc-suite-option-${suite.id}`}
                              className="items-start rounded-lg py-2 pr-8"
                            >
                              <div className="flex w-full flex-col gap-1">
                                <div className="flex items-center justify-between gap-2">
                                  <span className="text-xs font-medium text-foreground">
                                    {suite.label}
                                  </span>
                                  <Badge
                                    variant="outline"
                                    className="h-4 shrink-0 px-1.5 font-mono text-[10px] font-normal tabular-nums"
                                  >
                                    {suite.providerLabel} · {suite.costBadge}
                                  </Badge>
                                </div>
                                <div className="flex flex-col gap-0.5 font-mono text-[10px] text-muted-foreground">
                                  <span>Light: {suite.tiers.light}</span>
                                  <span>Medium: {suite.tiers.medium}</span>
                                  <span>Reasoning: {suite.tiers.reasoning}</span>
                                </div>
                                <div
                                  className={cn(
                                    'mt-1 flex items-start gap-1.5 rounded-md border px-2 py-1 text-[10px] leading-snug',
                                    suite.usesDataForTraining
                                      ? 'border-amber-500/25 bg-amber-500/10 text-amber-800 dark:text-amber-300'
                                      : 'border-border bg-muted/60 text-muted-foreground',
                                  )}
                                >
                                  {suite.usesDataForTraining ? (
                                    <TriangleAlertIcon
                                      aria-hidden="true"
                                      className="mt-0.5 size-3 shrink-0"
                                    />
                                  ) : (
                                    <InfoIcon
                                      aria-hidden="true"
                                      className="mt-0.5 size-3 shrink-0 text-primary"
                                    />
                                  )}
                                  <span>{suite.warning}</span>
                                </div>
                              </div>
                            </DropdownMenuRadioItem>
                          ))}
                        </DropdownMenuRadioGroup>
                      </DropdownMenuGroup>
                    </DropdownMenuContent>
                  </DropdownMenu>
                )
              ) : (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <InputGroupButton
                      type="button"
                      variant="ghost"
                      size="xs"
                      data-testid="kc-model-selector"
                      aria-label={`Model and reasoning effort: ${currentModelLabel}, ${currentEffortLabel}`}
                      className="h-8 min-w-0 max-w-[9.5rem] rounded-full px-2.5 text-xs font-medium text-muted-foreground hover:bg-accent hover:text-foreground @[36rem]/composer:max-w-[13rem] @[46rem]/composer:max-w-[15.5rem]"
                    >
                      <span className="truncate">
                        {currentModelLabel} · {currentEffortLabel}
                      </span>
                      <ChevronDownIcon data-icon="inline-end" aria-hidden="true" />
                    </InputGroupButton>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent
                    data-workspace-theme={theme}
                    align="end"
                    side="top"
                    sideOffset={8}
                    className="w-76 max-w-[calc(100vw-1.5rem)] p-1.5"
                  >
                    <DropdownMenuGroup>
                      <DropdownMenuLabel className="px-2 py-1 text-[11px] font-medium text-muted-foreground">
                        NVIDIA · Free (OpenRouter)
                      </DropdownMenuLabel>
                      <DropdownMenuRadioGroup
                        value={selectedModel}
                        onValueChange={onSelectModel}
                      >
                        {NVIDIA_MODELS.map((m) => (
                          <DropdownMenuRadioItem
                            key={m.id}
                            value={m.id}
                            className="rounded-md"
                          >
                            <span className="flex w-full items-center justify-between gap-2">
                              <span className="truncate text-xs">{m.label}</span>
                              <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                                {m.badge}
                              </span>
                            </span>
                          </DropdownMenuRadioItem>
                        ))}
                      </DropdownMenuRadioGroup>
                    </DropdownMenuGroup>

                    <DropdownMenuSeparator className="my-1" />

                    <DropdownMenuGroup>
                      <DropdownMenuLabel className="px-2 py-1 text-[11px] font-medium text-muted-foreground">
                        Gemini · Managed (Vertex AI)
                      </DropdownMenuLabel>
                      <DropdownMenuRadioGroup
                        value={selectedModel}
                        onValueChange={onSelectModel}
                      >
                        {GEMINI_MODELS.map((m) => (
                          <DropdownMenuRadioItem
                            key={m.id}
                            value={m.id}
                            className="rounded-md"
                          >
                            <span className="flex w-full items-center justify-between gap-2">
                              <span className="truncate text-xs">{m.label}</span>
                              <span className="shrink-0 font-mono text-[10px] text-muted-foreground">
                                {m.badge}
                              </span>
                            </span>
                          </DropdownMenuRadioItem>
                        ))}
                      </DropdownMenuRadioGroup>

                      <div className="mx-1 mt-1.5 mb-1 flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-2 text-[11px] leading-snug text-amber-800 dark:text-amber-300">
                        <TriangleAlertIcon
                          aria-hidden="true"
                          className="mt-0.5 size-3.5 shrink-0"
                        />
                        <span>
                          <strong>Heads up:</strong> Free OpenRouter models may
                          use prompts for training. Avoid sharing sensitive data.
                        </span>
                      </div>
                    </DropdownMenuGroup>

                    <DropdownMenuSeparator className="my-1" />

                    <DropdownMenuGroup>
                      <DropdownMenuLabel className="px-2 py-1 text-[11px] font-medium text-muted-foreground">
                        Reasoning Effort
                      </DropdownMenuLabel>
                      <DropdownMenuRadioGroup
                        value={selectedEffort}
                        onValueChange={(v) => onSelectEffort(v as EffortLevel)}
                      >
                        {EFFORTS.map((ef) => (
                          <DropdownMenuRadioItem
                            key={ef.id}
                            value={ef.id}
                            className="rounded-md text-xs"
                          >
                            {ef.label}
                          </DropdownMenuRadioItem>
                        ))}
                      </DropdownMenuRadioGroup>
                    </DropdownMenuGroup>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}

              {/* Context Window HoverCard */}
              <HoverCard openDelay={150} closeDelay={100}>
                <HoverCardTrigger asChild>
                  <InputGroupButton
                    type="button"
                    variant="ghost"
                    size="xs"
                    aria-label={`Chat window and memory: ${convoMessageCount} of ${maxConvoMessages} messages, ${contextPercent}% context used`}
                    className="hidden h-8 shrink-0 whitespace-nowrap rounded-full px-2 text-[11px] font-medium tabular-nums text-muted-foreground hover:bg-accent hover:text-foreground md:inline-flex"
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
                        {compactedMsgCount > 0
                          ? `${compactedMsgCount} msgs`
                          : 'None yet'}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span>Ticked sources</span>
                      <span>
                        {includedDocsCount} / {totalDocsCount}
                      </span>
                    </div>
                    <div className="flex justify-between">
                      <span>Daily LLM limit</span>
                      <span>{dailyLlmCalls} calls/day</span>
                    </div>
                  </div>
                  {canCompactConvo && (
                    <>
                      <Separator />
                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          size="xs"
                          variant="outline"
                          disabled={compactingConvo || convoMessageCount < 2}
                          onClick={onCompactConversation}
                          className="h-7 flex-1 text-[11px]"
                        >
                          {compactingConvo ? 'Compacting...' : 'Compact now'}
                        </Button>
                        {(convoWindowPercent >= 80 || isConvoWindowFull) && (
                          <Button
                            type="button"
                            size="xs"
                            variant="secondary"
                            disabled={compactingConvo}
                            onClick={onStartFreshChatWithMemory}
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

              {promptInput.length > 6500 && (
                <span
                  aria-live="polite"
                  className={cn(
                    'font-mono text-[10px] tabular-nums',
                    promptInput.length > 8000 ? 'text-destructive' : 'text-amber-500',
                  )}
                >
                  {promptInput.length.toLocaleString()}/8k
                </span>
              )}

              {/* Stop or Submit Prompt Button */}
              {sendingMessage ? (
                <InputGroupButton
                  type="button"
                  size="icon-sm"
                  variant="destructive"
                  className="rounded-full"
                  aria-label="Stop response"
                  title="Stop response"
                  data-testid="kc-stop-response-btn"
                  disabled={stoppingMessage}
                  onClick={onStopResponse}
                >
                  <SquareIcon aria-hidden="true" className="fill-current" />
                </InputGroupButton>
              ) : (
                <InputGroupButton
                  type="submit"
                  size="icon-sm"
                  variant="default"
                  className="rounded-full"
                  aria-label={
                    needsSuiteChoice
                      ? 'Choose a model suite before starting Deep Research'
                      : 'Send message'
                  }
                  title={
                    needsSuiteChoice
                      ? 'Choose a model suite before starting Deep Research'
                      : 'Send message'
                  }
                  data-testid="kc-send-btn"
                  disabled={submitDisabled}
                >
                  <ArrowUpIcon aria-hidden="true" />
                </InputGroupButton>
              )}
            </div>
          </InputGroupAddon>
        </InputGroup>
      </form>
      <div
        role="note"
        className="mx-auto mt-1.5 w-full max-w-3xl text-center text-[11px] text-muted-foreground"
      >
        AI can make mistakes. Please verify important information.
      </div>
    </div>
  )
}
