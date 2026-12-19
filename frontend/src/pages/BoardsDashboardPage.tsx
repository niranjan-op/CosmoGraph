import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import {
  ArrowUpRightIcon,
  CopyIcon,
  FolderKanbanIcon,
  LayersIcon,
  LayoutGridIcon,
  MessageSquareIcon,
  MessageSquarePlusIcon,
  MoonIcon,
  MoreHorizontalIcon,
  PenToolIcon,
  PencilIcon,
  PlusIcon,
  RefreshCwIcon,
  SearchIcon,
  SparklesIcon,
  SunIcon,
  Trash2Icon,
  UserIcon,
  XIcon,
} from 'lucide-react'
import type {
  BoardDashboardItem,
  BoardTemplateId,
  CanvasBoardLimits,
  CanvasConversationHubItem,
  CanvasConversationSessionGroup,
  CanvasConversationsHubResponse,
  CanvasPhase,
  DiagramKind,
} from '../components/canvas/types'
import { CanvasConversationsHub } from '../components/canvas/CanvasConversationsHub'
import { BrandGlyph, PatternDotGrid } from '../components/patterns/GraphPatterns'
import { ConfirmDialog } from '../components/shared/ConfirmDialog'
import { GraphLoader } from '../components/shared/GraphLoader'
import { InviteNotificationsPopover } from '../components/sharing/InviteNotificationsPopover'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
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
import { Field, FieldLabel } from '../components/ui/field'
import { Input } from '../components/ui/input'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from '../components/ui/input-group'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../components/ui/select'
import { Separator } from '../components/ui/separator'
import { Skeleton } from '../components/ui/skeleton'
import { ToggleGroup, ToggleGroupItem } from '../components/ui/toggle-group'
import { WorkspaceModeNav } from '../components/workspace/WorkspaceModeNav'
import { formatRelativeChatTime } from '../components/workspace/workspaceHelpers'
import {
  boardsDashboardQueryKey,
  canvasConversationsHubQueryKey,
  createCanvasSessionApi,
  deleteCanvasBoardApi,
  deleteCanvasThreadApi,
  duplicateCanvasBoardApi,
  getEffectiveIdToken,
  listAllCanvasConversationsApi,
  listBoardsDashboardApi,
  renameCanvasSessionApi,
  saveCanvasBoardApi,
  updateConversationApi,
} from '../lib/api'
import { getCachedQuery, invalidateQueryTag } from '../lib/queryCache'
import { useAuth } from '../lib/auth'
import { cn } from '../lib/utils'
import {
  loadWorkspaceState,
  runThemeViewTransition,
  saveWorkspaceState,
  setAppTheme,
  subscribeAppTheme,
  syncProjectsWithBackend,
  type WorkspaceProject,
} from '../lib/workspaceStore'

const DIAGRAM_KIND_LABELS: Record<DiagramKind, string> = {
  flowchart: 'User Flow',
  architecture: 'Architecture',
  dfd: 'Data Flow',
  uml: 'Actors & UML',
  deployment: 'Deployment',
  freeform: 'Freeform',
}

interface StarterCardDef {
  id: string
  title: string
  subtitle: string
  badge: string
  mode: 'single' | 'session_pack'
  phase?: CanvasPhase
  diagramKind?: DiagramKind
  templateId?: BoardTemplateId
  accentClass: string
}

const STARTER_CARDS: StarterCardDef[] = [
  {
    id: 'single-flowchart',
    title: 'Blank User Flow',
    subtitle: 'Map journeys, actors & decision branches',
    badge: '1 board',
    mode: 'single',
    phase: 'inception',
    diagramKind: 'flowchart',
    accentClass: 'border-cyan-500/30 hover:border-cyan-500/60',
  },
  {
    id: 'single-architecture',
    title: 'System Architecture',
    subtitle: 'Services, gateways, caches & data stores',
    badge: '1 board',
    mode: 'single',
    phase: 'system_design',
    diagramKind: 'architecture',
    accentClass: 'border-indigo-500/30 hover:border-indigo-500/60',
  },
  {
    id: 'single-dfd',
    title: 'Data Flow (DFD)',
    subtitle: 'Pipelines, queues, ETL & trust boundaries',
    badge: '1 board',
    mode: 'single',
    phase: 'inception',
    diagramKind: 'dfd',
    accentClass: 'border-sky-500/30 hover:border-sky-500/60',
  },
  {
    id: 'pack-product',
    title: 'Product Starter Pack',
    subtitle: 'New Canvas session: User Flow + Data Flow',
    badge: '2 boards',
    mode: 'session_pack',
    templateId: 'product_starter',
    accentClass: 'border-violet-500/35 hover:border-violet-500/65',
  },
  {
    id: 'pack-system',
    title: 'System Blueprint Pack',
    subtitle: 'New Canvas session: Arch + DFD + Deploy',
    badge: '3 boards',
    mode: 'session_pack',
    templateId: 'system_blueprint',
    accentClass: 'border-cyan-500/35 hover:border-cyan-500/65',
  },
]

