import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router'
import { KeyRoundIcon, MessageSquareIcon, PanelRightOpenIcon, PenToolIcon } from 'lucide-react'
import { usePanelRef } from 'react-resizable-panels'
import { BlankCanvasPrompt } from '../components/canvas/BlankCanvasPrompt'
import { PatternDotGrid } from '../components/patterns/GraphPatterns'
import { GraphLoader } from '../components/shared/GraphLoader'
import { PasswordInput } from '../components/shared/PasswordInput'
import { CanvasDiscoveryChat } from '../components/canvas/CanvasDiscoveryChat'
import { CanvasBoardBar, CanvasHeader } from '../components/canvas/CanvasHeader'
import {
  WorkspaceSettingsDialog,
  type WorkspaceSettingsTab,
} from '../components/settings/WorkspaceSettingsDialog'
import { ManageAccessDialog } from '../components/sharing/ManageAccessDialog'
import { CapturedKnowledgeDrawer } from '../components/canvas/CapturedKnowledgeDrawer'
import type {
  ExcalidrawBoardHandle,
  VisualReviewStatus,
} from '../components/canvas/ExcalidrawBoard'

const LazyExcalidrawBoard = lazy(() =>
  import('../components/canvas/ExcalidrawBoard').then((mod) => ({
    default: mod.ExcalidrawBoard,
  })),
)
import type {
  BoardTemplateId,
  CanvasBoardRecord,
  CanvasCard,
  CanvasDigest,
  CanvasPhase,
  CanvasSessionPayload,
  CanvasSessionSummary,
  CanvasThreadSummary,
  CanvasTraceStep,
  DiagramKind,
  DiscoveryQuestion,
  ExcalidrawLikeElement,
  QuotedCanvasElement,
  SemanticBoardPatch,
} from '../components/canvas/types'
import type { StagedAttachment } from '../components/chat/ChatComposer'
import { Button } from '../components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '../components/ui/dialog'
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from '../components/ui/resizable'
import { Tabs, TabsList, TabsTrigger } from '../components/ui/tabs'
import { ProjectVaultDialog } from '../components/vault/ProjectVaultDialog'
import {
  ApiError,
  bootstrapDiscoveryCanvasApi,
  cancelCanvasTurnApi,
  canvasSessionsQueryKey,
  compactConversationApi,
  createCanvasBoardApi,
  createCanvasBoardsBatchApi,
  createCanvasSessionApi,
  createCanvasThreadLightweightApi,
  deleteCanvasBoardApi,
  deleteCanvasThreadApi,
  extractTemporaryFileApi,
  getCanvasBoardApi,
  getEffectiveIdToken,
  getProjectCanvasApi,
  isTransientNetworkError,
  listCanvasSessionsApi,
  performCanvasActionApi,
  projectCanvasQueryKey,
  renameCanvasSessionApi,
  resumeCanvasTurnStreamApi,
  rewindCanvasApi,
  fetchUsageSummaryApi,
  saveCanvasBoardApi,
  streamCanvasTurnApi,
  syncCanvasGraphApi,
  updateConversationApi,
  updateProjectApi,
  visualReviewCanvasBoardApi,
  type CanvasStreamHandlers,
  type CanvasTurnDonePayload,
} from '../lib/api'
import { getCachedQuery } from '../lib/queryCache'
import { useAuth } from '../lib/auth'
import { MODELS, modelSupportsVision } from '../lib/modelCatalog'
import { collectCanvasVisitedResources } from '../lib/visitedResources'
import {
  API_KEY_TTL_DAYS,
  getLlmByokKey,
  getSerpApiKey,
  loadWorkspaceState,
  runThemeViewTransition,
  saveWorkspaceState,
  setAppTheme,
  setSerpApiKey,
  subscribeApiKeys,
  subscribeAppTheme,
  type EffortLevel,
  type ExecutionMode,
} from '../lib/workspaceStore'

function createBlankLocalBoard(): CanvasBoardRecord {
  return {
    board_uuid: 'local-blank-board',
    session_uuid: 'local-blank-session',
    project_uuid: 'new',
    phase: 'inception',
    title: 'User Journey',
    diagram_kind: 'flowchart',
    ordinal: 0,
    scene_json: { elements: [], appState: {} },
    semantic_index_json: {
      direction: 'LR',
      frames: [],
      nodes: [],
      edges: [],
      mermaid: '',
    },
    revision: 1,
  }
}

async function readFileAsDataUrl(file: File): Promise<string> {
  return await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
    reader.onerror = () => reject(new Error(`Failed to read ${file.name}`))
    reader.readAsDataURL(file)
  })
}

async function readFileAsTextSnippet(file: File): Promise<string> {
  const txt = await file.text()
  return txt.slice(0, 12_000)
}

interface AgentSceneSnapshot {
  elements: ExcalidrawLikeElement[]
  summary: string
}

interface BoardAgentHistory {
  past: AgentSceneSnapshot[]
  future: AgentSceneSnapshot[]
}

const MAX_AGENT_HISTORY = 20

