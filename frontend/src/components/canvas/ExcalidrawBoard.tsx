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
import { CheckCircle2Icon, QuoteIcon, RotateCcwIcon, SparklesIcon } from 'lucide-react'
import { GraphLoader } from '../shared/GraphLoader'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Spinner } from '../ui/spinner'
import {
  applySemanticPatchToElements,
  buildCanvasDigest,
  getDefaultCanvasBackground,
  markUserMovedElements,
  normalizeAgentElementStyles,
} from './semanticPatcher'
import type {
  CanvasBoardRecord,
  CanvasDigest,
  ExcalidrawLikeElement,
  QuotedCanvasElement,
  SemanticBoardPatch,
} from './types'

export interface ExcalidrawBoardHandle {
  applyPatch: (patch: SemanticBoardPatch) => Promise<ExcalidrawLikeElement[] | null>
  restoreScene: (elements: ExcalidrawLikeElement[]) => ExcalidrawLikeElement[]
  getDigest: (consumeDelta?: boolean) => CanvasDigest
  exportFreehandSnapshot: () => Promise<string | null>
  getCurrentScene: () => {
    elements: ExcalidrawLikeElement[]
    appState: Record<string, unknown>
  }
}

export interface VisualReviewStatus {
  state: 'checking' | 'repaired' | 'passed'
  message: string
}

export interface ExcalidrawBoardProps {
  board: CanvasBoardRecord
  theme: 'light' | 'dark'
  agentUpdating: boolean
  savingBoard: boolean
  visualReviewStatus?: VisualReviewStatus | null
  onSaveBoard: (
    boardUuid: string,
    sceneJson: { elements: ExcalidrawLikeElement[]; appState: Record<string, unknown> },
    digest: CanvasDigest,
  ) => void | Promise<void>
  onQuoteElements?: (elements: QuotedCanvasElement[]) => void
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
  return savedLive.length > 0 ? normalizeForExcalidraw(normalizeAgentElementStyles(savedLive)) : []
}

function isSceneBehindSemanticIndex(
  elements: readonly ExcalidrawLikeElement[],
  semanticIndex: CanvasBoardRecord['semantic_index_json'] | null | undefined,
): boolean {
  const semNodes = semanticIndex?.nodes || []
  if (semNodes.length === 0) return false
  if (elements.length === 0) return true
  const presentSemanticIds = new Set<string>()
  for (const el of elements) {
    if (el.isDeleted) continue
    const cd = (el.customData || {}) as Record<string, unknown>
    if (
      cd.source === 'agent' &&
      typeof cd.semanticId === 'string' &&
      cd.semanticId &&
      cd.kind !== 'label' &&
      cd.kind !== 'edge' &&
      cd.kind !== 'frame' &&
      cd.kind !== 'decor'
    ) {
      presentSemanticIds.add(cd.semanticId)
    } else if (
      cd.source !== 'agent' &&
      el.type !== 'freedraw' &&
      el.type !== 'arrow' &&
      el.type !== 'line' &&
      !(el.type === 'text' && el.containerId)
    ) {
      presentSemanticIds.add(`user-${el.id.slice(0, 10)}`)
    }
  }
  return semNodes.some((n) => !presentSemanticIds.has(n.id))
}

function extractSelectedQuotedElements(
  elements: readonly ExcalidrawLikeElement[],
  selectedIdsMap: Record<string, boolean> | undefined,
  board: CanvasBoardRecord,
): QuotedCanvasElement[] {
  if (!selectedIdsMap) return []
  const selectedIds = new Set(
    Object.entries(selectedIdsMap)
      .filter(([, isSelected]) => Boolean(isSelected))
      .map(([id]) => id),
  )
  if (selectedIds.size === 0) return []

  const live = elements.filter((e) => !e.isDeleted)
  const byId = new Map<string, ExcalidrawLikeElement>()
  for (const el of live) byId.set(el.id, el)

  const semNodes = board.semantic_index_json?.nodes || []
  const semFrames = board.semantic_index_json?.frames || []
  const semEdges = board.semantic_index_json?.edges || []
  const frameById = new Map(semFrames.map((f) => [f.id, f.label]))
  const nodeBySemId = new Map(semNodes.map((n) => [n.id, n]))

  const result: QuotedCanvasElement[] = []
  const seen = new Set<string>()

  const getBoundText = (el: ExcalidrawLikeElement): string => {
    if (typeof el.text === 'string' && el.text.trim()) return el.text.trim()
    for (const bound of el.boundElements || []) {
      if (bound.type === 'text') {
        const txtEl = byId.get(bound.id)
        if (txtEl && typeof txtEl.text === 'string' && txtEl.text.trim()) {
          return txtEl.text.trim()
        }
      }
    }
    return ''
  }

  for (const el of live) {
    if (!selectedIds.has(el.id)) continue
    // If the user clicked a bound text element, resolve to its parent container shape
    const target = el.containerId ? byId.get(el.containerId) ?? el : el
    const cd = (target.customData || {}) as Record<string, unknown>
    const semId = typeof cd.semanticId === 'string' && cd.semanticId ? cd.semanticId : target.id
    if (seen.has(semId)) continue

    const cdKind = typeof cd.kind === 'string' ? cd.kind : ''
    if (cdKind === 'decor' || cdKind === 'label') continue

    const semNode = nodeBySemId.get(semId)
    if (semNode) {
      seen.add(semId)
      const neighbors = semEdges
        .filter((e) => e.source === semNode.id || e.target === semNode.id)
        .map((e) => {
          const otherId = e.source === semNode.id ? e.target : e.source
          const otherLbl = nodeBySemId.get(otherId)?.label || otherId
          const dir = e.source === semNode.id ? '→' : '←'
          return `${dir} ${otherLbl}${e.label ? ` (${e.label})` : ''}`
        })
        .slice(0, 6)
      result.push({
        id: semNode.id,
        label: semNode.label,
        kind: semNode.kind,
        description: semNode.description || '',
        group_label: semNode.group_id ? frameById.get(semNode.group_id) || '' : '',
        neighbors,
      })
      continue
    }

    if (cdKind === 'frame' || frameById.has(semId)) {
      seen.add(semId)
      const label = frameById.get(semId) || getBoundText(target) || 'Stage Frame'
      result.push({ id: semId, label, kind: 'frame' })
      continue
    }

    const label = getBoundText(target) || `${target.type} element`
    seen.add(semId)
    result.push({
      id: semId,
      label: label.replace(/\s+/g, ' ').slice(0, 120),
      kind: target.type === 'arrow' || target.type === 'line' ? 'edge' : cdKind || target.type || 'element',
    })
  }

  return result.slice(0, 10)
}

