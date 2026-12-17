import React, {
  Component,
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from 'react'
import {
  Excalidraw,
  exportToBlob,
  getSceneVersion,
  restoreElements,
} from '@excalidraw/excalidraw'
import '@excalidraw/excalidraw/index.css'
import type { ExcalidrawImperativeAPI } from '@excalidraw/excalidraw/types'
import { RotateCcwIcon } from 'lucide-react'
import { GraphLoader } from '../shared/GraphLoader'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Spinner } from '../ui/spinner'
import {
  applySemanticPatchToElements,
  buildCanvasDigest,
  markUserMovedElements,
} from './semanticPatcher'
import type {
  CanvasBoardRecord,
  CanvasDigest,
  ExcalidrawLikeElement,
  SemanticBoardPatch,
} from './types'

export interface ExcalidrawBoardHandle {
  applyPatch: (patch: SemanticBoardPatch) => Promise<ExcalidrawLikeElement[] | null>
  getDigest: (consumeDelta?: boolean) => CanvasDigest
  exportFreehandSnapshot: () => Promise<string | null>
  getCurrentScene: () => {
    elements: ExcalidrawLikeElement[]
    appState: Record<string, unknown>
  }
}

export interface ExcalidrawBoardProps {
  board: CanvasBoardRecord
  theme: 'light' | 'dark'
  agentUpdating: boolean
  savingBoard: boolean
  onSaveBoard: (
    boardUuid: string,
    sceneJson: { elements: ExcalidrawLikeElement[]; appState: Record<string, unknown> },
    digest: CanvasDigest,
  ) => void | Promise<void>
}

const PERSISTABLE_APP_STATE_KEYS = [
  'viewBackgroundColor',
  'gridSize',
  'gridStep',
  'gridModeEnabled',
  'scrollX',
  'scrollY',
  'zoom',
] as const

/**
 * Strip non-serializable Excalidraw runtime fields (most critically `collaborators`,
 * which is a `Map` at runtime and becomes `{}` after JSON round-trip, crashing
 * Excalidraw's `<InteractiveCanvas>` with `collaborators.forEach is not a function`).
 */
function sanitizePersistedAppState(
  raw: Record<string, unknown> | null | undefined,
): Record<string, unknown> {
  if (!raw || typeof raw !== 'object') return {}
  const clean: Record<string, unknown> = {}
  for (const key of PERSISTABLE_APP_STATE_KEYS) {
    const value = raw[key]
    if (value !== undefined) {
      clean[key] = value
    }
  }
  return clean
}

interface CanvasErrorBoundaryProps {
  children: React.ReactNode
}

interface CanvasErrorBoundaryState {
  errorMessage: string | null
  resetCount: number
}

class CanvasErrorBoundary extends Component<CanvasErrorBoundaryProps, CanvasErrorBoundaryState> {
  state: CanvasErrorBoundaryState = { errorMessage: null, resetCount: 0 }

  static getDerivedStateFromError(error: unknown): Partial<CanvasErrorBoundaryState> {
    return {
      errorMessage: error instanceof Error ? error.message : 'Canvas rendering error',
    }
  }

  render(): React.ReactNode {
    if (this.state.errorMessage) {
      return (
        <div className="flex size-full flex-col items-center justify-center gap-3 bg-background p-6 text-center text-foreground">
          <p className="text-sm font-medium text-foreground">
            The diagram canvas encountered a rendering issue.
          </p>
          <p className="max-w-md text-xs text-muted-foreground">{this.state.errorMessage}</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              this.setState((prev) => ({ errorMessage: null, resetCount: prev.resetCount + 1 }))
            }
          >
            <RotateCcwIcon data-icon="inline-start" />
            Reload canvas
          </Button>
        </div>
      )
    }
    return <React.Fragment key={this.state.resetCount}>{this.props.children}</React.Fragment>
  }
}

function normalizeForExcalidraw(
  rawElements: readonly ExcalidrawLikeElement[],
): ExcalidrawLikeElement[] {
  if (!rawElements || rawElements.length === 0) return []
  return restoreElements(rawElements as never, null, {
    repairBindings: true,
    refreshDimensions: true,
  }) as unknown as ExcalidrawLikeElement[]
}

