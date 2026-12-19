import React, { useState } from 'react'
import { Link } from 'react-router'
import {
  ArchiveIcon,
  ChevronDownIcon,
  GitBranchIcon,
  LayersIcon,
  LayoutGridIcon,
  MessageSquareIcon,
  MessageSquarePlusIcon,
  MoonIcon,
  MoreHorizontalIcon,
  PenToolIcon,
  PencilIcon,
  PlusIcon,
  Redo2Icon,
  RefreshCwIcon,
  ScanEyeIcon,
  SettingsIcon,
  SparklesIcon,
  SunIcon,
  Trash2Icon,
  Undo2Icon,
  UserIcon,
} from 'lucide-react'
import { BrandGlyph } from '../patterns/GraphPatterns'
import { InviteNotificationsPopover } from '../sharing/InviteNotificationsPopover'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu'
import { Field, FieldGroup, FieldLabel } from '../ui/field'
import { Input } from '../ui/input'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../ui/select'
import { Tabs, TabsList, TabsTrigger } from '../ui/tabs'
import { ToggleGroup, ToggleGroupItem } from '../ui/toggle-group'
import { WorkspaceModeNav } from '../workspace/WorkspaceModeNav'
import type {
  BoardTemplateId,
  CanvasBoardLimits,
  CanvasBoardRecord,
  CanvasPhase,
  CanvasSessionSummary,
  DiagramKind,
} from './types'

export interface CanvasHeaderProps {
  projectId: string | null
  projectName: string
  canEdit: boolean
  theme: 'light' | 'dark'
  onToggleTheme: (event: React.MouseEvent<HTMLElement>) => void
  vaultReady: boolean
  graphNodeCount: number
  pendingGraphCount?: number
  syncingGraph?: boolean
  onSyncGraph?: () => void
  onRenameProject: (nextName: string) => Promise<void>
  onOpenKnowledgeDrawer: () => void
  onOpenVaultDialog: () => void
  onOpenSettings: () => void
}

const DIAGRAM_KIND_LABELS: Record<DiagramKind, string> = {
  flowchart: 'User Flow',
  dfd: 'Data Flow',
  uml: 'Actors & UML',
  architecture: 'Architecture',
  deployment: 'Deployment',
  freeform: 'Freeform',
}

