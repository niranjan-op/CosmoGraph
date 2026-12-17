import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { MessageSquareIcon, PenToolIcon } from 'lucide-react'
import { BlankCanvasPrompt } from '../components/canvas/BlankCanvasPrompt'
import { PatternDotGrid } from '../components/patterns/GraphPatterns'
import { GraphLoader } from '../components/shared/GraphLoader'
import { CanvasDiscoveryChat } from '../components/canvas/CanvasDiscoveryChat'
import { CanvasBoardBar, CanvasHeader } from '../components/canvas/CanvasHeader'
import { CanvasSettingsDialog } from '../components/canvas/CanvasSettingsDialog'
import { CapturedKnowledgeDrawer } from '../components/canvas/CapturedKnowledgeDrawer'
import {
  ExcalidrawBoard,
  type ExcalidrawBoardHandle,
} from '../components/canvas/ExcalidrawBoard'
import type {
  CanvasBoardRecord,
  CanvasCard,
  CanvasDigest,
  CanvasPhase,
  CanvasSessionPayload,
  CanvasTraceStep,
  DiagramKind,
  DiscoveryQuestion,
  ExcalidrawLikeElement,
  SemanticBoardPatch,
} from '../components/canvas/types'
import type { StagedAttachment } from '../components/chat/ChatComposer'
import { Button } from '../components/ui/button'
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from '../components/ui/resizable'
import { Tabs, TabsList, TabsTrigger } from '../components/ui/tabs'
import { ProjectVaultDialog } from '../components/vault/ProjectVaultDialog'
import {
  bootstrapDiscoveryCanvasApi,
  createCanvasBoardApi,
  deleteCanvasBoardApi,
  extractTemporaryFileApi,
  getEffectiveIdToken,
  getProjectCanvasApi,
  performCanvasActionApi,
  saveCanvasBoardApi,
  streamCanvasTurnApi,
  updateProjectApi,
} from '../lib/api'
import { useAuth } from '../lib/auth'
import { MODELS } from '../lib/modelCatalog'
import {
  getLlmByokKey,
  getSerpApiKey,
  loadWorkspaceState,
  runThemeViewTransition,
  saveWorkspaceState,
  setAppTheme,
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

export function DiscoveryCanvasPage(): React.ReactElement {
  const { projectId } = useParams<{ projectId?: string }>()
  const navigate = useNavigate()
  const { user, loading: authLoading } = useAuth()

  const initialStore = useMemo(() => loadWorkspaceState(), [])
  const [theme, setTheme] = useState<'light' | 'dark'>(initialStore.theme)
  const [executionMode, setExecutionMode] = useState<ExecutionMode>('managed')
  const [settingsDialogOpen, setSettingsDialogOpen] = useState(false)
  const [selectedModel, setSelectedModel] = useState<string>(
    () => MODELS.find((m) => m.tier === 'reasoning')?.id || 'nvidia/nemotron-3-ultra-550b-a55b:free',
  )
  const [selectedEffort, setSelectedEffort] = useState<EffortLevel>('medium')
  const [webSearchEnabled, setWebSearchEnabled] = useState<boolean>(false)

  const [sessionData, setSessionData] = useState<CanvasSessionPayload | null>(null)
  const [loadingSession, setLoadingSession] = useState<boolean>(Boolean(projectId))
  const [loadError, setLoadError] = useState<string | null>(null)
  const [promptDismissed, setPromptDismissed] = useState<boolean>(false)

  const [promptInput, setPromptInput] = useState('')
  const [stagedAttachments, setStagedAttachments] = useState<StagedAttachment[]>([])
  const [extractingAttachment, setExtractingAttachment] = useState(false)
  const [sending, setSending] = useState(false)
  const [bootstrapping, setBootstrapping] = useState(false)
  const [streamingText, setStreamingText] = useState('')
  const [streamingTraces, setStreamingTraces] = useState<CanvasTraceStep[]>([])
  const [savingBoard, setSavingBoard] = useState(false)
  const [busyCardAction, setBusyCardAction] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  const [knowledgeDrawerOpen, setKnowledgeDrawerOpen] = useState(false)
  const [vaultDialogOpen, setVaultDialogOpen] = useState(false)
  const [mobilePane, setMobilePane] = useState<'canvas' | 'chat'>('canvas')
  const [isDesktop, setIsDesktop] = useState<boolean>(() =>
    typeof window === 'undefined' ? true : window.innerWidth >= 1024,
  )

  const boardRef = useRef<ExcalidrawBoardHandle | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const bootstrappedProjectIdRef = useRef<string | null>(null)
  const loadedProjectIdRef = useRef<string | null>(null)
  const userTokenRef = useRef<string | null>(user?.idToken ?? null)
  const pendingBootstrapTurnRef = useRef<{
    projectUuid: string
    query: string
    attachments: StagedAttachment[]
  } | null>(null)

  userTokenRef.current = user?.idToken ?? null
  const userUid = user?.uid ?? null

  // Theme subscription
  useEffect(() => {
    return subscribeAppTheme((next) => setTheme(next))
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

  // Load existing project canvas session when `projectId` changes (never re-fetch or wipe UI on token refresh / tab focus)
  useEffect(() => {
    if (!projectId) {
      loadedProjectIdRef.current = null
      setSessionData(null)
      setLoadingSession(false)
      return
    }
    if (authLoading || !userUid) {
      return
    }
    if (bootstrappedProjectIdRef.current === projectId) {
      bootstrappedProjectIdRef.current = null
      loadedProjectIdRef.current = projectId
      setLoadingSession(false)
      return
    }
    if (loadedProjectIdRef.current === projectId) {
      setLoadingSession(false)
      return
    }

    let cancelled = false
    setLoadingSession(true)
    setLoadError(null)
    void (async () => {
      try {
        const token = getEffectiveIdToken(userTokenRef.current)
        const data = await getProjectCanvasApi(token, projectId)
        if (!cancelled) {
          loadedProjectIdRef.current = projectId
          setSessionData(data)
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
  }, [projectId, authLoading, userUid])

  const localBlankBoard = useMemo(() => createBlankLocalBoard(), [])
  const activeBoard: CanvasBoardRecord = useMemo(() => {
    if (!sessionData || sessionData.boards.length === 0) return localBlankBoard
    return (
      sessionData.boards.find((b) => b.board_uuid === sessionData.active_board_uuid) ||
      sessionData.boards[0]
    )
  }, [sessionData, localBlankBoard])

  const handleUploadFiles = useCallback(
    async (files: FileList | null) => {
      if (!files || files.length === 0) return
      setExtractingAttachment(true)
      setActionError(null)
      try {
        const token = user ? getEffectiveIdToken(user.idToken) : ''
        const nextItems: StagedAttachment[] = []
        for (const file of Array.from(files)) {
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
      const target = sessionData?.boards.find((b) => b.board_uuid === boardUuid)
      const targetHasSemanticNodes = (target?.semantic_index_json?.nodes?.length ?? 0) > 0
      if (!force && targetHasSemanticNodes && sceneJson.elements.length === 0 && digest.nodes.length === 0) {
        return
      }
      setSavingBoard(true)
      try {
        const token = getEffectiveIdToken(user.idToken)
        const updated = await saveCanvasBoardApi(token, targetProj, boardUuid, {
          scene_json: sceneJson,
          semantic_index_json: {
            direction: digest.direction,
            frames: digest.frames,
            nodes: digest.nodes,
            edges: digest.edges,
          },
          expected_revision: force ? undefined : target?.revision,
          force,
        })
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
    },
    [projectId, sessionData?.boards, user],
  )

  const executeDiscoveryTurn = useCallback(
    async (
      targetProjectId: string,
      queryText: string,
      attachments: StagedAttachment[],
      currentSession?: CanvasSessionPayload | null,
    ) => {
      if (!user || !queryText.trim()) return
      const effSession = currentSession ?? sessionData
      const effBoardUuid = effSession?.active_board_uuid || null
      const effPhase = effSession?.phase || 'inception'

      const digest = boardRef.current ? boardRef.current.getDigest(true) : null
      let freehandSnapshot: string | null = null
      if (digest?.has_unlabeled_freehand && boardRef.current) {
        freehandSnapshot = await boardRef.current.exportFreehandSnapshot()
      }

      const optimisticHumanId = `temp-human-${Date.now()}`
      setSessionData((prev) => {
        if (!prev) return prev
        return {
          ...prev,
          messages: [
            ...prev.messages,
            {
              message_uuid: optimisticHumanId,
              convo_uuid: prev.convo_uuid,
              user_uuid: user.uid,
              content: queryText,
              type: 'human',
              status: 'answered',
              mode: executionMode,
              model: selectedModel,
              input_tokens: 0,
              output_tokens: 0,
              created_at: new Date().toISOString(),
            },
          ],
        }
      })

      setSending(true)
      setStreamingText('')
      setStreamingTraces([])
      setActionError(null)
      const controller = new AbortController()
      abortRef.current = controller

      try {
        const token = getEffectiveIdToken(user.idToken)
        const byokKey = executionMode === 'byok' ? getLlmByokKey() : null
        const serpKey = getSerpApiKey() || null
        const done = await streamCanvasTurnApi(
          token,
          targetProjectId,
          {
            query: queryText,
            board_uuid: effBoardUuid,
            phase: effPhase,
            digest,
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
            web_search: webSearchEnabled,
            byokKey,
            serpKey,
          },
          {
            signal: controller.signal,
            onInit(init) {
              setSessionData((prev) =>
                prev
                  ? {
                      ...prev,
                      project_name: init.project_name || prev.project_name,
                      phase: init.phase,
                      active_board_uuid: init.active_board_uuid,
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
            },
            onBoardCreated(board) {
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
              // Update React board state immediately so remounted boards always have latest semantic_index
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
                  const mergedEls = await boardRef.current?.applyPatch(patch)
                  if (mergedEls && mergedEls.length > 0 && boardRef.current) {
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
                    void handleSaveBoard(patch.board_uuid, scene, nextDigest, true, targetProjectId)
                  }
                })()
              })
            },
            onCard(card: CanvasCard) {
              setSessionData((prev) => {
                if (!prev) return prev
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
            },
            onToken(delta) {
              setStreamingText((prev) => prev + delta)
            },
          },
        )

        setSessionData((prev) => {
          if (!prev) return prev
          return {
            ...prev,
            project_name: done.project_name || prev.project_name,
            phase: done.phase,
            active_board_uuid: done.active_board_uuid,
            state: done.state,
            graph_node_count: done.graph_sync?.total_nodes ?? prev.graph_node_count,
            messages: [
              ...prev.messages,
              {
                message_uuid: done.ai_message_uuid,
                convo_uuid: prev.convo_uuid,
                user_uuid: user.uid,
                content: done.answer,
                type: 'ai',
                status: 'answered',
                mode: executionMode,
                model: selectedModel,
                input_tokens: done.metrics?.input_tokens || 0,
                output_tokens: done.metrics?.output_tokens || 0,
                created_at: new Date().toISOString(),
              },
            ],
          }
        })
      } catch (err) {
        if ((err as { name?: string })?.name !== 'AbortError') {
          setActionError(err instanceof Error ? err.message : 'Discovery turn failed')
        }
      } finally {
        setSending(false)
        setStreamingText('')
        setStreamingTraces([])
        abortRef.current = null
      }
    },
    [executionMode, handleSaveBoard, selectedEffort, selectedModel, sessionData, user, webSearchEnabled],
  )

  // Fire pending initial turn immediately after `/canvas/new` -> `/projects/:id/canvas` redirect
  useEffect(() => {
    const pending = pendingBootstrapTurnRef.current
    if (!pending || !projectId || pending.projectUuid !== projectId || !sessionData) return
    pendingBootstrapTurnRef.current = null
    void executeDiscoveryTurn(projectId, pending.query, pending.attachments, sessionData)
  }, [executeDiscoveryTurn, projectId, sessionData])

  const handleBlankPromptSubmit = useCallback(async () => {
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
      await executeDiscoveryTurn(projectId, effectiveQuery, currentAttachments)
    }
  }, [executeDiscoveryTurn, navigate, projectId, promptInput, stagedAttachments, user])

  const handleSendChat = useCallback(async () => {
    const clean = promptInput.trim()
    if ((!clean && stagedAttachments.length === 0) || !projectId || sending) return
    const effectiveQuery = clean || 'Please inspect the attached file/image and update our design.'
    const attachmentsCopy = [...stagedAttachments]
    setPromptInput('')
    setStagedAttachments([])
    await executeDiscoveryTurn(projectId, effectiveQuery, attachmentsCopy)
  }, [executeDiscoveryTurn, projectId, promptInput, sending, stagedAttachments])

  const handleSubmitQuestionAnswers = useCallback(
    async (formattedAnswer: string) => {
      if (!projectId || sending) return
      setSessionData((prev) =>
        prev
          ? {
              ...prev,
              state: { ...prev.state, pending_questions: [] },
            }
          : prev,
      )
      await executeDiscoveryTurn(projectId, formattedAnswer, [])
    },
    [executeDiscoveryTurn, projectId, sending],
  )

  const handleSkipQuestions = useCallback(async () => {
    if (!projectId || sending) return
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
    )
  }, [executeDiscoveryTurn, projectId, sending])

  const handleDismissQuestions = useCallback(async () => {
    setSessionData((prev) =>
      prev
        ? {
            ...prev,
            state: { ...prev.state, pending_questions: [] },
          }
        : prev,
    )
    if (projectId && user) {
      try {
        const token = getEffectiveIdToken(user.idToken)
        await performCanvasActionApi(token, projectId, { action: 'dismiss_questions' })
      } catch {
        // non-blocking dismissal
      }
    }
  }, [projectId, user])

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
        const res = await performCanvasActionApi(token, projectId, payload)
        setSessionData(res.session)
        return res.session
      } catch (err) {
        setActionError(err instanceof Error ? err.message : 'Action failed')
        return null
      } finally {
        setBusyCardAction(false)
      }
    },
    [projectId, user],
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
      const token = getEffectiveIdToken(user.idToken)
      const board = await createCanvasBoardApi(token, projectId, payload)
      setSessionData((prev) =>
        prev
          ? {
              ...prev,
              phase: board.phase,
              active_board_uuid: board.board_uuid,
              boards: [...prev.boards, board],
            }
          : prev,
      )
    },
    [projectId, user],
  )

  const handleDeleteBoard = useCallback(
    async (boardUuid: string) => {
      if (!projectId || !user) return
      try {
        const token = getEffectiveIdToken(user.idToken)
        const res = await deleteCanvasBoardApi(token, projectId, boardUuid)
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

  if (authLoading || loadingSession) {
    return (
      <div
        data-workspace-theme={theme}
        className="relative flex h-dvh flex-col items-center justify-center bg-background text-foreground"
      >
        <GraphLoader variant="bar" label="Loading Discovery Canvas" className="fixed inset-x-0 top-0 z-50" />
        <GraphLoader
          variant="stage"
          label="Preparing Discovery Canvas…"
          sublabel="Restoring your boards, decisions, and session context"
        />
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

  const showBlankPrompt =
    !sending &&
    !bootstrapping &&
    !promptDismissed &&
    (!projectId || (sessionData !== null && sessionData.messages.length === 0))

  const currentPhase: CanvasPhase = sessionData?.phase || 'inception'

  const canvasPane = (
    <div className="flex size-full min-h-0 flex-col overflow-hidden">
      {projectId && (
        <CanvasBoardBar
          theme={theme}
          phase={currentPhase}
          phaseReady={Boolean(sessionData?.state.phase_ready)}
          canEdit={true}
          boards={sessionData?.boards || [activeBoard]}
          activeBoardUuid={activeBoard.board_uuid}
          onSwitchPhase={(nextPhase) => void handleSwitchPhase(nextPhase)}
          onSelectBoard={(boardUuid) =>
            void handleAction({ action: 'switch_board', board_uuid: boardUuid })
          }
          onCreateBoard={handleCreateBoard}
          onDeleteBoard={handleDeleteBoard}
        />
      )}
      <div className="relative min-h-0 flex-1 overflow-hidden">
        <PatternDotGrid
          id="discovery-canvas-dot-grid"
          className="pointer-events-none absolute inset-0 z-10 opacity-[0.06]"
        />
        <ExcalidrawBoard
          key={activeBoard.board_uuid}
          ref={boardRef}
          board={activeBoard}
          theme={theme}
          agentUpdating={sending}
          savingBoard={savingBoard}
          onSaveBoard={handleSaveBoard}
        />
        {showBlankPrompt && (
          <BlankCanvasPrompt
            promptInput={promptInput}
            onPromptInputChange={setPromptInput}
            stagedAttachments={stagedAttachments}
            onUploadFiles={(files) => void handleUploadFiles(files)}
            onRemoveAttachment={handleRemoveAttachment}
            extractingAttachment={extractingAttachment}
            submitting={bootstrapping}
            onSubmit={() => void handleBlankPromptSubmit()}
            onDismissToCanvas={projectId ? () => setPromptDismissed(true) : undefined}
          />
        )}
      </div>
    </div>
  )

  const chatPane = (
    <CanvasDiscoveryChat
      theme={theme}
      phase={currentPhase}
      messages={sessionData?.messages || []}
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
      selectedModel={selectedModel}
      onSelectModel={setSelectedModel}
      selectedEffort={selectedEffort}
      onSelectEffort={setSelectedEffort}
      webSearchEnabled={webSearchEnabled}
      onToggleWebSearch={() => setWebSearchEnabled((v) => !v)}
      onSend={() => void handleSendChat()}
      onStop={() => abortRef.current?.abort()}
      onSubmitQuestionAnswers={(ans) => void handleSubmitQuestionAnswers(ans)}
      onSkipQuestions={() => void handleSkipQuestions()}
      onDismissQuestions={() => void handleDismissQuestions()}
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
        onRenameProject={handleRenameProject}
        onOpenKnowledgeDrawer={() => setKnowledgeDrawerOpen(true)}
        onOpenVaultDialog={() => setVaultDialogOpen(true)}
        onOpenSettings={() => setSettingsDialogOpen(true)}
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
              withHandle
              aria-label="Resize canvas and chat panels"
              className="bg-transparent"
            />
            <ResizablePanel
              id="chat"
              minSize="24%"
              maxSize="48%"
              className="min-h-0 overflow-hidden p-3 pl-1.5"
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

      <CanvasSettingsDialog
        open={settingsDialogOpen}
        onOpenChange={setSettingsDialogOpen}
        theme={theme}
        onSetTheme={handleSetTheme}
        projectId={projectId || null}
        projectName={sessionData?.project_name || 'New Discovery Idea'}
        idToken={user ? getEffectiveIdToken(user.idToken) : null}
        executionMode={executionMode}
        onExecutionModeChange={setExecutionMode}
        onRenameProject={handleRenameProject}
        onDeletedProject={() => navigate('/projects', { replace: true })}
      />
    </div>
  )
}
