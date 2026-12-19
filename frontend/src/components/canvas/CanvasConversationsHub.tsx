import React, { useMemo, useState } from 'react'
import {
  ArrowUpRightIcon,
  FolderKanbanIcon,
  LayersIcon,
  ListIcon,
  MessageSquareIcon,
  MessageSquarePlusIcon,
  MoreHorizontalIcon,
  PenToolIcon,
  PencilIcon,
  SearchIcon,
  Trash2Icon,
  XIcon,
} from 'lucide-react'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '../ui/empty'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '../ui/input-group'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../ui/select'
import { Skeleton } from '../ui/skeleton'
import { Spinner } from '../ui/spinner'
import { ToggleGroup, ToggleGroupItem } from '../ui/toggle-group'
import { formatRelativeChatTime } from '../workspace/workspaceHelpers'
import type {
  CanvasConversationHubItem,
  CanvasConversationSessionGroup,
} from './types'

export interface CanvasConversationsHubProps {
  theme: 'light' | 'dark'
  projectScoped: boolean
  loading: boolean
  conversations: CanvasConversationHubItem[]
  sessions: CanvasConversationSessionGroup[]
  searchQuery: string
  onSearchQueryChange: (value: string) => void
  projects?: Array<{ project_uuid: string; name: string }>
  selectedProjectFilter?: string
  onSelectedProjectFilterChange?: (value: string) => void
  busyActionId?: string | null
  onOpenConversation: (item: CanvasConversationHubItem) => void
  onOpenSession: (session: CanvasConversationSessionGroup) => void
  onCreateChatInSession: (session: CanvasConversationSessionGroup) => void
  onRequestRenameSession: (session: CanvasConversationSessionGroup) => void
  onRequestRenameChat: (item: CanvasConversationHubItem) => void
  onRequestDeleteChat: (item: CanvasConversationHubItem) => void
}