export function CanvasHeader({
  projectId,
  projectName,
  canEdit,
  theme,
  onToggleTheme,
  vaultReady,
  graphNodeCount,
  pendingGraphCount = 0,
  syncingGraph = false,
  onSyncGraph,
  onRenameProject,
  onOpenKnowledgeDrawer,
  onOpenVaultDialog,
  onOpenSettings,
}: CanvasHeaderProps): React.ReactElement {
  const [isEditingTitle, setIsEditingTitle] = useState(false)
  const [titleDraft, setTitleDraft] = useState(projectName)

  const handleSaveTitle = async (): Promise<void> => {
    const clean = titleDraft.trim()
    setIsEditingTitle(false)
    if (!clean || clean === projectName) return
    await onRenameProject(clean)
  }

  return (
    <header className="pt-safe flex min-h-13 shrink-0 items-center justify-between gap-2 border-b border-border/80 bg-card/95 px-2.5 sm:gap-3 sm:px-4">
      {/* Left: Brand breadcrumb + inline editable workspace title */}
      <div className="flex min-w-0 flex-1 items-center gap-1.5 sm:gap-2">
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

        {projectId && canEdit ? (
          <input
            type="text"
            value={isEditingTitle ? titleDraft : projectName}
            onFocus={() => {
              setTitleDraft(projectName)
              setIsEditingTitle(true)
            }}
            onChange={(e) => setTitleDraft(e.target.value)}
            onBlur={() => void handleSaveTitle()}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.currentTarget.blur()
              } else if (e.key === 'Escape') {
                setTitleDraft(projectName)
                setIsEditingTitle(false)
                e.currentTarget.blur()
              }
            }}
            className="h-8 min-w-0 flex-1 truncate rounded border border-transparent bg-transparent px-1 text-sm font-semibold tracking-tight text-foreground transition-colors hover:border-border hover:bg-muted/30 focus:border-input focus:bg-background focus:ring-1 focus:ring-ring focus:outline-none sm:h-7 sm:max-w-xs sm:flex-initial sm:text-[15px] sm:field-sizing-content"
            title="Click to rename workspace"
            aria-label="Workspace Name"
          />
        ) : (
          <span className="truncate px-1 text-sm font-semibold tracking-tight text-foreground sm:text-[15px]">
            {projectName}
          </span>
        )}
      </div>

      {/* Center: Primary Mode Switcher matching ProjectWorkspacePage */}
      {projectId && (
        <WorkspaceModeNav
          projectId={projectId}
          activeView="canvas"
          graphNodesCount={graphNodeCount}
          className="hidden md:inline-flex"
        />
      )}

      {/* Right: Consolidated Canvas Tools menu + quiet icon controls */}
      <div className="flex shrink-0 items-center justify-end gap-1 sm:gap-1.5 lg:flex-1">
        {projectId && canEdit && onSyncGraph && pendingGraphCount > 0 && (
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={syncingGraph}
            onClick={onSyncGraph}
            title={`Commit ${pendingGraphCount} staged discovery update(s) to the Knowledge Graph`}
            data-testid="kc-canvas-sync-graph-btn"
            className="h-8 gap-1.5 border border-primary/30 bg-primary/10 px-2.5 text-xs font-medium text-primary hover:bg-primary/15"
          >
            <RefreshCwIcon
              className={syncingGraph ? 'size-3.5 animate-spin' : 'size-3.5'}
              aria-hidden="true"
            />
            <span className="hidden lg:inline">
              {syncingGraph ? 'Syncing…' : 'Sync Graph'}
            </span>
            {!syncingGraph && (
              <span className="font-mono text-[11px] tabular-nums">+{pendingGraphCount}</span>
            )}
          </Button>
        )}

        {projectId && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label="Canvas tools (Vault, Knowledge, Graph Sync)"
                data-testid="kc-canvas-tools-menu-btn"
                className="relative h-8 gap-1.5 px-2.5 text-xs font-medium text-foreground/85 hover:bg-muted/70 hover:text-foreground"
              >
                <GitBranchIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                <span className="hidden sm:inline">Project</span>
                <ChevronDownIcon className="size-3 text-muted-foreground" aria-hidden="true" />
                {(vaultReady || pendingGraphCount > 0) && (
                  <span
                    aria-hidden="true"
                    className="size-1.5 rounded-full bg-primary"
                  />
                )}
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent data-workspace-theme={theme} align="end" className="w-56">
              <DropdownMenuLabel className="text-xs font-medium text-muted-foreground">
                Canvas &amp; Project Tools
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuGroup>
                <DropdownMenuItem
                  onClick={onOpenKnowledgeDrawer}
                  data-testid="kc-canvas-knowledge-btn"
                  className="flex items-center justify-between gap-2 text-xs"
                >
                  <span className="flex items-center gap-2">
                    <GitBranchIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                    <span>Captured Knowledge</span>
                  </span>
                  <Badge variant="secondary" className="h-4 px-1.5 font-mono text-[10px] tabular-nums">
                    {graphNodeCount}
                  </Badge>
                </DropdownMenuItem>
                {canEdit && onSyncGraph && (
                  <DropdownMenuItem
                    disabled={syncingGraph}
                    onClick={onSyncGraph}
                    data-testid={pendingGraphCount === 0 ? 'kc-canvas-sync-graph-btn' : undefined}
                    className="flex items-center justify-between gap-2 text-xs"
                  >
                    <span className="flex items-center gap-2">
                      <RefreshCwIcon
                        className={syncingGraph ? 'size-3.5 animate-spin text-primary' : 'size-3.5 text-muted-foreground'}
                        aria-hidden="true"
                      />
                      <span>{syncingGraph ? 'Updating Knowledge Graph…' : 'Update Knowledge Graph'}</span>
                    </span>
                    {pendingGraphCount > 0 && !syncingGraph && (
                      <Badge variant="default" className="h-4 px-1.5 font-mono text-[10px] tabular-nums">
                        +{pendingGraphCount}
                      </Badge>
                    )}
                  </DropdownMenuItem>
                )}
                <DropdownMenuItem
                  onClick={onOpenVaultDialog}
                  data-testid="kc-canvas-vault-btn"
                  className="flex items-center justify-between gap-2 text-xs"
                >
                  <span className="flex items-center gap-2">
                    <ArchiveIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                    <span>Project Vault</span>
                  </span>
                  {vaultReady && (
                    <Badge variant="secondary" className="h-4 px-1.5 text-[10px] text-primary">
                      Ready
                    </Badge>
                  )}
                </DropdownMenuItem>
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        )}

        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={onOpenSettings}
          aria-label="Workspace Settings"
          title="Workspace Settings"
          data-testid="kc-canvas-settings-btn"
          className="text-muted-foreground hover:text-foreground"
        >
          <SettingsIcon />
        </Button>

        <InviteNotificationsPopover theme={theme} />

        <Button
          asChild
          variant="ghost"
          size="icon-sm"
          aria-label="Profile & Settings"
          title="Profile & Settings"
          data-testid="kc-canvas-profile-link"
          className="text-muted-foreground hover:text-foreground"
        >
          <Link to="/profile">
            <UserIcon />
          </Link>
        </Button>

        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={onToggleTheme}
          aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          className="text-muted-foreground hover:text-foreground"
        >
          {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
        </Button>
      </div>
    </header>
  )
}