function svgToDataUri(svg: string): string {
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

export function BoardsDashboardPage(): React.ReactElement {
  const { projectId } = useParams<{ projectId?: string }>()
  const [searchParams, setSearchParams] = useSearchParams()
  const navigate = useNavigate()
  const { user, loading: authLoading } = useAuth()

  const activeTab: 'boards' | 'chats' =
    searchParams.get('tab') === 'chats' ? 'chats' : 'boards'

  const setActiveTab = useCallback(
    (next: 'boards' | 'chats') => {
      setSearchParams(
        (prev) => {
          const copy = new URLSearchParams(prev)
          if (next === 'chats') {
            copy.set('tab', 'chats')
          } else {
            copy.delete('tab')
          }
          return copy
        },
        { replace: true },
      )
    },
    [setSearchParams],
  )

  const initialCachedDash = useMemo(
    () =>
      getCachedQuery<import('../components/canvas/types').BoardsDashboardResponse>(
        boardsDashboardQueryKey({
          projectUuid: projectId || null,
          diagramKind: 'all',
          search: '',
          sort: 'updated_desc',
        }),
      ),
    [projectId],
  )
  const initialCachedChats = useMemo(
    () =>
      getCachedQuery<CanvasConversationsHubResponse>(
        canvasConversationsHubQueryKey({
          projectUuid: projectId || null,
          search: '',
        }),
      ),
    [projectId],
  )
  const [store, setStore] = useState(() => loadWorkspaceState())
  const [theme, setTheme] = useState<'light' | 'dark'>(store.theme)
  const [projects, setProjects] = useState<WorkspaceProject[]>(store.projects)
  const [boards, setBoards] = useState<BoardDashboardItem[]>(() => initialCachedDash?.boards || [])
  const [canvasConversations, setCanvasConversations] = useState<CanvasConversationHubItem[]>(
    () => initialCachedChats?.conversations || [],
  )
  const [canvasSessionGroups, setCanvasSessionGroups] = useState<CanvasConversationSessionGroup[]>(
    () => initialCachedChats?.sessions || [],
  )
  const [loadingChats, setLoadingChats] = useState(() => initialCachedChats === null)
  const [chatSearchQuery, setChatSearchQuery] = useState('')
  const [limits, setLimits] = useState<CanvasBoardLimits>(
    () =>
      initialCachedDash?.limits || {
        max_per_session: 15,
        max_per_project: 45,
        max_batch: 3,
      },
  )
  const [loading, setLoading] = useState(() => initialCachedDash === null)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Filters
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedProjectFilter, setSelectedProjectFilter] = useState<string>(projectId || 'all')
  const [selectedKind, setSelectedKind] = useState<DiagramKind | 'all'>('all')
  const [sortBy, setSortBy] = useState<'updated_desc' | 'created_desc' | 'title_asc'>('updated_desc')

  // Creation target workspace (used on global /boards)
  const [targetProjectUuid, setTargetProjectUuid] = useState<string>(projectId || '')
  const [busyActionId, setBusyActionId] = useState<string | null>(null)

  // Rename / Delete state
  const [boardToRename, setBoardToRename] = useState<BoardDashboardItem | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const [renaming, setRenaming] = useState(false)
  const [boardToDelete, setBoardToDelete] = useState<BoardDashboardItem | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [sessionToRename, setSessionToRename] = useState<{
    sessionUuid: string
    projectUuid: string
    title: string
  } | null>(null)
  const [sessionRenameDraft, setSessionRenameDraft] = useState('')
  const [renamingSession, setRenamingSession] = useState(false)
  const [chatToRename, setChatToRename] = useState<CanvasConversationHubItem | null>(null)
  const [chatRenameDraft, setChatRenameDraft] = useState('')
  const [renamingChat, setRenamingChat] = useState(false)
  const [chatToDelete, setChatToDelete] = useState<CanvasConversationHubItem | null>(null)
  const [deletingChat, setDeletingChat] = useState(false)

  useEffect(() => {
    return subscribeAppTheme((next) => setTheme(next))
  }, [])

  useEffect(() => {
    if (!authLoading && !user) {
      navigate('/login', { replace: true })
    }
  }, [authLoading, user, navigate])

  useEffect(() => {
    if (projectId) {
      setSelectedProjectFilter(projectId)
      setTargetProjectUuid(projectId)
    }
  }, [projectId])

  const editableProjects = useMemo(
    () => projects.filter((p) => p.role === 'owner' || p.role === 'edit'),
    [projects],
  )

  useEffect(() => {
    if (!projectId && !targetProjectUuid && editableProjects.length > 0) {
      setTargetProjectUuid(editableProjects[0].project_uuid)
    }
  }, [editableProjects, projectId, targetProjectUuid])

  const currentProject = useMemo(
    () => (projectId ? projects.find((p) => p.project_uuid === projectId) || null : null),
    [projectId, projects],
  )

  const loadDashboard = useCallback(
    async (silent = false) => {
      if (!user) return
      if (silent) {
        setRefreshing(true)
      } else {
        setLoading(true)
      }
      setError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const activeProjFilter = projectId || (selectedProjectFilter !== 'all' ? selectedProjectFilter : null)
        const [dashRes, chatsRes, syncedProjects] = await Promise.all([
          listBoardsDashboardApi(token, {
            projectUuid: activeProjFilter,
            diagramKind: selectedKind,
            search: searchQuery,
            sort: sortBy,
          }),
          listAllCanvasConversationsApi(token, {
            projectUuid: activeProjFilter,
            search: chatSearchQuery,
          }),
          syncProjectsWithBackend(user.idToken, store).catch(() => store.projects),
        ])
        setBoards(dashRes.boards)
        setLimits(dashRes.limits)
        setCanvasConversations(chatsRes.conversations)
        setCanvasSessionGroups(chatsRes.sessions)
        if (syncedProjects.length > 0) {
          setProjects(syncedProjects)
          const nextStore = { ...store, projects: syncedProjects }
          setStore(nextStore)
          saveWorkspaceState(nextStore)
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Unable to load boards dashboard.')
      } finally {
        setLoading(false)
        setLoadingChats(false)
        setRefreshing(false)
      }
    },
    [chatSearchQuery, projectId, searchQuery, selectedKind, selectedProjectFilter, sortBy, store, user],
  )

  useEffect(() => {
    if (authLoading || !user) return
    const timer = window.setTimeout(() => {
      void loadDashboard(boards.length > 0 || canvasConversations.length > 0)
    }, searchQuery || chatSearchQuery ? 180 : 0)
    return () => window.clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [authLoading, user, projectId, selectedProjectFilter, selectedKind, sortBy, searchQuery, chatSearchQuery])

  const handleToggleTheme = (event: React.MouseEvent<HTMLElement>): void => {
    const next = theme === 'dark' ? 'light' : 'dark'
    void runThemeViewTransition(event, () => {
      const cur = loadWorkspaceState()
      saveWorkspaceState({ ...cur, theme: next })
      setAppTheme(next)
      setTheme(next)
    })
  }

  const openBoardInCanvas = (board: BoardDashboardItem): void => {
    navigate(
      `/projects/${board.project_uuid}/canvas?convo=${encodeURIComponent(board.convo_uuid)}&board=${encodeURIComponent(board.board_uuid)}`,
    )
  }

  const handleStarterCreate = async (starter: StarterCardDef): Promise<void> => {
    if (!user) return
    const projId = projectId || targetProjectUuid || editableProjects[0]?.project_uuid
    if (!projId) {
      navigate('/canvas/new')
      return
    }
    setBusyActionId(starter.id)
    setError(null)
    try {
      const token = getEffectiveIdToken(user.idToken)
      if (starter.mode === 'session_pack') {
        const createdSession = await createCanvasSessionApi(token, projId, {
          title: starter.title,
          visibility: 'shared',
          template_id: starter.templateId || 'product_starter',
        })
        navigate(
          `/projects/${projId}/canvas?convo=${encodeURIComponent(createdSession.convo_uuid)}`,
        )
      } else {
        const createdSession = await createCanvasSessionApi(token, projId, {
          title: starter.title,
          visibility: 'shared',
          template_id: 'blank',
          board_title: starter.title,
          diagram_kind: starter.diagramKind || 'flowchart',
        })
        const firstBoardId = createdSession.active_board_uuid || createdSession.boards[0]?.board_uuid
        const boardParam = firstBoardId ? `&board=${encodeURIComponent(firstBoardId)}` : ''
        navigate(
          `/projects/${projId}/canvas?convo=${encodeURIComponent(createdSession.convo_uuid)}${boardParam}`,
        )
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to create board.')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleStartNewChatOnBoard = (board: BoardDashboardItem): void => {
    navigate(
      `/projects/${board.project_uuid}/canvas?session=${encodeURIComponent(board.session_uuid)}&board=${encodeURIComponent(board.board_uuid)}&newChat=1`,
    )
  }

  const handleDuplicateBoard = async (board: BoardDashboardItem): Promise<void> => {
    if (!user) return
    setBusyActionId(`dup-${board.board_uuid}`)
    setError(null)
    try {
      const token = getEffectiveIdToken(user.idToken)
      await duplicateCanvasBoardApi(token, board.project_uuid, board.board_uuid)
      await loadDashboard(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to duplicate board.')
    } finally {
      setBusyActionId(null)
    }
  }

  const handleRenameSubmit = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!boardToRename || !user || !renameDraft.trim()) return
    setRenaming(true)
    setError(null)
    try {
      const token = getEffectiveIdToken(user.idToken)
      await saveCanvasBoardApi(token, boardToRename.project_uuid, boardToRename.board_uuid, {
        title: renameDraft.trim(),
        force: true,
      })
      setBoards((prev) =>
        prev.map((b) =>
          b.board_uuid === boardToRename.board_uuid
            ? { ...b, title: renameDraft.trim(), updated_at: new Date().toISOString() }
            : b,
        ),
      )
      setBoardToRename(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to rename board.')
    } finally {
      setRenaming(false)
    }
  }

  const handleConfirmDelete = async (): Promise<void> => {
    if (!boardToDelete || !user) return
    setDeleting(true)
    setError(null)
    try {
      const token = getEffectiveIdToken(user.idToken)
      await deleteCanvasBoardApi(token, boardToDelete.project_uuid, boardToDelete.board_uuid)
      setBoards((prev) => prev.filter((b) => b.board_uuid !== boardToDelete.board_uuid))
      setBoardToDelete(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to delete board.')
    } finally {
      setDeleting(false)
    }
  }

  const handleOpenCanvasConversation = (item: CanvasConversationHubItem): void => {
    const boardParam = item.board_uuid ? `&board=${encodeURIComponent(item.board_uuid)}` : ''
    navigate(
      `/projects/${item.project_uuid}/canvas?convo=${encodeURIComponent(item.convo_uuid)}${boardParam}`,
    )
  }

  const handleOpenCanvasSessionGroup = (sess: CanvasConversationSessionGroup): void => {
    navigate(
      `/projects/${sess.project_uuid}/canvas?convo=${encodeURIComponent(sess.primary_convo_uuid)}`,
    )
  }

  const handleCreateChatInSessionGroup = (sess: CanvasConversationSessionGroup): void => {
    navigate(
      `/projects/${sess.project_uuid}/canvas?session=${encodeURIComponent(sess.session_uuid)}&newChat=1`,
    )
  }

  const handleRenameSessionSubmit = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!sessionToRename || !user || !sessionRenameDraft.trim()) return
    const clean = sessionRenameDraft.trim()
    setRenamingSession(true)
    setError(null)
    try {
      const token = getEffectiveIdToken(user.idToken)
      await renameCanvasSessionApi(token, sessionToRename.projectUuid, sessionToRename.sessionUuid, clean)
      setCanvasSessionGroups((prev) =>
        prev.map((s) =>
          s.session_uuid === sessionToRename.sessionUuid ? { ...s, title: clean } : s,
        ),
      )
      setCanvasConversations((prev) =>
        prev.map((c) =>
          c.session_uuid === sessionToRename.sessionUuid ? { ...c, session_title: clean } : c,
        ),
      )
      setBoards((prev) =>
        prev.map((b) =>
          b.session_uuid === sessionToRename.sessionUuid
            ? { ...b, session_title: clean, conversation_title: clean }
            : b,
        ),
      )
      setSessionToRename(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to rename canvas.')
    } finally {
      setRenamingSession(false)
    }
  }

  const handleRenameChatSubmit = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!chatToRename || !user || !chatRenameDraft.trim()) return
    const clean = chatRenameDraft.trim()
    setRenamingChat(true)
    setError(null)
    try {
      const token = getEffectiveIdToken(user.idToken)
      const updated = await updateConversationApi(token, chatToRename.project_uuid, chatToRename.convo_uuid, {
        title: clean,
      })
      const nextTitle = updated.title || clean
      setCanvasConversations((prev) =>
        prev.map((c) =>
          c.convo_uuid === chatToRename.convo_uuid ? { ...c, title: nextTitle } : c,
        ),
      )
      setChatToRename(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to rename canvas chat.')
    } finally {
      setRenamingChat(false)
    }
  }

  const handleConfirmDeleteChat = async (): Promise<void> => {
    if (!chatToDelete || !user) return
    setDeletingChat(true)
    setError(null)
    try {
      const token = getEffectiveIdToken(user.idToken)
      await deleteCanvasThreadApi(token, chatToDelete.project_uuid, chatToDelete.convo_uuid)
      setCanvasConversations((prev) =>
        prev.filter((c) => c.convo_uuid !== chatToDelete.convo_uuid),
      )
      setCanvasSessionGroups((prev) =>
        prev.map((s) =>
          s.session_uuid === chatToDelete.session_uuid
            ? { ...s, thread_count: Math.max(1, s.thread_count - 1) }
            : s,
        ),
      )
      setChatToDelete(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to delete canvas chat.')
    } finally {
      setDeletingChat(false)
    }
  }

  return (
    <div
      data-workspace-theme={theme}
      className="relative min-h-dvh bg-background text-foreground"
    >
      <PatternDotGrid id="boards-dashboard-grid" className="pointer-events-none opacity-[0.04]" />

      {/* Top Navigation Bar */}
      <header className="pt-safe sticky top-0 z-30 border-b border-border bg-sidebar/95 backdrop-blur-md">
        {(loading || refreshing || Boolean(busyActionId)) && (
          <GraphLoader
            variant="bar"
            label={busyActionId ? 'Creating board…' : 'Loading boards…'}
            className="absolute inset-x-0 bottom-0 z-40"
          />
        )}
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-3 px-3 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            <Link
              to="/projects"
              aria-label="Back to Workspaces"
              className="flex shrink-0 items-center gap-2 text-[15px] font-semibold tracking-tight text-foreground transition-opacity hover:opacity-90"
            >
              <BrandGlyph size={22} />
              <span className="hidden sm:inline">CosmoGraph</span>
            </Link>
            <Separator orientation="vertical" className="hidden h-5 bg-border sm:block" />
            {projectId ? (
              <span className="truncate text-[15px] font-semibold text-foreground">
                {currentProject?.name || 'Workspace'} · Boards
              </span>
            ) : (
              <div className="inline-flex items-center gap-0.5 rounded-lg border border-border/80 bg-muted/60 p-0.5">
                <Link
                  to="/projects"
                  className="inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[13px] font-medium text-muted-foreground transition-colors hover:text-foreground"
                >
                  <FolderKanbanIcon className="size-3.5" aria-hidden="true" />
                  <span>Workspaces</span>
                </Link>
                <span
                  aria-current="page"
                  className="inline-flex h-7 items-center gap-1.5 rounded-md bg-background px-2.5 text-[13px] font-medium text-foreground shadow-2xs ring-1 ring-border/70"
                >
                  <LayoutGridIcon className="size-3.5 text-cyan-500" aria-hidden="true" />
                  <span>Boards</span>
                </span>
              </div>
            )}
          </div>

          {projectId && (
            <WorkspaceModeNav
              projectId={projectId}
              activeView="boards"
              className="hidden md:inline-flex"
            />
          )}

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            {projectId && (
              <Button type="button" variant="outline" size="sm" asChild className="h-8 text-[13px]">
                <Link to="/boards">All Workspaces</Link>
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              onClick={() => {
                invalidateQueryTag('global:boards')
                invalidateQueryTag('canvas:conversations')
                if (projectId) invalidateQueryTag(`project:${projectId}`)
                void loadDashboard(true)
              }}
              disabled={refreshing}
              aria-label="Refresh boards"
              title="Refresh boards"
            >
              <RefreshCwIcon className={cn('size-3.5', refreshing && 'animate-spin')} />
            </Button>
            <InviteNotificationsPopover theme={theme} />
            <Button
              asChild
              variant="ghost"
              size="icon-sm"
              aria-label="Profile & Settings"
              title="Profile & Settings"
              data-testid="kc-boards-profile-link"
            >
              <Link to="/profile">
                <UserIcon />
              </Link>
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={handleToggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            >
              {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-7xl flex-col gap-8 px-4 py-7 sm:px-6 lg:px-8">
        {/* Hero / Quick Create Strip (Canva-style) */}
        <section className="flex flex-col gap-5">
          <div className="flex flex-wrap items-end justify-between gap-4 border-b border-border/80 pb-5">
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
                  {activeTab === 'chats'
                    ? projectId
                      ? `${currentProject?.name || 'Workspace'} Canvas Chats`
                      : 'All Canvas Conversations'
                    : projectId
                      ? `${currentProject?.name || 'Workspace'} Boards`
                      : 'Boards Studio'}
                </h1>
                <Badge variant="secondary" className="font-mono text-xs tabular-nums">
                  {activeTab === 'chats'
                    ? `${canvasConversations.length} ${canvasConversations.length === 1 ? 'chat' : 'chats'}`
                    : `${boards.length} ${boards.length === 1 ? 'board' : 'boards'}`}
                </Badge>
              </div>
              <p className="max-w-2xl text-[15px] leading-relaxed text-foreground/80">
                {activeTab === 'chats' ? (
                  <>
                    Every conversation across all your Canvases in one place—organized by Canvas and board so you can switch, rename, or pick up any thread without losing track.
                  </>
                ) : (
                  <>
                    Visual architecture, user flows, and data models synced to your Canvas conversations. Up to{' '}
                    <span className="font-mono text-foreground">{limits.max_per_session}</span> boards per session ·{' '}
                    <span className="font-mono text-foreground">{limits.max_per_project}</span> per workspace.
                  </>
                )}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <ToggleGroup
                type="single"
                variant="outline"
                size="sm"
                spacing={0}
                value={activeTab}
                onValueChange={(val) => {
                  if (val === 'boards' || val === 'chats') setActiveTab(val)
                }}
                aria-label="Boards studio view"
                className="h-9"
              >
                <ToggleGroupItem
                  value="boards"
                  data-testid="kc-boards-tab-boards"
                  className="h-full gap-1.5 px-3 text-xs font-medium"
                >
                  <LayoutGridIcon className="size-3.5" aria-hidden="true" />
                  <span>Boards</span>
                  <span className="font-mono text-[11px] opacity-75 tabular-nums">{boards.length}</span>
                </ToggleGroupItem>
                <ToggleGroupItem
                  value="chats"
                  data-testid="kc-boards-tab-chats"
                  className="h-full gap-1.5 px-3 text-xs font-medium"
                >
                  <MessageSquareIcon className="size-3.5 text-cyan-500" aria-hidden="true" />
                  <span>Canvas Chats</span>
                  <span className="font-mono text-[11px] opacity-75 tabular-nums">
                    {canvasConversations.length}
                  </span>
                </ToggleGroupItem>
              </ToggleGroup>

              {activeTab === 'boards' && !projectId && editableProjects.length > 0 && (
                <div className="flex items-center gap-2.5">
                  <span className="text-sm text-muted-foreground">Create in:</span>
                  <Select value={targetProjectUuid} onValueChange={setTargetProjectUuid}>
                    <SelectTrigger className="h-9 w-56 text-sm" aria-label="Target workspace for new boards">
                      <SelectValue placeholder="Choose workspace" />
                    </SelectTrigger>
                    <SelectContent data-workspace-theme={theme}>
                      <SelectGroup>
                        {editableProjects.map((p) => (
                          <SelectItem key={p.project_uuid} value={p.project_uuid} className="text-sm">
                            {p.name}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </div>
              )}
            </div>
          </div>

          {activeTab === 'boards' && (
          <div
            data-testid="kc-boards-template-strip"
            className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-5"
          >
            {STARTER_CARDS.map((starter) => {
              const isBusy = busyActionId === starter.id
              return (
                <button
                  key={starter.id}
                  type="button"
                  disabled={Boolean(busyActionId)}
                  onClick={() => void handleStarterCreate(starter)}
                  data-testid={`kc-starter-${starter.id}`}
                  className={cn(
                    'group flex flex-col justify-between gap-3.5 rounded-xl border bg-card/80 p-4 text-left transition-all hover:-translate-y-0.5 hover:bg-card hover:shadow-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60',
                    starter.accentClass,
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex size-8 items-center justify-center rounded-lg border border-border/80 bg-muted/60 text-cyan-500">
                      {starter.mode === 'session_pack' ? (
                        <SparklesIcon className="size-4" aria-hidden="true" />
                      ) : (
                        <PlusIcon className="size-4" aria-hidden="true" />
                      )}
                    </span>
                    <Badge variant="outline" className="h-5 px-2 font-mono text-[11px]">
                      {starter.badge}
                    </Badge>
                  </div>
                  <div className="flex flex-col gap-1">
                    <span className="text-sm font-semibold text-foreground group-hover:text-primary">
                      {isBusy ? 'Creating…' : starter.title}
                    </span>
                    <span className="text-[13px] leading-snug text-muted-foreground">
                      {starter.subtitle}
                    </span>
                  </div>
                </button>
              )
            })}
          </div>
          )}
        </section>

        {error && (
          <div
            role="alert"
            className="flex items-center justify-between gap-3 rounded-xl border border-destructive/35 bg-destructive/10 px-4 py-3 text-sm text-destructive"
          >
            <span>{error}</span>
            <Button type="button" variant="ghost" size="sm" onClick={() => setError(null)}>
              Dismiss
            </Button>
          </div>
        )}

        {activeTab === 'chats' ? (
          <CanvasConversationsHub
            theme={theme}
            projectScoped={Boolean(projectId)}
            loading={loadingChats}
            conversations={canvasConversations}
            sessions={canvasSessionGroups}
            searchQuery={chatSearchQuery}
            onSearchQueryChange={setChatSearchQuery}
            projects={projects}
            selectedProjectFilter={selectedProjectFilter}
            onSelectedProjectFilterChange={setSelectedProjectFilter}
            busyActionId={busyActionId}
            onOpenConversation={handleOpenCanvasConversation}
            onOpenSession={handleOpenCanvasSessionGroup}
            onCreateChatInSession={(sess) => handleCreateChatInSessionGroup(sess)}
            onRequestRenameSession={(sess) => {
              setSessionToRename({
                sessionUuid: sess.session_uuid,
                projectUuid: sess.project_uuid,
                title: sess.title,
              })
              setSessionRenameDraft(sess.title)
            }}
            onRequestRenameChat={(item) => {
              setChatToRename(item)
              setChatRenameDraft(item.title)
            }}
            onRequestDeleteChat={(item) => setChatToDelete(item)}
          />
        ) : (
        <>
        {/* Filter & Search Bar */}
        <section className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <InputGroup className="h-10 w-full bg-card/85 sm:max-w-sm">
              <InputGroupAddon>
                <SearchIcon aria-hidden="true" />
              </InputGroupAddon>
              <InputGroupInput
                type="text"
                placeholder="Search boards, workspaces, or diagram nodes…"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                aria-label="Search boards"
                className="text-sm"
              />
              {searchQuery && (
                <InputGroupAddon align="inline-end">
                  <InputGroupButton
                    size="icon-xs"
                    onClick={() => setSearchQuery('')}
                    aria-label="Clear search"
                  >
                    <XIcon aria-hidden="true" />
                  </InputGroupButton>
                </InputGroupAddon>
              )}
            </InputGroup>

            <div className="flex flex-wrap items-center gap-2">
              {!projectId && projects.length > 0 && (
                <Select value={selectedProjectFilter} onValueChange={setSelectedProjectFilter}>
                  <SelectTrigger className="h-10 w-48 text-sm" aria-label="Filter by workspace">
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

              <Select
                value={sortBy}
                onValueChange={(v) => setSortBy(v as 'updated_desc' | 'created_desc' | 'title_asc')}
              >
                <SelectTrigger className="h-10 w-40 text-sm" aria-label="Sort boards">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent data-workspace-theme={theme}>
                  <SelectGroup>
                    <SelectItem value="updated_desc" className="text-sm">
                      Recently edited
                    </SelectItem>
                    <SelectItem value="created_desc" className="text-sm">
                      Newest first
                    </SelectItem>
                    <SelectItem value="title_asc" className="text-sm">
                      Title A–Z
                    </SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
          </div>

          {/* Diagram Kind Pills */}
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter by diagram kind">
            <Button
              type="button"
              size="sm"
              variant={selectedKind === 'all' ? 'default' : 'outline'}
              onClick={() => setSelectedKind('all')}
              className="h-8 rounded-full px-3.5 text-[13px]"
            >
              All types
            </Button>
            {(Object.entries(DIAGRAM_KIND_LABELS) as Array<[DiagramKind, string]>).map(([k, lbl]) => (
              <Button
                key={k}
                type="button"
                size="sm"
                variant={selectedKind === k ? 'default' : 'outline'}
                onClick={() => setSelectedKind(k)}
                className="h-8 rounded-full px-3.5 text-[13px]"
              >
                {lbl}
              </Button>
            ))}
          </div>
        </section>

        {/* Visual Board Card Grid */}
        <section aria-label="Diagram boards" className="pb-12">
          {loading ? (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {Array.from({ length: 8 }).map((_, i) => (
                <div key={i} className="flex flex-col gap-2 rounded-xl border border-border bg-card/60 p-3">
                  <Skeleton className="aspect-video w-full rounded-lg" />
                  <Skeleton className="h-4 w-2/3" />
                  <Skeleton className="h-3 w-1/2" />
                </div>
              ))}
            </div>
          ) : boards.length === 0 ? (
            <Empty className="border border-dashed border-border/80 bg-card/40 py-14">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <LayersIcon aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle className="text-lg">
                  {searchQuery || selectedKind !== 'all' || (!projectId && selectedProjectFilter !== 'all')
                    ? 'No matching boards found'
                    : 'No boards created yet'}
                </EmptyTitle>
                <EmptyDescription className="text-sm">
                  {searchQuery || selectedKind !== 'all'
                    ? 'Try clearing your search or choosing another diagram type.'
                    : 'Pick a starter template above or launch a new Discovery Canvas session to sketch your first diagram.'}
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Button
                  type="button"
                  size="default"
                  onClick={() => void handleStarterCreate(STARTER_CARDS[0])}
                  disabled={Boolean(busyActionId)}
                >
                  <PenToolIcon data-icon="inline-start" />
                  <span>Create First Board</span>
                </Button>
              </EmptyContent>
            </Empty>
          ) : (
            <div
              data-testid="kc-boards-grid"
              className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
            >
              {boards.map((board) => {
                const canWrite = board.project_role === 'owner' || board.project_role === 'edit'
                const editedLabel = formatRelativeChatTime(board.updated_at || board.created_at)
                return (
                  <article
                    key={board.board_uuid}
                    data-testid={`kc-board-card-${board.board_uuid}`}
                    className="group flex flex-col overflow-hidden rounded-xl border border-border/80 bg-card/85 transition-all hover:border-cyan-500/50 hover:shadow-md"
                  >
                    {/* 16:9 Vector Thumbnail */}
                    <button
                      type="button"
                      onClick={() => openBoardInCanvas(board)}
                      className="relative aspect-video w-full overflow-hidden border-b border-border/70 bg-slate-950 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      aria-label={`Open ${board.title} in Discovery Canvas`}
                    >
                      <img
                        src={svgToDataUri(board.thumbnail_svg)}
                        alt={`${board.title} diagram preview`}
                        loading="lazy"
                        className="size-full object-cover transition-transform duration-200 group-hover:scale-[1.02]"
                      />
                      <div className="pointer-events-none absolute top-2 left-2 flex items-center gap-1">
                        <Badge
                          variant="secondary"
                          className="h-5 border border-white/15 bg-slate-900/80 px-2 text-[11px] font-medium text-slate-100 backdrop-blur-xs"
                        >
                          {DIAGRAM_KIND_LABELS[board.diagram_kind] || board.diagram_kind}
                        </Badge>
                      </div>
                      <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center justify-end bg-gradient-to-t from-slate-950/75 via-transparent to-transparent p-2.5 opacity-0 transition-opacity group-hover:opacity-100">
                        <span className="inline-flex items-center gap-1 rounded-md bg-background/95 px-2.5 py-1 text-xs font-medium text-foreground shadow-xs">
                          <span>Open Canvas</span>
                          <ArrowUpRightIcon className="size-3.5" aria-hidden="true" />
                        </span>
                      </div>
                    </button>

                    {/* Metadata & Actions */}
                    <div className="flex flex-1 flex-col gap-2.5 p-3.5">
                      <div className="flex items-start justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => openBoardInCanvas(board)}
                          className="min-w-0 flex-1 text-left focus-visible:outline-none"
                        >
                          <h2 className="truncate text-[15px] font-semibold text-foreground group-hover:text-primary">
                            {board.title}
                          </h2>
                          <p className="mt-0.5 flex items-center gap-1.5 truncate text-[13px] text-muted-foreground">
                            <PenToolIcon className="size-3.5 shrink-0 text-cyan-500" aria-hidden="true" />
                            <span className="truncate">{board.session_title || board.conversation_title}</span>
                          </p>
                        </button>

                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-xs"
                              aria-label={`Board options for ${board.title}`}
                              className="shrink-0 text-muted-foreground hover:text-foreground"
                            >
                              <MoreHorizontalIcon className="size-4" />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent data-workspace-theme={theme} align="end" className="w-56">
                            <DropdownMenuGroup>
                              <DropdownMenuItem onClick={() => openBoardInCanvas(board)} className="gap-2 text-sm">
                                <ArrowUpRightIcon className="size-4" aria-hidden="true" />
                                <span>Open in Canvas</span>
                              </DropdownMenuItem>
                              {canWrite && (
                                <DropdownMenuItem
                                  onClick={() => handleStartNewChatOnBoard(board)}
                                  className="gap-2 text-sm font-medium text-primary"
                                >
                                  <MessageSquarePlusIcon className="size-4" aria-hidden="true" />
                                  <span>New chat on this board</span>
                                </DropdownMenuItem>
                              )}
                            </DropdownMenuGroup>
                            {canWrite && (
                              <>
                                <DropdownMenuSeparator />
                                <DropdownMenuGroup>
                                  <DropdownMenuItem
                                    onClick={() => void handleDuplicateBoard(board)}
                                    disabled={busyActionId === `dup-${board.board_uuid}`}
                                    className="gap-2 text-sm"
                                  >
                                    <CopyIcon className="size-4" aria-hidden="true" />
                                    <span>Duplicate</span>
                                  </DropdownMenuItem>
                                  <DropdownMenuItem
                                    onClick={() => {
                                      setBoardToRename(board)
                                      setRenameDraft(board.title)
                                    }}
                                    className="gap-2 text-sm"
                                  >
                                    <PencilIcon className="size-4" aria-hidden="true" />
                                    <span>Rename Board</span>
                                  </DropdownMenuItem>
                                  <DropdownMenuItem
                                    onClick={() => {
                                      const curName = board.session_title || board.conversation_title
                                      setSessionToRename({
                                        sessionUuid: board.session_uuid,
                                        projectUuid: board.project_uuid,
                                        title: curName,
                                      })
                                      setSessionRenameDraft(curName)
                                    }}
                                    className="gap-2 text-sm"
                                  >
                                    <PenToolIcon className="size-4" aria-hidden="true" />
                                    <span>Rename Canvas</span>
                                  </DropdownMenuItem>
                                </DropdownMenuGroup>
                                <DropdownMenuSeparator />
                                <DropdownMenuGroup>
                                  <DropdownMenuItem
                                    onClick={() => setBoardToDelete(board)}
                                    className="gap-2 text-sm text-destructive focus:text-destructive"
                                  >
                                    <Trash2Icon className="size-4" aria-hidden="true" />
                                    <span>Delete</span>
                                  </DropdownMenuItem>
                                </DropdownMenuGroup>
                              </>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </div>

                      <div className="mt-auto flex items-center justify-between gap-2 border-t border-border/60 pt-2.5 text-xs text-muted-foreground">
                        <span className="truncate font-medium text-foreground/80">
                          {projectId ? (board.phase === 'system_design' ? 'System Design' : 'Inception') : board.project_name}
                        </span>
                        <span className="shrink-0 font-mono text-[11px] tabular-nums">
                          {board.node_count}n · {board.edge_count}e
                          {(board.thread_count ?? 1) > 1 ? ` · ${board.thread_count} chats` : ''}
                          {editedLabel ? ` · ${editedLabel}` : ''}
                        </span>
                      </div>
                    </div>
                  </article>
                )
              })}
            </div>
          )}
        </section>
        </>
        )}
      </main>

      {/* Rename Board Dialog */}
      <Dialog open={Boolean(boardToRename)} onOpenChange={(open) => !open && setBoardToRename(null)}>
        <DialogContent data-workspace-theme={theme} className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Rename Board</DialogTitle>
            <DialogDescription>Give this diagram board a clear, memorable title.</DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleRenameSubmit(e)} className="flex flex-col gap-4">
            <Field>
              <FieldLabel htmlFor="kc-rename-board-input">Board Title</FieldLabel>
              <Input
                id="kc-rename-board-input"
                value={renameDraft}
                onChange={(e) => setRenameDraft(e.target.value)}
                autoFocus
                required
                maxLength={100}
              />
            </Field>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setBoardToRename(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={renaming || !renameDraft.trim()}>
                {renaming ? 'Saving…' : 'Save Title'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete Confirmation Dialog */}
      <ConfirmDialog
        open={Boolean(boardToDelete)}
        onOpenChange={(open) => !open && setBoardToDelete(null)}
        title="Delete Diagram Board"
        description={
          boardToDelete
            ? `Delete "${boardToDelete.title}"? This removes the board scene permanently (sessions must keep at least 1 board).`
            : ''
        }
        confirmLabel={deleting ? 'Deleting…' : 'Delete Board'}
        variant="destructive"
        loading={deleting}
        theme={theme}
        onConfirm={() => void handleConfirmDelete()}
      />

      {/* Rename Canvas Session Dialog */}
      <Dialog
        open={Boolean(sessionToRename)}
        onOpenChange={(open) => !open && setSessionToRename(null)}
      >
        <DialogContent data-workspace-theme={theme} className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Rename Canvas</DialogTitle>
            <DialogDescription>
              Update this Canvas name without changing its individual chat thread titles.
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleRenameSessionSubmit(e)} className="flex flex-col gap-4">
            <Field>
              <FieldLabel htmlFor="kc-hub-rename-session-input">Canvas Name</FieldLabel>
              <Input
                id="kc-hub-rename-session-input"
                value={sessionRenameDraft}
                onChange={(e) => setSessionRenameDraft(e.target.value)}
                autoFocus
                required
                maxLength={120}
              />
            </Field>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setSessionToRename(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={renamingSession || !sessionRenameDraft.trim()}>
                {renamingSession ? 'Saving…' : 'Save Name'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Rename Canvas Chat Dialog */}
      <Dialog
        open={Boolean(chatToRename)}
        onOpenChange={(open) => !open && setChatToRename(null)}
      >
        <DialogContent data-workspace-theme={theme} className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Rename Canvas Chat</DialogTitle>
            <DialogDescription>Give this Canvas conversation thread a clear title.</DialogDescription>
          </DialogHeader>
          <form onSubmit={(e) => void handleRenameChatSubmit(e)} className="flex flex-col gap-4">
            <Field>
              <FieldLabel htmlFor="kc-hub-rename-chat-input">Chat Title</FieldLabel>
              <Input
                id="kc-hub-rename-chat-input"
                value={chatRenameDraft}
                onChange={(e) => setChatRenameDraft(e.target.value)}
                autoFocus
                required
                maxLength={120}
              />
            </Field>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setChatToRename(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={renamingChat || !chatRenameDraft.trim()}>
                {renamingChat ? 'Saving…' : 'Save Title'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Delete Canvas Chat Confirmation */}
      <ConfirmDialog
        open={Boolean(chatToDelete)}
        onOpenChange={(open) => !open && setChatToDelete(null)}
        title="Delete Canvas Chat"
        description={
          chatToDelete
            ? `Delete "${chatToDelete.title}" from "${chatToDelete.session_title}"? Your boards and other threads stay intact.`
            : ''
        }
        confirmLabel={deletingChat ? 'Deleting…' : 'Delete Chat'}
        variant="destructive"
        loading={deletingChat}
        theme={theme}
        onConfirm={() => void handleConfirmDeleteChat()}
      />
    </div>
  )
}