export function DiscoveryCanvasPage(): React.ReactElement {
  const { projectId } = useParams<{ projectId?: string }>()
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedConvoUuid = searchParams.get('convo')
  const requestedSessionUuid = searchParams.get('session')
  const requestedBoardUuid = searchParams.get('board')
  const requestedNewChat = searchParams.get('newChat') === '1'
  const navigate = useNavigate()
  const { user, loading: authLoading } = useAuth()

  const initialStore = useMemo(() => loadWorkspaceState(), [])
  const [theme, setTheme] = useState<'light' | 'dark'>(initialStore.theme)
  const [executionMode, setExecutionMode] = useState<ExecutionMode>('managed')
  const [settingsDialogOpen, setSettingsDialogOpen] = useState(false)
  const [settingsTab, setSettingsTab] = useState<WorkspaceSettingsTab>('general')
  const [hasSerpApiKey, setHasSerpApiKey] = useState<boolean>(() => Boolean(getSerpApiKey()))
  const [serpPromptOpen, setSerpPromptOpen] = useState(false)
  const [serpPromptDraft, setSerpPromptDraft] = useState('')
  const pendingAfterSerpRef = useRef<((useWebSearch: boolean) => Promise<void>) | null>(null)
  const [selectedModel, setSelectedModel] = useState<string>(
    () =>
      MODELS.find((m) => m.id === 'nvidia/nemotron-3.5-lightning:free')?.id ||
      MODELS.find((m) => m.tier === 'light')?.id ||
      'nvidia/nemotron-3.5-lightning:free',
  )
  const [selectedEffort, setSelectedEffort] = useState<EffortLevel>('medium')
  const [webSearchEnabled, setWebSearchEnabled] = useState<boolean>(false)
  const [draftThread, setDraftThread] = useState<{
    boardUuid: string | null
    boardTitle: string | null
    title: string
  } | null>(null)
  const [syncingGraph, setSyncingGraph] = useState(false)
  const [pendingGraphCount, setPendingGraphCount] = useState(0)

  const initialCachedCanvas = useMemo(
    () =>
      projectId
        ? getCachedQuery<CanvasSessionPayload>(
            projectCanvasQueryKey(projectId, {
              sessionUuid: requestedSessionUuid,
              convoUuid: requestedConvoUuid,
              lazy: true,
            }),
          )
        : null,
    // Read once on mount for instant SWR hydration; the load effect below handles key changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  )
  const initialCachedSessions = useMemo(
    () =>
      projectId
        ? getCachedQuery<CanvasSessionSummary[]>(canvasSessionsQueryKey(projectId))
        : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  )

  const [sessionData, setSessionData] = useState<CanvasSessionPayload | null>(initialCachedCanvas)
  const [canvasSessions, setCanvasSessions] = useState<CanvasSessionSummary[]>(
    initialCachedSessions || [],
  )
  const canvasVisitedResources = useMemo(
    () =>
      collectCanvasVisitedResources(
        sessionData?.state.visited_resources,
        sessionData?.messages || [],
        sessionData?.state.cards || [],
      ),
    [sessionData],
  )
  const [loadingSession, setLoadingSession] = useState<boolean>(
    Boolean(projectId) && initialCachedCanvas === null,
  )
  const [loadError, setLoadError] = useState<string | null>(null)
  const [promptDismissed, setPromptDismissed] = useState<boolean>(false)

  const [promptInput, setPromptInput] = useState('')
  const [stagedAttachments, setStagedAttachments] = useState<StagedAttachment[]>([])
  const [quotedElements, setQuotedElements] = useState<QuotedCanvasElement[]>([])
  const [extractingAttachment, setExtractingAttachment] = useState(false)
  const [sending, setSending] = useState(false)
  const [bootstrapping, setBootstrapping] = useState(false)
  const [streamingText, setStreamingText] = useState('')
  const [streamingTraces, setStreamingTraces] = useState<CanvasTraceStep[]>([])
  const [savingBoard, setSavingBoard] = useState(false)
  const [busyCardAction, setBusyCardAction] = useState(false)
  const [compactingConvo, setCompactingConvo] = useState(false)
  const [creatingThread, setCreatingThread] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [webSearchNotice, setWebSearchNotice] = useState<{
    message: string
    isQuotaLimit: boolean
  } | null>(null)

  const [knowledgeDrawerOpen, setKnowledgeDrawerOpen] = useState(false)
  const [vaultDialogOpen, setVaultDialogOpen] = useState(false)
  const [manageAccessOpen, setManageAccessOpen] = useState(false)
  const [managedWebSearchEnabled, setManagedWebSearchEnabled] = useState(false)
  const [mobilePane, setMobilePane] = useState<'canvas' | 'chat'>('canvas')
  const [chatCollapsed, setChatCollapsed] = useState(false)
  const [agentHistoryByBoard, setAgentHistoryByBoard] = useState<Record<string, BoardAgentHistory>>({})
  const [visualReviewStatus, setVisualReviewStatus] = useState<VisualReviewStatus | null>(null)
  const [isDesktop, setIsDesktop] = useState<boolean>(() =>
    typeof window === 'undefined' ? true : window.innerWidth >= 1024,
  )
  const [rewinding, setRewinding] = useState(false)
  const [rewindNotice, setRewindNotice] = useState<string | null>(null)
  const [boardReloadVersion, setBoardReloadVersion] = useState(0)

  const boardRef = useRef<ExcalidrawBoardHandle | null>(null)
  const chatPanelRef = usePanelRef()
  const abortRef = useRef<AbortController | null>(null)
  const activeTurnIdRef = useRef<string | null>(null)
  const bootstrappedProjectIdRef = useRef<string | null>(null)
  const loadedProjectIdRef = useRef<string | null>(null)
  const userTokenRef = useRef<string | null>(user?.idToken ?? null)
  const lastTurnPromptRef = useRef<string>('')
  const visualReviewSeqRef = useRef<number>(0)
  const visualStatusTimerRef = useRef<number | null>(null)
  const boardRevisionsRef = useRef<Record<string, number>>({})
  const boardHasSemanticNodesRef = useRef<Record<string, boolean>>({})
  const appliedPatchKeysRef = useRef<Set<string>>(new Set())
  const saveQueueByBoardRef = useRef<Record<string, Promise<void>>>({})
  const pendingResumeTurnRef = useRef<{ projectUuid: string; turnId: string } | null>(null)
  const pendingBootstrapTurnRef = useRef<{
    projectUuid: string
    query: string
    attachments: StagedAttachment[]
    webSearchOverride?: boolean
  } | null>(null)

  userTokenRef.current = user?.idToken ?? null
  const userUid = user?.uid ?? null

  // Theme subscription
  useEffect(() => {
    return subscribeAppTheme((next) => setTheme(next))
  }, [])

  // API key subscription (persisted in localStorage for 30 days)
  useEffect(() => {
    setHasSerpApiKey(Boolean(getSerpApiKey()))
    return subscribeApiKeys(() => setHasSerpApiKey(Boolean(getSerpApiKey())))
  }, [])

  const openSettingsTab = useCallback((tab: WorkspaceSettingsTab) => {
    setSettingsTab(tab)
    setSettingsDialogOpen(true)
  }, [])

  // Responsive viewport listener
  useEffect(() => {
    const onResize = () => setIsDesktop(window.innerWidth >= 1024)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  const handleSetTheme = useCallback(
    (next: 'light' | 'dark', event: React.MouseEvent<HTMLElement>) => {
      if (next === theme) return
      void runThemeViewTransition(event, () => {
        const store = loadWorkspaceState()
        saveWorkspaceState({ ...store, theme: next })
        setAppTheme(next)
        setTheme(next)
      })
    },
    [theme],
  )

  const handleToggleTheme = useCallback(
    (event: React.MouseEvent<HTMLElement>) => {
      handleSetTheme(theme === 'dark' ? 'light' : 'dark', event)
    },
    [handleSetTheme, theme],
  )

  // Redirect unauthenticated users cleanly
  useEffect(() => {
    if (!authLoading && !user) {
      navigate('/login', { replace: true })
    }
  }, [authLoading, user, navigate])

  // Load existing project canvas session when `projectId` or requested session/convo changes
  useEffect(() => {
    const loadKey = projectId
      ? `${projectId}:${requestedSessionUuid || ''}:${requestedConvoUuid || ''}`
      : null
    if (!projectId || !loadKey) {
      loadedProjectIdRef.current = null
      setSessionData(null)
      setCanvasSessions([])
      setLoadingSession(false)
      return
    }
    if (authLoading || !userUid) {
      return
    }
    if (bootstrappedProjectIdRef.current === projectId) {
      bootstrappedProjectIdRef.current = null
      loadedProjectIdRef.current = loadKey
      setLoadingSession(false)
      return
    }
    if (loadedProjectIdRef.current === loadKey) {
      setLoadingSession(false)
      return
    }

    let cancelled = false
    const cachedSnap = getCachedQuery<CanvasSessionPayload>(
      projectCanvasQueryKey(projectId, {
        sessionUuid: requestedSessionUuid,
        convoUuid: requestedConvoUuid,
        lazy: true,
      }),
    )
    const cachedSessList = getCachedQuery<CanvasSessionSummary[]>(
      canvasSessionsQueryKey(projectId),
    )
    if (cachedSnap) {
      setSessionData(cachedSnap)
      if (cachedSessList) setCanvasSessions(cachedSessList)
      setLoadingSession(false)
    } else {
      setLoadingSession(true)
    }
    setLoadError(null)
    void (async () => {
      try {
        const token = getEffectiveIdToken(userTokenRef.current)
        const [data, sessionsList] = await Promise.all([
          getProjectCanvasApi(token, projectId, {
            sessionUuid: requestedSessionUuid,
            convoUuid: requestedConvoUuid,
            lazy: true,
          }),
          listCanvasSessionsApi(token, projectId).catch(() => []),
        ])
        let hydratedData = data
        if (requestedBoardUuid) {
          const targetBoard = data.boards.find((b) => b.board_uuid === requestedBoardUuid)
          if (targetBoard) {
            let fullBoard = targetBoard
            if (targetBoard.scene_loaded === false) {
              try {
                fullBoard = await getCanvasBoardApi(token, projectId, requestedBoardUuid)
              } catch {
                // keep metadata if fetch fails
              }
            }
            hydratedData = {
              ...data,
              phase: fullBoard.phase,
              active_board_uuid: fullBoard.board_uuid,
              boards: data.boards.map((b) => (b.board_uuid === fullBoard.board_uuid ? fullBoard : b)),
            }
          }
        }
        if (!cancelled) {
          loadedProjectIdRef.current = loadKey
          setSessionData(hydratedData)
          setCanvasSessions(sessionsList)
          if (requestedNewChat) {
            const targetBoard = requestedBoardUuid
              ? hydratedData.boards.find((b) => b.board_uuid === requestedBoardUuid) || null
              : hydratedData.boards.find((b) => b.board_uuid === hydratedData.active_board_uuid) || null
            const bTitle = targetBoard?.title || null
            setDraftThread({
              boardUuid: targetBoard ? targetBoard.board_uuid : null,
              boardTitle: bTitle,
              title: bTitle ? `${bTitle} — New Chat` : 'New Chat',
            })
            setSearchParams(
              (prev) => {
                const next = new URLSearchParams(prev)
                next.delete('newChat')
                return next
              },
              { replace: true },
            )
          } else {
            setDraftThread(null)
          }
          if (hydratedData.active_turn_id && !requestedNewChat) {
            pendingResumeTurnRef.current = { projectUuid: projectId, turnId: hydratedData.active_turn_id }
          }
        }
      } catch (err) {
        if (!cancelled) {
          setLoadError(err instanceof Error ? err.message : 'Failed to load discovery canvas')
        }
      } finally {
        if (!cancelled) {
          setLoadingSession(false)
        }
      }
    })()

    return () => {
      cancelled = true
    }
  }, [projectId, requestedSessionUuid, requestedConvoUuid, requestedBoardUuid, requestedNewChat, setSearchParams, authLoading, userUid])

  const localBlankBoard = useMemo(() => createBlankLocalBoard(), [])
  const activeBoard: CanvasBoardRecord = useMemo(() => {
    if (!sessionData || sessionData.boards.length === 0) return localBlankBoard
    return (
      sessionData.boards.find((b) => b.board_uuid === sessionData.active_board_uuid) ||
      sessionData.boards[0]
    )
  }, [sessionData, localBlankBoard])

  const handleUploadFiles = useCallback(
    async (files: FileList | File[] | null) => {
      const fileArray = files ? Array.from(files) : []
      if (fileArray.length === 0) return
      setExtractingAttachment(true)
      setActionError(null)
      try {
        const token = user ? getEffectiveIdToken(user.idToken) : ''
        const nextItems: StagedAttachment[] = []
        for (const file of fileArray) {
          const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
          if (file.type.startsWith('image/')) {
            const dataUrl = await readFileAsDataUrl(file)
            nextItems.push({
              id,
              name: file.name,
              size_bytes: file.size,
              temporary: true,
              image_data_url: dataUrl,
            })
          } else if (projectId && token) {
            const extracted = await extractTemporaryFileApi(token, projectId, file)
            nextItems.push({
              id,
              name: extracted.name,
              size_bytes: extracted.size_bytes,
              temporary: true,
              content: extracted.content,
            })
          } else {
            const snippet = await readFileAsTextSnippet(file)
            nextItems.push({
              id,
              name: file.name,
              size_bytes: file.size,
              temporary: true,
              content: snippet,
            })
          }
        }
        setStagedAttachments((prev) => [...prev, ...nextItems].slice(0, 5))
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to attach file')
      } finally {
        setExtractingAttachment(false)
      }
    },
    [projectId, user],
  )

  const handleRemoveAttachment = useCallback((id: string) => {
    setStagedAttachments((prev) => prev.filter((a) => a.id !== id))
  }, [])

  useEffect(() => {
    if (!sessionData?.boards) return
    for (const b of sessionData.boards) {
      const prevRev = boardRevisionsRef.current[b.board_uuid]
      if (prevRev === undefined || b.revision > prevRev) {
        boardRevisionsRef.current[b.board_uuid] = b.revision
      }
      boardHasSemanticNodesRef.current[b.board_uuid] =
        (b.semantic_index_json?.nodes?.length ?? 0) > 0
    }
  }, [sessionData?.boards])

  const handleSaveBoard = useCallback(
    async (
      boardUuid: string,
      sceneJson: { elements: ExcalidrawLikeElement[]; appState: Record<string, unknown> },
      digest: CanvasDigest,
      force = false,
      projectOverride?: string,
    ) => {
      const targetProj = projectOverride || projectId
      if (!targetProj || !user || boardUuid === 'local-blank-board') return

      const prevChain = saveQueueByBoardRef.current[boardUuid] ?? Promise.resolve()
      const run = prevChain.then(async () => {
        const targetHasSemanticNodes = Boolean(boardHasSemanticNodesRef.current[boardUuid])
        if (
          !force &&
          targetHasSemanticNodes &&
          sceneJson.elements.length === 0 &&
          digest.nodes.length === 0
        ) {
          return
        }
        setSavingBoard(true)
        try {
          const token = getEffectiveIdToken(userTokenRef.current ?? user.idToken)
          const basePayload = {
            scene_json: sceneJson,
            semantic_index_json: {
              direction: digest.direction,
              frames: digest.frames,
              nodes: digest.nodes,
              edges: digest.edges,
            },
          }
          const expectedRevision = boardRevisionsRef.current[boardUuid]
          let updated: CanvasBoardRecord
          try {
            updated = await saveCanvasBoardApi(token, targetProj, boardUuid, {
              ...basePayload,
              expected_revision: force ? undefined : expectedRevision,
              force,
            })
          } catch (err) {
            if (!force && err instanceof ApiError && err.status === 409) {
              // Server revision is newer (e.g., an agent turn landed while this autosave was in flight).
              // Drop the stale autosave instead of force-overwriting the newer board.
              console.warn('Dropped stale board autosave after revision conflict (409)')
              return
            }
            throw err
          }
          boardRevisionsRef.current[updated.board_uuid] = updated.revision
          boardHasSemanticNodesRef.current[updated.board_uuid] =
            (updated.semantic_index_json?.nodes?.length ?? 0) > 0
          setSessionData((prev) => {
            if (!prev) return prev
            return {
              ...prev,
              boards: prev.boards.map((b) => (b.board_uuid === updated.board_uuid ? updated : b)),
            }
          })
        } catch (err) {
          console.warn('Board autosave error:', err)
        } finally {
          setSavingBoard(false)
        }
      })
      saveQueueByBoardRef.current[boardUuid] = run.catch(() => {})
      return run
    },
    [projectId, user],
  )

  const applyDonePayload = useCallback(
    (done: CanvasTurnDonePayload | null) => {
      if (!done || !user) return
      let boardToHydrate: CanvasBoardRecord | null = null
      if (done.boards && done.boards.length > 0) {
        const targetId = done.active_board_uuid || done.boards[0]?.board_uuid
        const targetBoard = done.boards.find((b) => b.board_uuid === targetId) || null
        if (targetBoard) {
          const prevRev = boardRevisionsRef.current[targetBoard.board_uuid] ?? 0
          const patchKey = `${targetBoard.board_uuid}:${targetBoard.revision}`
          const sem = targetBoard.semantic_index_json
          const hasNodes = Boolean(sem?.nodes && sem.nodes.length > 0)
          if (
            targetBoard.revision > prevRev &&
            hasNodes &&
            !appliedPatchKeysRef.current.has(patchKey)
          ) {
            appliedPatchKeysRef.current.add(patchKey)
            boardToHydrate = targetBoard
          }
        }
        for (const b of done.boards) {
          const curRev = boardRevisionsRef.current[b.board_uuid]
          if (curRev === undefined || b.revision > curRev) {
            boardRevisionsRef.current[b.board_uuid] = b.revision
          }
          boardHasSemanticNodesRef.current[b.board_uuid] =
            (b.semantic_index_json?.nodes?.length ?? 0) > 0
        }
      }
      setSessionData((prev) => {
        if (!prev) return prev
        const alreadyHasAi = prev.messages.some((m) => m.message_uuid === done.ai_message_uuid)
        const nextMessages = alreadyHasAi
          ? prev.messages.map((m) =>
              m.message_uuid === done.ai_message_uuid
                ? {
                    ...m,
                    content: done.answer,
                    status: 'answered' as const,
                    input_tokens: done.metrics?.input_tokens || m.input_tokens,
                    output_tokens: done.metrics?.output_tokens || m.output_tokens,
                  }
                : m,
            )
          : [
              ...prev.messages,
              {
                message_uuid: done.ai_message_uuid,
                convo_uuid: prev.convo_uuid,
                user_uuid: user.uid,
                content: done.answer,
                type: 'ai' as const,
                status: 'answered' as const,
                mode: executionMode,
                model: selectedModel,
                input_tokens: done.metrics?.input_tokens || 0,
                output_tokens: done.metrics?.output_tokens || 0,
                created_at: new Date().toISOString(),
              },
            ]
        const rawNextBoards =
          done.boards && done.boards.length > 0
            ? done.boards.map((incoming) => {
                const existing = prev.boards.find((b) => b.board_uuid === incoming.board_uuid)
                const incomingHasEls = Boolean(incoming.scene_json?.elements?.length)
                if (!incomingHasEls && existing?.scene_json?.elements?.length && incoming.revision <= existing.revision) {
                  return { ...incoming, scene_json: existing.scene_json }
                }
                return incoming
              })
            : prev.boards
        const nextBoards = done.board_memory
          ? rawNextBoards.map((b) =>
              b.board_uuid === done.board_memory?.board_uuid
                ? {
                    ...b,
                    memory_summary: done.board_memory.memory_summary,
                    memory_updated_at: done.board_memory.memory_updated_at ?? b.memory_updated_at,
                  }
                : b,
            )
          : rawNextBoards
        const mergedVisited =
          Array.isArray(done.visited_resources) && done.visited_resources.length > 0
            ? done.visited_resources
            : done.state?.visited_resources
        const nextState = mergedVisited
          ? { ...done.state, visited_resources: mergedVisited }
          : done.state
        const nextWindow =
          done.window || done.compaction
            ? {
                ...(prev.window || {
                  compacted_message_count: 0,
                  message_count: nextMessages.length,
                  max_messages: 200,
                  window_full: false,
                }),
                ...(done.window || {}),
                summary:
                  done.compaction?.summary !== undefined
                    ? done.compaction.summary
                    : (done.window?.summary ?? prev.window?.summary ?? null),
                compacted_message_count:
                  done.window?.compacted_message_count ??
                  done.compaction?.compacted_message_count ??
                  prev.window?.compacted_message_count ??
                  0,
                compacted_at:
                  done.compaction?.compacted_at ??
                  done.window?.compacted_at ??
                  prev.window?.compacted_at ??
                  null,
              }
            : prev.window
        const nextConvoTitle =
          (done.generated_title && done.generated_title.trim()) ||
          (done.conversation_title && done.conversation_title.trim()) ||
          prev.conversation_title
        const nextThreads =
          nextConvoTitle && prev.threads
            ? prev.threads.map((t) =>
                t.convo_uuid === (done.convo_uuid || prev.convo_uuid)
                  ? { ...t, title: nextConvoTitle, message_count: Math.max(t.message_count, nextMessages.length) }
                  : t,
              )
            : prev.threads
        return {
          ...prev,
          active_turn_id: null,
          project_name: done.project_name || prev.project_name,
          conversation_title: nextConvoTitle,
          threads: nextThreads,
          phase: done.phase,
          active_board_uuid: done.active_board_uuid,
          boards: nextBoards,
          state: nextState,
          window: nextWindow,
          doc_count: done.doc_count ?? prev.doc_count,
          graph_node_count: done.graph_sync?.total_nodes ?? prev.graph_node_count,
          messages: nextMessages,
        }
      })
      if (typeof done.graph_sync?.pending_nodes === 'number') {
        setPendingGraphCount(done.graph_sync.pending_nodes)
      } else {
        setPendingGraphCount(done.state?.pending_graph_updates?.nodes?.length ?? 0)
      }

      if (boardToHydrate && boardToHydrate.semantic_index_json) {
        const recoveredBoard = boardToHydrate
        const sem = recoveredBoard.semantic_index_json
        window.requestAnimationFrame(() => {
          void (async () => {
            if (!boardRef.current) return
            const mergedEls = await boardRef.current.applyPatch({
              board_uuid: recoveredBoard.board_uuid,
              direction: sem.direction || 'LR',
              upsert_frames: sem.frames || [],
              upsert_nodes: sem.nodes || [],
              upsert_edges: sem.edges || [],
              remove_ids: [],
              summary: 'Synced board after reconnect',
              semantic_index: sem,
              revision: recoveredBoard.revision,
            })
            if (mergedEls && mergedEls.length > 0 && boardRef.current) {
              const nextDigest = boardRef.current.getDigest()
              const scene = {
                elements: mergedEls,
                appState: boardRef.current.getCurrentScene().appState,
              }
              await handleSaveBoard(
                recoveredBoard.board_uuid,
                scene,
                nextDigest,
                true,
                done.project_uuid,
              )
            }
          })()
        })
      }
    },
    [executionMode, handleSaveBoard, selectedModel, user],
  )

  const setTimedVisualStatus = useCallback((next: VisualReviewStatus | null, clearAfterMs?: number) => {
    if (visualStatusTimerRef.current) {
      window.clearTimeout(visualStatusTimerRef.current)
      visualStatusTimerRef.current = null
    }
    setVisualReviewStatus(next)
    if (next && clearAfterMs && clearAfterMs > 0) {
      visualStatusTimerRef.current = window.setTimeout(() => {
        setVisualReviewStatus(null)
        visualStatusTimerRef.current = null
      }, clearAfterMs)
    }
  }, [])

  const runVisualSelfCorrection = useCallback(
    async (targetProjectId: string, targetBoardUuid: string, lastPrompt: string) => {
      if (!boardRef.current || !userTokenRef.current) return
      const seq = ++visualReviewSeqRef.current
      // Give Excalidraw a beat to paint fonts & ELK layout before exporting PNG
      await new Promise((resolve) => window.setTimeout(resolve, 160))
      if (seq !== visualReviewSeqRef.current || !boardRef.current) return

      const snapshot = await boardRef.current.exportFreehandSnapshot()
      if (!snapshot || seq !== visualReviewSeqRef.current) return

      setTimedVisualStatus({ state: 'checking', message: 'Visual check…' })
      try {
        const token = getEffectiveIdToken(userTokenRef.current)
        const byokKey = executionMode === 'byok' ? getLlmByokKey() : null
        const review = await visualReviewCanvasBoardApi(token, targetProjectId, targetBoardUuid, {
          snapshot_data_url: snapshot,
          last_user_prompt: lastPrompt,
          mode: executionMode,
          model: executionMode === 'byok' ? selectedModel : null,
          byokKey,
        })
        if (seq !== visualReviewSeqRef.current || !boardRef.current) return

        if (review.status === 'repaired' && review.patch) {
          const preRepairElements = (boardRef.current.getCurrentScene().elements || []).map((el) => ({
            ...el,
          }))
          const repairedEls = await boardRef.current.applyPatch(review.patch)
          if (seq !== visualReviewSeqRef.current || !boardRef.current) return
          if (repairedEls && repairedEls.length > 0) {
            const repairLabel =
              review.issues.length > 0
                ? `Visual self-correction (${review.issues[0].slice(0, 60)})`
                : 'Visual self-correction'
            setAgentHistoryByBoard((prev) => {
              const current = prev[targetBoardUuid] || { past: [], future: [] }
              const nextPast = [
                ...current.past,
                { elements: preRepairElements, summary: repairLabel },
              ].slice(-MAX_AGENT_HISTORY)
              return {
                ...prev,
                [targetBoardUuid]: { past: nextPast, future: [] },
              }
            })
            const nextDigest = boardRef.current.getDigest()
            const repairedScene = {
              elements: repairedEls,
              appState: boardRef.current.getCurrentScene().appState,
            }
            if (review.patch?.revision !== undefined) {
              boardRevisionsRef.current[targetBoardUuid] = review.patch.revision
            }
            setSessionData((prev) =>
              prev
                ? {
                    ...prev,
                    boards: prev.boards.map((b) =>
                      b.board_uuid === targetBoardUuid
                        ? {
                            ...b,
                            revision: review.patch?.revision ?? b.revision,
                            scene_json: repairedScene,
                            semantic_index_json: review.patch?.semantic_index ?? b.semantic_index_json,
                          }
                        : b,
                    ),
                  }
                : prev,
            )
            void handleSaveBoard(targetBoardUuid, repairedScene, nextDigest, true, targetProjectId)
            const issueCount = Math.max(1, review.issues.length)
            setTimedVisualStatus(
              {
                state: 'repaired',
                message: `Visual check fixed ${issueCount} ${issueCount === 1 ? 'issue' : 'issues'}`,
              },
              4500,
            )
            return
          }
        }
        setTimedVisualStatus({ state: 'passed', message: 'Visual check passed' }, 2200)
      } catch (err) {
        console.warn('Visual self-correction skipped:', err)
        if (seq === visualReviewSeqRef.current) {
          setTimedVisualStatus(null)
        }
      }
    },
    [executionMode, handleSaveBoard, selectedModel, setTimedVisualStatus],
  )

  const buildStreamHandlers = useCallback(
    (targetProjectId: string, signal: AbortSignal): CanvasStreamHandlers => ({
      signal,
      onReconnect() {
        // Server replays full buffered `streaming_text` on reconnect; clear local accumulator to avoid doubling.
        setStreamingText('')
      },
      onInit(init) {
        if (init.turn_id || init.ai_message_uuid) {
          activeTurnIdRef.current = init.turn_id || init.ai_message_uuid || null
        }
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                project_name: init.project_name || prev.project_name,
                phase: init.phase ?? prev.phase,
                active_board_uuid:
                  init.active_board_uuid !== undefined
                    ? init.active_board_uuid
                    : prev.active_board_uuid,
              }
            : prev,
        )
      },
      onTrace(step) {
        setStreamingTraces((prev) => {
          const idx = prev.findIndex((t) => t.id === step.id)
          if (idx >= 0) {
            const copy = [...prev]
            copy[idx] = step
            return copy
          }
          return [...prev, step]
        })
        if (step.status === 'error') {
          const combined = `${step.title || ''} ${step.detail || ''}`.toLowerCase()
          const isQuota =
            combined.includes('serpapi') ||
            combined.includes('serp_search') ||
            combined.includes('hourly limit') ||
            combined.includes('monthly limit') ||
            combined.includes('quota exceeded')
          if (isQuota || step.kind === 'web_search') {
            const detailText = (step.detail || step.title || 'Web lookup failed.').trim()
            setWebSearchNotice({
              message: isQuota
                ? `Web search paused: ${detailText}`
                : `Web lookup issue: ${detailText}`,
              isQuotaLimit: isQuota,
            })
          }
        } else if (step.status === 'done' && step.kind === 'web_search') {
          setWebSearchNotice((prev) => (prev?.isQuotaLimit ? null : prev))
        }
      },
      onBoardCreated(board) {
        boardRevisionsRef.current[board.board_uuid] = board.revision
        boardHasSemanticNodesRef.current[board.board_uuid] =
          (board.semantic_index_json?.nodes?.length ?? 0) > 0
        setSessionData((prev) => {
          if (!prev) return prev
          const exists = prev.boards.some((b) => b.board_uuid === board.board_uuid)
          return {
            ...prev,
            active_board_uuid: board.board_uuid,
            phase: board.phase,
            boards: exists
              ? prev.boards.map((b) => (b.board_uuid === board.board_uuid ? board : b))
              : [...prev.boards, board],
          }
        })
      },
      onBoardSwitched(boardUuid) {
        setSessionData((prev) =>
          prev ? { ...prev, active_board_uuid: boardUuid } : prev,
        )
      },
      onPatch(patch: SemanticBoardPatch) {
        const patchKey =
          patch.revision !== undefined ? `${patch.board_uuid}:${patch.revision}` : null
        if (patchKey && appliedPatchKeysRef.current.has(patchKey)) {
          return
        }
        if (patchKey) {
          appliedPatchKeysRef.current.add(patchKey)
        }
        if (patch.revision !== undefined) {
          boardRevisionsRef.current[patch.board_uuid] = patch.revision
        }
        setSessionData((prev) => {
          if (!prev) return prev
          return {
            ...prev,
            active_board_uuid: patch.board_uuid,
            boards: prev.boards.map((b) =>
              b.board_uuid === patch.board_uuid
                ? {
                    ...b,
                    revision: patch.revision ?? b.revision,
                    semantic_index_json: patch.semantic_index ?? b.semantic_index_json,
                  }
                : b,
            ),
          }
        })
        window.requestAnimationFrame(() => {
          void (async () => {
            const prePatchElements = (boardRef.current?.getCurrentScene().elements || []).map((el) => ({
              ...el,
            }))
            const mergedEls = await boardRef.current?.applyPatch(patch)
            if (mergedEls && mergedEls.length > 0 && boardRef.current) {
              const editSummary = (patch.summary || 'Agent diagram update').trim()
              setAgentHistoryByBoard((prev) => {
                const current = prev[patch.board_uuid] || { past: [], future: [] }
                const nextPast = [
                  ...current.past,
                  { elements: prePatchElements, summary: editSummary },
                ].slice(-MAX_AGENT_HISTORY)
                return {
                  ...prev,
                  [patch.board_uuid]: { past: nextPast, future: [] },
                }
              })
              setSessionData((prev) => {
                if (!prev) return prev
                return {
                  ...prev,
                  boards: prev.boards.map((b) =>
                    b.board_uuid === patch.board_uuid
                      ? {
                          ...b,
                          scene_json: {
                            ...(b.scene_json || {}),
                            elements: mergedEls,
                          },
                        }
                      : b,
                  ),
                }
              })
              const nextDigest = boardRef.current.getDigest()
              const scene = {
                elements: mergedEls,
                appState: boardRef.current.getCurrentScene().appState,
              }
              await handleSaveBoard(patch.board_uuid, scene, nextDigest, true, targetProjectId)
            }
          })()
        })
      },
      onCard(card: CanvasCard) {
        if (card.kind === 'phase_transition') return
        setSessionData((prev) => {
          if (!prev) return prev
          if (prev.state.cards.some((c) => c.card_id === card.card_id)) return prev
          return {
            ...prev,
            state: {
              ...prev.state,
              cards: [...prev.state.cards, card],
            },
          }
        })
      },
      onChecklistUpdated(features) {
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                state: {
                  ...prev.state,
                  features,
                },
              }
            : prev,
        )
      },
      onQuestions(questions: DiscoveryQuestion[]) {
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                state: {
                  ...prev.state,
                  pending_questions: questions,
                },
              }
            : prev,
        )
      },
      onGraphSynced(info) {
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                graph_node_count: info.total_nodes,
              }
            : prev,
        )
        setPendingGraphCount(0)
      },
      onGraphPending(info) {
        setPendingGraphCount(info.pending_nodes)
      },
      onToken(delta) {
        setStreamingText((prev) => prev + delta)
      },
    }),
    [handleSaveBoard],
  )

  const executeDiscoveryTurn = useCallback(
    async (
      targetProjectId: string,
      queryText: string,
      attachments: StagedAttachment[],
      currentSession?: CanvasSessionPayload | null,
      quotes: QuotedCanvasElement[] = [],
      webSearchOverride?: boolean,
      answeredQuestionIds: string[] = [],
    ) => {
      if (!user || !queryText.trim()) return
      const effSession = currentSession ?? sessionData
      const activeDraft = !currentSession ? draftThread : null
      const effBoardUuid = activeDraft
        ? activeDraft.boardUuid ?? effSession?.active_board_uuid ?? null
        : effSession?.active_board_uuid || null
      const effPhase = effSession?.phase || 'inception'

      const digest = boardRef.current ? boardRef.current.getDigest(true) : null
      let freehandSnapshot: string | null = null
      // Only capture a PNG snapshot when unlabeled freehand strokes exist AND the chosen model supports vision.
      if (digest?.has_unlabeled_freehand && modelSupportsVision(selectedModel) && boardRef.current) {
        freehandSnapshot = await boardRef.current.exportFreehandSnapshot()
      }
      lastTurnPromptRef.current = queryText.trim()
      visualReviewSeqRef.current += 1
      setTimedVisualStatus(null)

      const persistedQuery =
        quotes.length > 0
          ? `[Quoted from diagram: ${quotes.map((q) => q.label).join(' · ')}]\n${queryText}`
          : queryText

      setSending(true)
      setStreamingText('')
      setStreamingTraces([])
      setActionError(null)
      const controller = new AbortController()
      abortRef.current = controller
      activeTurnIdRef.current = null

      try {
        const token = getEffectiveIdToken(user.idToken)
        const byokKey = executionMode === 'byok' ? getLlmByokKey() : null
        const serpKey = getSerpApiKey() || null

        let targetConvoUuid = effSession?.convo_uuid ?? null
        let createdDraftResult:
          | Awaited<ReturnType<typeof createCanvasThreadLightweightApi>>
          | null = null
        if (activeDraft && effSession?.session_uuid) {
          createdDraftResult = await createCanvasThreadLightweightApi(token, targetProjectId, {
            session_uuid: effSession.session_uuid,
            board_uuid: activeDraft.boardUuid,
            visibility: 'shared',
          })
          targetConvoUuid = createdDraftResult.convo_uuid
          loadedProjectIdRef.current = `${targetProjectId}::${createdDraftResult.convo_uuid}`
          setDraftThread(null)
          setSearchParams({ convo: createdDraftResult.convo_uuid }, { replace: true })
          void listCanvasSessionsApi(token, targetProjectId)
            .then((updatedSessions) => setCanvasSessions(updatedSessions))
            .catch(() => {})
        }

        const optimisticHumanId = `temp-human-${Date.now()}`
        const answeredIdSet = new Set(answeredQuestionIds)
        setSessionData((prev) => {
          if (!prev) return prev
          const remainingQuestions =
            answeredIdSet.size > 0
              ? (prev.state.pending_questions || []).filter((q) => !answeredIdSet.has(q.id))
              : prev.state.pending_questions || []
          const optimisticMsg = {
            message_uuid: optimisticHumanId,
            convo_uuid: targetConvoUuid || prev.convo_uuid,
            user_uuid: user.uid,
            content: persistedQuery,
            type: 'human' as const,
            status: 'answered' as const,
            mode: executionMode,
            model: selectedModel,
            input_tokens: 0,
            output_tokens: 0,
            created_at: new Date().toISOString(),
          }
          if (createdDraftResult && 'lightweight' in createdDraftResult) {
            const nextThreads = [
              createdDraftResult.thread,
              ...(prev.threads || []).filter((t) => t.convo_uuid !== createdDraftResult.convo_uuid),
            ]
            return {
              ...prev,
              convo_uuid: createdDraftResult.convo_uuid,
              conversation_title: createdDraftResult.conversation_title,
              thread_board_uuid: createdDraftResult.thread_board_uuid,
              active_board_uuid: createdDraftResult.active_board_uuid ?? prev.active_board_uuid,
              phase: createdDraftResult.phase,
              threads: nextThreads,
              window: createdDraftResult.window,
              state: { ...prev.state, pending_questions: remainingQuestions },
              messages: [optimisticMsg],
            }
          }
          return {
            ...prev,
            state: { ...prev.state, pending_questions: remainingQuestions },
            messages: [...prev.messages, optimisticMsg],
          }
        })

        const done = await streamCanvasTurnApi(
          token,
          targetProjectId,
          {
            query: persistedQuery,
            session_uuid: effSession?.session_uuid ?? null,
            convo_uuid: targetConvoUuid,
            board_uuid: effBoardUuid,
            phase: effPhase,
            digest,
            quoted_elements: quotes,
            answered_question_ids: answeredQuestionIds,
            freehand_snapshot_data_url: freehandSnapshot,
            ephemeral_attachments: attachments.map((a) => ({
              name: a.name,
              size_bytes: a.size_bytes,
              content: a.content,
              image_data_url: a.image_data_url,
            })),
            mode: executionMode,
            model: selectedModel || undefined,
            effort: selectedEffort,
            web_search: webSearchOverride ?? webSearchEnabled,
            byokKey,
            serpKey,
          },
          buildStreamHandlers(targetProjectId, controller.signal),
        )
        applyDonePayload(done)
      } catch (err) {
        if ((err as { name?: string })?.name !== 'AbortError') {
          if (err instanceof ApiError && err.status === 409) {
            setSessionData((prev) =>
              prev
                ? {
                    ...prev,
                    window: {
                      ...(prev.window || {
                        compacted_message_count: 0,
                        message_count: prev.messages.length,
                        max_messages: 200,
                        window_full: true,
                      }),
                      window_full: true,
                    },
                  }
                : prev,
            )
          }
          setActionError(
            isTransientNetworkError(err)
              ? 'Connection lost while streaming the canvas turn. Refresh to check if it completed, or try again.'
              : err instanceof Error
                ? err.message
                : 'Discovery turn failed',
          )
        }
      } finally {
        setSending(false)
        setStreamingText('')
        setStreamingTraces([])
        abortRef.current = null
        activeTurnIdRef.current = null
      }
    },
    [
      applyDonePayload,
      buildStreamHandlers,
      draftThread,
      executionMode,
      selectedEffort,
      selectedModel,
      sessionData,
      setSearchParams,
      user,
      webSearchEnabled,
    ],
  )

  // Resume an in-flight canvas turn automatically after a page refresh
  useEffect(() => {
    const pending = pendingResumeTurnRef.current
    if (!pending || !projectId || pending.projectUuid !== projectId || !user || sending) return
    pendingResumeTurnRef.current = null
    const controller = new AbortController()
    abortRef.current = controller
    activeTurnIdRef.current = pending.turnId
    setSending(true)
    setStreamingText('')
    setStreamingTraces([])
    setActionError(null)
    void (async () => {
      try {
        const token = getEffectiveIdToken(user.idToken)
        const done = await resumeCanvasTurnStreamApi(
          token,
          pending.projectUuid,
          pending.turnId,
          buildStreamHandlers(pending.projectUuid, controller.signal),
          {
            sessionUuid: sessionData?.session_uuid,
            convoUuid: sessionData?.convo_uuid,
          },
        )
        applyDonePayload(done)
      } catch (err) {
        if ((err as { name?: string })?.name !== 'AbortError') {
          setActionError(
            isTransientNetworkError(err)
              ? 'Connection lost while reconnecting to the active canvas turn. Refresh to check its latest status.'
              : err instanceof Error
                ? err.message
                : 'Could not resume active canvas turn',
          )
        }
      } finally {
        setSending(false)
        setStreamingText('')
        setStreamingTraces([])
        abortRef.current = null
        activeTurnIdRef.current = null
      }
    })()
  }, [applyDonePayload, buildStreamHandlers, projectId, sending, sessionData, user])

  // Fire pending initial turn immediately after `/canvas/new` -> `/projects/:id/canvas` redirect
  useEffect(() => {
    const pending = pendingBootstrapTurnRef.current
    if (!pending || !projectId || pending.projectUuid !== projectId || !sessionData) return
    pendingBootstrapTurnRef.current = null
    void executeDiscoveryTurn(
      projectId,
      pending.query,
      pending.attachments,
      sessionData,
      [],
      pending.webSearchOverride,
    )
  }, [executeDiscoveryTurn, projectId, sessionData])

  useEffect(() => {
    if (!user) return
    const token = getEffectiveIdToken(user.idToken)
    if (!token) return
    let active = true
    void fetchUsageSummaryApi(token)
      .then((summary) => {
        if (!active) return
        setManagedWebSearchEnabled(
          Boolean(
            summary?.web_search_status?.vertex_enabled ||
              summary?.web_search_status?.openrouter_enabled,
          ),
        )
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [user])

  const gateWithSerpKeyIfNeeded = useCallback(
    (action: (useWebSearch: boolean) => Promise<void>) => {
      const hasBuiltInWebSearch =
        Boolean(getSerpApiKey()) ||
        (executionMode === 'managed'
          ? managedWebSearchEnabled
          : Boolean(getLlmByokKey()))
      if (webSearchEnabled && !hasBuiltInWebSearch) {
        pendingAfterSerpRef.current = action
        setSerpPromptDraft('')
        setSerpPromptOpen(true)
        return
      }
      void action(webSearchEnabled)
    },
    [executionMode, managedWebSearchEnabled, webSearchEnabled],
  )

  const handleSyncGraph = useCallback(async () => {
    if (!projectId || !user || syncingGraph) return
    setSyncingGraph(true)
    setActionError(null)
    try {
      const token = getEffectiveIdToken(user.idToken)
      const res = await syncCanvasGraphApi(token, projectId, {
        sessionUuid: sessionData?.session_uuid,
        convoUuid: sessionData?.convo_uuid,
      })
      setPendingGraphCount(res.pending_nodes ?? 0)
      setSessionData((prev) =>
        prev
          ? {
              ...prev,
              graph_node_count: res.total_nodes ?? prev.graph_node_count,
              state: {
                ...prev.state,
                pending_graph_updates: { nodes: [], edges: [] },
              },
            }
          : prev,
      )
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to update Knowledge Graph')
    } finally {
      setSyncingGraph(false)
    }
  }, [projectId, sessionData?.convo_uuid, sessionData?.session_uuid, syncingGraph, user])

  const handleConfirmSerpPrompt = useCallback(
    (saveKey: boolean) => {
      const action = pendingAfterSerpRef.current
      pendingAfterSerpRef.current = null
      if (saveKey) {
        const clean = serpPromptDraft.trim()
        if (!clean) return
        setSerpApiKey(clean)
        setSerpPromptOpen(false)
        setSerpPromptDraft('')
        if (action) void action(true)
      } else {
        setWebSearchEnabled(false)
        setSerpPromptOpen(false)
        setSerpPromptDraft('')
        if (action) void action(false)
      }
    },
    [serpPromptDraft],
  )

  const runBlankPromptSubmit = useCallback(
    async (useWebSearch: boolean) => {
      const clean = promptInput.trim()
      if ((!clean && stagedAttachments.length === 0) || !user) return
      const effectiveQuery = clean || 'Please review the attached brief/sketch and help me design it.'
      const currentAttachments = [...stagedAttachments]

      if (!projectId) {
        setBootstrapping(true)
        setActionError(null)
        try {
          const token = getEffectiveIdToken(user.idToken)
          const bootstrapped = await bootstrapDiscoveryCanvasApi(token, {
            initial_prompt: effectiveQuery,
          })
          bootstrappedProjectIdRef.current = bootstrapped.project_uuid
          pendingBootstrapTurnRef.current = {
            projectUuid: bootstrapped.project_uuid,
            query: effectiveQuery,
            attachments: currentAttachments,
            webSearchOverride: useWebSearch,
          }
          setSessionData(bootstrapped)
          setPromptDismissed(true)
          setPromptInput('')
          setStagedAttachments([])
          navigate(`/projects/${bootstrapped.project_uuid}/canvas`, { replace: true })
        } catch (err) {
          setActionError(err instanceof Error ? err.message : 'Could not create discovery canvas')
        } finally {
          setBootstrapping(false)
        }
      } else {
        setPromptInput('')
        setStagedAttachments([])
        setPromptDismissed(true)
        await executeDiscoveryTurn(projectId, effectiveQuery, currentAttachments, undefined, [], useWebSearch)
      }
    },
    [executeDiscoveryTurn, navigate, projectId, promptInput, stagedAttachments, user],
  )

  const handleBlankPromptSubmit = useCallback(() => {
    const clean = promptInput.trim()
    if ((!clean && stagedAttachments.length === 0) || !user) return
    gateWithSerpKeyIfNeeded(runBlankPromptSubmit)
  }, [gateWithSerpKeyIfNeeded, promptInput, runBlankPromptSubmit, stagedAttachments.length, user])

  const handleCompactConversation = useCallback(async () => {
    if (!projectId || !sessionData?.convo_uuid || !user || compactingConvo || sending) return
    const token = getEffectiveIdToken(user.idToken)
    if (!token) {
      setActionError('Authentication required to compact conversation.')
      return
    }
    setActionError(null)
    setCompactingConvo(true)
    try {
      const res = await compactConversationApi(token, projectId, sessionData.convo_uuid, {
        mode: executionMode,
        model: selectedModel,
        force: true,
        byokKey: executionMode === 'byok' ? getLlmByokKey() : undefined,
      })
      setSessionData((prev) => {
        if (!prev) return prev
        const prevWin = prev.window || {
          compacted_message_count: 0,
          message_count: prev.messages.length,
          max_messages: 200,
          window_full: false,
        }
        return {
          ...prev,
          window: {
            ...prevWin,
            summary: res.summary ?? prevWin.summary ?? null,
            compacted_message_count: res.compacted_message_count,
            compacted_at: res.compacted_at ?? prevWin.compacted_at ?? null,
          },
        }
      })
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Unable to compact conversation.')
    } finally {
      setCompactingConvo(false)
    }
  }, [compactingConvo, executionMode, projectId, selectedModel, sending, sessionData?.convo_uuid, user])

  const handleStartFreshCanvasWithMemory = useCallback(async () => {
    if (!projectId || !sessionData?.convo_uuid || !user || compactingConvo || sending) return
    const token = getEffectiveIdToken(user.idToken)
    if (!token) {
      setActionError('Authentication required to carry over into a new chat thread.')
      return
    }
    setActionError(null)
    setCompactingConvo(true)
    try {
      const baseTitle = sessionData.conversation_title || sessionData.project_name || 'Canvas'
      const created = await createCanvasThreadLightweightApi(token, projectId, {
        session_uuid: sessionData.session_uuid,
        board_uuid: sessionData.active_board_uuid ?? null,
        title: `${baseTitle} (cont.)`,
        visibility: 'shared',
        carry_over_from_convo_uuid: sessionData.convo_uuid,
        byokKey: executionMode === 'byok' ? getLlmByokKey() : undefined,
      })
      const nextKey = `${projectId}::${created.convo_uuid}`
      loadedProjectIdRef.current = nextKey
      setSessionData((prev) => {
        if ('lightweight' in created) {
          if (!prev) return prev
          const nextThreads = [
            created.thread,
            ...(prev.threads || []).filter((t) => t.convo_uuid !== created.convo_uuid),
          ]
          return {
            ...prev,
            convo_uuid: created.convo_uuid,
            conversation_title: created.conversation_title,
            thread_board_uuid: created.thread_board_uuid,
            active_board_uuid: created.active_board_uuid ?? prev.active_board_uuid,
            phase: created.phase,
            messages: [],
            threads: nextThreads,
            window: created.window,
          }
        }
        if (!prev) return created
        const prevSceneById = new Map(
          prev.boards.filter((b) => b.scene_loaded !== false).map((b) => [b.board_uuid, b]),
        )
        return {
          ...created,
          boards: created.boards.map((b) => {
            if (b.scene_loaded === false) {
              const cached = prevSceneById.get(b.board_uuid)
              if (cached && cached.revision === b.revision) return cached
            }
            return b
          }),
        }
      })
      setSearchParams({ convo: created.convo_uuid }, { replace: true })
      setPromptInput('')
      setStagedAttachments([])
      setQuotedElements([])
      void listCanvasSessionsApi(token, projectId)
        .then((updatedSessions) => setCanvasSessions(updatedSessions))
        .catch(() => {})
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : 'Unable to carry over to a new chat thread.',
      )
    } finally {
      setCompactingConvo(false)
    }
  }, [
    compactingConvo,
    executionMode,
    projectId,
    sending,
    sessionData?.active_board_uuid,
    sessionData?.conversation_title,
    sessionData?.convo_uuid,
    sessionData?.project_name,
    sessionData?.session_uuid,
    setSearchParams,
    user,
  ])

  const handleSelectThread = useCallback(
    async (thread: CanvasThreadSummary) => {
      if (!projectId || !user || sending || creatingThread) return
      if (thread.convo_uuid === sessionData?.convo_uuid) {
        if (draftThread) {
          setDraftThread(null)
          setPromptInput('')
          setStagedAttachments([])
          setQuotedElements([])
        }
        return
      }
      setDraftThread(null)
      setActionError(null)
      setCreatingThread(true)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const loaded = await getProjectCanvasApi(token, projectId, {
          sessionUuid: thread.session_uuid,
          convoUuid: thread.convo_uuid,
          lazy: true,
        })
        const nextKey = `${projectId}::${loaded.convo_uuid}`
        loadedProjectIdRef.current = nextKey
        setSessionData((prev) => {
          if (!prev || prev.session_uuid !== loaded.session_uuid) return loaded
          const prevSceneById = new Map(
            prev.boards.filter((b) => b.scene_loaded !== false).map((b) => [b.board_uuid, b]),
          )
          return {
            ...loaded,
            boards: loaded.boards.map((b) => {
              if (b.scene_loaded === false) {
                const cached = prevSceneById.get(b.board_uuid)
                if (cached && cached.revision === b.revision) return cached
              }
              return b
            }),
          }
        })
        setSearchParams({ convo: loaded.convo_uuid }, { replace: true })
        setPromptInput('')
        setStagedAttachments([])
        setQuotedElements([])
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Unable to switch chat thread.')
      } finally {
        setCreatingThread(false)
      }
    },
    [creatingThread, draftThread, projectId, sending, sessionData?.convo_uuid, setSearchParams, user],
  )

  const handleCreateThread = useCallback(
    async (opts?: { boardUuid?: string | null; title?: string }) => {
      if (!projectId || !sessionData?.session_uuid || !user || sending || creatingThread) return
      setActionError(null)
      const targetBoardUuid =
        opts && 'boardUuid' in opts ? (opts.boardUuid ?? null) : (sessionData.active_board_uuid ?? null)
      const targetBoard = targetBoardUuid
        ? sessionData.boards.find((b) => b.board_uuid === targetBoardUuid) || null
        : null
      // Switch active board locally if the user asked for a chat on a specific board tab
      if (targetBoard && targetBoard.board_uuid !== sessionData.active_board_uuid) {
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                phase: targetBoard.phase,
                active_board_uuid: targetBoard.board_uuid,
              }
            : prev,
        )
      }
      // Keep the new chat as a zero-latency local draft until the user actually sends a message,
      // so blank conversations with 0 messages are never persisted to the database.
      const boardTitle = targetBoard?.title || null
      setDraftThread({
        boardUuid: targetBoardUuid,
        boardTitle,
        title: opts?.title?.trim() || (boardTitle ? `${boardTitle} — New Chat` : 'New Chat'),
      })
      setPromptInput('')
      setStagedAttachments([])
      setQuotedElements([])
    },
    [
      creatingThread,
      projectId,
      sending,
      sessionData?.active_board_uuid,
      sessionData?.boards,
      sessionData?.session_uuid,
      user,
    ],
  )

  const handleDeleteThread = useCallback(
    async (convoUuid: string) => {
      if (!projectId || !sessionData?.session_uuid || !user || sending || creatingThread) return
      setActionError(null)
      setCreatingThread(true)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const deleted = await deleteCanvasThreadApi(token, projectId, convoUuid)
        const nextLoaded = await getProjectCanvasApi(token, projectId, {
          sessionUuid: deleted.session_uuid,
          convoUuid: deleted.next_convo_uuid,
          lazy: true,
        })
        const nextKey = `${projectId}::${nextLoaded.convo_uuid}`
        loadedProjectIdRef.current = nextKey
        setSessionData(nextLoaded)
        setSearchParams({ convo: nextLoaded.convo_uuid }, { replace: true })
        const updatedSessions = await listCanvasSessionsApi(token, projectId).catch(() => [])
        setCanvasSessions(updatedSessions)
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Unable to delete chat thread.')
      } finally {
        setCreatingThread(false)
      }
    },
    [creatingThread, projectId, sending, sessionData?.session_uuid, setSearchParams, user],
  )

  const handleSelectCanvasSession = useCallback(
    (target: CanvasSessionSummary) => {
      if (!projectId || target.session_uuid === sessionData?.session_uuid || sending) return
      setSearchParams({ convo: target.convo_uuid })
    },
    [projectId, sending, sessionData?.session_uuid, setSearchParams],
  )

  const handleRenameCanvasSession = useCallback(
    async (sessionUuid: string, title: string) => {
      if (!projectId || !user) return
      const clean = title.trim()
      if (!clean) return
      setActionError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const updated = await renameCanvasSessionApi(token, projectId, sessionUuid, clean)
        setSessionData((prev) =>
          prev && prev.session_uuid === sessionUuid
            ? { ...prev, session_title: updated.title }
            : prev,
        )
        setCanvasSessions((prev) =>
          prev.map((s) =>
            s.session_uuid === sessionUuid ? { ...s, title: updated.title } : s,
          ),
        )
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Unable to rename canvas.')
        throw err
      }
    },
    [projectId, user],
  )

  const handleRenameThread = useCallback(
    async (convoUuid: string, title: string) => {
      if (!projectId || !user) return
      const clean = title.trim()
      if (!clean) return
      setActionError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const updated = await updateConversationApi(token, projectId, convoUuid, { title: clean })
        const nextTitle = updated.title || clean
        setSessionData((prev) => {
          if (!prev) return prev
          return {
            ...prev,
            conversation_title: prev.convo_uuid === convoUuid ? nextTitle : prev.conversation_title,
            threads: (prev.threads || []).map((t) =>
              t.convo_uuid === convoUuid ? { ...t, title: nextTitle } : t,
            ),
          }
        })
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Unable to rename chat thread.')
        throw err
      }
    },
    [projectId, user],
  )

  const handleRenameBoard = useCallback(
    async (boardUuid: string, title: string) => {
      if (!projectId || !user) return
      const clean = title.trim()
      if (!clean) return
      setActionError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const saved = await saveCanvasBoardApi(token, projectId, boardUuid, {
          title: clean,
          force: true,
        })
        if (saved.revision !== undefined) {
          boardRevisionsRef.current[boardUuid] = saved.revision
        }
        setSessionData((prev) => {
          if (!prev) return prev
          return {
            ...prev,
            boards: prev.boards.map((b) =>
              b.board_uuid === boardUuid
                ? { ...b, title: saved.title, revision: saved.revision ?? b.revision }
                : b,
            ),
            threads: (prev.threads || []).map((t) =>
              t.board_uuid === boardUuid ? { ...t, board_title: saved.title } : t,
            ),
          }
        })
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Unable to rename board.')
        throw err
      }
    },
    [projectId, user],
  )

  const handleCreateCanvasSession = useCallback(
    async (payload: {
      title: string
      template_id: BoardTemplateId
      board_title?: string
      diagram_kind?: DiagramKind
    }) => {
      if (!projectId || !user) return
      setActionError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const created = await createCanvasSessionApi(token, projectId, {
          title: payload.title,
          visibility: 'shared',
          template_id: payload.template_id,
          board_title: payload.board_title,
          diagram_kind: payload.diagram_kind,
        })
        const nextKey = `${projectId}::${created.convo_uuid}`
        loadedProjectIdRef.current = nextKey
        setSessionData(created)
        setSearchParams({ convo: created.convo_uuid })
        const updatedSessions = await listCanvasSessionsApi(token, projectId).catch(() => [])
        setCanvasSessions(updatedSessions)
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to create Canvas session')
        throw err
      }
    },
    [projectId, setSearchParams, user],
  )

  const handleSendChat = useCallback(() => {
    const clean = promptInput.trim()
    if ((!clean && stagedAttachments.length === 0 && quotedElements.length === 0) || !projectId || sending) return
    if (sessionData?.window?.window_full) {
      setActionError(
        `This conversation reached its ${sessionData.window.max_messages || 200}-message window limit.`,
      )
      return
    }
    const effectiveQuery =
      clean ||
      (quotedElements.length > 0
        ? 'Please review these quoted diagram elements and suggest improvements or clarify how they fit together.'
        : 'Please inspect the attached file/image and update our design.')
    const attachmentsCopy = [...stagedAttachments]
    const quotesCopy = [...quotedElements]
    gateWithSerpKeyIfNeeded(async (useWebSearch) => {
      setPromptInput('')
      setStagedAttachments([])
      setQuotedElements([])
      await executeDiscoveryTurn(projectId, effectiveQuery, attachmentsCopy, undefined, quotesCopy, useWebSearch)
    })
  }, [
    executeDiscoveryTurn,
    gateWithSerpKeyIfNeeded,
    projectId,
    promptInput,
    quotedElements,
    sending,
    sessionData?.window?.max_messages,
    sessionData?.window?.window_full,
    stagedAttachments,
  ])

  const handleStopTurn = useCallback(() => {
    const turnId = activeTurnIdRef.current
    abortRef.current?.abort()
    if (turnId && projectId && user) {
      const token = getEffectiveIdToken(user.idToken)
      void cancelCanvasTurnApi(token, projectId, turnId).catch(() => {})
    }
  }, [projectId, user])

  const handleRewindMessage = useCallback(
    async (messageUuid: string, opts?: { includeTarget?: boolean; restoreToInput?: boolean }) => {
      if (!projectId || !user || sending || rewinding) return
      const token = getEffectiveIdToken(user.idToken)
      if (!token) return
      setRewinding(true)
      setActionError(null)
      setRewindNotice(null)
      try {
        const res = await rewindCanvasApi(token, projectId, {
          message_uuid: messageUuid,
          session_uuid: sessionData?.session_uuid ?? null,
          convo_uuid: sessionData?.convo_uuid ?? null,
          include_target: opts?.includeTarget ?? true,
        })
        setSessionData(res.session)
        for (const b of res.session.boards || []) {
          if (typeof b.revision === 'number') {
            boardRevisionsRef.current[b.board_uuid] = b.revision
          }
          boardHasSemanticNodesRef.current[b.board_uuid] =
            (b.semantic_index_json?.nodes?.length ?? 0) > 0
        }
        if (res.board_edits_reverted) {
          setAgentHistoryByBoard({})
          setBoardReloadVersion((v) => v + 1)
        }
        if ((opts?.restoreToInput ?? true) && res.restored_prompt) {
          setPromptInput(res.restored_prompt)
        }
        setRewindNotice(
          res.board_edits_reverted
            ? `Rewound ${res.deleted_count} ${res.deleted_count === 1 ? 'message' : 'messages'} and restored canvas edits.`
            : `Rewound ${res.deleted_count} ${res.deleted_count === 1 ? 'message' : 'messages'}.`,
        )
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to rewind conversation.')
      } finally {
        setRewinding(false)
      }
    },
    [projectId, rewinding, sending, sessionData?.convo_uuid, sessionData?.session_uuid, user],
  )

  const handleRetryTurn = useCallback(
    async (humanMessageUuid: string | null, promptText: string) => {
      const clean = promptText.trim()
      if (!clean || !projectId || !user || sending || rewinding) return
      setActionError(null)
      setRewindNotice(null)
      if (humanMessageUuid && !humanMessageUuid.startsWith('temp-')) {
        const token = getEffectiveIdToken(user.idToken)
        if (token) {
          setRewinding(true)
          try {
            const res = await rewindCanvasApi(token, projectId, {
              message_uuid: humanMessageUuid,
              session_uuid: sessionData?.session_uuid ?? null,
              convo_uuid: sessionData?.convo_uuid ?? null,
              include_target: true,
            })
            setSessionData(res.session)
            if (res.board_edits_reverted) {
              setAgentHistoryByBoard({})
              setBoardReloadVersion((v) => v + 1)
            }
          } catch {
            // Fall through and retry directly if server row was already absent (e.g. failed before persist)
          } finally {
            setRewinding(false)
          }
        }
      }
      gateWithSerpKeyIfNeeded(async (useWebSearch) => {
        await executeDiscoveryTurn(projectId, clean, [], undefined, [], useWebSearch)
      })
    },
    [
      executeDiscoveryTurn,
      gateWithSerpKeyIfNeeded,
      projectId,
      rewinding,
      sending,
      sessionData?.convo_uuid,
      sessionData?.session_uuid,
      user,
    ],
  )

  const handleCollapseChat = useCallback(() => {
    const panel = chatPanelRef.current
    if (panel) {
      panel.collapse()
    }
    setChatCollapsed(true)
  }, [chatPanelRef])

  const handleExpandChat = useCallback(() => {
    const panel = chatPanelRef.current
    if (panel) {
      panel.expand()
    }
    setChatCollapsed(false)
  }, [chatPanelRef])

  const handleQuoteElements = useCallback(
    (selected: QuotedCanvasElement[]) => {
      if (selected.length === 0) return
      setQuotedElements((prev) => {
        const byId = new Map(prev.map((item) => [item.id, item]))
        for (const item of selected) {
          byId.set(item.id, item)
        }
        return Array.from(byId.values()).slice(0, 10)
      })
      if (isDesktop && chatCollapsed) {
        handleExpandChat()
      } else if (!isDesktop) {
        setMobilePane('chat')
      }
    },
    [chatCollapsed, handleExpandChat, isDesktop],
  )

  const handleSubmitQuestionAnswers = useCallback(
    (formattedAnswer: string, answeredIds: string[] = []) => {
      if (!projectId || sending) return
      gateWithSerpKeyIfNeeded(async (useWebSearch) => {
        const dropSet = new Set(answeredIds)
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                state: {
                  ...prev.state,
                  pending_questions:
                    dropSet.size > 0
                      ? (prev.state.pending_questions || []).filter((q) => !dropSet.has(q.id))
                      : [],
                },
              }
            : prev,
        )
        await executeDiscoveryTurn(
          projectId,
          formattedAnswer,
          [],
          undefined,
          [],
          useWebSearch,
          answeredIds,
        )
      })
    },
    [executeDiscoveryTurn, gateWithSerpKeyIfNeeded, projectId, sending],
  )

  const handleSkipQuestions = useCallback(async () => {
    if (!projectId || sending) return
    const allIds = (sessionData?.state.pending_questions || []).map((q) => q.id)
    setSessionData((prev) =>
      prev
        ? {
            ...prev,
            state: { ...prev.state, pending_questions: [] },
          }
        : prev,
    )
    await executeDiscoveryTurn(
      projectId,
      'Skip these questions for now and proceed with sensible MVP defaults.',
      [],
      undefined,
      [],
      undefined,
      allIds,
    )
  }, [executeDiscoveryTurn, projectId, sending, sessionData?.state.pending_questions])

  const handleDismissQuestions = useCallback(
    async (questionIds?: string[]) => {
      const dropSet = new Set(questionIds || [])
      setSessionData((prev) =>
        prev
          ? {
              ...prev,
              state: {
                ...prev.state,
                pending_questions:
                  dropSet.size > 0
                    ? (prev.state.pending_questions || []).filter((q) => !dropSet.has(q.id))
                    : [],
              },
            }
          : prev,
      )
      if (projectId && user) {
        try {
          const token = getEffectiveIdToken(user.idToken)
          await performCanvasActionApi(token, projectId, {
            action: 'dismiss_questions',
            session_uuid: sessionData?.session_uuid ?? null,
            convo_uuid: sessionData?.convo_uuid ?? null,
            question_ids: questionIds && questionIds.length > 0 ? questionIds : undefined,
          })
        } catch {
          // non-blocking dismissal
        }
      }
    },
    [projectId, sessionData?.convo_uuid, sessionData?.session_uuid, user],
  )

  const handleSaveBoardMemory = useCallback(
    async (payload: { userMemoryNotes: string; memorySummary: string }) => {
      if (!projectId || !user || !activeBoard || activeBoard.board_uuid === 'local-blank-board') {
        return
      }
      setActionError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const updated = await saveCanvasBoardApi(token, projectId, activeBoard.board_uuid, {
          user_memory_notes: payload.userMemoryNotes,
          memory_summary: payload.memorySummary,
          force: true,
        })
        boardRevisionsRef.current[updated.board_uuid] = updated.revision
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                boards: prev.boards.map((b) =>
                  b.board_uuid === updated.board_uuid
                    ? {
                        ...b,
                        revision: updated.revision,
                        user_memory_notes: updated.user_memory_notes ?? payload.userMemoryNotes,
                        memory_summary: updated.memory_summary ?? payload.memorySummary,
                        memory_updated_at: updated.memory_updated_at ?? new Date().toISOString(),
                      }
                    : b,
                ),
              }
            : prev,
        )
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Unable to save board memory.')
        throw err
      }
    },
    [activeBoard, projectId, user],
  )

  const handleRenameProject = useCallback(
    async (nextName: string) => {
      if (!projectId || !user) return
      try {
        const token = getEffectiveIdToken(user.idToken)
        await updateProjectApi(token, projectId, nextName)
        setSessionData((prev) => (prev ? { ...prev, project_name: nextName } : prev))
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to rename project')
      }
    },
    [projectId, user],
  )

  const handleAction = useCallback(
    async (payload: Parameters<typeof performCanvasActionApi>[2]) => {
      if (!projectId || !user) return null
      setBusyCardAction(true)
      setActionError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const res = await performCanvasActionApi(token, projectId, {
          ...payload,
          session_uuid: payload.session_uuid ?? sessionData?.session_uuid ?? null,
          convo_uuid: payload.convo_uuid ?? sessionData?.convo_uuid ?? null,
        })
        setSessionData(res.session)
        return res.session
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Action failed')
        return null
      } finally {
        setBusyCardAction(false)
      }
    },
    [projectId, sessionData?.convo_uuid, sessionData?.session_uuid, user],
  )

  const handleSelectBoard = useCallback(
    async (boardUuid: string) => {
      if (!projectId || !user) return
      const existing = sessionData?.boards.find((b) => b.board_uuid === boardUuid)
      if (existing && existing.scene_loaded === false) {
        try {
          const token = getEffectiveIdToken(user.idToken)
          const hydrated = await getCanvasBoardApi(token, projectId, boardUuid)
          setSessionData((prev) =>
            prev
              ? {
                  ...prev,
                  active_board_uuid: hydrated.board_uuid,
                  phase: hydrated.phase,
                  boards: prev.boards.map((b) => (b.board_uuid === hydrated.board_uuid ? hydrated : b)),
                }
              : prev,
          )
        } catch (err) {
          setActionError(err instanceof Error ? err.message : 'Failed to load board scene')
        }
      }
      await handleAction({ action: 'switch_board', board_uuid: boardUuid })
    },
    [handleAction, projectId, sessionData?.boards, user],
  )

  const handleSwitchPhase = useCallback(
    async (nextPhase: CanvasPhase) => {
      if (!projectId || !user || sending) return
      const updatedSession = await handleAction({ action: 'switch_phase', phase: nextPhase })
      if (!updatedSession || nextPhase !== 'system_design') return
      const targetBoard = updatedSession.boards.find(
        (b) => b.board_uuid === updatedSession.active_board_uuid,
      )
      const boardNodeCount = targetBoard?.semantic_index_json?.nodes?.length ?? 0
      if (boardNodeCount === 0) {
        await executeDiscoveryTurn(
          projectId,
          "Let's begin System Design. Review what we agreed during Inception, sketch the initial System Architecture on this board, and ask the key System Design questions (budget, hosting, storage/sync, auth, and UI direction) that we haven't decided yet.",
          [],
          updatedSession,
        )
      }
    },
    [executeDiscoveryTurn, handleAction, projectId, sending, user],
  )

  const handleCreateBoard = useCallback(
    async (payload: { phase: CanvasPhase; title: string; diagram_kind: DiagramKind }) => {
      if (!projectId || !user) return
      setActionError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const board = await createCanvasBoardApi(token, projectId, {
          ...payload,
          session_uuid: sessionData?.session_uuid ?? null,
          convo_uuid: sessionData?.convo_uuid ?? null,
        })
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                phase: board.phase,
                active_board_uuid: board.board_uuid,
                boards: [...prev.boards, board],
                board_limits: prev.board_limits
                  ? {
                      ...prev.board_limits,
                      session_count: (prev.board_limits.session_count ?? prev.boards.length) + 1,
                      project_count: (prev.board_limits.project_count ?? prev.boards.length) + 1,
                    }
                  : prev.board_limits,
              }
            : prev,
        )
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to create board')
        throw err
      }
    },
    [projectId, sessionData?.convo_uuid, sessionData?.session_uuid, user],
  )

  const handleCreateBoardPack = useCallback(
    async (templateId: BoardTemplateId) => {
      if (!projectId || !user) return
      setActionError(null)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const batch = await createCanvasBoardsBatchApi(token, projectId, {
          template_id: templateId,
          session_uuid: sessionData?.session_uuid ?? null,
          convo_uuid: sessionData?.convo_uuid ?? null,
        })
        const first = batch.boards[0]
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                phase: first?.phase ?? prev.phase,
                active_board_uuid: batch.active_board_uuid,
                boards: [...prev.boards, ...batch.boards],
                board_limits: prev.board_limits
                  ? {
                      ...prev.board_limits,
                      session_count:
                        (prev.board_limits.session_count ?? prev.boards.length) + batch.boards.length,
                      project_count:
                        (prev.board_limits.project_count ?? prev.boards.length) + batch.boards.length,
                    }
                  : prev.board_limits,
              }
            : prev,
        )
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to create starter board pack')
        throw err
      }
    },
    [projectId, sessionData?.convo_uuid, sessionData?.session_uuid, user],
  )

  const handleDeleteBoard = useCallback(
    async (boardUuid: string) => {
      if (!projectId || !user) return
      try {
        const token = getEffectiveIdToken(user.idToken)
        const res = await deleteCanvasBoardApi(token, projectId, boardUuid)
        setAgentHistoryByBoard((prev) => {
          if (!(boardUuid in prev)) return prev
          const next = { ...prev }
          delete next[boardUuid]
          return next
        })
        setSessionData((prev) =>
          prev
            ? {
                ...prev,
                active_board_uuid: res.active_board_uuid,
                boards: prev.boards.filter((b) => b.board_uuid !== boardUuid),
              }
            : prev,
        )
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Failed to delete board')
      }
    },
    [projectId, user],
  )

  const activeBoardHistory: BoardAgentHistory =
    agentHistoryByBoard[activeBoard.board_uuid] || { past: [], future: [] }

  const applyRestoredBoardSnapshot = useCallback(
    (boardUuid: string, targetElements: ExcalidrawLikeElement[]) => {
      if (!boardRef.current) return
      const restored = boardRef.current.restoreScene(targetElements)
      const nextDigest = boardRef.current.getDigest()
      const nextScene = {
        elements: restored,
        appState: boardRef.current.getCurrentScene().appState,
      }
      setSessionData((prev) =>
        prev
          ? {
              ...prev,
              boards: prev.boards.map((b) =>
                b.board_uuid === boardUuid
                  ? {
                      ...b,
                      scene_json: nextScene,
                      semantic_index_json: {
                        ...(b.semantic_index_json || {}),
                        direction: nextDigest.direction,
                        frames: nextDigest.frames,
                        nodes: nextDigest.nodes,
                        edges: nextDigest.edges,
                      },
                    }
                  : b,
              ),
            }
          : prev,
      )
      void handleSaveBoard(boardUuid, nextScene, nextDigest, true)
    },
    [handleSaveBoard],
  )

  const handleUndoAgentEdit = useCallback(() => {
    const boardUuid = activeBoard.board_uuid
    const current = agentHistoryByBoard[boardUuid]
    if (!current || current.past.length === 0 || !boardRef.current || sending) return
    visualReviewSeqRef.current += 1
    setTimedVisualStatus(null)
    const targetSnapshot = current.past[current.past.length - 1]
    const liveBeforeUndo = (boardRef.current.getCurrentScene().elements || []).map((el) => ({ ...el }))
    setAgentHistoryByBoard((prev) => {
      const hist = prev[boardUuid]
      if (!hist || hist.past.length === 0) return prev
      const nextPast = hist.past.slice(0, -1)
      const nextFuture = [
        { elements: liveBeforeUndo, summary: targetSnapshot.summary },
        ...hist.future,
      ].slice(0, MAX_AGENT_HISTORY)
      return {
        ...prev,
        [boardUuid]: { past: nextPast, future: nextFuture },
      }
    })
    applyRestoredBoardSnapshot(boardUuid, targetSnapshot.elements)
  }, [activeBoard.board_uuid, agentHistoryByBoard, applyRestoredBoardSnapshot, sending])

  const handleRedoAgentEdit = useCallback(() => {
    const boardUuid = activeBoard.board_uuid
    const current = agentHistoryByBoard[boardUuid]
    if (!current || current.future.length === 0 || !boardRef.current || sending) return
    visualReviewSeqRef.current += 1
    setTimedVisualStatus(null)
    const targetSnapshot = current.future[0]
    const liveBeforeRedo = (boardRef.current.getCurrentScene().elements || []).map((el) => ({ ...el }))
    setAgentHistoryByBoard((prev) => {
      const hist = prev[boardUuid]
      if (!hist || hist.future.length === 0) return prev
      const nextFuture = hist.future.slice(1)
      const nextPast = [
        ...hist.past,
        { elements: liveBeforeRedo, summary: targetSnapshot.summary },
      ].slice(-MAX_AGENT_HISTORY)
      return {
        ...prev,
        [boardUuid]: { past: nextPast, future: nextFuture },
      }
    })
    applyRestoredBoardSnapshot(boardUuid, targetSnapshot.elements)
  }, [activeBoard.board_uuid, agentHistoryByBoard, applyRestoredBoardSnapshot, sending])

  const cachedProjectName = useMemo(() => {
    if (!projectId) return 'New Discovery Idea'
    const found = initialStore.projects.find((p) => p.project_uuid === projectId)
    return found?.name || 'Discovery Canvas'
  }, [initialStore.projects, projectId])

  if (authLoading || loadingSession) {
    return (
      <div
        data-workspace-theme={theme}
        className="relative flex h-dvh flex-col overflow-hidden bg-background text-foreground"
      >
        <GraphLoader variant="bar" label="Loading Discovery Canvas" className="fixed inset-x-0 top-0 z-50" />
        <CanvasHeader
          projectId={projectId || null}
          projectName={sessionData?.project_name || cachedProjectName}
          canEdit={true}
          theme={theme}
          onToggleTheme={handleToggleTheme}
          vaultReady={false}
          graphNodeCount={0}
          pendingGraphCount={0}
          syncingGraph={false}
          onRenameProject={handleRenameProject}
          onOpenKnowledgeDrawer={() => setKnowledgeDrawerOpen(true)}
          onOpenVaultDialog={() => setVaultDialogOpen(true)}
          onOpenSettings={() => openSettingsTab('general')}
        />
        <div className="flex min-h-0 flex-1 items-center justify-center">
          <GraphLoader
            variant="stage"
            label="Preparing Discovery Canvas…"
            sublabel="Restoring your boards, decisions, and session context"
          />
        </div>
      </div>
    )
  }

  if (loadError) {
    return (
      <div
        data-workspace-theme={theme}
        className="flex h-dvh flex-col items-center justify-center gap-3 bg-background p-6 text-center text-foreground"
      >
        <p className="text-sm font-medium text-destructive">{loadError}</p>
        <Button type="button" variant="link" size="sm" onClick={() => navigate('/projects')}>
          Back to Workspaces
        </Button>
      </div>
    )
  }

  const activeBoardHasContent = Boolean(
    (activeBoard.semantic_index_json?.nodes?.length ?? 0) > 0 ||
      (activeBoard.scene_json?.elements || []).some((el) => !el.isDeleted),
  )
  const hasMultipleThreadsOrBoards =
    (sessionData?.threads?.length ?? 1) > 1 || (sessionData?.boards?.length ?? 1) > 1
  const showBlankPrompt =
    !sending &&
    !bootstrapping &&
    !promptDismissed &&
    !draftThread &&
    (!projectId ||
      (sessionData !== null &&
        sessionData.messages.length === 0 &&
        !activeBoardHasContent &&
        !hasMultipleThreadsOrBoards &&
        !sessionData.window?.summary))

  const currentPhase: CanvasPhase = sessionData?.phase || 'inception'

  const canvasPane = (
    <div className="flex size-full min-h-0 flex-col overflow-hidden">
      {projectId && (
        <CanvasBoardBar
          projectId={projectId}
          theme={theme}
          phase={currentPhase}
          phaseReady={Boolean(sessionData?.state.phase_ready)}
          canEdit={true}
          boards={sessionData?.boards || [activeBoard]}
          boardLimits={sessionData?.board_limits}
          activeBoardUuid={activeBoard.board_uuid}
          sessions={canvasSessions}
          activeSessionUuid={sessionData?.session_uuid ?? null}
          activeSessionTitle={sessionData?.session_title || sessionData?.conversation_title}
          onSelectSession={handleSelectCanvasSession}
          onRenameSession={handleRenameCanvasSession}
          onCreateSession={handleCreateCanvasSession}
          onCreateThread={(opts) => void handleCreateThread(opts)}
          onSwitchPhase={(nextPhase) => void handleSwitchPhase(nextPhase)}
          onSelectBoard={(boardUuid) => void handleSelectBoard(boardUuid)}
          onRenameBoard={handleRenameBoard}
          onCreateBoard={handleCreateBoard}
          onCreateBoardPack={handleCreateBoardPack}
          onDeleteBoard={handleDeleteBoard}
          canUndoAgent={activeBoardHistory.past.length > 0}
          canRedoAgent={activeBoardHistory.future.length > 0}
          undoCount={activeBoardHistory.past.length}
          redoCount={activeBoardHistory.future.length}
          undoLabel={
            activeBoardHistory.past.length > 0
              ? activeBoardHistory.past[activeBoardHistory.past.length - 1].summary
              : null
          }
          redoLabel={
            activeBoardHistory.future.length > 0 ? activeBoardHistory.future[0].summary : null
          }
          agentBusy={sending}
          visualChecking={visualReviewStatus?.state === 'checking'}
          onUndoAgent={handleUndoAgentEdit}
          onRedoAgent={handleRedoAgentEdit}
          onVisualCheck={
            projectId && activeBoard.board_uuid !== 'local-blank-board'
              ? () =>
                  void runVisualSelfCorrection(
                    projectId,
                    activeBoard.board_uuid,
                    lastTurnPromptRef.current || sessionData?.project_name || '',
                  )
              : undefined
          }
        />
      )}
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <PatternDotGrid
          id="discovery-canvas-dot-grid"
          className="pointer-events-none absolute inset-0 z-10 opacity-[0.06]"
        />
        <Suspense
          fallback={
            <div className="flex size-full items-center justify-center bg-background/80">
              <GraphLoader variant="stage" label="Loading board surface…" />
            </div>
          }
        >
          <LazyExcalidrawBoard
            key={`${activeBoard.board_uuid}-${boardReloadVersion}`}
            ref={boardRef}
            board={activeBoard}
            theme={theme}
            agentUpdating={sending}
            savingBoard={savingBoard}
            visualReviewStatus={visualReviewStatus}
            onSaveBoard={handleSaveBoard}
            onQuoteElements={projectId ? handleQuoteElements : undefined}
          />
        </Suspense>
        {isDesktop && projectId && !showBlankPrompt && chatCollapsed && (
          <div className="pointer-events-none absolute top-3 right-3 z-20">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleExpandChat}
              data-testid="kc-canvas-expand-chat-btn"
              className="pointer-events-auto bg-popover/95 shadow-elevated backdrop-blur-md"
            >
              <PanelRightOpenIcon data-icon="inline-start" />
              <span>{sending ? 'Agent working…' : 'Show Chat'}</span>
            </Button>
          </div>
        )}
        {showBlankPrompt && (
          <BlankCanvasPrompt
            promptInput={promptInput}
            onPromptInputChange={setPromptInput}
            stagedAttachments={stagedAttachments}
            onUploadFiles={(files) => void handleUploadFiles(files)}
            onRemoveAttachment={handleRemoveAttachment}
            extractingAttachment={extractingAttachment}
            submitting={bootstrapping}
            webSearchEnabled={webSearchEnabled}
            onToggleWebSearch={() => setWebSearchEnabled((v) => !v)}
            hasSerpApiKey={hasSerpApiKey}
            onSaveSerpApiKey={(key) => setSerpApiKey(key)}
            onOpenKeysSettings={() => openSettingsTab('keys')}
            onSubmit={handleBlankPromptSubmit}
            onDismissToCanvas={projectId ? () => setPromptDismissed(true) : undefined}
          />
        )}
      </div>
    </div>
  )

  const displayedMessages = draftThread ? [] : sessionData?.messages || []
  const totalConvoTokens = displayedMessages.reduce(
    (sum, m) => sum + (m.input_tokens || 0) + (m.output_tokens || 0),
    0,
  )
  const contextPercent = Math.min(100, Math.max(2, Math.round((totalConvoTokens / 128000) * 100)))
  const maxConvoMessages = sessionData?.window?.max_messages || 200
  const convoMessageCount = draftThread
    ? 0
    : Math.max(sessionData?.messages?.length || 0, sessionData?.window?.message_count || 0)
  const compactedMsgCount = draftThread ? 0 : sessionData?.window?.compacted_message_count || 0
  const convoWindowPercent = Math.min(100, Math.round((convoMessageCount / maxConvoMessages) * 100))
  const isConvoWindowFull = draftThread
    ? false
    : Boolean(sessionData?.window?.window_full || convoMessageCount >= maxConvoMessages)

  const chatPane = (
    <CanvasDiscoveryChat
      projectId={projectId ?? null}
      theme={theme}
      phase={currentPhase}
      messages={displayedMessages}
      cards={sessionData?.state.cards || []}
      features={sessionData?.state.features || []}
      pendingQuestions={sessionData?.state.pending_questions || []}
      streamingText={streamingText}
      streamingTraces={streamingTraces}
      sending={sending}
      promptInput={promptInput}
      onPromptInputChange={setPromptInput}
      stagedAttachments={stagedAttachments}
      onUploadFiles={(files) => void handleUploadFiles(files)}
      onRemoveAttachment={handleRemoveAttachment}
      extractingAttachment={extractingAttachment}
      quotedElements={quotedElements}
      onRemoveQuotedElement={(id) => setQuotedElements((prev) => prev.filter((q) => q.id !== id))}
      onClearQuotedElements={() => setQuotedElements([])}
      onCollapseChat={isDesktop ? handleCollapseChat : undefined}
      selectedModel={selectedModel}
      onSelectModel={setSelectedModel}
      selectedEffort={selectedEffort}
      onSelectEffort={setSelectedEffort}
      webSearchEnabled={webSearchEnabled}
      onToggleWebSearch={() => setWebSearchEnabled((v) => !v)}
      hasSerpApiKey={hasSerpApiKey}
      onOpenKeysSettings={() => openSettingsTab('keys')}
      onSend={handleSendChat}
      onStop={handleStopTurn}
      onSubmitQuestionAnswers={(ans, ids) => void handleSubmitQuestionAnswers(ans, ids)}
      onSkipQuestions={() => void handleSkipQuestions()}
      onDismissQuestions={(ids) => void handleDismissQuestions(ids)}
      busyCardAction={busyCardAction}
      onAdoptCard={(cardId, optionId) =>
        void handleAction({ action: 'adopt_card', card_id: cardId, option_id: optionId })
      }
      onSkipCard={(cardId) => void handleAction({ action: 'skip_card', card_id: cardId })}
      onSwitchPhase={(nextPhase) => void handleSwitchPhase(nextPhase)}
      onUpdateFeatureStatus={(featureId, status) =>
        void handleAction({
          action: 'update_feature_status',
          feature_id: featureId,
          feature_status: status,
        })
      }
      onOpenVault={() => setVaultDialogOpen(true)}
      visitedResources={canvasVisitedResources}
      isConvoWindowFull={isConvoWindowFull}
      convoMessageCount={convoMessageCount}
      maxConvoMessages={maxConvoMessages}
      contextPercent={contextPercent}
      convoWindowPercent={convoWindowPercent}
      totalConvoTokens={totalConvoTokens}
      compactedMsgCount={compactedMsgCount}
      compactingConvo={compactingConvo}
      canCompactConvo={!draftThread && Boolean(sessionData?.convo_uuid)}
      docCount={sessionData?.doc_count || 0}
      onCompactConversation={() => void handleCompactConversation()}
      onStartFreshCanvasWithMemory={() => void handleStartFreshCanvasWithMemory()}
      activeConvoUuid={draftThread ? null : (sessionData?.convo_uuid ?? null)}
      activeThreadTitle={draftThread ? draftThread.title : sessionData?.conversation_title}
      activeBoardUuid={activeBoard.board_uuid !== 'local-blank-board' ? activeBoard.board_uuid : null}
      activeBoardTitle={activeBoard.board_uuid !== 'local-blank-board' ? activeBoard.title : null}
      activeBoardMemory={activeBoard.board_uuid !== 'local-blank-board' ? (activeBoard.memory_summary || '') : ''}
      activeBoardUserNotes={activeBoard.board_uuid !== 'local-blank-board' ? (activeBoard.user_memory_notes || '') : ''}
      activeBoardMemoryUpdatedAt={
        activeBoard.board_uuid !== 'local-blank-board' ? (activeBoard.memory_updated_at ?? null) : null
      }
      onSaveBoardMemory={
        activeBoard.board_uuid !== 'local-blank-board' ? handleSaveBoardMemory : undefined
      }
      threads={sessionData?.threads || []}
      creatingThread={creatingThread}
      onSelectThread={(thread) => void handleSelectThread(thread)}
      onCreateThread={(opts) => void handleCreateThread(opts)}
      onRenameThread={handleRenameThread}
      onDeleteThread={(convoUuid) => void handleDeleteThread(convoUuid)}
      rewinding={rewinding}
      rewindNotice={rewindNotice}
      onDismissRewindNotice={() => setRewindNotice(null)}
      checkpointMessageUuids={sessionData?.state.checkpoint_message_uuids || []}
      onRewindMessage={(msgUuid) => void handleRewindMessage(msgUuid)}
      onRetryTurn={(humanMsgUuid, promptText) => void handleRetryTurn(humanMsgUuid, promptText)}
      actionError={actionError}
      onDismissActionError={() => setActionError(null)}
      lastTurnPrompt={lastTurnPromptRef.current}
    />
  )

  return (
    <div
      data-workspace-theme={theme}
      className="relative flex h-dvh flex-col overflow-hidden bg-background text-foreground"
    >
      {(sending || bootstrapping || busyCardAction) && (
        <GraphLoader
          variant="bar"
          label={
            bootstrapping
              ? 'Creating discovery workspace'
              : sending
                ? 'Agent updating canvas'
                : 'Updating decision state'
          }
          className="fixed inset-x-0 top-0 z-50"
        />
      )}
      <CanvasHeader
        projectId={projectId || null}
        projectName={sessionData?.project_name || 'New Discovery Idea'}
        canEdit={true}
        theme={theme}
        onToggleTheme={handleToggleTheme}
        vaultReady={Boolean(sessionData?.state.vault_ready)}
        graphNodeCount={sessionData?.graph_node_count || 0}
        pendingGraphCount={
          pendingGraphCount || sessionData?.state.pending_graph_updates?.nodes?.length || 0
        }
        syncingGraph={syncingGraph}
        onSyncGraph={() => void handleSyncGraph()}
        onRenameProject={handleRenameProject}
        onOpenKnowledgeDrawer={() => setKnowledgeDrawerOpen(true)}
        onOpenVaultDialog={() => setVaultDialogOpen(true)}
        onOpenSettings={() => openSettingsTab('general')}
      />

      {actionError && (
        <div
          role="alert"
          className="flex shrink-0 items-center justify-between border-b border-destructive/30 bg-destructive/10 px-4 py-1.5 text-xs text-destructive"
        >
          <span>{actionError}</span>
          <Button type="button" variant="link" size="xs" onClick={() => setActionError(null)}>
            Dismiss
          </Button>
        </div>
      )}

      {webSearchNotice && (
        <div
          role="status"
          data-testid="kc-canvas-web-search-notice"
          className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-amber-500/30 bg-amber-500/10 px-4 py-1.5 text-xs text-amber-950 dark:text-amber-200"
        >
          <span>{webSearchNotice.message}</span>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={() => openSettingsTab('keys')}
            >
              {webSearchNotice.isQuotaLimit ? 'Adjust SerpApi Limits' : 'Open API Keys'}
            </Button>
            <Button
              type="button"
              variant="link"
              size="xs"
              onClick={() => setWebSearchNotice(null)}
            >
              Dismiss
            </Button>
          </div>
        </div>
      )}

      {/* Mobile Pane Toggle */}
      {!isDesktop && projectId && !showBlankPrompt && (
        <div className="shrink-0 border-b border-border/80 bg-card/80 px-3 py-1.5">
          <Tabs
            value={mobilePane}
            onValueChange={(v) => setMobilePane(v as 'canvas' | 'chat')}
            className="w-full"
          >
            <TabsList className="w-full">
              <TabsTrigger value="canvas" className="flex-1 text-xs">
                <PenToolIcon data-icon="inline-start" />
                <span>Canvas</span>
              </TabsTrigger>
              <TabsTrigger value="chat" className="flex-1 text-xs">
                <MessageSquareIcon data-icon="inline-start" />
                <span>Discovery Chat</span>
              </TabsTrigger>
            </TabsList>
          </Tabs>
        </div>
      )}

      {/* Main Content */}
      <main className="min-h-0 flex-1 overflow-hidden">
        {!projectId || showBlankPrompt ? (
          canvasPane
        ) : isDesktop ? (
          <ResizablePanelGroup
            orientation="horizontal"
            defaultLayout={{ canvas: 66, chat: 34 }}
            className="h-full bg-background"
          >
            <ResizablePanel id="canvas" minSize="45%" className="min-h-0 overflow-hidden">
              {canvasPane}
            </ResizablePanel>
            <ResizableHandle
              withHandle={!chatCollapsed}
              aria-label="Resize canvas and chat panels"
              className={chatCollapsed ? 'w-0 overflow-hidden border-0 bg-transparent' : 'bg-transparent'}
            />
            <ResizablePanel
              id="chat"
              panelRef={chatPanelRef}
              collapsible
              collapsedSize="0%"
              minSize="24%"
              maxSize="48%"
              onResize={(panelSize) => {
                const collapsed = panelSize.asPercentage < 1
                setChatCollapsed((prev) => (prev === collapsed ? prev : collapsed))
              }}
              className={chatCollapsed ? 'min-h-0 overflow-hidden p-0' : 'min-h-0 overflow-hidden p-3 pl-1.5'}
            >
              <div className="size-full overflow-hidden rounded-2xl border border-border/80 bg-card/95 shadow-elevated backdrop-blur-md">
                {chatPane}
              </div>
            </ResizablePanel>
          </ResizablePanelGroup>
        ) : mobilePane === 'canvas' ? (
          canvasPane
        ) : (
          chatPane
        )}
      </main>

      {projectId && (
        <CapturedKnowledgeDrawer
          open={knowledgeDrawerOpen}
          onClose={() => setKnowledgeDrawerOpen(false)}
          projectUuid={projectId}
          canEdit={true}
          theme={theme}
          pendingGraphCount={
            pendingGraphCount || sessionData?.state.pending_graph_updates?.nodes?.length || 0
          }
          syncingGraph={syncingGraph}
          onSyncGraph={handleSyncGraph}
          onGraphCountChange={(count) =>
            setSessionData((prev) => (prev ? { ...prev, graph_node_count: count } : prev))
          }
        />
      )}

      {projectId && (
        <ProjectVaultDialog
          open={vaultDialogOpen}
          onOpenChange={setVaultDialogOpen}
          projectUuid={projectId}
          projectName={sessionData?.project_name || 'Project'}
          initialTab="export"
          canImport={true}
          executionMode={executionMode}
          selectedModel={selectedModel}
          byokApiKey={executionMode === 'byok' ? getLlmByokKey() : null}
          theme={theme}
        />
      )}

      <WorkspaceSettingsDialog
        open={settingsDialogOpen}
        onOpenChange={setSettingsDialogOpen}
        tab={settingsTab}
        onTabChange={setSettingsTab}
        theme={theme}
        idToken={user ? getEffectiveIdToken(user.idToken) : null}
        projectId={projectId || null}
        projectName={sessionData?.project_name || 'New Discovery Idea'}
        executionMode={executionMode}
        onExecutionModeChange={setExecutionMode}
        onRenameProject={handleRenameProject}
        onOpenManageAccess={projectId ? () => setManageAccessOpen(true) : undefined}
        onDeletedProject={() => navigate('/projects', { replace: true })}
        onKeysAndLimitsSaved={() => setWebSearchNotice(null)}
      />

      {projectId && (
        <ManageAccessDialog
          open={manageAccessOpen}
          onOpenChange={setManageAccessOpen}
          theme={theme}
          idToken={user ? getEffectiveIdToken(user.idToken) : null}
          projectId={projectId}
          projectName={sessionData?.project_name || 'Workspace'}
          onLeftProject={() => navigate('/projects', { replace: true })}
        />
      )}

      <Dialog
        open={serpPromptOpen}
        onOpenChange={(nextOpen) => {
          setSerpPromptOpen(nextOpen)
          if (!nextOpen) {
            pendingAfterSerpRef.current = null
          }
        }}
      >
        <DialogContent
          data-workspace-theme={theme}
          data-testid="kc-canvas-serp-preflight-dialog"
          className="sm:max-w-md"
        >
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <KeyRoundIcon className="size-4 text-primary" aria-hidden="true" />
              <span>Set SerpApi Key for Web Research</span>
            </DialogTitle>
            <DialogDescription className="text-xs leading-relaxed">
              Live web research is enabled so the Discovery agent can inspect real-world apps and best practices before designing. Your key is stored locally in this browser for {API_KEY_TTL_DAYS} days and never saved to our server database.
            </DialogDescription>
          </DialogHeader>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              handleConfirmSerpPrompt(true)
            }}
            className="flex flex-col gap-3"
          >
            <PasswordInput
              id="kc-preflight-serp-key"
              value={serpPromptDraft}
              onChange={(e) => setSerpPromptDraft(e.target.value)}
              placeholder="Paste your SerpApi key..."
              autoComplete="off"
              autoFocus
              showLabel="Show SerpApi key"
              hideLabel="Hide SerpApi key"
            />
            <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => handleConfirmSerpPrompt(false)}
                data-testid="kc-preflight-skip-web-btn"
              >
                Continue Without Web Search
              </Button>
              <Button
                type="submit"
                size="sm"
                disabled={!serpPromptDraft.trim()}
                data-testid="kc-preflight-save-key-btn"
              >
                Save Key &amp; Continue
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}