export const ExcalidrawBoard = forwardRef<ExcalidrawBoardHandle, ExcalidrawBoardProps>(
  function ExcalidrawBoard(
    { board, theme, agentUpdating, savingBoard, visualReviewStatus = null, onSaveBoard, onQuoteElements },
    ref,
  ) {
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
        // Default canvas background follows workspace mode: `#fafafa` in light, `#ffffff` in dark
        // (Excalidraw's `theme="dark"` inverts `#ffffff` cleanly to `#121212`).
        viewBackgroundColor: getDefaultCanvasBackground(theme),
        theme,
      }),
      // Computed once per mounted board; live theme updates sync via the effect below
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [board.board_uuid],
    )

    const apiRef = useRef<ExcalidrawImperativeAPI | null>(null)
    const onSaveBoardRef = useRef(onSaveBoard)
    onSaveBoardRef.current = onSaveBoard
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
    const pendingPatchesRef = useRef<SemanticBoardPatch[]>([])
    const patchSeqRef = useRef(0)
    const [selectedQuotes, setSelectedQuotes] = useState<QuotedCanvasElement[]>([])
    const lastSelectionKeyRef = useRef<string>('')

    const scheduleAutosave = useCallback(
      (elements: ExcalidrawLikeElement[], appState: Record<string, unknown>) => {
        if (agentUpdating) return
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
          void onSaveBoardRef.current(
            targetBoardUuid,
            {
              elements,
              appState: {
                viewBackgroundColor: getDefaultCanvasBackground(theme),
                gridSize: appState.gridSize,
              },
            },
            digest,
          )
        }, 1200)
      },
      [agentUpdating, board.board_uuid, board.semantic_index_json?.direction, theme],
    )

    // Keep live Excalidraw theme + canonical default background synchronized with workspace mode
    useEffect(() => {
      const api = apiRef.current
      if (!api) return
      suppressChangeRef.current = true
      api.updateScene({
        appState: {
          theme,
          viewBackgroundColor: getDefaultCanvasBackground(theme),
        },
      })
      const timer = window.setTimeout(() => {
        suppressChangeRef.current = false
      }, 60)
      return () => {
        window.clearTimeout(timer)
      }
    }, [theme])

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
        // Cancel any pending debounced autosave so a stale pre-patch snapshot cannot race the patch
        if (saveTimerRef.current) {
          window.clearTimeout(saveTimerRef.current)
          saveTimerRef.current = null
        }
        const seq = ++patchSeqRef.current
        const liveElements = (
          apiRef.current?.getSceneElements() || elementsRef.current
        ) as unknown as ExcalidrawLikeElement[]

        const rawMerged = await applySemanticPatchToElements(liveElements, patch, theme)
        if (seq !== patchSeqRef.current) return null
        const merged = normalizeForExcalidraw(rawMerged)
        elementsRef.current = merged
        lastSceneVersionRef.current = getSceneVersion(merged as never)

        if (apiRef.current) {
          suppressChangeRef.current = true
          apiRef.current.updateScene({ elements: merged as never })
          window.setTimeout(() => {
            apiRef.current?.scrollToContent(merged as never, { fitToContent: true })
            window.setTimeout(() => {
              suppressChangeRef.current = false
            }, 60)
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

    // Hydrate board asynchronously via ELK if scene_json is empty OR behind semantic_index_json
    useEffect(() => {
      const sem = board.semantic_index_json
      if (!isSceneBehindSemanticIndex(initialElements, sem)) return
      let cancelled = false
      hydratingRef.current = true
      const seq = ++patchSeqRef.current
      void (async () => {
        try {
          const rawSynthesized = await applySemanticPatchToElements(
            initialElements,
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
              apiRef.current?.scrollToContent(normalized as never, { fitToContent: true })
              window.setTimeout(() => {
                suppressChangeRef.current = false
              }, 60)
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
              api.scrollToContent(latest as never, { fitToContent: true })
              window.setTimeout(() => {
                suppressChangeRef.current = false
              }, 60)
            }, 80)
          })()
        } else if (elementsRef.current.length > 0) {
          suppressChangeRef.current = true
          api.updateScene({ elements: elementsRef.current as never })
          window.setTimeout(() => {
            api.scrollToContent(elementsRef.current as never, { fitToContent: true })
            window.setTimeout(() => {
              suppressChangeRef.current = false
            }, 60)
          }, 80)
        }
      },
      [theme],
    )

    const restoreSceneInternal = useCallback(
      (rawElements: ExcalidrawLikeElement[]): ExcalidrawLikeElement[] => {
        if (saveTimerRef.current) {
          window.clearTimeout(saveTimerRef.current)
          saveTimerRef.current = null
        }
        const restored = normalizeForExcalidraw(rawElements.map((e) => ({ ...e })))
        elementsRef.current = restored
        lastSceneVersionRef.current = getSceneVersion(restored as never)
        lastSelectionKeyRef.current = ''
        setSelectedQuotes([])
        if (apiRef.current) {
          suppressChangeRef.current = true
          apiRef.current.updateScene({ elements: restored as never })
          window.setTimeout(() => {
            suppressChangeRef.current = false
          }, 50)
        }
        lastDigestRef.current = buildCanvasDigest(
          restored,
          board.board_uuid,
          null,
          board.semantic_index_json?.direction || 'LR',
        )
        return restored
      },
      [board.board_uuid, board.semantic_index_json?.direction],
    )

    useImperativeHandle(
      ref,
      () => ({
        applyPatch: applyPatchInternal,
        restoreScene: restoreSceneInternal,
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
                exportWithDarkMode: theme === 'dark',
                viewBackgroundColor: getDefaultCanvasBackground(theme),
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
      [
        applyPatchInternal,
        board.board_uuid,
        board.semantic_index_json?.direction,
        restoreSceneInternal,
        theme,
      ],
    )

    const handleExcalidrawChange = useCallback(
      (rawElements: readonly unknown[], appState: unknown) => {
        const nextEls = rawElements as ExcalidrawLikeElement[]
        const stateObj = (appState || {}) as Record<string, unknown>

        // Track partial diagram element selections so the user can quote them to the agent
        if (onQuoteElements) {
          const selMap = stateObj.selectedElementIds as Record<string, boolean> | undefined
          const selKey = selMap
            ? Object.keys(selMap)
                .filter((k) => selMap[k])
                .sort()
                .join(',')
            : ''
          if (selKey !== lastSelectionKeyRef.current) {
            lastSelectionKeyRef.current = selKey
            setSelectedQuotes(extractSelectedQuotedElements(nextEls, selMap, board))
          }
        }

        if (suppressChangeRef.current || hydratingRef.current) return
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
        scheduleAutosave(marked, stateObj)
      },
      [board, onQuoteElements, scheduleAutosave],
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
          {!agentUpdating && visualReviewStatus && (
            <Badge
              variant={visualReviewStatus.state === 'repaired' ? 'default' : 'secondary'}
              role="status"
              aria-live="polite"
              data-testid="kc-canvas-visual-review-badge"
              className="pointer-events-auto gap-1.5 border border-border/80 bg-popover/95 px-2.5 py-1 text-foreground shadow-sm"
            >
              {visualReviewStatus.state === 'checking' ? (
                <Spinner />
              ) : visualReviewStatus.state === 'repaired' ? (
                <SparklesIcon className="size-3.5 text-primary" aria-hidden="true" />
              ) : (
                <CheckCircle2Icon className="size-3.5 text-emerald-500" aria-hidden="true" />
              )}
              <span>{visualReviewStatus.message}</span>
            </Badge>
          )}
        </div>
        {onQuoteElements && selectedQuotes.length > 0 && (
          <div className="pointer-events-none absolute bottom-4 left-1/2 z-20 flex -translate-x-1/2 items-center">
            <Button
              type="button"
              size="sm"
              data-testid="kc-canvas-quote-selection-btn"
              onClick={() => onQuoteElements(selectedQuotes)}
              className="pointer-events-auto shadow-elevated"
            >
              <QuoteIcon data-icon="inline-start" />
              <span>
                {selectedQuotes.length === 1
                  ? `Quote “${selectedQuotes[0].label.slice(0, 28)}” to agent`
                  : `Quote ${selectedQuotes.length} selected elements to agent`}
              </span>
            </Button>
          </div>
        )}
      </div>
    )
  },
)
