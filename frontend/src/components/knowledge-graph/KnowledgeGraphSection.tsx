import * as React from 'react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangleIcon,
  BoxIcon,
  Maximize2Icon,
  NetworkIcon,
  RefreshCwIcon,
  ScanIcon,
  SearchIcon,
  XIcon,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Empty,
  EmptyContent,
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
import { GraphLoader } from '@/components/shared/GraphLoader'
import { Skeleton } from '@/components/ui/skeleton'
import { Spinner } from '@/components/ui/spinner'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import {
  filterAndSortGraphEntities,
  summarizeEntityTypes,
} from '@/components/workspace/workspaceHelpers'
import {
  fetchProjectGraphApi,
  getEffectiveIdToken,
  type ProjectGraphRecord,
} from '@/lib/api'
import { cn } from '@/lib/utils'
import {
  DEFAULT_PITCH_3D,
  DEFAULT_YAW_3D,
  MAX_PITCH_3D,
  MAX_ZOOM,
  computeFitCamera,
  projectPoint2D,
  projectPoint3D,
  renderGraphFrame,
} from './canvasRenderer.ts'
import type { ProjectedNode } from './canvasRenderer.ts'
import { DisplayForcesPopover } from './DisplayForcesPopover.tsx'
import { buildKnowledgeGraph, computeVisibleSubgraph } from './graphModel.ts'
import { GraphOverlays } from './GraphOverlays.tsx'
import { GraphToolbar } from './GraphToolbar.tsx'
import type { TimelapseProgress } from './GraphToolbar.tsx'
import { attachGraphInteractions } from './interactionController.ts'
import type { OrbitInertia } from './interactionController.ts'
import { NodeInspectorDrawer } from './NodeInspectorDrawer.tsx'
import { KnowledgeGraphPhysics } from './physicsEngine.ts'
import {
  SpriteCache,
  buildColorMaps,
  getGraphThemePalette,
  resolveNodeColor,
} from './spriteCache.ts'
import type { ColorMaps } from './spriteCache.ts'
import { DEFAULT_CAMERA_2D, DEFAULT_FORCE_CONFIG } from './types.ts'
import type {
  BuiltKnowledgeGraph,
  CameraState,
  ColorMode,
  ForceConfig,
  GraphNode,
  GraphThemePalette,
  VisibleSubgraph,
} from './types.ts'

export interface KnowledgeGraphSectionProps {
  projectId: string
  idToken: string | null | undefined
  theme: 'dark' | 'light'
  refreshNonce: number
  expanded: boolean
  onExpandedChange: (expanded: boolean) => void
  onInspectDocument?: (docUuid: string) => void
  variant?: 'standalone' | 'sidebar'
  onStatsChange?: (stats: { totalNodes: number; totalEdges: number }) => void
}

const COLOR_MODE_CYCLE: readonly ColorMode[] = [
  'hierarchy',
  'type',
  'source',
  'topics',
]

const RAD_TO_DEG = 180 / Math.PI
const DEG_TO_RAD = Math.PI / 180
const AMBIENT_FRAME_INTERVAL_MS = 33
const AUTO_SPIN_RAD_PER_SEC = 0.24
const INERTIA_DECAY_RATE = 6.5
const INERTIA_STOP_EPSILON = 0.002
const CAMERA_EASE_RATE = 10
const POP_IN_PRUNE_SEC = 0.5

function clamp(value: number, min: number, max: number): number {
  return value < min ? min : value > max ? max : value
}

function normalizeDegrees(rad: number): number {
  const raw = rad * RAD_TO_DEG
  let wrapped = ((((raw + 180) % 360) + 360) % 360) - 180
  if (wrapped === -180 && raw > 0) wrapped = 180
  return Math.round(wrapped)
}

function formatTimelapseDate(iso: string | null | undefined): string {
  if (!iso) return ''
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return ''
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  }).format(parsed)
}