function getSavedLiveElements(board: CanvasBoardRecord): ExcalidrawLikeElement[] {
  const savedLive = (board.scene_json?.elements || []).filter((el) => !el.isDeleted)
  return savedLive.length > 0 ? normalizeForExcalidraw(savedLive) : []
}

export const ExcalidrawBoard = forwardRef<ExcalidrawBoardHandle, ExcalidrawBoardProps>(
  function ExcalidrawBoard({ board, theme, agentUpdating, savingBoard, onSaveBoard }, ref) {
    const initialElements = useMemo(
      () => getSavedLiveElements(board),
      // Computed once per mounted board (parent keys ExcalidrawBoard by board_uuid)
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [board.board_uuid],
    )

    const initialAppState = useMemo(
      () => ({
        ...sanitizePersistedAppState(board.scene_json?.appState),
        collaborators: new Map(),
        viewBackgroundColor: theme === 'dark' ? '#000000' : '#fafafa',
        theme,
      }),
      // Computed once per mounted board; live theme updates flow via the `theme` prop
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [board.board_uuid],
    )

    const apiRef = useRef<ExcalidrawImperativeAPI | null>(null)
    const elementsRef = useRef<ExcalidrawLikeElement[]>(initialElements)
    const lastSceneVersionRef = useRef<number>(getSceneVersion(initialElements as never))
    const lastDigestRef = useRef<CanvasDigest | null>(
      buildCanvasDigest(
        initialElements,
        board.board_uuid,
        null,
        board.semantic_index_json?.direction || 'LR',
      ),
    )
    const saveTimerRef = useRef<number | null>(null)
    const suppressChangeRef = useRef(false)
    const hydratingRef = useRef(false)
    const undoStackRef = useRef<ExcalidrawLikeElement[][]>([])
    const pendingPatchesRef = useRef<SemanticBoardPatch[]>([])
    const patchSeqRef = useRef(0)
    const [canUndoAgent, setCanUndoAgent] = useState(false)

    const scheduleAutosave = useCallback(
      (elements: ExcalidrawLikeElement[], appState: Record<string, unknown>) => {
        if (saveTimerRef.current) {
          window.clearTimeout(saveTimerRef.current)
        }
        const targetBoardUuid = board.board_uuid
        const direction = board.semantic_index_json?.direction || 'LR'
        saveTimerRef.current = window.setTimeout(() => {
          // Do NOT overwrite `lastDigestRef.current` during autosave — keep the baseline pinned
          // to what the agent last saw so `user_delta` stays intact until the user's next turn.
          const digest = buildCanvasDigest(
            elements,
            targetBoardUuid,
            null,
            direction,
          )
          void onSaveBoard(
            targetBoardUuid,
            {
              elements,
              appState: {
                viewBackgroundColor: appState.viewBackgroundColor,
                gridSize: appState.gridSize,
              },
            },
            digest,
          )
        }, 1200)
      },
      [board.board_uuid, board.semantic_index_json?.direction, onSaveBoard],
    )

    useEffect(() => {
      return () => {
        if (saveTimerRef.current) {
          window.clearTimeout(saveTimerRef.current)
        }
      }
    }, [])

    const applyPatchInternal = useCallback(
      async (patch: SemanticBoardPatch): Promise<ExcalidrawLikeElement[] | null> => {
        if (patch.board_uuid && patch.board_uuid !== board.board_uuid) {
          return null
        }
        const seq = ++patchSeqRef.current
        const liveElements = (
          apiRef.current?.getSceneElements() || elementsRef.current
        ) as unknown as ExcalidrawLikeElement[]
        undoStackRef.current.push(liveElements.map((e) => ({ ...e })))
        if (undoStackRef.current.length > 10) undoStackRef.current.shift()
        setCanUndoAgent(true)

        const rawMerged = await applySemanticPatchToElements(liveElements, patch, theme)
        if (seq !== patchSeqRef.current) return null
        const merged = normalizeForExcalidraw(rawMerged)
        elementsRef.current = merged
        lastSceneVersionRef.current = getSceneVersion(merged as never)

        if (apiRef.current) {
          suppressChangeRef.current = true
          apiRef.current.updateScene({ elements: merged as never })
          window.setTimeout(() => {
            suppressChangeRef.current = false
            apiRef.current?.scrollToContent(merged as never, { fitToContent: true })
          }, 60)
        } else {
          pendingPatchesRef.current.push(patch)
        }

        const digest = buildCanvasDigest(
          merged,
          board.board_uuid,
          lastDigestRef.current,
          patch.direction || 'LR',
        )
        lastDigestRef.current = digest
        return merged
      },
      [board.board_uuid, theme],
    )

    // Hydrate board asynchronously via ELK if scene_json is empty but semantic_index has nodes
    useEffect(() => {
      if (initialElements.length > 0) return
      const sem = board.semantic_index_json
      if (!sem || !Array.isArray(sem.nodes) || sem.nodes.length === 0) return
      let cancelled = false
      hydratingRef.current = true
      const seq = ++patchSeqRef.current
      void (async () => {
        try {
          const rawSynthesized = await applySemanticPatchToElements(
            [],
            {
              board_uuid: board.board_uuid,
              direction: sem.direction || 'LR',
              upsert_frames: sem.frames || [],
              upsert_nodes: sem.nodes || [],
              upsert_edges: sem.edges || [],
              remove_ids: [],
              semantic_index: sem,
            },
            theme,
          )
          if (cancelled || seq !== patchSeqRef.current) return
          const normalized = normalizeForExcalidraw(rawSynthesized)
          elementsRef.current = normalized
          lastSceneVersionRef.current = getSceneVersion(normalized as never)
          lastDigestRef.current = buildCanvasDigest(
            normalized,
            board.board_uuid,
            null,
            sem.direction || 'LR',
          )
          if (apiRef.current) {
            suppressChangeRef.current = true
            apiRef.current.updateScene({ elements: normalized as never })
            window.setTimeout(() => {
              suppressChangeRef.current = false
              apiRef.current?.scrollToContent(normalized as never, { fitToContent: true })
            }, 80)
          }
        } finally {
          if (!cancelled) {
            hydratingRef.current = false
          }
        }
      })()
      return () => {
        cancelled = true
        hydratingRef.current = false
      }
      // Run once per mounted board
      // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [board.board_uuid])

    const handleExcalidrawApi = useCallback(
      (api: ExcalidrawImperativeAPI) => {
        apiRef.current = api
        if (pendingPatchesRef.current.length > 0) {
          const queued = pendingPatchesRef.current.splice(0)
          const seq = ++patchSeqRef.current
          void (async () => {
            let latest = elementsRef.current
            for (const patch of queued) {
              latest = normalizeForExcalidraw(
                await applySemanticPatchToElements(latest, patch, theme),
              )
            }
            if (seq !== patchSeqRef.current) return
            elementsRef.current = latest
            lastSceneVersionRef.current = getSceneVersion(latest as never)
            suppressChangeRef.current = true
            api.updateScene({ elements: latest as never })
            window.setTimeout(() => {
              suppressChangeRef.current = false
              api.scrollToContent(latest as never, { fitToContent: true })
            }, 80)
          })()
        } else if (elementsRef.current.length > 0) {
          suppressChangeRef.current = true
          api.updateScene({ elements: elementsRef.current as never })
          window.setTimeout(() => {
            suppressChangeRef.current = false
            api.scrollToContent(elementsRef.current as never, { fitToContent: true })
          }, 80)
        }
      },
      [theme],
    )

    useImperativeHandle(
      ref,
      () => ({
        applyPatch: applyPatchInternal,
        getDigest(consumeDelta = false) {
          const liveElements = (
            apiRef.current?.getSceneElements() || elementsRef.current
          ) as unknown as ExcalidrawLikeElement[]
          const digest = buildCanvasDigest(
            liveElements,
            board.board_uuid,
            lastDigestRef.current,
            board.semantic_index_json?.direction || 'LR',
          )
          if (consumeDelta) {
            lastDigestRef.current = digest
          }
          return digest
        },
        async exportFreehandSnapshot() {
          const liveElements = (
            apiRef.current?.getSceneElements() || elementsRef.current
          ).filter((e) => !e.isDeleted)
          if (liveElements.length === 0) return null
          try {
            const blob = await exportToBlob({
              elements: liveElements as never,
              appState: {
                exportBackground: true,
                viewBackgroundColor: theme === 'dark' ? '#000000' : '#fafafa',
              },
              files: apiRef.current?.getFiles() ?? null,
              maxWidthOrHeight: 1024,
              mimeType: 'image/png',
            })
            return await new Promise<string | null>((resolve) => {
              const reader = new FileReader()
              reader.onloadend = () =>
                resolve(typeof reader.result === 'string' ? reader.result : null)
              reader.onerror = () => resolve(null)
              reader.readAsDataURL(blob)
            })
          } catch {
            return null
          }
        },
        getCurrentScene() {
          const liveElements = (
            apiRef.current?.getSceneElements() || elementsRef.current
          ) as unknown as ExcalidrawLikeElement[]
          const rawAppState = (apiRef.current?.getAppState() || {}) as unknown as Record<
            string,
            unknown
          >
          return { elements: liveElements, appState: sanitizePersistedAppState(rawAppState) }
        },
      }),
      [applyPatchInternal, board.board_uuid, board.semantic_index_json?.direction, theme],
    )

    const handleUndoAgentEdit = useCallback(() => {
      const prev = undoStackRef.current.pop()
      if (!prev) return
      setCanUndoAgent(undoStackRef.current.length > 0)
      elementsRef.current = prev
      lastSceneVersionRef.current = getSceneVersion(prev as never)
      suppressChangeRef.current = true
      apiRef.current?.updateScene({ elements: prev as never })
      window.setTimeout(() => {
        suppressChangeRef.current = false
      }, 40)
      scheduleAutosave(prev, {})
    }, [scheduleAutosave])

    const handleExcalidrawChange = useCallback(
      (rawElements: readonly unknown[], appState: unknown) => {
        if (suppressChangeRef.current || hydratingRef.current) return
        const nextEls = rawElements as ExcalidrawLikeElement[]
        const nextVersion = getSceneVersion(nextEls as never)
        if (nextVersion === lastSceneVersionRef.current) return

        const marked = markUserMovedElements(elementsRef.current, nextEls)
        const didMarkMoved = marked.some((el, i) => el !== nextEls[i])
        elementsRef.current = marked
        lastSceneVersionRef.current = getSceneVersion(marked as never)

        if (didMarkMoved) {
          suppressChangeRef.current = true
          apiRef.current?.updateScene({ elements: marked as never })
          window.setTimeout(() => {
            suppressChangeRef.current = false
          }, 0)
        }
        scheduleAutosave(marked, (appState || {}) as Record<string, unknown>)
      },
      [scheduleAutosave],
    )

    return (
      <div className="kc-excalidraw-host relative size-full overflow-hidden bg-background">
        {(agentUpdating || savingBoard) && (
          <GraphLoader
            variant="bar"
            label={agentUpdating ? 'Updating diagram' : 'Saving board'}
            className="absolute inset-x-0 top-0 z-30"
          />
        )}
        <CanvasErrorBoundary key={board.board_uuid}>
          <Excalidraw
            key={board.board_uuid}
            excalidrawAPI={handleExcalidrawApi}
            initialData={{
              elements: initialElements as never,
              appState: initialAppState as never,
            }}
            theme={theme}
            onChange={handleExcalidrawChange}
            UIOptions={{
              canvasActions: {
                loadScene: false,
                saveToActiveFile: false,
                toggleTheme: false,
              },
            }}
          />
        </CanvasErrorBoundary>

        <div className="pointer-events-none absolute top-3 left-1/2 z-20 flex -translate-x-1/2 items-center gap-2">
          {agentUpdating && (
            <Badge
              variant="secondary"
              role="status"
              aria-live="polite"
              className="pointer-events-auto gap-1.5 border border-border bg-popover/95 px-2.5 py-1 text-foreground shadow-sm"
            >
              <Spinner />
              <span>Updating diagram…</span>
            </Badge>
          )}
          {!agentUpdating && savingBoard && (
            <Badge variant="outline" className="pointer-events-auto bg-popover/90 text-muted-foreground">
              Saving…
            </Badge>
          )}
          {canUndoAgent && !agentUpdating && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleUndoAgentEdit}
              className="pointer-events-auto bg-popover/95 shadow-sm"
            >
              <RotateCcwIcon data-icon="inline-start" />
              Undo agent edit
            </Button>
          )}
        </div>
      </div>
    )
  },
)