export interface CanvasBoardBarProps {
  projectId?: string | null
  theme: 'light' | 'dark'
  phase: CanvasPhase
  phaseReady: boolean
  canEdit: boolean
  boards: CanvasBoardRecord[]
  boardLimits?: CanvasBoardLimits
  activeBoardUuid: string | null
  sessions?: CanvasSessionSummary[]
  activeSessionUuid?: string | null
  activeSessionTitle?: string
  onSelectSession?: (session: CanvasSessionSummary) => void
  onRenameSession?: (sessionUuid: string, title: string) => Promise<void>
  onCreateSession?: (payload: {
    title: string
    template_id: BoardTemplateId
    board_title?: string
    diagram_kind?: DiagramKind
  }) => Promise<void>
  onCreateThread?: (opts?: { boardUuid?: string | null }) => void
  onSwitchPhase: (phase: CanvasPhase) => void
  onSelectBoard: (boardUuid: string) => void
  onRenameBoard?: (boardUuid: string, title: string) => Promise<void>
  onCreateBoard: (payload: {
    phase: CanvasPhase
    title: string
    diagram_kind: DiagramKind
  }) => Promise<void>
  onCreateBoardPack?: (templateId: BoardTemplateId) => Promise<void>
  onDeleteBoard: (boardUuid: string) => Promise<void>
  canUndoAgent?: boolean
  canRedoAgent?: boolean
  undoCount?: number
  redoCount?: number
  undoLabel?: string | null
  redoLabel?: string | null
  agentBusy?: boolean
  visualChecking?: boolean
  onUndoAgent?: () => void
  onRedoAgent?: () => void
  onVisualCheck?: () => void
}