function getInitialReducedMotion(): boolean {
  if (typeof window === 'undefined' || !window.matchMedia) return false
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

const GRAPH_CACHE_TTL_MS = 5 * 60 * 1000
const GRAPH_SESSION_KEY_PREFIX = 'kc_graph_cache_v1:'

interface CachedGraphEntry {
  record: ProjectGraphRecord
  fetchedAt: number
}

const memoryGraphCache = new Map<string, CachedGraphEntry>()

function readCachedGraph(projectId: string): CachedGraphEntry | null {
  const inMem = memoryGraphCache.get(projectId)
  if (inMem) return inMem
  if (typeof window === 'undefined') return null
  try {
    const raw = window.sessionStorage.getItem(`${GRAPH_SESSION_KEY_PREFIX}${projectId}`)
    if (!raw) return null
    const parsed = JSON.parse(raw) as CachedGraphEntry
    if (parsed && parsed.record && Array.isArray(parsed.record.nodes) && typeof parsed.fetchedAt === 'number') {
      memoryGraphCache.set(projectId, parsed)
      return parsed
    }
  } catch {
    // ignore storage read errors
  }
  return null
}

function writeCachedGraph(projectId: string, record: ProjectGraphRecord): void {
  const entry: CachedGraphEntry = { record, fetchedAt: Date.now() }
  memoryGraphCache.set(projectId, entry)
  if (typeof window === 'undefined') return
  try {
    window.sessionStorage.setItem(
      `${GRAPH_SESSION_KEY_PREFIX}${projectId}`,
      JSON.stringify(entry),
    )
  } catch {
    // ignore quota errors for very large graphs
  }
}

export function KnowledgeGraphSection({
  projectId,
  idToken,
  theme,
  refreshNonce,
  expanded,
  onExpandedChange,
  onInspectDocument,
  variant = 'standalone',
  onStatsChange,
}: KnowledgeGraphSectionProps): React.ReactElement {
  // Hydrate immediately from client cache when switching back to a project so we never blank out or rebuild from scratch.
  const initialCached = useMemo(
    () => (projectId ? readCachedGraph(projectId) : null),
    [projectId],
  )
  // Remote data state
  const [graph, setGraph] = useState<BuiltKnowledgeGraph | null>(() =>
    initialCached ? buildKnowledgeGraph(initialCached.record) : null,
  )
  const [initialLoading, setInitialLoading] = useState(!initialCached)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [manualRefreshTick, setManualRefreshTick] = useState(0)

  // Interactive graph UI state
  const [mode3d, setMode3d] = useState(false)
  const [colorMode, setColorMode] = useState<ColorMode>('hierarchy')
  const [forceConfig, setForceConfig] = useState<ForceConfig>(() => ({
    ...DEFAULT_FORCE_CONFIG,
  }))
  const [searchQuery, setSearchQuery] = useState('')
  const [entityTypeFilter, setEntityTypeFilter] = useState('all')
  const [localGraph, setLocalGraph] = useState(false)
  const [hideOrphans, setHideOrphans] = useState(false)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [forcesOpen, setForcesOpen] = useState(false)
  const [fullscreen, setFullscreen] = useState(false)
  const [autoSpin, setAutoSpin] = useState(false)
  const [reducedMotion, setReducedMotion] = useState<boolean>(() =>
    getInitialReducedMotion(),
  )

  // Chronological Timelapse state
  const [timelapseActive, setTimelapseActive] = useState(false)
  const [timelapseStep, setTimelapseStep] = useState<number | null>(null)

  // Synced 3D orbit dock angles (in degrees)
  const [orbitAnglesDeg, setOrbitAnglesDeg] = useState<{
    yaw: number
    pitch: number
  }>(() => ({
    yaw: normalizeDegrees(DEFAULT_YAW_3D),
    pitch: Math.round(DEFAULT_PITCH_3D * RAD_TO_DEG),
  }))

  // Derived theme palette & color maps
  const palette: GraphThemePalette = useMemo(
    () => getGraphThemePalette(theme),
    [theme],
  )

  const colorMaps: ColorMaps = useMemo(
    () =>
      graph
        ? buildColorMaps(graph)
        : {
            sourceDocIndex: new Map<string, number>(),
            entityTypeIndex: new Map<string, number>(),
            hasNamedSourceDocs: false,
          },
    [graph],
  )

  const visibleSubgraph: VisibleSubgraph | null = useMemo(() => {
    if (!graph) return null
    return computeVisibleSubgraph(graph, {
      query: searchQuery,
      hideOrphans,
      localGraph,
      selectedNodeId,
      timelapseLimit: timelapseActive ? timelapseStep : null,
    })
  }, [
    graph,
    searchQuery,
    hideOrphans,
    localGraph,
    selectedNodeId,
    timelapseActive,
    timelapseStep,
  ])

  const selectedNode: GraphNode | null = useMemo(() => {
    if (!graph || !selectedNodeId) return null
    return graph.nodeMap.get(selectedNodeId) ?? null
  }, [graph, selectedNodeId])

  const timelapseProgress: TimelapseProgress | null = useMemo(() => {
    if (!timelapseActive || !graph || timelapseStep === null) return null
    const total = graph.chronologicalNodeIds.length
    const shown = Math.max(0, Math.min(timelapseStep, total))
    const latestId = shown > 0 ? graph.chronologicalNodeIds[shown - 1] : null
    const latestNode = latestId ? graph.nodeMap.get(latestId) : null
    const dateLabel = formatTimelapseDate(
      latestNode?.createdAt ?? latestNode?.updatedAt,
    )
    return { shown, total, dateLabel }
  }, [timelapseActive, graph, timelapseStep])

  // Persistent engine & rendering refs
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const canvasContainerRef = useRef<HTMLDivElement | null>(null)
  const physicsRef = useRef<KnowledgeGraphPhysics | null>(null)
  const spriteCacheRef = useRef<SpriteCache | null>(null)
  const cameraRef = useRef<CameraState>({ ...DEFAULT_CAMERA_2D })
  const targetCameraRef = useRef<CameraState>({ ...DEFAULT_CAMERA_2D })
  const orbitInertiaRef = useRef<OrbitInertia>({ vyaw: 0, vpitch: 0 })
  const projectedRef = useRef<ProjectedNode[]>([])
  const hoveredIdRef = useRef<string | null>(null)
  const pointerActiveRef = useRef(false)
  const dirtyRef = useRef(true)
  const popInTimesRef = useRef<Map<string, number>>(new Map())
  const viewportRef = useRef({ width: 0, height: 0, dpr: 1 })
  const hasInitialFitRef = useRef(false)
  const lastGraphRef = useRef<BuiltKnowledgeGraph | null>(null)
  const reducedMotionRef = useRef<boolean>(getInitialReducedMotion())
  const timelapseStepRef = useRef<number>(0)
  const lastSyncedOrbitRef = useRef<{ yaw: number; pitch: number }>({
    yaw: normalizeDegrees(DEFAULT_YAW_3D),
    pitch: Math.round(DEFAULT_PITCH_3D * RAD_TO_DEG),
  })

  // State mirror refs for stable rAF & interaction callbacks
  const mode3dRef = useRef(mode3d)
  const colorModeRef = useRef(colorMode)
  const paletteRef = useRef(palette)
  const colorMapsRef = useRef(colorMaps)
  const subgraphRef = useRef(visibleSubgraph)
  const selectedIdRef = useRef(selectedNodeId)
  const autoSpinRef = useRef(autoSpin)
  const forcesOpenRef = useRef(forcesOpen)
  const searchQueryRef = useRef(searchQuery)
  const fullscreenRef = useRef(fullscreen)

  useEffect(() => {
    mode3dRef.current = mode3d
    dirtyRef.current = true
  }, [mode3d])

  useEffect(() => {
    colorModeRef.current = colorMode
    dirtyRef.current = true
  }, [colorMode])

  useEffect(() => {
    colorMapsRef.current = colorMaps
    dirtyRef.current = true
  }, [colorMaps])

  useEffect(() => {
    subgraphRef.current = visibleSubgraph
    dirtyRef.current = true
  }, [visibleSubgraph])

  useEffect(() => {
    selectedIdRef.current = selectedNodeId
    dirtyRef.current = true
  }, [selectedNodeId])

  useEffect(() => {
    autoSpinRef.current = autoSpin
    dirtyRef.current = true
  }, [autoSpin])

  const hasLoadedProjectRef = useRef<string | null>(
    initialCached ? projectId : null,
  )
  const fetchSeqRef = useRef(0)

  const effectiveToken = useMemo(() => getEffectiveIdToken(idToken), [idToken])
  const showLoadingSkeleton =
    initialLoading && Boolean(projectId) && Boolean(effectiveToken)
  const canFullscreen =
    !showLoadingSkeleton && !error && Boolean(graph && graph.nodes.length > 0)
  const effectiveFullscreen = fullscreen && canFullscreen
  const effectiveForcesOpen = forcesOpen && (expanded || effectiveFullscreen)
  const canFullscreenRef = useRef(canFullscreen)

  useEffect(() => {
    forcesOpenRef.current = effectiveForcesOpen
  }, [effectiveForcesOpen])

  useEffect(() => {
    searchQueryRef.current = searchQuery
  }, [searchQuery])

  useEffect(() => {
    fullscreenRef.current = effectiveFullscreen
    canFullscreenRef.current = canFullscreen
  }, [effectiveFullscreen, canFullscreen])

  // Lazy engine accessors
  const getPhysics = useCallback((): KnowledgeGraphPhysics => {
    if (!physicsRef.current) {
      physicsRef.current = new KnowledgeGraphPhysics(DEFAULT_FORCE_CONFIG, false)
    }
    return physicsRef.current
  }, [])

  const getSpriteCache = useCallback((): SpriteCache => {
    if (!spriteCacheRef.current) {
      spriteCacheRef.current = new SpriteCache()
    }
    return spriteCacheRef.current
  }, [])

  // Live theme sync: invalidate sprite cache & trigger immediate redraw
  useEffect(() => {
    paletteRef.current = palette
    spriteCacheRef.current?.clear()
    dirtyRef.current = true
  }, [palette])

  // Dynamic prefers-reduced-motion subscription
  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return undefined
    const mql = window.matchMedia('(prefers-reduced-motion: reduce)')
    reducedMotionRef.current = mql.matches

    const onChange = (e: MediaQueryListEvent): void => {
      reducedMotionRef.current = e.matches
      setReducedMotion(e.matches)
      dirtyRef.current = true
    }

    mql.addEventListener('change', onChange)
    return () => {
      mql.removeEventListener('change', onChange)
    }
  }, [])

  // Fit camera helper
  const fitCameraToNodes = useCallback(
    (
      nodes: GraphNode[],
      use3d: boolean,
      immediate: boolean,
      yaw = DEFAULT_YAW_3D,
      pitch = DEFAULT_PITCH_3D,
    ): void => {
      const { width, height } = viewportRef.current
      const w = width > 0 ? width : 800
      const h = height > 0 ? height : 540
      const fitted = computeFitCamera(nodes, w, h, use3d, yaw, pitch)
      orbitInertiaRef.current = { vyaw: 0, vpitch: 0 }
      targetCameraRef.current = { ...fitted }
      if (immediate || reducedMotionRef.current) {
        cameraRef.current = { ...fitted }
      }
      const nextYaw = normalizeDegrees(fitted.yaw)
      const nextPitch = Math.round(fitted.pitch * RAD_TO_DEG)
      lastSyncedOrbitRef.current = { yaw: nextYaw, pitch: nextPitch }
      setOrbitAnglesDeg({ yaw: nextYaw, pitch: nextPitch })
      dirtyRef.current = true
    },
    [],
  )

  // Smoothly center camera on a specific entity node
  const centerOnNode = useCallback((node: GraphNode): void => {
    const target = targetCameraRef.current
    const zoom = clamp(Math.max(target.zoom, 1.15), 0.25, MAX_ZOOM)
    const zeroPanCam: CameraState = {
      ...target,
      panX: 0,
      panY: 0,
      zoom,
    }
    const projected = mode3dRef.current
      ? projectPoint3D(node.x, node.y, node.z, zeroPanCam, 0, 0)
      : projectPoint2D(node.x, node.y, zeroPanCam, 0, 0)

    const nextCam: CameraState = {
      ...target,
      zoom,
      panX: -projected.sx,
      panY: -projected.sy,
    }
    orbitInertiaRef.current = { vyaw: 0, vpitch: 0 }
    targetCameraRef.current = nextCam
    if (reducedMotionRef.current) {
      cameraRef.current = { ...nextCam }
    }
    dirtyRef.current = true
  }, [])

  // Fetch project graph on projectId / token / refreshNonce / manual refresh
  useEffect(() => {
    if (!projectId || !effectiveToken) {
      return undefined
    }

    const reqId = ++fetchSeqRef.current
    const cached = readCachedGraph(projectId)
    const isForcedRefresh = refreshNonce > 0 || manualRefreshTick > 0
    const cacheIsFresh =
      cached !== null && Date.now() - cached.fetchedAt < GRAPH_CACHE_TTL_MS

    const loadGraph = async (): Promise<void> => {
      await Promise.resolve()
      if (fetchSeqRef.current !== reqId) return

      const isFirstLoadForProject = hasLoadedProjectRef.current !== projectId
      if (isFirstLoadForProject && cached) {
        const hydrated = buildKnowledgeGraph(cached.record)
        hasLoadedProjectRef.current = projectId
        setGraph(hydrated)
        setInitialLoading(false)
        setError(null)
        if (!isForcedRefresh && cacheIsFresh) {
          setRefreshing(false)
          return
        }
      } else if (!isFirstLoadForProject && !isForcedRefresh && cacheIsFresh) {
        setInitialLoading(false)
        setRefreshing(false)
        setError(null)
        return
      }

      if (isFirstLoadForProject && !cached) {
        setInitialLoading(true)
        setGraph(null)
        selectedIdRef.current = null
        setSelectedNodeId(null)
        setLocalGraph(false)
        setFullscreen(false)
        hasInitialFitRef.current = false
      } else {
        setRefreshing(true)
      }
      setError(null)
      setTimelapseActive(false)
      setTimelapseStep(null)
      popInTimesRef.current.clear()

      try {
        const record = await fetchProjectGraphApi(effectiveToken, projectId)
        if (fetchSeqRef.current !== reqId) return
        writeCachedGraph(projectId, record)
        const built = buildKnowledgeGraph(record)
        hasLoadedProjectRef.current = projectId
        setGraph(built)
        if (built.nodes.length === 0) {
          setFullscreen(false)
        }
        const prevSelectedId = selectedIdRef.current
        if (prevSelectedId && !built.nodeMap.has(prevSelectedId)) {
          selectedIdRef.current = null
          setSelectedNodeId(null)
          setLocalGraph(false)
        }
      } catch (err) {
        if (fetchSeqRef.current !== reqId) return
        if (!cached) {
          setFullscreen(false)
          setError(
            err instanceof Error
              ? err.message
              : 'Unable to load the project knowledge graph.',
          )
        }
      } finally {
        if (fetchSeqRef.current === reqId) {
          setInitialLoading(false)
          setRefreshing(false)
        }
      }
    }

    void loadGraph()

    return () => {
      fetchSeqRef.current += 1
    }
  }, [projectId, effectiveToken, refreshNonce, manualRefreshTick])

  // Push visible subgraph into physics engine whenever graph or filters change
  useEffect(() => {
    if (!visibleSubgraph || !graph) return
    const physics = getPhysics()
    const isNewGraph = lastGraphRef.current !== graph

    physics.setGraph(visibleSubgraph.nodes, visibleSubgraph.physicsLinks)

    if (isNewGraph) {
      lastGraphRef.current = graph
      hasInitialFitRef.current = false
      physics.warmup(25, 25)
      if (viewportRef.current.width > 0 && viewportRef.current.height > 0) {
        fitCameraToNodes(
          visibleSubgraph.nodes,
          mode3dRef.current,
          true,
          mode3dRef.current ? DEFAULT_YAW_3D : 0,
          mode3dRef.current ? DEFAULT_PITCH_3D : DEFAULT_CAMERA_2D.pitch,
        )
        hasInitialFitRef.current = true
      }
    } else if (timelapseActive) {
      physics.reheat(0.32, 0)
    } else {
      physics.reheat(0.45, 0)
    }

    dirtyRef.current = true
  }, [graph, visibleSubgraph, timelapseActive, getPhysics, fitCameraToNodes])

  // Sync physics force config changes
  useEffect(() => {
    if (!physicsRef.current) return
    physicsRef.current.updateConfig(forceConfig, true)
    dirtyRef.current = true
  }, [forceConfig])

  // Timelapse chronological playback timer
  useEffect(() => {
    if (!timelapseActive || !graph || !(expanded || effectiveFullscreen)) {
      return undefined
    }
    const total = graph.chronologicalNodeIds.length
    if (total === 0) return undefined

    const delayMs = Math.max(
      70,
      Math.min(320, Math.round(4500 / Math.max(1, total))),
    )

    const timer = window.setInterval(() => {
      const nextStep = timelapseStepRef.current + 1
      if (nextStep > total) {
        window.clearInterval(timer)
        setTimelapseActive(false)
        setTimelapseStep(null)
        return
      }

      timelapseStepRef.current = nextStep
      const revealedId = graph.chronologicalNodeIds[nextStep - 1]
      if (revealedId) {
        popInTimesRef.current.set(revealedId, performance.now() / 1000)
      }

      if (nextStep >= total) {
        window.clearInterval(timer)
        setTimelapseActive(false)
        setTimelapseStep(null)
      } else {
        setTimelapseStep(nextStep)
      }
      dirtyRef.current = true
    }, delayMs)

    return () => {
      window.clearInterval(timer)
    }
  }, [timelapseActive, graph, expanded, effectiveFullscreen])

  // Lock document body scroll only while fullscreen overlay is actually rendered
  useEffect(() => {
    if (!effectiveFullscreen || typeof document === 'undefined') return undefined
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = prevOverflow
    }
  }, [effectiveFullscreen])

  // Global keyboard shortcuts: F11 fullscreen + prioritized Escape step-back
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent): void => {
      if (
        e.defaultPrevented ||
        document.querySelector('[data-slot="dialog-content"]')
      ) {
        return
      }

      if (e.key === 'F11') {
        if (!canFullscreenRef.current) return
        e.preventDefault()
        setFullscreen((prev) => !prev)
        return
      }

      if (e.key === 'Escape') {
        if (forcesOpenRef.current) {
          e.preventDefault()
          setForcesOpen(false)
          return
        }
        if (searchQueryRef.current.length > 0) {
          e.preventDefault()
          setSearchQuery('')
          return
        }
        if (selectedIdRef.current !== null) {
          e.preventDefault()
          selectedIdRef.current = null
          setSelectedNodeId(null)
          setLocalGraph(false)
          return
        }
        if (fullscreenRef.current) {
          e.preventDefault()
          setFullscreen(false)
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [])

  // Whether the interactive canvas viewport is mounted
  const isCanvasMounted = Boolean(
    canFullscreen && (expanded || effectiveFullscreen),
  )

  // Canvas ResizeObserver, pointer/wheel/key interactions, and single rAF loop
  useEffect(() => {
    if (!isCanvasMounted) return undefined

    const canvas = canvasRef.current
    const container = canvasContainerRef.current
    if (!canvas || !container) return undefined

    const ctx = canvas.getContext('2d')
    if (!ctx) return undefined

    const physics = getPhysics()
    const spriteCache = getSpriteCache()

    const syncCanvasSize = (width: number, height: number): void => {
      if (width <= 0 || height <= 0) return
      const dpr = Math.max(1, window.devicePixelRatio || 1)
      const pixelW = Math.round(width * dpr)
      const pixelH = Math.round(height * dpr)
      if (canvas.width !== pixelW) canvas.width = pixelW
      if (canvas.height !== pixelH) canvas.height = pixelH
      viewportRef.current = { width, height, dpr }

      if (
        !hasInitialFitRef.current &&
        subgraphRef.current &&
        subgraphRef.current.nodes.length > 0
      ) {
        fitCameraToNodes(
          subgraphRef.current.nodes,
          mode3dRef.current,
          true,
          mode3dRef.current ? DEFAULT_YAW_3D : 0,
          mode3dRef.current ? DEFAULT_PITCH_3D : DEFAULT_CAMERA_2D.pitch,
        )
        hasInitialFitRef.current = true
      }

      dirtyRef.current = true
    }

    const initialRect = container.getBoundingClientRect()
    syncCanvasSize(initialRect.width, initialRect.height)

    const resizeObserver = new ResizeObserver((entries) => {
      const entry = entries[0]
      if (!entry) return
      syncCanvasSize(entry.contentRect.width, entry.contentRect.height)
    })
    resizeObserver.observe(container)

    const detachInteractions = attachGraphInteractions(canvas, {
      getMode3D: () => mode3dRef.current,
      getCamera: () => cameraRef.current,
      getTargetCamera: () => targetCameraRef.current,
      setTargetCamera: (next) => {
        targetCameraRef.current = { ...targetCameraRef.current, ...next }
        dirtyRef.current = true
      },
      setCameraImmediate: (next) => {
        cameraRef.current = { ...cameraRef.current, ...next }
        dirtyRef.current = true
      },
      getProjectedNodes: () => projectedRef.current,
      getPhysics,
      getOrbitInertia: () => orbitInertiaRef.current,
      setOrbitInertia: (vyaw, vpitch) => {
        orbitInertiaRef.current = { vyaw, vpitch }
        dirtyRef.current = true
      },
      getAutoSpin: () => autoSpinRef.current,
      setAutoSpin: (enabled) => {
        autoSpinRef.current = enabled
        setAutoSpin(enabled)
        dirtyRef.current = true
      },
      setPointerActive: (active) => {
        pointerActiveRef.current = active
        dirtyRef.current = true
      },
      setHoveredNodeId: (id) => {
        if (hoveredIdRef.current !== id) {
          hoveredIdRef.current = id
          dirtyRef.current = true
        }
      },
      onSelectNode: (node) => {
        setSelectedNodeId(node ? node.id : null)
        if (!node) setLocalGraph(false)
        dirtyRef.current = true
      },
      onActivity: () => {
        dirtyRef.current = true
      },
      isReducedMotion: () => reducedMotionRef.current,
    })

    const loopState = {
      rafId: 0,
      lastFrameTime: performance.now(),
      lastRenderTime: 0,
    }

    const tickFrame = (now: number): void => {
      loopState.rafId = window.requestAnimationFrame(tickFrame)

      const dt = clamp((now - loopState.lastFrameTime) / 1000, 0.001, 0.05)
      loopState.lastFrameTime = now
      const timeSec = now / 1000
      const reducedMotion = reducedMotionRef.current
      const is3d = mode3dRef.current
      const pointerActive = pointerActiveRef.current

      let isActive = false

      // 1. Physics simulation tick
      const currentAlpha = physics.getAlpha()
      if (currentAlpha > 0) {
        physics.tick()
        isActive = true
      }

      const cam = cameraRef.current
      const target = targetCameraRef.current
      const inertia = orbitInertiaRef.current

      // 2. 3D Turntable auto-spin
      if (is3d && autoSpinRef.current && !pointerActive && !reducedMotion) {
        const nextYaw = cam.yaw + AUTO_SPIN_RAD_PER_SEC * dt
        cam.yaw = nextYaw
        target.yaw = nextYaw
        isActive = true
      }

      // 3. 3D Flick inertia decay
      if (
        is3d &&
        !pointerActive &&
        (Math.abs(inertia.vyaw) > 0 || Math.abs(inertia.vpitch) > 0)
      ) {
        cam.yaw += inertia.vyaw * dt
        cam.pitch = clamp(
          cam.pitch + inertia.vpitch * dt,
          -MAX_PITCH_3D,
          MAX_PITCH_3D,
        )
        target.yaw = cam.yaw
        target.pitch = cam.pitch

        const decay = Math.exp(-INERTIA_DECAY_RATE * dt)
        inertia.vyaw *= decay
        inertia.vpitch *= decay
        if (Math.abs(inertia.vyaw) < INERTIA_STOP_EPSILON) inertia.vyaw = 0
        if (Math.abs(inertia.vpitch) < INERTIA_STOP_EPSILON) inertia.vpitch = 0
        isActive = true
      }

      // 4. Camera exponential easing toward targetCamera
      const lerp = reducedMotion ? 1 : 1 - Math.exp(-CAMERA_EASE_RATE * dt)
      const dPanX = target.panX - cam.panX
      const dPanY = target.panY - cam.panY
      const dZoom = target.zoom - cam.zoom
      const dYaw = target.yaw - cam.yaw
      const dPitch = target.pitch - cam.pitch

      if (
        Math.abs(dPanX) > 0.05 ||
        Math.abs(dPanY) > 0.05 ||
        Math.abs(dZoom) > 1e-4 ||
        Math.abs(dYaw) > 1e-4 ||
        Math.abs(dPitch) > 1e-4
      ) {
        cam.panX = Math.abs(dPanX) <= 0.05 ? target.panX : cam.panX + dPanX * lerp
        cam.panY = Math.abs(dPanY) <= 0.05 ? target.panY : cam.panY + dPanY * lerp
        cam.zoom = Math.abs(dZoom) <= 1e-4 ? target.zoom : cam.zoom + dZoom * lerp
        cam.yaw = Math.abs(dYaw) <= 1e-4 ? target.yaw : cam.yaw + dYaw * lerp
        cam.pitch =
          Math.abs(dPitch) <= 1e-4 ? target.pitch : cam.pitch + dPitch * lerp
        isActive = true
      }

      // 5. Prune completed Timelapse pop-in animations
      const popInTimes = popInTimesRef.current
      if (popInTimes.size > 0) {
        for (const [id, startSec] of popInTimes) {
          if (timeSec - startSec >= POP_IN_PRUNE_SEC) {
            popInTimes.delete(id)
          }
        }
        if (popInTimes.size > 0) {
          isActive = true
        }
      }

      // 6. Sync 3D Orbit Dock readouts only when integer degrees change
      if (is3d) {
        const yawDeg = normalizeDegrees(cam.yaw)
        const pitchDeg = Math.round(cam.pitch * RAD_TO_DEG)
        if (
          yawDeg !== lastSyncedOrbitRef.current.yaw ||
          pitchDeg !== lastSyncedOrbitRef.current.pitch
        ) {
          lastSyncedOrbitRef.current = { yaw: yawDeg, pitch: pitchDeg }
          setOrbitAnglesDeg({ yaw: yawDeg, pitch: pitchDeg })
        }
      }

      // 7. Render at 60 FPS during active motion, or ~30 FPS for ambient drift
      const shouldRender =
        dirtyRef.current ||
        isActive ||
        pointerActive ||
        (!reducedMotion &&
          now - loopState.lastRenderTime >= AMBIENT_FRAME_INTERVAL_MS)

      const currentSubgraph = subgraphRef.current
      const { width, height, dpr } = viewportRef.current

      if (shouldRender && currentSubgraph && width > 0 && height > 0) {
        projectedRef.current = renderGraphFrame(ctx, {
          width,
          height,
          dpr,
          nodes: currentSubgraph.nodes,
          directedEdges: currentSubgraph.directedEdges,
          camera: cam,
          mode3d: is3d,
          colorMode: colorModeRef.current,
          colorMaps: colorMapsRef.current,
          palette: paletteRef.current,
          spriteCache,
          hoveredId: hoveredIdRef.current,
          selectedId: selectedIdRef.current,
          filterMatchIds: currentSubgraph.filterMatchIds,
          timeSec,
          ambientMotion: !reducedMotion,
          popInTimes: popInTimes.size > 0 ? popInTimes : undefined,
        })
        dirtyRef.current = false
        loopState.lastRenderTime = now
      }
    }

    loopState.rafId = window.requestAnimationFrame(tickFrame)

    return () => {
      window.cancelAnimationFrame(loopState.rafId)
      resizeObserver.disconnect()
      detachInteractions()
      viewportRef.current = { width: 0, height: 0, dpr: 1 }
    }
  }, [isCanvasMounted, getPhysics, getSpriteCache, fitCameraToNodes])

  // Toolbar & overlay action handlers
  const handleToggle3D = useCallback((): void => {
    const next = !mode3dRef.current
    mode3dRef.current = next
    setMode3d(next)
    const physics = getPhysics()
    physics.setMode3D(next)
    if (!next) {
      autoSpinRef.current = false
      setAutoSpin(false)
      orbitInertiaRef.current = { vyaw: 0, vpitch: 0 }
    }
    const nodes = subgraphRef.current?.nodes ?? []
    if (nodes.length > 0) {
      fitCameraToNodes(
        nodes,
        next,
        false,
        next ? DEFAULT_YAW_3D : 0,
        next ? DEFAULT_PITCH_3D : DEFAULT_CAMERA_2D.pitch,
      )
    }
  }, [getPhysics, fitCameraToNodes])

  const handleResetView = useCallback((): void => {
    const nodes = subgraphRef.current?.nodes ?? []
    fitCameraToNodes(
      nodes,
      mode3dRef.current,
      false,
      mode3dRef.current ? DEFAULT_YAW_3D : 0,
      mode3dRef.current ? DEFAULT_PITCH_3D : DEFAULT_CAMERA_2D.pitch,
    )
  }, [fitCameraToNodes])

  const handleRefresh = useCallback((): void => {
    setManualRefreshTick((n) => n + 1)
  }, [])

  const handleToggleLocalGraph = useCallback((): void => {
    setLocalGraph((prev) => {
      if (!selectedIdRef.current) return false
      return !prev
    })
  }, [])

  const handleToggleTimelapse = useCallback((): void => {
    if (timelapseActive) {
      setTimelapseActive(false)
      setTimelapseStep(null)
      popInTimesRef.current.clear()
      dirtyRef.current = true
      return
    }
    if (!graph || graph.chronologicalNodeIds.length === 0) return
    popInTimesRef.current.clear()
    timelapseStepRef.current = 1
    const firstId = graph.chronologicalNodeIds[0]
    if (firstId) {
      popInTimesRef.current.set(firstId, performance.now() / 1000)
    }
    setTimelapseStep(1)
    setTimelapseActive(true)
    dirtyRef.current = true
  }, [timelapseActive, graph])

  const handleCycleColorMode = useCallback((): void => {
    setColorMode((prev) => {
      const idx = COLOR_MODE_CYCLE.indexOf(prev)
      return COLOR_MODE_CYCLE[(idx + 1) % COLOR_MODE_CYCLE.length]
    })
  }, [])

  const handleForceConfigChange = useCallback(
    (patch: Partial<ForceConfig>): void => {
      setForceConfig((prev) => ({ ...prev, ...patch }))
    },
    [],
  )

  const handleResetDefaults = useCallback((): void => {
    setForceConfig({ ...DEFAULT_FORCE_CONFIG })
    getPhysics().updateConfig(DEFAULT_FORCE_CONFIG, true)
    dirtyRef.current = true
  }, [getPhysics])

  const handleRebloom = useCallback((): void => {
    getPhysics().rebloom()
    dirtyRef.current = true
  }, [getPhysics])

  const handleYawDegChange = useCallback((deg: number): void => {
    const rad = deg * DEG_TO_RAD
    orbitInertiaRef.current.vyaw = 0
    cameraRef.current.yaw = rad
    targetCameraRef.current.yaw = rad
    const rounded = Math.round(deg)
    lastSyncedOrbitRef.current.yaw = rounded
    setOrbitAnglesDeg((prev) =>
      prev.yaw === rounded ? prev : { ...prev, yaw: rounded },
    )
    dirtyRef.current = true
  }, [])

  const handlePitchDegChange = useCallback((deg: number): void => {
    const clampedRad = clamp(deg * DEG_TO_RAD, -MAX_PITCH_3D, MAX_PITCH_3D)
    orbitInertiaRef.current.vpitch = 0
    cameraRef.current.pitch = clampedRad
    targetCameraRef.current.pitch = clampedRad
    const rounded = Math.round(clampedRad * RAD_TO_DEG)
    lastSyncedOrbitRef.current.pitch = rounded
    setOrbitAnglesDeg((prev) =>
      prev.pitch === rounded ? prev : { ...prev, pitch: rounded },
    )
    dirtyRef.current = true
  }, [])

  const handleInspectorSelectNode = useCallback(
    (nodeId: string): void => {
      setSelectedNodeId(nodeId)
      const targetNode = graph?.nodeMap.get(nodeId)
      if (targetNode) {
        centerOnNode(targetNode)
      }
      dirtyRef.current = true
    },
    [graph, centerOnNode],
  )

  const handleCloseInspector = useCallback((): void => {
    setSelectedNodeId(null)
    setLocalGraph(false)
    dirtyRef.current = true
  }, [])

  useEffect(() => {
    if (!onStatsChange) return
    onStatsChange({
      totalNodes: graph?.totalNodes ?? 0,
      totalEdges: graph?.directedEdges.length ?? 0,
    })
  }, [graph, onStatsChange])

  const handleHoverSidebarEntity = useCallback((nodeId: string | null): void => {
    if (hoveredIdRef.current !== nodeId) {
      hoveredIdRef.current = nodeId
      dirtyRef.current = true
    }
  }, [])

  const isSidebarMode = variant === 'sidebar'

  const sidebarEntityTypes = useMemo(() => {
    if (!graph) return []
    return summarizeEntityTypes(graph.nodes, 4)
  }, [graph])

  const effectiveEntityTypeFilter = sidebarEntityTypes.some(
    (item) => item.type === entityTypeFilter,
  )
    ? entityTypeFilter
    : 'all'

  const sidebarEntities = useMemo(() => {
    if (!graph) return []
    const baseNodes = visibleSubgraph?.nodes ?? graph.nodes
    return filterAndSortGraphEntities(
      baseNodes,
      searchQuery,
      effectiveEntityTypeFilter,
    )
  }, [graph, visibleSubgraph, searchQuery, effectiveEntityTypeFilter])

  useEffect(() => {
    if (!isSidebarMode) return undefined
    const rafId = window.requestAnimationFrame(() => {
      const nodes = subgraphRef.current?.nodes ?? []
      if (nodes.length > 0 && viewportRef.current.width > 0) {
        fitCameraToNodes(
          nodes,
          mode3dRef.current,
          false,
          mode3dRef.current ? DEFAULT_YAW_3D : 0,
          mode3dRef.current ? DEFAULT_PITCH_3D : DEFAULT_CAMERA_2D.pitch,
        )
      }
    })
    return () => window.cancelAnimationFrame(rafId)
  }, [effectiveFullscreen, isSidebarMode, fitCameraToNodes])

  const toolbarStats = useMemo(
    () => ({
      visibleNodes: visibleSubgraph?.nodes.length ?? 0,
      visibleEdges: visibleSubgraph?.directedEdges.length ?? 0,
      componentCount: visibleSubgraph?.componentCount ?? 0,
      loadedNodes: graph?.nodes.length ?? 0,
      totalNodes: graph?.totalNodes ?? 0,
      loadedEdges: graph?.directedEdges.length ?? 0,
      totalEdges: graph?.totalEdges ?? 0,
      truncated: graph?.truncated ?? false,
    }),
    [visibleSubgraph, graph],
  )

  // Loading state (initial fetch)
  if (showLoadingSkeleton) {
    if (isSidebarMode) {
      return (
        <section
          aria-label="Knowledge Graph"
          role="status"
          className="flex h-full min-h-0 w-full flex-col bg-sidebar text-sidebar-foreground"
        >
          <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border px-3">
            <div className="flex items-center gap-2">
              <Spinner className="size-3.5 text-primary" />
              <Skeleton className="h-4 w-28" />
            </div>
            <Skeleton className="h-6 w-20 rounded-md" />
          </div>
          <div className="relative flex min-h-[210px] flex-[52_1_0%] items-center justify-center p-4">
            <Skeleton className="size-full rounded-lg" />
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
              <GraphLoader variant="stage" size="sm" label="Mapping knowledge graph…" />
            </div>
          </div>
          <div className="flex flex-[48_1_0%] flex-col gap-2 border-t border-border p-3">
            <Skeleton className="h-8 w-full rounded-md" />
            <Skeleton className="h-8 w-full rounded-md" />
            <Skeleton className="h-8 w-full rounded-md" />
            <Skeleton className="h-8 w-3/4 rounded-md" />
          </div>
          <span className="sr-only">Loading Knowledge Graph…</span>
        </section>
      )
    }
    return (
      <section
        aria-label="Knowledge Graph"
        role="status"
        className="rounded-xl border border-border bg-card shadow-xs"
      >
        <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
          <div className="flex items-center gap-2.5">
            <Spinner className="size-4 text-aurora-cyan" />
            <Skeleton className="h-4 w-36" />
            <Skeleton className="h-5 w-44 rounded-full" />
          </div>
          <div className="flex items-center gap-2">
            <Skeleton className="hidden h-7 w-40 rounded-lg sm:block" />
            <Skeleton className="h-7 w-20 rounded-lg" />
            <Skeleton className="h-7 w-7 rounded-lg" />
          </div>
        </div>
        {expanded && (
          <div className="relative p-4">
            <Skeleton className="h-[480px] w-full rounded-lg" />
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
              <GraphLoader
                variant="stage"
                label="Mapping knowledge graph…"
                sublabel="Resolving entities, decisions, and citations"
              />
            </div>
          </div>
        )}
        <span className="sr-only">Loading Knowledge Graph…</span>
      </section>
    )
  }

  // Error state
  if (error) {
    if (isSidebarMode) {
      return (
        <section
          aria-label="Knowledge Graph"
          className="flex h-full min-h-0 w-full flex-col bg-sidebar text-sidebar-foreground"
        >
          <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border bg-card/75 px-3">
            <div className="flex items-center gap-2">
              <NetworkIcon className="size-4 text-primary" aria-hidden="true" />
              <h2 className="text-[13px] font-semibold tracking-tight text-foreground">
                Knowledge Graph
              </h2>
            </div>
          </div>
          <div className="flex flex-1 flex-col items-center justify-center gap-3 p-5 text-center">
            <span className="flex size-9 items-center justify-center rounded-lg bg-destructive/15 text-destructive">
              <AlertTriangleIcon className="size-4" aria-hidden="true" />
            </span>
            <div className="flex flex-col gap-1">
              <h3 className="text-sm font-semibold text-foreground">
                Unable to load graph
              </h3>
              <p className="text-xs leading-relaxed text-muted-foreground">
                {error}
              </p>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleRefresh}
            >
              <RefreshCwIcon data-icon="inline-start" aria-hidden="true" />
              <span>Retry</span>
            </Button>
          </div>
        </section>
      )
    }
    return (
      <section
        aria-label="Knowledge Graph"
        className="rounded-xl border border-destructive/30 bg-card p-5 shadow-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-lg bg-destructive/15 text-destructive">
              <AlertTriangleIcon className="size-4" aria-hidden="true" />
            </span>
            <div className="space-y-1">
              <h2 className="text-sm font-semibold text-foreground">
                Unable to load Knowledge Graph
              </h2>
              <p className="text-xs leading-relaxed text-muted-foreground">
                {error}
              </p>
            </div>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleRefresh}
          >
            <RefreshCwIcon data-icon="inline-start" aria-hidden="true" />
            <span>Retry</span>
          </Button>
        </div>
      </section>
    )
  }

  // Empty state (0 nodes)
  if (!graph || graph.nodes.length === 0) {
    if (isSidebarMode) {
      return (
        <section
          aria-label="Knowledge Graph"
          className="flex h-full min-h-0 w-full flex-col bg-sidebar text-sidebar-foreground"
        >
          <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border bg-card/75 px-3">
            <div className="flex items-center gap-2">
              <NetworkIcon className="size-4 text-primary" aria-hidden="true" />
              <h2 className="text-[13px] font-semibold tracking-tight text-foreground">
                Knowledge Graph
              </h2>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              disabled={refreshing}
              aria-label="Refresh knowledge graph"
              title="Refresh graph"
              onClick={handleRefresh}
            >
              <RefreshCwIcon
                className={cn(refreshing && 'animate-spin')}
                aria-hidden="true"
              />
            </Button>
          </div>
          <div className="flex flex-1 items-center justify-center p-4">
            <Empty className="border border-dashed border-border/80 bg-card/40 p-6">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <NetworkIcon className="size-4 text-primary" aria-hidden="true" />
                </EmptyMedia>
                <EmptyTitle className="text-sm">No graph entities yet</EmptyTitle>
                <EmptyDescription className="text-xs">
                  Upload sources in the right panel to automatically map decisions, concepts, and relationships here.
                </EmptyDescription>
              </EmptyHeader>
              <EmptyContent>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={refreshing}
                  onClick={handleRefresh}
                >
                  <RefreshCwIcon
                    data-icon="inline-start"
                    className={cn(refreshing && 'animate-spin')}
                    aria-hidden="true"
                  />
                  <span>Refresh</span>
                </Button>
              </EmptyContent>
            </Empty>
          </div>
        </section>
      )
    }
    return (
      <section
        aria-label="Knowledge Graph"
        className="rounded-xl border border-border bg-card shadow-xs"
      >
        <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-2.5">
          <div className="flex items-center gap-2">
            <span className="flex size-7 shrink-0 items-center justify-center rounded-lg border border-border bg-muted/60 text-aurora-cyan">
              <NetworkIcon className="size-4" aria-hidden="true" />
            </span>
            <h2 className="text-sm font-semibold tracking-tight text-foreground">
              Knowledge Graph
            </h2>
          </div>
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            disabled={refreshing}
            aria-label="Refresh knowledge graph"
            title="Refresh graph"
            onClick={handleRefresh}
          >
            <RefreshCwIcon
              className={cn('size-3.5', refreshing && 'animate-spin')}
              aria-hidden="true"
            />
          </Button>
        </div>

        <Empty className="min-h-64 p-8">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <NetworkIcon className="size-4 text-aurora-cyan" aria-hidden="true" />
            </EmptyMedia>
            <EmptyTitle>No graph entities yet</EmptyTitle>
            <EmptyDescription>
              Entities and relationships extracted from your workspace documents
              will appear here as an interactive map once files finish indexing.
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={refreshing}
              onClick={handleRefresh}
            >
              <RefreshCwIcon
                data-icon="inline-start"
                className={cn(refreshing && 'animate-spin')}
                aria-hidden="true"
              />
              <span>Refresh</span>
            </Button>
          </EmptyContent>
        </Empty>
      </section>
    )
  }

  const visibleNodes = visibleSubgraph?.nodes ?? []

  if (isSidebarMode && !effectiveFullscreen) {
    return (
      <section
        aria-label="Knowledge Graph"
        data-workspace-theme={theme}
        className="flex h-full min-h-0 w-full flex-col bg-sidebar text-sidebar-foreground [container-type:inline-size]"
      >
        {/* Compact 1-row sidebar graph header */}
        <div className="flex h-11 shrink-0 items-center justify-between gap-2 border-b border-border bg-card/80 px-3">
          <div className="flex min-w-0 items-center gap-2">
            <NetworkIcon className="size-4 shrink-0 text-primary" aria-hidden="true" />
            <h2 className="truncate text-[13px] font-semibold tracking-tight text-foreground">
              Knowledge Graph
            </h2>
            <Badge
              variant="secondary"
              className="shrink-0 px-1.5 py-0 font-mono text-[10px] tabular-nums"
              title={`${toolbarStats.visibleNodes} entities · ${toolbarStats.visibleEdges} links`}
            >
              {toolbarStats.visibleNodes} · {toolbarStats.visibleEdges}
            </Badge>
          </div>

          <div className="flex shrink-0 items-center gap-0.5">
            <Button
              type="button"
              variant={mode3d ? 'secondary' : 'ghost'}
              size="icon-xs"
              aria-pressed={mode3d}
              aria-label={mode3d ? 'Switch to 2D view' : 'Switch to 3D view'}
              title={mode3d ? 'Switch to 2D view' : 'Switch to 3D view'}
              onClick={handleToggle3D}
            >
              <BoxIcon aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              aria-label="Reset graph view"
              title="Reset view"
              onClick={handleResetView}
            >
              <ScanIcon aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              disabled={refreshing}
              aria-label="Refresh knowledge graph"
              title="Refresh graph"
              onClick={handleRefresh}
            >
              <RefreshCwIcon
                className={cn(refreshing && 'animate-spin')}
                aria-hidden="true"
              />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              aria-label="Expand knowledge graph fullscreen"
              title="Expand fullscreen (F11)"
              onClick={() => setFullscreen(true)}
            >
              <Maximize2Icon aria-hidden="true" />
            </Button>
          </div>
        </div>

        {/* Top ~52%: ~1:1 square interactive canvas */}
        <div
          ref={canvasContainerRef}
          className="relative min-h-[210px] w-full flex-[52_1_0%] overflow-hidden bg-background/40 select-none"
        >
          <canvas
            ref={canvasRef}
            tabIndex={0}
            role="img"
            aria-label="Interactive project knowledge graph"
            className="block h-full w-full outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />

          {visibleNodes.length === 0 && searchQuery.trim().length > 0 && (
            <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center p-4">
              <div className="pointer-events-auto flex flex-col items-center gap-2 rounded-xl border border-border bg-card/95 px-4 py-3 text-center shadow-md">
                <p className="text-xs font-medium text-foreground">
                  No entities match &ldquo;{searchQuery.trim()}&rdquo;
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={() => setSearchQuery('')}
                >
                  Clear filter
                </Button>
              </div>
            </div>
          )}
        </div>

        {/* Bottom ~48%: Searchable Entity Explorer OR Inline Node Inspector */}
        <div className="flex min-h-0 flex-[48_1_0%] flex-col border-t border-border bg-card/45">
          {selectedNode ? (
            <NodeInspectorDrawer
              variant="inline"
              backLabel="All entities"
              node={selectedNode}
              graph={graph}
              localGraphActive={localGraph}
              onClose={handleCloseInspector}
              onSelectNode={handleInspectorSelectNode}
              onToggleLocalGraph={handleToggleLocalGraph}
              onCenterNode={centerOnNode}
              onInspectDocument={onInspectDocument}
            />
          ) : (
            <>
              <div className="flex shrink-0 flex-col gap-2 border-b border-border/80 px-3 py-2.5">
                <InputGroup className="h-8 bg-card/80">
                  <InputGroupAddon>
                    <SearchIcon aria-hidden="true" />
                  </InputGroupAddon>
                  <InputGroupInput
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Escape' && searchQuery.length > 0) {
                        e.preventDefault()
                        e.stopPropagation()
                        setSearchQuery('')
                      }
                    }}
                    placeholder="Search entities..."
                    aria-label="Search knowledge graph entities"
                    className="text-xs"
                  />
                  {searchQuery && (
                    <InputGroupAddon align="inline-end">
                      <InputGroupButton
                        size="icon-xs"
                        onClick={() => setSearchQuery('')}
                        aria-label="Clear entity search"
                      >
                        <XIcon aria-hidden="true" />
                      </InputGroupButton>
                    </InputGroupAddon>
                  )}
                </InputGroup>

                {sidebarEntityTypes.length > 1 && (
                  <ToggleGroup
                    type="single"
                    size="sm"
                    spacing={1}
                    value={effectiveEntityTypeFilter}
                    onValueChange={(val) => {
                      if (val) setEntityTypeFilter(val)
                    }}
                    aria-label="Filter entities by type"
                    className="w-full justify-start overflow-x-auto pb-0.5"
                  >
                    <ToggleGroupItem
                      value="all"
                      className="h-6 px-2 text-[11px]"
                    >
                      All
                    </ToggleGroupItem>
                    {sidebarEntityTypes.map((item) => (
                      <ToggleGroupItem
                        key={item.type}
                        value={item.type}
                        className="h-6 gap-1 px-2 text-[11px]"
                      >
                        <span>{item.type}</span>
                        <span className="font-mono text-[10px] text-muted-foreground tabular-nums">
                          {item.count}
                        </span>
                      </ToggleGroupItem>
                    ))}
                  </ToggleGroup>
                )}
              </div>

              <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-1.5">
                {sidebarEntities.length === 0 ? (
                  <div className="flex flex-1 flex-col items-center justify-center gap-1.5 px-3 py-6 text-center">
                    <p className="text-xs font-medium text-foreground">
                      No matching entities
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      Try clearing the search or type filter.
                    </p>
                  </div>
                ) : (
                  <div className="flex flex-col gap-0.5">
                    {sidebarEntities.map((node) => {
                      const dotColor = resolveNodeColor(
                        node,
                        colorMode,
                        palette,
                        colorMaps,
                      )
                      return (
                        <button
                          key={node.id}
                          type="button"
                          onMouseEnter={() => handleHoverSidebarEntity(node.id)}
                          onMouseLeave={() => handleHoverSidebarEntity(null)}
                          onClick={() => handleInspectorSelectNode(node.id)}
                          className="group flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left transition-colors hover:bg-accent/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          <span
                            className="size-2 shrink-0 rounded-full"
                            style={{ backgroundColor: dotColor }}
                            aria-hidden="true"
                          />
                          <span className="min-w-0 flex-1 truncate text-xs font-medium text-foreground group-hover:text-primary">
                            {node.name}
                          </span>
                          <span className="shrink-0 text-[11px] text-muted-foreground">
                            {node.type}
                          </span>
                          <span
                            className="shrink-0 font-mono text-[10px] text-muted-foreground/80 tabular-nums"
                            title={`${node.degree} connections`}
                          >
                            {node.degree}
                          </span>
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </section>
    )
  }

  return (
    <section
      aria-label="Knowledge Graph"
      data-workspace-theme={theme}
      className={cn(
        effectiveFullscreen
          ? 'fixed inset-0 z-50 flex flex-col bg-background'
          : 'relative rounded-xl border border-border bg-card shadow-xs',
      )}
    >
      <GraphToolbar
        stats={toolbarStats}
        mode3d={mode3d}
        onToggle3D={handleToggle3D}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        localGraph={localGraph}
        canLocalGraph={selectedNode !== null}
        onToggleLocalGraph={handleToggleLocalGraph}
        hideOrphans={hideOrphans}
        onToggleHideOrphans={() => setHideOrphans((prev) => !prev)}
        timelapseActive={timelapseActive}
        timelapseProgress={timelapseProgress}
        onToggleTimelapse={handleToggleTimelapse}
        onResetView={handleResetView}
        onRefresh={handleRefresh}
        refreshing={refreshing}
        forcesOpen={effectiveForcesOpen}
        onToggleForces={() => setForcesOpen((prev) => !prev)}
        fullscreen={effectiveFullscreen}
        onToggleFullscreen={() => setFullscreen((prev) => !prev)}
        expanded={expanded}
        onToggleExpanded={() => {
          if (expanded) {
            setForcesOpen(false)
            setTimelapseActive(false)
            setTimelapseStep(null)
            popInTimesRef.current.clear()
            viewportRef.current = { width: 0, height: 0, dpr: 1 }
          }
          onExpandedChange(!expanded)
        }}
      >
        <DisplayForcesPopover
          open={effectiveForcesOpen}
          onClose={() => setForcesOpen(false)}
          colorMode={colorMode}
          onColorModeChange={setColorMode}
          forceConfig={forceConfig}
          onForceConfigChange={handleForceConfigChange}
          mode3d={mode3d}
          onResetDefaults={handleResetDefaults}
          onRebloom={handleRebloom}
        />
      </GraphToolbar>

      {(expanded || effectiveFullscreen) && (
        <div
          ref={canvasContainerRef}
          className={cn(
            'relative w-full overflow-hidden select-none',
            effectiveFullscreen
              ? 'min-h-0 flex-1'
              : 'h-[540px] rounded-b-xl lg:h-[620px]',
          )}
        >
          <canvas
            ref={canvasRef}
            tabIndex={0}
            role="img"
            aria-label="Interactive project knowledge graph"
            className="block h-full w-full outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />

          {/* No-match overlay when search filter hides every node */}
          {visibleNodes.length === 0 && searchQuery.trim().length > 0 && (
            <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center p-4">
              <div className="pointer-events-auto flex flex-col items-center gap-2 rounded-xl border border-border bg-card/90 px-5 py-4 text-center shadow-lg backdrop-blur-md">
                <p className="text-sm font-medium text-foreground">
                  No entities match &ldquo;{searchQuery.trim()}&rdquo;
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setSearchQuery('')}
                >
                  Clear filter
                </Button>
              </div>
            </div>
          )}

          <GraphOverlays
            visibleNodes={visibleNodes}
            colorMode={colorMode}
            onCycleColorMode={handleCycleColorMode}
            palette={palette}
            colorMaps={colorMaps}
            topicNames={graph.topicNames}
            mode3d={mode3d}
            autoSpin={autoSpin}
            onToggleAutoSpin={() => setAutoSpin((prev) => !prev)}
            yawDeg={orbitAnglesDeg.yaw}
            pitchDeg={orbitAnglesDeg.pitch}
            onYawDegChange={handleYawDegChange}
            onPitchDegChange={handlePitchDegChange}
            inspectorOpen={selectedNode !== null}
            reducedMotion={reducedMotion}
          />

          <NodeInspectorDrawer
            node={selectedNode}
            graph={graph}
            localGraphActive={localGraph}
            onClose={handleCloseInspector}
            onSelectNode={handleInspectorSelectNode}
            onToggleLocalGraph={handleToggleLocalGraph}
            onCenterNode={centerOnNode}
            onInspectDocument={onInspectDocument}
          />
        </div>
      )}
    </section>
  )
}

export default KnowledgeGraphSection
