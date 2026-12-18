import React, { useState } from 'react'
import { Link } from 'react-router'
import {
  ArchiveIcon,
  GitBranchIcon,
  LayersIcon,
  MoonIcon,
  PlusIcon,
  Redo2Icon,
  RefreshCwIcon,
  ScanEyeIcon,
  SettingsIcon,
  SunIcon,
  Trash2Icon,
  Undo2Icon,
} from 'lucide-react'
import { BrandGlyph } from '../patterns/GraphPatterns'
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
import type { CanvasBoardRecord, CanvasPhase, DiagramKind } from './types'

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

      {/* Right: Vault, Captured Knowledge, Workspace Settings & Theme (lg:flex-1 balances left flex-1 so ModeNav stays dead center) */}
      <div className="flex shrink-0 items-center justify-end gap-1.5 sm:gap-2 lg:flex-1">
        {projectId && (
          <Button
            type="button"
            variant={vaultReady ? 'default' : 'outline'}
            size="sm"
            onClick={onOpenVaultDialog}
          >
            <ArchiveIcon data-icon="inline-start" />
            <span className="hidden lg:inline">Vault</span>
          </Button>
        )}

        {projectId && canEdit && onSyncGraph && (
          <Button
            type="button"
            variant={pendingGraphCount > 0 ? 'default' : 'outline'}
            size="sm"
            disabled={syncingGraph}
            onClick={onSyncGraph}
            title={
              pendingGraphCount > 0
                ? `Commit ${pendingGraphCount} staged discovery update(s) to the Knowledge Graph`
                : 'Update the project Knowledge Graph from the current canvas and dossier'
            }
            data-testid="kc-canvas-sync-graph-btn"
          >
            <RefreshCwIcon
              data-icon="inline-start"
              className={syncingGraph ? 'animate-spin' : undefined}
            />
            <span className="hidden lg:inline">
              {syncingGraph ? 'Updating…' : 'Update Graph'}
            </span>
            {pendingGraphCount > 0 && !syncingGraph && (
              <Badge variant="secondary" className="font-mono tabular-nums">
                +{pendingGraphCount}
              </Badge>
            )}
          </Button>
        )}

        {projectId && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onOpenKnowledgeDrawer}
            data-testid="kc-canvas-knowledge-btn"
          >
            <GitBranchIcon data-icon="inline-start" />
            <span className="hidden xl:inline">Knowledge</span>
            <Badge variant="secondary" className="font-mono tabular-nums">
              {graphNodeCount}
            </Badge>
          </Button>
        )}

        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onOpenSettings}
          aria-label="Workspace Settings"
          data-testid="kc-canvas-settings-btn"
        >
          <SettingsIcon data-icon="inline-start" />
          <span className="hidden lg:inline">Settings</span>
        </Button>

        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          onClick={onToggleTheme}
          aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        >
          {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
        </Button>
      </div>
    </header>
  )
}

export interface CanvasBoardBarProps {
  theme: 'light' | 'dark'
  phase: CanvasPhase
  phaseReady: boolean
  canEdit: boolean
  boards: CanvasBoardRecord[]
  activeBoardUuid: string | null
  onSwitchPhase: (phase: CanvasPhase) => void
  onSelectBoard: (boardUuid: string) => void
  onCreateBoard: (payload: {
    phase: CanvasPhase
    title: string
    diagram_kind: DiagramKind
  }) => Promise<void>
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
  theme,
  phase,
  phaseReady,
  canEdit,
  boards,
  activeBoardUuid,
  onSwitchPhase,
  onSelectBoard,
  onCreateBoard,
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

