import React from 'react'
import { ArrowLeftIcon, FileTextIcon, MessageSquareIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import type { ProjectSummaryStatus } from '@/lib/api'
import type {
  ConversationVisibility,
  WorkspaceConversation,
} from '@/lib/workspaceStore'
import {
  WorkspaceConversationList,
  type ConversationKindFilter,
  type ConversationVisibilityFilter,
} from './WorkspaceConversationList'
import { WorkspaceProjectSummary } from './WorkspaceProjectSummary'

export type LeftPaneMode = 'summary' | 'chats'

export interface WorkspaceLeftPaneProps {
  mode: LeftPaneMode
  onModeChange: (mode: LeftPaneMode) => void
  isProjectHome: boolean
  onReturnToProjectHome: () => void
  theme: 'dark' | 'light'

  // Persisted project summary props (used when mode === 'summary')
  projectName: string
  projectDescription?: string
  summaryMd: string | null | undefined
  summaryUpdatedAt: string | null | undefined
  summaryStatus: ProjectSummaryStatus
  summaryError: string | null | undefined
  summarySourceCount: number
  totalSourcesCount: number
  canRefreshSummary: boolean
  refreshingSummary: boolean
  onRefreshSummary: () => void
  onUploadSources?: () => void

  // Conversations list props (used when mode === 'chats')
  conversations: WorkspaceConversation[]
  activeConvoUuid: string
  isDraftConvo: boolean
  convoSearchQuery: string
  onConvoSearchQueryChange: (query: string) => void
  convoVisibilityFilter: ConversationVisibilityFilter
  onConvoVisibilityFilterChange: (filter: ConversationVisibilityFilter) => void
  convoKindFilter?: ConversationKindFilter
  onConvoKindFilterChange?: (filter: ConversationKindFilter) => void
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
  onStartNewChat: () => void
  onStartNewCanvas?: () => void
}

export function WorkspaceLeftPane({
  mode,
  onModeChange,
  isProjectHome,
  onReturnToProjectHome,
  theme,
  projectName,
  projectDescription,
  summaryMd,
  summaryUpdatedAt,
  summaryStatus,
  summaryError,
  summarySourceCount,
  totalSourcesCount,
  canRefreshSummary,
  refreshingSummary,
  onRefreshSummary,
  onUploadSources,
  conversations,
  activeConvoUuid,
  isDraftConvo,
  convoSearchQuery,
  onConvoSearchQueryChange,
  convoVisibilityFilter,
  onConvoVisibilityFilterChange,
  convoKindFilter = 'all',
  onConvoKindFilterChange,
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
  onStartNewChat,
  onStartNewCanvas,
}: WorkspaceLeftPaneProps): React.ReactElement {
  return (
    <div className="flex h-full min-h-0 w-full flex-col bg-sidebar text-sidebar-foreground">
      {/* When inside an Active Chat, let the user return to Project Home or toggle between Chats and Project Brief */}
      {!isProjectHome && (
        <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/80 px-3 py-2.5">
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={onReturnToProjectHome}
            data-testid="kc-back-to-project-home-btn"
            className="h-7 px-2 text-xs font-medium text-muted-foreground hover:text-foreground"
          >
            <ArrowLeftIcon data-icon="inline-start" aria-hidden="true" />
            <span>Home</span>
          </Button>

          <ToggleGroup
            type="single"
            variant="outline"
            size="sm"
            spacing={0}
            value={mode}
            onValueChange={(val) => {
              if (val) onModeChange(val as LeftPaneMode)
            }}
            aria-label="Left pane mode"
          >
            <ToggleGroupItem
              value="chats"
              data-testid="kc-left-mode-chats"
              className="h-7 gap-1 px-2 text-xs"
            >
              <MessageSquareIcon aria-hidden="true" />
              <span>Chats</span>
            </ToggleGroupItem>
            <ToggleGroupItem
              value="summary"
              data-testid="kc-left-mode-summary"
              className="h-7 gap-1 px-2 text-xs"
            >
              <FileTextIcon aria-hidden="true" />
              <span>Brief</span>
            </ToggleGroupItem>
          </ToggleGroup>
        </div>
      )}

      {mode === 'summary' ? (
        <div className="flex min-h-0 flex-1 flex-col">
          <WorkspaceProjectSummary
            projectName={projectName}
            projectDescription={projectDescription}
            summaryMd={summaryMd}
            summaryUpdatedAt={summaryUpdatedAt}
            summaryStatus={summaryStatus}
            summaryError={summaryError}
            summarySourceCount={summarySourceCount}
            totalSourcesCount={totalSourcesCount}
            canRefresh={canRefreshSummary}
            refreshingRequest={refreshingSummary}
            onRefreshSummary={onRefreshSummary}
            onUploadSources={onUploadSources}
          />
        </div>
      ) : (
        <WorkspaceConversationList
          variant="sidebar"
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
          onStartNewChat={onStartNewChat}
          onStartNewCanvas={onStartNewCanvas}
        />
      )}
    </div>
  )
}
