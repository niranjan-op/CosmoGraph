import React from 'react'
import {
  LockIcon,
  MessageSquareIcon,
  MessageSquarePlusIcon,
  MoreHorizontalIcon,
  PencilIcon,
  SearchIcon,
  Share2Icon,
  Trash2Icon,
  UsersIcon,
  XIcon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '@/components/ui/input-group'
import { Spinner } from '@/components/ui/spinner'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { cn } from '@/lib/utils'
import type {
  ConversationVisibility,
  WorkspaceConversation,
} from '@/lib/workspaceStore'
import { formatRelativeChatTime } from './workspaceHelpers'

export type ConversationVisibilityFilter = 'all' | 'shared' | 'private'

export interface WorkspaceConversationListProps {
  variant: 'hub' | 'sidebar'
  conversations: WorkspaceConversation[]
  activeConvoUuid: string
  isDraftConvo: boolean
  searchQuery: string
  onSearchQueryChange: (query: string) => void
  visibilityFilter: ConversationVisibilityFilter
  onVisibilityFilterChange: (filter: ConversationVisibilityFilter) => void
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
  theme: 'dark' | 'light'
  onStartNewChat?: () => void
}

export function WorkspaceConversationList({
  variant,
  conversations,
  activeConvoUuid,
  isDraftConvo,
  searchQuery,
  onSearchQueryChange,
  visibilityFilter,
  onVisibilityFilterChange,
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
  theme,
  onStartNewChat,
}: WorkspaceConversationListProps): React.ReactElement {
  const isHub = variant === 'hub'

  const filterBar = (
    <div
      className={cn(
        'flex flex-col gap-2',
        isHub
          ? 'sm:flex-row sm:items-center sm:justify-between'
          : 'border-b border-border bg-muted/30 p-3',
      )}
    >
      <InputGroup
        className={cn(
          'bg-card/80',
          isHub ? 'h-9 sm:max-w-xs sm:flex-1' : 'h-8',
        )}
      >
        <InputGroupAddon>
          <SearchIcon aria-hidden="true" />
        </InputGroupAddon>
        <InputGroupInput
          type="text"
          placeholder="Search chats..."
          value={searchQuery}
          onChange={(e) => onSearchQueryChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape' && searchQuery.length > 0) {
              e.preventDefault()
              e.stopPropagation()
              onSearchQueryChange('')
            }
          }}
          aria-label="Search conversations"
          className="text-xs sm:text-xs"
        />
        {searchQuery && (
          <InputGroupAddon align="inline-end">
            <InputGroupButton
              size="icon-xs"
              onClick={() => onSearchQueryChange('')}
              aria-label="Clear search"
            >
              <XIcon aria-hidden="true" />
            </InputGroupButton>
          </InputGroupAddon>
        )}
      </InputGroup>

      <ToggleGroup
        type="single"
        variant="outline"
        size="sm"
        spacing={0}
        value={visibilityFilter}
        onValueChange={(val) => {
          if (val) onVisibilityFilterChange(val as ConversationVisibilityFilter)
        }}
        aria-label="Filter conversations by visibility"
        className={cn(isHub ? 'shrink-0 self-start sm:self-auto' : 'w-full')}
      >
        <ToggleGroupItem
          value="all"
          data-testid="kc-convo-filter-all"
          className={cn('text-xs', !isHub && 'flex-1')}
        >
          All
        </ToggleGroupItem>
        <ToggleGroupItem
          value="shared"
          data-testid="kc-convo-filter-shared"
          className={cn('text-xs', !isHub && 'flex-1')}
        >
          Shared
        </ToggleGroupItem>
        <ToggleGroupItem
          value="private"
          data-testid="kc-convo-filter-private"
          className={cn('text-xs', !isHub && 'flex-1')}
        >
          Private
        </ToggleGroupItem>
      </ToggleGroup>

      {!isHub && onStartNewChat && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onStartNewChat}
          aria-label="New chat"
          title="New chat"
          data-testid="kc-new-chat-btn"
          className="w-full justify-start bg-card/80"
        >
          <MessageSquarePlusIcon data-icon="inline-start" className="text-primary" />
          <span>New chat</span>
        </Button>
      )}
    </div>
  )

  const emptyMessage = searchQuery.trim()
    ? `No conversations match "${searchQuery.trim()}".`
    : visibilityFilter === 'private'
      ? 'No private conversations yet.'
      : visibilityFilter === 'shared'
        ? 'No shared conversations yet.'
        : 'No previous chats yet. Ask a question above to start your first thread.'

  const rowsContent =
    conversations.length === 0 ? (
      isHub ? (
        <Empty className="border border-dashed border-border/80 bg-card/30 py-8">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <MessageSquareIcon aria-hidden="true" />
            </EmptyMedia>
            <EmptyTitle className="text-sm">
              {searchQuery.trim() || visibilityFilter !== 'all'
                ? 'No matching chats'
                : 'No previous chats'}
            </EmptyTitle>
            <EmptyDescription className="text-xs">
              {emptyMessage}
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <div className="px-3 py-8 text-center text-xs text-muted-foreground">
          {emptyMessage}
        </div>
      )
    ) : (
      <div
        className={cn(
          isHub
            ? 'flex flex-col divide-y divide-border/60 overflow-hidden rounded-xl border border-border bg-card/55'
            : 'flex flex-col gap-0.5',
        )}
      >
        {conversations.map((convo) => {
          const isSelected = !isDraftConvo && convo.convo_uuid === activeConvoUuid
          const isRenamingRow = renamingConvoUuid === convo.convo_uuid
          const isWorking = isConversationWorking(convo.convo_uuid)
          const timeLabel = formatRelativeChatTime(
            convo.updated_at || convo.created_at,
          )
          const msgCount = convo.message_count ?? 0

          return (
            <div
              key={convo.convo_uuid}
              data-working={isWorking ? 'true' : undefined}
              className={cn(
                'group relative flex items-center text-left transition-colors',
                isHub
                  ? 'px-3.5 py-2.5 hover:bg-accent/55'
                  : cn(
                      'rounded-lg border px-2.5 py-2',
                      isSelected
                        ? 'border-primary/50 bg-secondary text-foreground shadow-xs'
                        : 'border-transparent text-muted-foreground hover:bg-sidebar-accent/70 hover:text-foreground',
                    ),
              )}
            >
              {isRenamingRow ? (
                <input
                  type="text"
                  value={titleDraft}
                  onChange={(e) => onTitleDraftChange(e.target.value)}
                  onBlur={() => onSaveRename(convo.convo_uuid)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      onSaveRename(convo.convo_uuid)
                    } else if (e.key === 'Escape') {
                      onCancelRename()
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
                    onClick={() => onSelectConversation(convo.convo_uuid)}
                    className={cn(
                      'flex min-w-0 flex-1 items-center gap-2.5 text-left focus-visible:outline-none',
                      isHub ? 'pr-10' : 'pr-8',
                    )}
                  >
                    {isWorking ? (
                      <Spinner
                        className="size-3.5 shrink-0 text-primary"
                        aria-label="Generating response"
                      />
                    ) : convo.visibility === 'private' ? (
                      <LockIcon
                        className="size-3.5 shrink-0 text-muted-foreground"
                        aria-label="Private conversation"
                      />
                    ) : isHub ? (
                      <MessageSquareIcon
                        className="size-3.5 shrink-0 text-muted-foreground/80 group-hover:text-primary"
                        aria-hidden="true"
                      />
                    ) : null}

                    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                      <span className="truncate font-sans text-[13.5px] font-medium leading-snug text-foreground group-hover:text-primary">
                        {convo.title}
                      </span>
                      {(isWorking || isHub) && (
                        <span className="flex items-center gap-2 text-[11px] leading-tight text-muted-foreground">
                          {isWorking && (
                            <span className="font-medium text-primary">
                              Generating…
                            </span>
                          )}
                          {isHub && msgCount > 0 && (
                            <span className="font-mono tabular-nums">
                              {msgCount} {msgCount === 1 ? 'msg' : 'msgs'}
                            </span>
                          )}
                          {isHub && convo.visibility === 'private' && (
                            <span>Private</span>
                          )}
                        </span>
                      )}
                    </span>

                    {isHub && timeLabel && (
                      <span className="shrink-0 font-mono text-[11px] text-muted-foreground tabular-nums">
                        {timeLabel}
                      </span>
                    )}
                  </button>

                  <div className="absolute right-2 top-1/2 flex -translate-y-1/2 items-center opacity-100 transition-opacity focus-within:opacity-100 [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:group-hover:opacity-100">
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
                          <MoreHorizontalIcon aria-hidden="true" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent
                        data-workspace-theme={theme}
                        align="end"
                        className="w-52 font-sans"
                      >
                        <DropdownMenuGroup>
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
                              data-workspace-theme={theme}
                              className="w-48 font-sans"
                            >
                              <DropdownMenuRadioGroup
                                value={convo.visibility}
                                onValueChange={(val) =>
                                  onChangeVisibility(
                                    convo,
                                    val as ConversationVisibility,
                                  )
                                }
                              >
                                <DropdownMenuRadioItem
                                  value="shared"
                                  className="text-sm"
                                >
                                  <UsersIcon className="size-3.5 text-foreground/80" />
                                  <span>Shared</span>
                                </DropdownMenuRadioItem>
                                <DropdownMenuRadioItem
                                  value="private"
                                  className="text-sm"
                                >
                                  <LockIcon className="size-3.5 text-foreground/80" />
                                  <span>Private</span>
                                </DropdownMenuRadioItem>
                              </DropdownMenuRadioGroup>
                            </DropdownMenuSubContent>
                          </DropdownMenuSub>

                          <DropdownMenuItem
                            onSelect={() => onStartRename(convo)}
                            className="text-sm"
                          >
                            <PencilIcon className="size-3.5" />
                            <span>Rename</span>
                          </DropdownMenuItem>
                        </DropdownMenuGroup>
                        <DropdownMenuSeparator />
                        <DropdownMenuGroup>
                          <DropdownMenuItem
                            onSelect={() => onRequestDelete(convo)}
                            className="text-sm text-destructive focus:text-destructive"
                          >
                            <Trash2Icon className="size-3.5" />
                            <span>Delete</span>
                          </DropdownMenuItem>
                        </DropdownMenuGroup>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>
                </>
              )}
            </div>
          )
        })}
      </div>
    )

  if (isHub) {
    return (
      <div className="flex flex-col gap-3">
        {filterBar}
        {rowsContent}
      </div>
    )
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {filterBar}
      <div className="min-w-0 flex-1 overflow-x-hidden overflow-y-auto p-2">
        {rowsContent}
      </div>
    </div>
  )
}