  return (
    <div className="flex h-10 shrink-0 items-center justify-between gap-2 border-b border-border/80 bg-card/70 px-3">
      <div className="flex min-w-0 flex-1 items-center gap-2.5">
        <ToggleGroup
          type="single"
          variant="outline"
          size="sm"
          spacing={0}
          value={phase}
          onValueChange={(val) => {
            if (val === 'inception' || val === 'system_design') {
              onSwitchPhase(val)
            }
          }}
          aria-label="Discovery phase"
          className="shrink-0"
        >
          <ToggleGroupItem value="inception" className="h-7 px-2.5 text-xs">
            1. Inception
          </ToggleGroupItem>
          <ToggleGroupItem value="system_design" className="h-7 px-2.5 text-xs">
            2. System Design
            {phaseReady && phase === 'inception' && (
              <Badge variant="secondary" className="ml-1.5 h-4 px-1 text-[10px]">
                Ready
              </Badge>
            )}
          </ToggleGroupItem>
        </ToggleGroup>

        <div className="h-4 w-px shrink-0 bg-border/80" aria-hidden="true" />

        <LayersIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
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
                className="shrink-0 grow-0 px-2.5 text-xs"
              >
                <span>{board.title}</span>
                <Badge variant="secondary" className="h-4 px-1.5 text-[10px]">
                  {DIAGRAM_KIND_LABELS[board.diagram_kind] || board.diagram_kind}
                </Badge>
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
      </div>

      {/* Controls stay strictly outside TabsList per WAI-ARIA tabs guidance */}
      {canEdit && (
        <div className="flex shrink-0 items-center gap-1">
          {(onUndoAgent || onRedoAgent) && (
            <>
              <div
                role="group"
                aria-label="Agent edit history"
                className="flex items-center gap-0.5 rounded-md border border-border/70 bg-background/70 p-0.5"
              >
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  disabled={!canUndoAgent || agentBusy}
                  onClick={onUndoAgent}
                  aria-label="Undo agent edit"
                  title={
                    canUndoAgent
                      ? undoLabel
                        ? `Undo agent edit: ${undoLabel}`
                        : 'Undo last agent edit'
                      : 'No agent edits to undo'
                  }
                  data-testid="kc-canvas-undo-agent-btn"
                  className="h-6 px-2 text-xs"
                >
                  <Undo2Icon data-icon="inline-start" />
                  <span className="hidden sm:inline">Undo</span>
                  {undoCount > 1 && (
                    <span className="font-mono text-[10px] text-muted-foreground tabular-nums">
                      {undoCount}
                    </span>
                  )}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  disabled={!canRedoAgent || agentBusy}
                  onClick={onRedoAgent}
                  aria-label="Redo agent edit"
                  title={
                    canRedoAgent
                      ? redoLabel
                        ? `Redo agent edit: ${redoLabel}`
                        : 'Redo agent edit'
                      : 'No agent edits to redo'
                  }
                  data-testid="kc-canvas-redo-agent-btn"
                  className="h-6 px-2 text-xs"
                >
                  <Redo2Icon data-icon="inline-start" />
                  <span className="hidden sm:inline">Redo</span>
                  {redoCount > 1 && (
                    <span className="font-mono text-[10px] text-muted-foreground tabular-nums">
                      {redoCount}
                    </span>
                  )}
                </Button>
              </div>
              {onVisualCheck && (
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  disabled={agentBusy || visualChecking}
                  onClick={onVisualCheck}
                  aria-label="Run visual self-correction check on diagram"
                  title="Screenshot this board with the vision model and auto-fix overlapping labels, orphans, or hallucinated nodes"
                  data-testid="kc-canvas-visual-check-btn"
                  className="h-7 px-2 text-xs"
                >
                  <ScanEyeIcon data-icon="inline-start" />
                  <span className="hidden md:inline">
                    {visualChecking ? 'Checking…' : 'Visual Check'}
                  </span>
                </Button>
              )}
              <div className="mx-0.5 h-4 w-px shrink-0 bg-border/80" aria-hidden="true" />
            </>
          )}
          {activeBoard && boards.length > 1 && (
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={() => void onDeleteBoard(activeBoard.board_uuid)}
              aria-label={`Delete board ${activeBoard.title}`}
              title={`Delete ${activeBoard.title}`}
            >
              <Trash2Icon />
            </Button>
          )}
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={() => {
              setNewBoardKind(phase === 'system_design' ? 'architecture' : 'flowchart')
              setNewBoardOpen(true)
            }}
          >
            <PlusIcon data-icon="inline-start" />
            <span>New Board</span>
          </Button>
        </div>
      )}

      <Dialog open={newBoardOpen} onOpenChange={setNewBoardOpen}>
        <DialogContent data-workspace-theme={theme} className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Create Diagram Board</DialogTitle>
            <DialogDescription>
              Add a new tab under {phase === 'inception' ? '1. Inception' : '2. System Design'}.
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
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setNewBoardOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={creatingBoard || !newBoardTitle.trim()}>
                {creatingBoard ? 'Creating…' : 'Create Board'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
