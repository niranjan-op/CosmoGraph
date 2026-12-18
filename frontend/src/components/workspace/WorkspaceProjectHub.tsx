import React from 'react'
import { Link } from 'react-router'
import {
  DatabaseIcon,
  MessageSquareIcon,
  NetworkIcon,
} from 'lucide-react'
import {
  ChatComposer,
  type StagedAttachment,
} from '@/components/chat/ChatComposer'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Separator } from '@/components/ui/separator'
import { Spinner } from '@/components/ui/spinner'
import type { ModelSetsResponse } from '@/lib/api'
import type { ModelSuiteId } from '@/lib/modelCatalog'
import type {
  AgentQueryMode,
  ConversationVisibility,
  EffortLevel,
  ExecutionMode,
  WorkspaceConversation,
  WorkspaceProject,
} from '@/lib/workspaceStore'
import {
  WorkspaceConversationList,
  type ConversationKindFilter,
  type ConversationVisibilityFilter,
} from './WorkspaceConversationList'

export interface WorkspaceProjectHubProps {
  project: WorkspaceProject
  totalSourcesCount: number
  inFlightDocsCount: number
  totalChatsCount: number
  graphStats: { totalNodes: number; totalEdges: number } | null
  onOpenGraphView?: () => void
  theme: 'dark' | 'light'

  // ChatComposer props
  composerFileInputRef: React.RefObject<HTMLInputElement | null>
  promptInput: string
  onPromptInputChange: (value: string) => void
  stagedAttachments: StagedAttachment[]
  onRemoveStagedAttachment: (id: string) => void
  onUploadFiles: (files: FileList | null) => void
  extractingAttachment: boolean
  onSendMessage: () => void
  onStopResponse: () => void
  sendingMessage: boolean
  stoppingMessage: boolean
  includedDocsCount: number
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
  onCompactConversation: () => void
  onStartFreshChatWithMemory: () => void

  // Previous chats list props
  conversations: WorkspaceConversation[]
  activeConvoUuid: string
  isDraftConvo: boolean
  convoSearchQuery: string
  onConvoSearchQueryChange: (query: string) => void
  convoVisibilityFilter: ConversationVisibilityFilter
  onConvoVisibilityFilterChange: (filter: ConversationVisibilityFilter) => void
  convoKindFilter?: ConversationKindFilter
  onConvoKindFilterChange?: (filter: ConversationKindFilter) => void
  onStartNewCanvas?: () => void
  renamingConvoUuid: string | null
  titleDraft: string
  onTitleDraftChange: (title: string) => void
  onStartRename: (convo: WorkspaceConversation) => void
  onSaveRename: (convoUuid: string) => void
  onCancelRename: () => void
  onSelectConversation: (convoUuid: string) => void
  onChangeVisibility: (
    convo: WorkspaceConversation,
    visibility: ConversationVisibility,
  ) => void
  onRequestDelete: (convo: WorkspaceConversation) => void
  isConversationWorking: (convoUuid: string) => boolean
}