export function CanvasConversationsHub({
  theme,
  projectScoped,
  loading,
  conversations,
  sessions,
  searchQuery,
  onSearchQueryChange,
  projects = [],
  selectedProjectFilter = 'all',
  onSelectedProjectFilterChange,
  busyActionId = null,
  onOpenConversation,
  onOpenSession,
  onCreateChatInSession,
  onRequestRenameSession,
  onRequestRenameChat,
  onRequestDeleteChat,
}: CanvasConversationsHubProps): React.ReactElement {
  const [selectedSessionFilter, setSelectedSessionFilter] = useState<string>('all')
  const [viewLayout, setViewLayout] = useState<'grouped' | 'flat'>('grouped')

  const effectiveSessionFilter = useMemo(() => {
    if (selectedSessionFilter === 'all') return 'all'
    return sessions.some((s) => s.session_uuid === selectedSessionFilter)
      ? selectedSessionFilter
      : 'all'
  }, [selectedSessionFilter, sessions])

  const filteredConversations = useMemo(() => {
    if (effectiveSessionFilter === 'all') return conversations
    return conversations.filter((c) => c.session_uuid === effectiveSessionFilter)
  }, [conversations, effectiveSessionFilter])

  const sessionMap = useMemo(() => {
    const map = new Map<string, CanvasConversationSessionGroup>()
    for (const s of sessions) {
      map.set(s.session_uuid, s)
    }
    return map
  }, [sessions])

  const groupedSections = useMemo(() => {
    const bySession = new Map<string, CanvasConversationHubItem[]>()
    for (const convo of filteredConversations) {
      const list = bySession.get(convo.session_uuid) || []
      list.push(convo)
      bySession.set(convo.session_uuid, list)
    }
    const ordered: Array<{
      session: CanvasConversationSessionGroup
      items: CanvasConversationHubItem[]
    }> = []
    for (const [sessId, items] of bySession.entries()) {
      const first = items[0]
      const meta = sessionMap.get(sessId) || {
        session_uuid: sessId,
        project_uuid: first.project_uuid,
        project_name: first.project_name,
        project_role: first.project_role,
        primary_convo_uuid: first.convo_uuid,
        title: first.session_title,
        board_count: first.board_count,
        thread_count: items.length,
        message_count: items.reduce((acc, it) => acc + it.message_count, 0),
        updated_at: first.updated_at,
      }
      ordered.push({ session: meta, items })
    }
    return ordered
  }, [filteredConversations, sessionMap])

  return (
    <section
      aria-label="All Canvas Conversations"
      data-testid="kc-canvas-conversations-hub"
      className="flex flex-col gap-5 pb-12"
    >
      {/* Search & Filter Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <InputGroup className="h-10 w-full bg-card/85 sm:max-w-sm">
          <InputGroupAddon>
            <SearchIcon aria-hidden="true" />
          </InputGroupAddon>
          <InputGroupInput
            type="text"
            placeholder="Search canvas chats, canvases, or boards…"
            value={searchQuery}
            onChange={(e) => onSearchQueryChange(e.target.value)}
            aria-label="Search canvas conversations"
            className="text-sm"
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

        <div className="flex flex-wrap items-center gap-2">
          {!projectScoped && projects.length > 0 && onSelectedProjectFilterChange && (
            <Select value={selectedProjectFilter} onValueChange={onSelectedProjectFilterChange}>
              <SelectTrigger className="h-10 w-44 text-sm" aria-label="Filter by workspace">
                <SelectValue placeholder="All workspaces" />
              </SelectTrigger>
              <SelectContent data-workspace-theme={theme}>
                <SelectGroup>
                  <SelectItem value="all" className="text-sm">
                    All workspaces
                  </SelectItem>
                  {projects.map((p) => (
                    <SelectItem key={p.project_uuid} value={p.project_uuid} className="text-sm">
                      {p.name}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          )}

          {sessions.length > 1 && (
            <Select value={effectiveSessionFilter} onValueChange={setSelectedSessionFilter}>
              <SelectTrigger className="h-10 w-52 text-sm" aria-label="Filter by canvas">
                <SelectValue placeholder="All canvases" />
              </SelectTrigger>
              <SelectContent data-workspace-theme={theme}>
                <SelectGroup>
                  <SelectItem value="all" className="text-sm">
                    All canvases ({sessions.length})
                  </SelectItem>
                  {sessions.map((s) => (
                    <SelectItem key={s.session_uuid} value={s.session_uuid} className="text-sm">
                      {projectScoped ? s.title : `${s.title} · ${s.project_name}`}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          )}

          <ToggleGroup
            type="single"
            variant="outline"
            size="sm"
            spacing={0}
            value={viewLayout}
            onValueChange={(val) => {
              if (val === 'grouped' || val === 'flat') setViewLayout(val)
            }}
            aria-label="Conversation grouping"
            className="h-10"
          >
            <ToggleGroupItem
              value="grouped"
              data-testid="kc-canvas-chats-layout-grouped"
              className="h-full gap-1.5 px-3 text-xs"
            >
              <LayersIcon className="size-3.5" aria-hidden="true" />
              <span>By Canvas</span>
            </ToggleGroupItem>
            <ToggleGroupItem
              value="flat"
              data-testid="kc-canvas-chats-layout-flat"
              className="h-full gap-1.5 px-3 text-xs"
            >
              <ListIcon className="size-3.5" aria-hidden="true" />
              <span>Recent</span>
            </ToggleGroupItem>
          </ToggleGroup>
        </div>
      </div>

      {/* Body */}
      {loading ? (
        <div className="flex flex-col gap-4">
          {Array.from({ length: 3 }).map((_, idx) => (
            <div
              key={idx}
              className="flex flex-col gap-3 rounded-xl border border-border bg-card/60 p-4"
            >
              <Skeleton className="h-5 w-52" />
              <Skeleton className="h-12 w-full rounded-lg" />
              <Skeleton className="h-12 w-full rounded-lg" />
            </div>
          ))}
        </div>
      ) : filteredConversations.length === 0 ? (
        <Empty className="border border-dashed border-border/80 bg-card/40 py-14">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <MessageSquareIcon aria-hidden="true" />
            </EmptyMedia>
            <EmptyTitle className="text-lg">
              {searchQuery || effectiveSessionFilter !== 'all'
                ? 'No matching canvas chats'
                : 'No canvas conversations yet'}
            </EmptyTitle>
            <EmptyDescription className="text-sm">
              {searchQuery || effectiveSessionFilter !== 'all'
                ? 'Try clearing your search or switching back to all canvases.'
                : 'Start a Discovery Canvas session from the Boards tab to create your first diagram and chat thread.'}
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : viewLayout === 'grouped' ? (
        <div className="flex flex-col gap-4" data-testid="kc-canvas-chats-grouped-list">
          {groupedSections.map(({ session, items }) => {
            const canWrite = session.project_role === 'owner' || session.project_role === 'edit'
            const creatingHere = busyActionId === `new-thread-${session.session_uuid}`
            return (
              <section
                key={session.session_uuid}
                data-testid={`kc-canvas-session-group-${session.session_uuid}`}
                className="overflow-hidden rounded-xl border border-border/80 bg-card/75"
              >
                {/* Canvas Group Header */}
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 bg-muted/30 px-4 py-3">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="inline-flex size-7 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-500">
                      <PenToolIcon className="size-3.5" aria-hidden="true" />
                    </span>
                    <div className="flex min-w-0 flex-col">
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => onOpenSession(session)}
                          className="truncate text-left text-[15px] font-semibold text-foreground transition-colors hover:text-primary focus-visible:outline-none"
                        >
                          {session.title}
                        </button>
                        {!projectScoped && (
                          <Badge variant="outline" className="h-5 gap-1 px-2 text-[11px] font-normal">
                            <FolderKanbanIcon className="size-3 text-muted-foreground" aria-hidden="true" />
                            <span>{session.project_name}</span>
                          </Badge>
                        )}
                      </div>
                      <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
                        {session.board_count} {session.board_count === 1 ? 'board' : 'boards'} ·{' '}
                        {items.length} {items.length === 1 ? 'chat' : 'chats'}
                      </span>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    {canWrite && (
                      <>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          onClick={() => onRequestRenameSession(session)}
                          data-testid={`kc-hub-rename-session-${session.session_uuid}`}
                          className="h-7 gap-1.5 px-2 text-xs text-muted-foreground hover:text-foreground"
                        >
                          <PencilIcon className="size-3" aria-hidden="true" />
                          <span>Rename Canvas</span>
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          disabled={Boolean(busyActionId)}
                          onClick={() => onCreateChatInSession(session)}
                          className="h-7 gap-1.5 px-2.5 text-xs"
                        >
                          {creatingHere ? (
                            <Spinner className="size-3" />
                          ) : (
                            <MessageSquarePlusIcon className="size-3 text-primary" aria-hidden="true" />
                          )}
                          <span>New Chat</span>
                        </Button>
                      </>
                    )}
                    <Button
                      type="button"
                      variant="ghost"
                      size="xs"
                      onClick={() => onOpenSession(session)}
                      className="h-7 gap-1 px-2 text-xs text-muted-foreground hover:text-foreground"
                    >
                      <span>Open</span>
                      <ArrowUpRightIcon className="size-3.5" aria-hidden="true" />
                    </Button>
                  </div>
                </div>

                {/* Chat Rows inside this Canvas */}
                <div className="divide-y divide-border/60">
                  {items.map((convo) => {
                    const canDelete = canWrite && session.thread_count > 1
                    const timeLabel = formatRelativeChatTime(convo.updated_at || convo.created_at)
                    return (
                      <div
                        key={convo.convo_uuid}
                        data-testid={`kc-canvas-chat-row-${convo.convo_uuid}`}
                        className="group flex items-center justify-between gap-3 px-4 py-3 transition-colors hover:bg-accent/45"
                      >
                        <button
                          type="button"
                          onClick={() => onOpenConversation(convo)}
                          className="flex min-w-0 flex-1 items-start gap-3 text-left focus-visible:outline-none"
                        >
                          <span className="mt-0.5 shrink-0 text-muted-foreground group-hover:text-primary">
                            {convo.has_active_turn ? (
                              <Spinner className="size-4 text-primary" aria-label="Generating response" />
                            ) : (
                              <MessageSquareIcon className="size-4" aria-hidden="true" />
                            )}
                          </span>
                          <span className="flex min-w-0 flex-1 flex-col gap-1">
                            <span className="flex flex-wrap items-center gap-2">
                              <span className="truncate text-sm font-medium text-foreground group-hover:text-primary">
                                {convo.title}
                              </span>
                              <Badge
                                variant="secondary"
                                className="h-5 shrink-0 px-2 text-[11px] font-normal"
                              >
                                {convo.board_title ? `Board: ${convo.board_title}` : 'All boards'}
                              </Badge>
                              {convo.visibility === 'private' && (
                                <Badge variant="outline" className="h-5 shrink-0 px-1.5 text-[10px]">
                                  Private
                                </Badge>
                              )}
                            </span>
                            {convo.last_message_preview && (
                              <span className="line-clamp-1 text-xs text-muted-foreground">
                                {convo.last_message_preview}
                              </span>
                            )}
                          </span>
                        </button>

                        <div className="flex shrink-0 items-center gap-2.5">
                          <span className="hidden font-mono text-[11px] text-muted-foreground tabular-nums sm:inline">
                            {convo.message_count} {convo.message_count === 1 ? 'msg' : 'msgs'}
                            {timeLabel ? ` · ${timeLabel}` : ''}
                          </span>
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button
                                type="button"
                                variant="ghost"
                                size="icon-xs"
                                aria-label={`Chat options for ${convo.title}`}
                                className="text-muted-foreground hover:text-foreground"
                              >
                                <MoreHorizontalIcon className="size-4" />
                              </Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent data-workspace-theme={theme} align="end" className="w-48">
                              <DropdownMenuGroup>
                                <DropdownMenuItem
                                  onClick={() => onOpenConversation(convo)}
                                  className="gap-2 text-xs"
                                >
                                  <ArrowUpRightIcon className="size-3.5" aria-hidden="true" />
                                  <span>Open in Canvas</span>
                                </DropdownMenuItem>
                                {canWrite && (
                                  <DropdownMenuItem
                                    onClick={() => onRequestRenameChat(convo)}
                                    data-testid={`kc-hub-rename-chat-${convo.convo_uuid}`}
                                    className="gap-2 text-xs"
                                  >
                                    <PencilIcon className="size-3.5" aria-hidden="true" />
                                    <span>Rename chat…</span>
                                  </DropdownMenuItem>
                                )}
                              </DropdownMenuGroup>
                              {canDelete && (
                                <>
                                  <DropdownMenuSeparator />
                                  <DropdownMenuGroup>
                                    <DropdownMenuItem
                                      onClick={() => onRequestDeleteChat(convo)}
                                      className="gap-2 text-xs text-destructive focus:text-destructive"
                                    >
                                      <Trash2Icon className="size-3.5" aria-hidden="true" />
                                      <span>Delete chat</span>
                                    </DropdownMenuItem>
                                  </DropdownMenuGroup>
                                </>
                              )}
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </div>
                      </div>
                    )
                  })}
                </div>
              </section>
            )
          })}
        </div>
      ) : (
        /* Flat chronological list across all canvases */
        <div
          data-testid="kc-canvas-chats-flat-list"
          className="divide-y divide-border/60 overflow-hidden rounded-xl border border-border/80 bg-card/75"
        >
          {filteredConversations.map((convo) => {
            const canWrite = convo.project_role === 'owner' || convo.project_role === 'edit'
            const sessMeta = sessionMap.get(convo.session_uuid)
            const canDelete = canWrite && (sessMeta?.thread_count ?? 1) > 1
            const timeLabel = formatRelativeChatTime(convo.updated_at || convo.created_at)
            return (
              <div
                key={convo.convo_uuid}
                data-testid={`kc-canvas-chat-row-${convo.convo_uuid}`}
                className="group flex items-center justify-between gap-3 px-4 py-3 transition-colors hover:bg-accent/45"
              >
                <button
                  type="button"
                  onClick={() => onOpenConversation(convo)}
                  className="flex min-w-0 flex-1 items-start gap-3 text-left focus-visible:outline-none"
                >
                  <span className="mt-0.5 shrink-0 text-cyan-500">
                    {convo.has_active_turn ? (
                      <Spinner className="size-4 text-primary" aria-label="Generating response" />
                    ) : (
                      <MessageSquareIcon className="size-4" aria-hidden="true" />
                    )}
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col gap-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-sm font-medium text-foreground group-hover:text-primary">
                        {convo.title}
                      </span>
                      <Badge
                        variant="outline"
                        className="h-5 shrink-0 gap-1 border-cyan-500/35 bg-cyan-500/10 px-2 text-[11px] font-normal text-cyan-700 dark:text-cyan-300"
                      >
                        <PenToolIcon className="size-2.5" aria-hidden="true" />
                        <span>{convo.session_title}</span>
                      </Badge>
                      <Badge variant="secondary" className="h-5 shrink-0 px-2 text-[11px] font-normal">
                        {convo.board_title ? `Board: ${convo.board_title}` : 'All boards'}
                      </Badge>
                      {!projectScoped && (
                        <Badge variant="outline" className="h-5 shrink-0 px-2 text-[11px] font-normal">
                          {convo.project_name}
                        </Badge>
                      )}
                    </span>
                    {convo.last_message_preview && (
                      <span className="line-clamp-1 text-xs text-muted-foreground">
                        {convo.last_message_preview}
                      </span>
                    )}
                  </span>
                </button>

                <div className="flex shrink-0 items-center gap-2.5">
                  <span className="hidden font-mono text-[11px] text-muted-foreground tabular-nums sm:inline">
                    {convo.message_count} {convo.message_count === 1 ? 'msg' : 'msgs'}
                    {timeLabel ? ` · ${timeLabel}` : ''}
                  </span>
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-xs"
                        aria-label={`Chat options for ${convo.title}`}
                        className="text-muted-foreground hover:text-foreground"
                      >
                        <MoreHorizontalIcon className="size-4" />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent data-workspace-theme={theme} align="end" className="w-48">
                      <DropdownMenuGroup>
                        <DropdownMenuItem
                          onClick={() => onOpenConversation(convo)}
                          className="gap-2 text-xs"
                        >
                          <ArrowUpRightIcon className="size-3.5" aria-hidden="true" />
                          <span>Open in Canvas</span>
                        </DropdownMenuItem>
                        {canWrite && (
                          <DropdownMenuItem
                            onClick={() => onRequestRenameChat(convo)}
                            className="gap-2 text-xs"
                          >
                            <PencilIcon className="size-3.5" aria-hidden="true" />
                            <span>Rename chat…</span>
                          </DropdownMenuItem>
                        )}
                      </DropdownMenuGroup>
                      {canDelete && (
                        <>
                          <DropdownMenuSeparator />
                          <DropdownMenuGroup>
                            <DropdownMenuItem
                              onClick={() => onRequestDeleteChat(convo)}
                              className="gap-2 text-xs text-destructive focus:text-destructive"
                            >
                              <Trash2Icon className="size-3.5" aria-hidden="true" />
                              <span>Delete chat</span>
                            </DropdownMenuItem>
                          </DropdownMenuGroup>
                        </>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}