export function CanvasBoardBar({
  projectId,
  theme,
  phase,
  phaseReady,
  canEdit,
  boards,
  boardLimits,
  activeBoardUuid,
  sessions = [],
  activeSessionUuid,
  activeSessionTitle,
  onSelectSession,
  onRenameSession,
  onCreateSession,
  onCreateThread,
  onSwitchPhase,
  onSelectBoard,
  onRenameBoard,
  onCreateBoard,
  onCreateBoardPack,
  onDeleteBoard,
  canUndoAgent = false,
  canRedoAgent = false,
  undoCount = 0,
  redoCount = 0,
  undoLabel = null,
  redoLabel = null,
  agentBusy = false,
  visualChecking = false,
  onUndoAgent,
  onRedoAgent,
  onVisualCheck,
}: CanvasBoardBarProps): React.ReactElement {
  const [newBoardOpen, setNewBoardOpen] = useState(false)
  const [newBoardTitle, setNewBoardTitle] = useState('')
  const [newBoardKind, setNewBoardKind] = useState<DiagramKind>(
    phase === 'system_design' ? 'architecture' : 'flowchart',
  )
  const [creatingBoard, setCreatingBoard] = useState(false)
  const [newSessionOpen, setNewSessionOpen] = useState(false)
  const [newSessionTitle, setNewSessionTitle] = useState('')
  const [newSessionBoardTitle, setNewSessionBoardTitle] = useState('')
  const [newSessionBoardKind, setNewSessionBoardKind] = useState<DiagramKind>('flowchart')
  const [newSessionTemplate, setNewSessionTemplate] = useState<BoardTemplateId>('blank')
  const [creatingSession, setCreatingSession] = useState(false)
  const [renameSessionTarget, setRenameSessionTarget] = useState<{
    sessionUuid: string
    title: string
  } | null>(null)
  const [renameSessionDraft, setRenameSessionDraft] = useState('')
  const [renamingSession, setRenamingSession] = useState(false)
  const [renameBoardTarget, setRenameBoardTarget] = useState<{
    boardUuid: string
    title: string
  } | null>(null)
  const [renameBoardDraft, setRenameBoardDraft] = useState('')
  const [renamingBoard, setRenamingBoard] = useState(false)

  const maxPerSession = boardLimits?.max_per_session ?? 15
  const maxPerProject = boardLimits?.max_per_project ?? 45
  const sessionBoardCount = boardLimits?.session_count ?? boards.length
  const projectBoardCount = boardLimits?.project_count ?? boards.length
  const atBoardCap = sessionBoardCount >= maxPerSession || projectBoardCount >= maxPerProject

  const phaseBoards = boards.filter((b) => b.phase === phase)
  const activeBoard = phaseBoards.find((b) => b.board_uuid === activeBoardUuid) || phaseBoards[0]

  const handleCreateBoardSubmit = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    const clean = newBoardTitle.trim()
    if (!clean) return
    setCreatingBoard(true)
    try {
      await onCreateBoard({ phase, title: clean, diagram_kind: newBoardKind })
      setNewBoardTitle('')
      setNewBoardOpen(false)
    } finally {
      setCreatingBoard(false)
    }
  }

  const handleCreatePackClick = async (templateId: BoardTemplateId): Promise<void> => {
    if (!onCreateBoardPack) return
    setCreatingBoard(true)
    try {
      await onCreateBoardPack(templateId)
      setNewBoardOpen(false)
    } finally {
      setCreatingBoard(false)
    }
  }

  const handleCreateSessionSubmit = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!onCreateSession) return
    setCreatingSession(true)
    try {
      const cleanBoard = newSessionBoardTitle.trim()
      const cleanSession = newSessionTitle.trim() || cleanBoard || 'New Canvas Idea'
      await onCreateSession({
        title: cleanSession,
        template_id: newSessionTemplate,
        board_title: newSessionTemplate === 'blank' && cleanBoard ? cleanBoard : undefined,
        diagram_kind: newSessionTemplate === 'blank' ? newSessionBoardKind : undefined,
      })
      setNewSessionTitle('')
      setNewSessionBoardTitle('')
      setNewSessionBoardKind('flowchart')
      setNewSessionTemplate('blank')
      setNewSessionOpen(false)
    } finally {
      setCreatingSession(false)
    }
  }

  const handleRenameSessionSubmit = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!onRenameSession || !renameSessionTarget) return
    const clean = renameSessionDraft.trim()
    if (!clean) return
    setRenamingSession(true)
    try {
      await onRenameSession(renameSessionTarget.sessionUuid, clean)
      setRenameSessionTarget(null)
    } finally {
      setRenamingSession(false)
    }
  }

  const handleRenameBoardSubmit = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!onRenameBoard || !renameBoardTarget) return
    const clean = renameBoardDraft.trim()
    if (!clean) return
    setRenamingBoard(true)
    try {
      await onRenameBoard(renameBoardTarget.boardUuid, clean)
      setRenameBoardTarget(null)
    } finally {
      setRenamingBoard(false)
    }
  }

  return (
    <div className="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-border/70 bg-background/80 px-3">
      <div className="flex min-w-0 flex-1 items-center gap-2">
        {(onSelectSession || onRenameSession) && activeSessionUuid && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                data-testid="kc-canvas-session-switcher"
                className="h-7 max-w-44 shrink-0 gap-1.5 px-2 text-xs font-medium text-muted-foreground hover:text-foreground"
                title={activeSessionTitle ? `Canvas: ${activeSessionTitle} — switch or rename` : 'Switch or rename Canvas'}
              >
                <PenToolIcon className="size-3 shrink-0 text-cyan-500" aria-hidden="true" />
                <span className="truncate">{activeSessionTitle || 'Discovery Canvas'}</span>
                <ChevronDownIcon className="size-3 shrink-0 opacity-70" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent data-workspace-theme={theme} align="start" className="w-68">
              <DropdownMenuLabel className="text-[11px] font-medium text-muted-foreground">
                Canvases ({Math.max(1, sessions.length)})
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              {sessions.length > 0 && onSelectSession && (
                <DropdownMenuGroup className="max-h-60 overflow-y-auto">
                  {sessions.map((s) => (
                    <DropdownMenuItem
                      key={s.session_uuid}
                      onClick={() => onSelectSession(s)}
                      className="flex items-center justify-between gap-2 text-xs"
                    >
                      <span
                        className={
                          s.session_uuid === activeSessionUuid
                            ? 'truncate font-semibold text-primary'
                            : 'truncate'
                        }
                      >
                        {s.title}
                      </span>
                      <Badge variant="secondary" className="h-4 shrink-0 px-1.5 font-mono text-[10px] tabular-nums">
                        {s.board_count}b{(s.thread_count ?? 1) > 1 ? ` · ${s.thread_count}c` : ''}
                      </Badge>
                    </DropdownMenuItem>
                  ))}
                </DropdownMenuGroup>
              )}
              {canEdit && onRenameSession && activeSessionUuid && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem
                      data-testid="kc-canvas-rename-session-item"
                      onClick={() => {
                        const cur = activeSessionTitle || 'Discovery Canvas'
                        setRenameSessionTarget({ sessionUuid: activeSessionUuid, title: cur })
                        setRenameSessionDraft(cur)
                      }}
                      className="gap-2 text-xs"
                    >
                      <PencilIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                      <span>Rename this canvas…</span>
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                </>
              )}
              {canEdit && onCreateSession && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem
                      data-testid="kc-canvas-new-session-item"
                      onClick={() => setNewSessionOpen(true)}
                      className="gap-2 text-xs font-medium text-primary"
                    >
                      <PlusIcon className="size-3.5" aria-hidden="true" />
                      <span>New canvas &amp; chat…</span>
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                </>
              )}
              {projectId && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem asChild className="gap-2 text-xs">
                      <Link to={`/projects/${projectId}/boards?tab=chats`}>
                        <MessageSquareIcon className="size-3.5 text-cyan-500" aria-hidden="true" />
                        <span>All Canvas Chats</span>
                      </Link>
                    </DropdownMenuItem>
                    <DropdownMenuItem asChild className="gap-2 text-xs">
                      <Link to={`/projects/${projectId}/boards`}>
                        <LayoutGridIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                        <span>All Boards Studio</span>
                      </Link>
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}

        <ToggleGroup
          type="single"
          variant="default"
          size="sm"
          spacing={0}
          value={phase}
          onValueChange={(val) => {
            if (val === 'inception' || val === 'system_design') {
              onSwitchPhase(val)
            }
          }}
          aria-label="Discovery phase"
          className="shrink-0 rounded-lg bg-muted/55 p-0.5"
        >
          <ToggleGroupItem
            value="inception"
            className="h-6 rounded-md px-2.5 text-xs font-medium data-[state=on]:bg-background data-[state=on]:text-foreground data-[state=on]:shadow-2xs"
          >
            Inception
          </ToggleGroupItem>
          <ToggleGroupItem
            value="system_design"
            className="h-6 rounded-md px-2.5 text-xs font-medium data-[state=on]:bg-background data-[state=on]:text-foreground data-[state=on]:shadow-2xs"
          >
            System Design
            {phaseReady && phase === 'inception' && (
              <span
                aria-label="Ready for System Design"
                className="ml-1.5 inline-block size-1.5 rounded-full bg-primary"
              />
            )}
          </ToggleGroupItem>
        </ToggleGroup>

        <div className="h-4 w-px shrink-0 bg-border/60" aria-hidden="true" />

        <Tabs
          value={activeBoard?.board_uuid || ''}
          onValueChange={(val) => {
            if (val) onSelectBoard(val)
          }}
          className="min-w-0 flex-1"
        >
          <TabsList
            variant="line"
            className="h-8 w-full justify-start overflow-x-auto overflow-y-hidden"
          >
            {phaseBoards.map((board) => (
              <TabsTrigger
                key={board.board_uuid}
                value={board.board_uuid}
                onDoubleClick={() => {
                  if (!canEdit || !onRenameBoard) return
                  setRenameBoardTarget({ boardUuid: board.board_uuid, title: board.title })
                  setRenameBoardDraft(board.title)
                }}
                title={`${board.title} (${DIAGRAM_KIND_LABELS[board.diagram_kind] || board.diagram_kind})${canEdit && onRenameBoard ? ' — double-click to rename' : ''}`}
                className="shrink-0 grow-0 gap-1.5 px-2.5 text-xs"
              >
                <span>{board.title}</span>
                <span className="hidden text-[11px] font-normal text-muted-foreground xl:inline">
                  · {DIAGRAM_KIND_LABELS[board.diagram_kind] || board.diagram_kind}
                </span>
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </div>

      {/* Quiet contextual board actions */}
      {canEdit && (
        <div className="flex shrink-0 items-center gap-1">
          {(canUndoAgent || canRedoAgent) && (onUndoAgent || onRedoAgent) && (
            <div
              role="group"
              aria-label="Agent edit history"
              className="flex items-center gap-0.5"
            >
              {canUndoAgent && onUndoAgent && (
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  disabled={agentBusy}
                  onClick={onUndoAgent}
                  aria-label="Undo agent edit"
                  title={undoLabel ? `Undo agent edit: ${undoLabel}` : 'Undo last agent edit'}
                  data-testid="kc-canvas-undo-agent-btn"
                  className="h-7 gap-1 px-2 text-xs text-muted-foreground hover:text-foreground"
                >
                  <Undo2Icon className="size-3.5" aria-hidden="true" />
                  <span className="hidden sm:inline">Undo AI</span>
                  {undoCount > 1 && (
                    <span className="font-mono text-[10px] tabular-nums">{undoCount}</span>
                  )}
                </Button>
              )}
              {canRedoAgent && onRedoAgent && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-xs"
                  disabled={agentBusy}
                  onClick={onRedoAgent}
                  aria-label="Redo agent edit"
                  title={redoLabel ? `Redo agent edit: ${redoLabel}` : 'Redo agent edit'}
                  data-testid="kc-canvas-redo-agent-btn"
                  className="size-7 text-muted-foreground hover:text-foreground"
                >
                  <Redo2Icon className="size-3.5" aria-hidden="true" />
                  {redoCount > 1 && <span className="sr-only">{redoCount}</span>}
                </Button>
              )}
            </div>
          )}

          {visualChecking && (
            <span className="inline-flex h-7 items-center gap-1.5 rounded-md bg-muted/60 px-2 text-xs text-muted-foreground">
              <ScanEyeIcon className="size-3.5 animate-pulse text-primary" aria-hidden="true" />
              <span>Checking…</span>
            </span>
          )}

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                data-testid="kc-canvas-new-menu-btn"
                aria-label="Create new board or chat"
                className="h-7 gap-1 px-2 text-xs font-medium text-muted-foreground hover:text-foreground"
              >
                <PlusIcon className="size-3.5" aria-hidden="true" />
                <span>New</span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent data-workspace-theme={theme} align="end" className="w-60">
              <DropdownMenuLabel className="text-xs font-medium text-muted-foreground">
                Create in Canvas
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuGroup>
                <DropdownMenuItem
                  data-testid="kc-canvas-new-board-in-chat-item"
                  disabled={atBoardCap}
                  onClick={() => {
                    setNewBoardKind(phase === 'system_design' ? 'architecture' : 'flowchart')
                    setNewBoardOpen(true)
                  }}
                  className="flex items-start gap-2 text-xs"
                >
                  <LayersIcon className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                  <span className="flex flex-col">
                    <span className="font-medium text-foreground">Add board to this chat</span>
                    <span className="text-[11px] text-muted-foreground">
                      Shares context ({sessionBoardCount}/{maxPerSession} in session)
                    </span>
                  </span>
                </DropdownMenuItem>
                {onCreateSession && (
                  <DropdownMenuItem
                    data-testid="kc-canvas-new-board-and-chat-item"
                    disabled={projectBoardCount >= maxPerProject}
                    onClick={() => {
                      setNewSessionBoardKind(phase === 'system_design' ? 'architecture' : 'flowchart')
                      setNewSessionOpen(true)
                    }}
                    className="flex items-start gap-2 text-xs"
                  >
                    <PenToolIcon className="mt-0.5 size-3.5 shrink-0 text-primary" aria-hidden="true" />
                    <span className="flex flex-col">
                      <span className="font-medium text-primary">New board &amp; new chat</span>
                      <span className="text-[11px] text-muted-foreground">
                        Fresh diagram with a brand-new chat
                      </span>
                    </span>
                  </DropdownMenuItem>
                )}
                {onCreateThread && activeBoard && (
                  <DropdownMenuItem
                    data-testid="kc-canvas-new-chat-on-board-item"
                    disabled={agentBusy}
                    onClick={() => onCreateThread({ boardUuid: activeBoard.board_uuid })}
                    className="flex items-start gap-2 text-xs"
                  >
                    <MessageSquarePlusIcon className="mt-0.5 size-3.5 shrink-0 text-primary" aria-hidden="true" />
                    <span className="flex flex-col">
                      <span className="font-medium text-foreground">New chat on this board</span>
                      <span className="truncate text-[11px] text-muted-foreground">
                        Fresh thread on {activeBoard.title}
                      </span>
                    </span>
                  </DropdownMenuItem>
                )}
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                aria-label="More board options"
                title="Board actions"
                data-testid="kc-canvas-board-more-btn"
                className="size-7 text-muted-foreground hover:text-foreground"
              >
                <MoreHorizontalIcon className="size-4" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent data-workspace-theme={theme} align="end" className="w-56">
              <DropdownMenuLabel className="text-xs font-medium text-muted-foreground">
                {activeBoard?.title || 'Board Actions'}
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuGroup>
                {onRenameBoard && activeBoard && (
                  <DropdownMenuItem
                    data-testid="kc-canvas-rename-board-btn"
                    onClick={() => {
                      setRenameBoardTarget({ boardUuid: activeBoard.board_uuid, title: activeBoard.title })
                      setRenameBoardDraft(activeBoard.title)
                    }}
                    className="gap-2 text-xs"
                  >
                    <PencilIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                    <span>Rename board…</span>
                  </DropdownMenuItem>
                )}
                {onRenameSession && activeSessionUuid && (
                  <DropdownMenuItem
                    data-testid="kc-canvas-more-rename-session-btn"
                    onClick={() => {
                      const cur = activeSessionTitle || 'Discovery Canvas'
                      setRenameSessionTarget({ sessionUuid: activeSessionUuid, title: cur })
                      setRenameSessionDraft(cur)
                    }}
                    className="gap-2 text-xs"
                  >
                    <PenToolIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                    <span>Rename canvas…</span>
                  </DropdownMenuItem>
                )}
                {onVisualCheck && (
                  <DropdownMenuItem
                    disabled={agentBusy || visualChecking}
                    onClick={onVisualCheck}
                    data-testid="kc-canvas-visual-check-btn"
                    className="gap-2 text-xs"
                  >
                    <ScanEyeIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                    <span>{visualChecking ? 'Running Visual Check…' : 'Visual Self-Check'}</span>
                  </DropdownMenuItem>
                )}
                {projectId && (
                  <>
                    <DropdownMenuItem asChild className="gap-2 text-xs">
                      <Link to={`/projects/${projectId}/boards?tab=chats`}>
                        <MessageSquareIcon className="size-3.5 text-cyan-500" aria-hidden="true" />
                        <span>All Canvas Chats</span>
                      </Link>
                    </DropdownMenuItem>
                    <DropdownMenuItem asChild className="gap-2 text-xs">
                      <Link to={`/projects/${projectId}/boards`}>
                        <LayoutGridIcon className="size-3.5 text-muted-foreground" aria-hidden="true" />
                        <span>All Boards Studio</span>
                      </Link>
                    </DropdownMenuItem>
                  </>
                )}
              </DropdownMenuGroup>
              {activeBoard && boards.length > 1 && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuGroup>
                    <DropdownMenuItem
                      onClick={() => void onDeleteBoard(activeBoard.board_uuid)}
                      className="gap-2 text-xs text-destructive focus:text-destructive"
                    >
                      <Trash2Icon className="size-3.5" aria-hidden="true" />
                      <span>Delete {activeBoard.title}</span>
                    </DropdownMenuItem>
                  </DropdownMenuGroup>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      )}

      <Dialog open={newBoardOpen} onOpenChange={setNewBoardOpen}>
        <DialogContent data-workspace-theme={theme} className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Create Diagram Board</DialogTitle>
            <DialogDescription>
              Add a new tab under {phase === 'inception' ? '1. Inception' : '2. System Design'} (
              {sessionBoardCount}/{maxPerSession} session · {projectBoardCount}/{maxPerProject} workspace).
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleCreateBoardSubmit(e)} className="flex flex-col gap-4">
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="kc-new-board-title">Board Title</FieldLabel>
                <Input
                  id="kc-new-board-title"
                  placeholder={phase === 'inception' ? 'e.g. Booking Flow' : 'e.g. Cloud Topology'}
                  value={newBoardTitle}
                  onChange={(e) => setNewBoardTitle(e.target.value)}
                  autoFocus
                  required
                  maxLength={80}
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="kc-new-board-kind">Diagram Type</FieldLabel>
                <Select
                  value={newBoardKind}
                  onValueChange={(v) => setNewBoardKind(v as DiagramKind)}
                >
                  <SelectTrigger id="kc-new-board-kind" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent data-workspace-theme={theme}>
                    <SelectGroup>
                      {Object.entries(DIAGRAM_KIND_LABELS).map(([k, lbl]) => (
                        <SelectItem key={k} value={k}>
                          {lbl}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
            </FieldGroup>
            {onCreateBoardPack && (
              <div className="flex flex-col gap-1.5 rounded-lg border border-border/80 bg-muted/35 p-2.5">
                <span className="flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground">
                  <SparklesIcon className="size-3 text-cyan-500" aria-hidden="true" />
                  <span>Or create a starter pack (up to {boardLimits?.max_batch ?? 3} boards at once)</span>
                </span>
                <div className="grid grid-cols-2 gap-1.5">
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={creatingBoard || sessionBoardCount + 2 > maxPerSession}
                    onClick={() => void handleCreatePackClick('product_starter')}
                    className="h-auto justify-start py-1.5 text-left text-[11px]"
                  >
                    <span className="flex flex-col">
                      <span className="font-medium text-foreground">Product Starter</span>
                      <span className="text-[10px] text-muted-foreground">User Flow + DFD (2)</span>
                    </span>
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    disabled={creatingBoard || sessionBoardCount + 3 > maxPerSession}
                    onClick={() => void handleCreatePackClick('system_blueprint')}
                    className="h-auto justify-start py-1.5 text-left text-[11px]"
                  >
                    <span className="flex flex-col">
                      <span className="font-medium text-foreground">System Blueprint</span>
                      <span className="text-[10px] text-muted-foreground">Arch + DFD + Deploy (3)</span>
                    </span>
                  </Button>
                </div>
              </div>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setNewBoardOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={creatingBoard || !newBoardTitle.trim() || atBoardCap}>
                {creatingBoard ? 'Creating…' : 'Create Board'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog open={newSessionOpen} onOpenChange={setNewSessionOpen}>
        <DialogContent data-workspace-theme={theme} className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>New Board &amp; Chat</DialogTitle>
            <DialogDescription>
              Start a fresh Canvas conversation paired with its own diagram board while sharing this workspace&apos;s documents and Knowledge Graph.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleCreateSessionSubmit(e)} className="flex flex-col gap-4">
            <FieldGroup>
              <Field>
                <FieldLabel htmlFor="kc-new-session-title">Chat Title</FieldLabel>
                <Input
                  id="kc-new-session-title"
                  placeholder="e.g. Realtime Sync Architecture"
                  value={newSessionTitle}
                  onChange={(e) => setNewSessionTitle(e.target.value)}
                  autoFocus
                  maxLength={100}
                />
              </Field>
              <Field>
                <FieldLabel htmlFor="kc-new-session-template">Starting Boards</FieldLabel>
                <Select
                  value={newSessionTemplate}
                  onValueChange={(v) => setNewSessionTemplate(v as BoardTemplateId)}
                >
                  <SelectTrigger id="kc-new-session-template" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent data-workspace-theme={theme}>
                    <SelectGroup>
                      <SelectItem value="blank">Single blank board (1 board)</SelectItem>
                      <SelectItem value="product_starter">Product Starter — Flow + DFD (2 boards)</SelectItem>
                      <SelectItem value="system_blueprint">System Blueprint — Arch + DFD + Deploy (3 boards)</SelectItem>
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
              {newSessionTemplate === 'blank' && (
                <>
                  <Field>
                    <FieldLabel htmlFor="kc-new-session-board-title">Board Title</FieldLabel>
                    <Input
                      id="kc-new-session-board-title"
                      placeholder="e.g. Sync Sequence or User Journey"
                      value={newSessionBoardTitle}
                      onChange={(e) => setNewSessionBoardTitle(e.target.value)}
                      maxLength={80}
                    />
                  </Field>
                  <Field>
                    <FieldLabel htmlFor="kc-new-session-board-kind">Diagram Type</FieldLabel>
                    <Select
                      value={newSessionBoardKind}
                      onValueChange={(v) => setNewSessionBoardKind(v as DiagramKind)}
                    >
                      <SelectTrigger id="kc-new-session-board-kind" className="w-full">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent data-workspace-theme={theme}>
                        <SelectGroup>
                          {Object.entries(DIAGRAM_KIND_LABELS).map(([k, lbl]) => (
                            <SelectItem key={k} value={k}>
                              {lbl}
                            </SelectItem>
                          ))}
                        </SelectGroup>
                      </SelectContent>
                    </Select>
                  </Field>
                </>
              )}
            </FieldGroup>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setNewSessionOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={creatingSession || projectBoardCount >= maxPerProject}>
                {creatingSession ? 'Creating…' : 'Create Board & Chat'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(renameSessionTarget)}
        onOpenChange={(open) => !open && setRenameSessionTarget(null)}
      >
        <DialogContent data-workspace-theme={theme} className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Rename Canvas</DialogTitle>
            <DialogDescription>
              Update this Canvas name without changing individual chat thread titles.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleRenameSessionSubmit(e)} className="flex flex-col gap-4">
            <Field>
              <FieldLabel htmlFor="kc-rename-canvas-session-input">Canvas Name</FieldLabel>
              <Input
                id="kc-rename-canvas-session-input"
                value={renameSessionDraft}
                onChange={(e) => setRenameSessionDraft(e.target.value)}
                placeholder="e.g. Notes App Architecture"
                autoFocus
                required
                maxLength={120}
              />
            </Field>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setRenameSessionTarget(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={renamingSession || !renameSessionDraft.trim()}>
                {renamingSession ? 'Saving…' : 'Save Name'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(renameBoardTarget)}
        onOpenChange={(open) => !open && setRenameBoardTarget(null)}
      >
        <DialogContent data-workspace-theme={theme} className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Rename Board</DialogTitle>
            <DialogDescription>Give this diagram board tab a clear, memorable title.</DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleRenameBoardSubmit(e)} className="flex flex-col gap-4">
            <Field>
              <FieldLabel htmlFor="kc-rename-canvas-board-input">Board Title</FieldLabel>
              <Input
                id="kc-rename-canvas-board-input"
                value={renameBoardDraft}
                onChange={(e) => setRenameBoardDraft(e.target.value)}
                placeholder="e.g. User Journey"
                autoFocus
                required
                maxLength={100}
              />
            </Field>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setRenameBoardTarget(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={renamingBoard || !renameBoardDraft.trim()}>
                {renamingBoard ? 'Saving…' : 'Save Title'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