export function WorkspaceProjectHub({
  project,
  totalSourcesCount,
  inFlightDocsCount,
  totalChatsCount,
  graphStats,
  onOpenGraphView,
  theme,
  composerFileInputRef,
  promptInput,
  onPromptInputChange,
  stagedAttachments,
  onRemoveStagedAttachment,
  onUploadFiles,
  extractingAttachment,
  onSendMessage,
  onStopResponse,
  sendingMessage,
  stoppingMessage,
  includedDocsCount,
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
  onCompactConversation,
  onStartFreshChatWithMemory,
  conversations,
  activeConvoUuid,
  isDraftConvo,
  convoSearchQuery,
  onConvoSearchQueryChange,
  convoVisibilityFilter,
  onConvoVisibilityFilterChange,
  convoKindFilter = 'all',
  onConvoKindFilterChange,
  onStartNewCanvas,
  renamingConvoUuid,
  titleDraft,
  onTitleDraftChange,
  onStartRename,
  onSaveRename,
  onCancelRename,
  onSelectConversation,
  onChangeVisibility,
  onRequestDelete,
  isConversationWorking,
}: WorkspaceProjectHubProps): React.ReactElement {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto [container-type:inline-size]">
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-7 px-5 py-7 sm:px-8 sm:py-10">
        {/* Clean Project Header */}
        <header className="flex flex-col gap-3">
          <div className="flex min-w-0 flex-col gap-1.5">
            <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-[26px]">
              {project.name}
            </h1>
            {project.description?.trim() && (
              <p className="max-w-[65ch] text-sm leading-relaxed text-muted-foreground">
                {project.description.trim()}
              </p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-muted-foreground tabular-nums">
            <Link
              to={`/projects/${project.project_uuid}/knowledge-base`}
              className="inline-flex items-center gap-1.5 rounded-md py-0.5 transition-colors hover:text-foreground"
            >
              <DatabaseIcon className="size-3.5 text-primary" aria-hidden="true" />
              <span>
                {totalSourcesCount} {totalSourcesCount === 1 ? 'source' : 'sources'}
              </span>
            </Link>
            <span className="inline-flex items-center gap-1.5 py-0.5">
              <MessageSquareIcon className="size-3.5 text-primary" aria-hidden="true" />
              <span>
                {totalChatsCount} {totalChatsCount === 1 ? 'chat' : 'chats'}
              </span>
            </span>
            {onOpenGraphView ? (
              <button
                type="button"
                onClick={onOpenGraphView}
                className="inline-flex items-center gap-1.5 rounded-md py-0.5 transition-colors hover:text-foreground"
              >
                <NetworkIcon className="size-3.5 text-primary" aria-hidden="true" />
                <span>
                  {graphStats
                    ? `${graphStats.totalNodes} ${graphStats.totalNodes === 1 ? 'entity' : 'entities'}`
                    : 'Open graph'}
                </span>
              </button>
            ) : (
              <span className="inline-flex items-center gap-1.5 py-0.5">
                <NetworkIcon className="size-3.5 text-primary" aria-hidden="true" />
                <span>
                  {graphStats
                    ? `${graphStats.totalNodes} ${graphStats.totalNodes === 1 ? 'entity' : 'entities'}`
                    : 'Graph ready'}
                </span>
              </span>
            )}
            {inFlightDocsCount > 0 && (
              <span className="inline-flex items-center gap-1.5 text-primary">
                <Spinner className="size-3" />
                <span>Indexing {inFlightDocsCount}…</span>
              </span>
            )}
          </div>
        </header>

        {/* Focal Chat Input Bar */}
        <section aria-label="Start a project conversation">
          <ChatComposer
            variant="embedded"
            theme={theme}
            composerFileInputRef={composerFileInputRef}
            promptInput={promptInput}
            onPromptInputChange={onPromptInputChange}
            stagedAttachments={stagedAttachments}
            onRemoveStagedAttachment={onRemoveStagedAttachment}
            onUploadFiles={onUploadFiles}
            extractingAttachment={extractingAttachment}
            onSendMessage={onSendMessage}
            onStopResponse={onStopResponse}
            sendingMessage={sendingMessage}
            stoppingMessage={stoppingMessage}
            includedDocsCount={includedDocsCount}
            totalDocsCount={totalSourcesCount}
            dailyLlmCalls={dailyLlmCalls}
            selectedModel={selectedModel}
            onSelectModel={onSelectModel}
            selectedEffort={selectedEffort}
            onSelectEffort={onSelectEffort}
            researchMode={researchMode}
            onChangeResearchMode={onChangeResearchMode}
            selectedResearchSuite={selectedResearchSuite}
            onSelectResearchSuite={onSelectResearchSuite}
            modelSetOverrides={modelSetOverrides}
            deepResearchWebEnabled={deepResearchWebEnabled}
            onToggleDeepResearchWeb={onToggleDeepResearchWeb}
            executionMode={executionMode}
            onChangeExecutionMode={onChangeExecutionMode}
            webSearchConfigured={webSearchConfigured}
            onOpenKeysSettings={onOpenKeysSettings}
            isConvoWindowFull={isConvoWindowFull}
            convoMessageCount={convoMessageCount}
            maxConvoMessages={maxConvoMessages}
            contextPercent={contextPercent}
            convoWindowPercent={convoWindowPercent}
            totalConvoTokens={totalConvoTokens}
            compactedMsgCount={compactedMsgCount}
            compactingConvo={compactingConvo}
            canCompactConvo={false}
            onCompactConversation={onCompactConversation}
            onStartFreshChatWithMemory={onStartFreshChatWithMemory}
          />
        </section>

        <Separator />

        {/* All Previous Chats Listed Below */}
        <section aria-label="Previous chats" className="flex flex-col gap-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold tracking-tight text-foreground">
                Previous conversations
              </h2>
              <Badge
                variant="secondary"
                className="px-1.5 py-0 font-mono text-[11px] tabular-nums"
              >
                {totalChatsCount}
              </Badge>
            </div>
            {onStartNewCanvas && (
              <Button
                type="button"
                variant="outline"
                size="xs"
                onClick={onStartNewCanvas}
                data-testid="kc-hub-new-canvas-btn"
                className="gap-1.5 text-xs"
              >
                <span>New Canvas Idea</span>
              </Button>
            )}
          </div>

          <WorkspaceConversationList
            variant="hub"
            conversations={conversations}
            activeConvoUuid={activeConvoUuid}
            isDraftConvo={isDraftConvo}
            searchQuery={convoSearchQuery}
            onSearchQueryChange={onConvoSearchQueryChange}
            visibilityFilter={convoVisibilityFilter}
            onVisibilityFilterChange={onConvoVisibilityFilterChange}
            kindFilter={convoKindFilter}
            onKindFilterChange={onConvoKindFilterChange}
            renamingConvoUuid={renamingConvoUuid}
            titleDraft={titleDraft}
            onTitleDraftChange={onTitleDraftChange}
            onStartRename={onStartRename}
            onSaveRename={onSaveRename}
            onCancelRename={onCancelRename}
            onSelectConversation={onSelectConversation}
            onChangeVisibility={onChangeVisibility}
            onRequestDelete={onRequestDelete}
            isConversationWorking={isConversationWorking}
            theme={theme}
          />
        </section>
      </div>
    </div>
  )
}
