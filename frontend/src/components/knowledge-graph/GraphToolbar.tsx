import * as React from 'react'
import {
  BoxIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  EyeOffIcon,
  FocusIcon,
  Maximize2Icon,
  Minimize2Icon,
  NetworkIcon,
  PlayIcon,
  RefreshCwIcon,
  ScanIcon,
  SearchIcon,
  SlidersHorizontalIcon,
  SquareIcon,
  XIcon,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'

export interface GraphToolbarStats {
  visibleNodes: number
  visibleEdges: number
  componentCount: number
  loadedNodes: number
  totalNodes: number
  loadedEdges: number
  totalEdges: number
  truncated: boolean
}

export interface TimelapseProgress {
  shown: number
  total: number
  dateLabel: string
}

export interface GraphToolbarProps {
  stats: GraphToolbarStats
  mode3d: boolean
  onToggle3D: () => void
  searchQuery: string
  onSearchChange: (q: string) => void
  localGraph: boolean
  canLocalGraph: boolean
  onToggleLocalGraph: () => void
  hideOrphans: boolean
  onToggleHideOrphans: () => void
  timelapseActive: boolean
  timelapseProgress: TimelapseProgress | null
  onToggleTimelapse: () => void
  onResetView: () => void
  onRefresh: () => void
  refreshing: boolean
  forcesOpen: boolean
  onToggleForces: () => void
  fullscreen: boolean
  onToggleFullscreen: () => void
  expanded: boolean
  onToggleExpanded: () => void
  children?: React.ReactNode
}

const ACTIVE_TOGGLE_CLASSES =
  'border-aurora-cyan/45 bg-aurora-cyan/14 text-foreground shadow-xs hover:bg-aurora-cyan/20 dark:border-aurora-cyan/40 dark:bg-aurora-cyan/15'

export function GraphToolbar({
  stats,
  mode3d,
  onToggle3D,
  searchQuery,
  onSearchChange,
  localGraph,
  canLocalGraph,
  onToggleLocalGraph,
  hideOrphans,
  onToggleHideOrphans,
  timelapseActive,
  timelapseProgress,
  onToggleTimelapse,
  onResetView,
  onRefresh,
  refreshing,
  forcesOpen,
  onToggleForces,
  fullscreen,
  onToggleFullscreen,
  expanded,
  onToggleExpanded,
  children,
}: GraphToolbarProps): React.ReactElement {
  const clusterWord = stats.componentCount === 1 ? 'cluster' : 'clusters'

  const statsLabel =
    timelapseActive && timelapseProgress
      ? `Timelapse · ${timelapseProgress.shown}/${timelapseProgress.total}${
          timelapseProgress.dateLabel ? ` · ${timelapseProgress.dateLabel}` : ''
        }`
      : `${stats.visibleNodes} entities · ${stats.visibleEdges} links · ${stats.componentCount} ${clusterWord}${
          mode3d ? ' · 3D' : ''
        }`

  const handleSearchKeyDown = (e: React.KeyboardEvent<HTMLInputElement>): void => {
    if (e.key === 'Escape' && searchQuery.length > 0) {
      e.preventDefault()
      e.stopPropagation()
      e.nativeEvent.stopPropagation()
      onSearchChange('')
    }
  }

  return (
    <div
      className={cn(
        'relative z-20 flex flex-wrap items-center justify-between gap-2 border-b border-border bg-card/90 px-3.5 py-2.5 backdrop-blur-md',
        !fullscreen && 'rounded-t-xl',
        !fullscreen && !expanded && 'rounded-b-xl border-b-0',
      )}
    >
      {/* Left: Title + Live Stats Pill + Truncation Badge */}
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <div className="flex items-center gap-2">
          <span className="flex size-7 shrink-0 items-center justify-center rounded-lg border border-border bg-muted/60 text-aurora-cyan">
            <NetworkIcon className="size-4" aria-hidden="true" />
          </span>
          <h2 className="text-sm font-semibold tracking-tight text-foreground">
            Knowledge Graph
          </h2>
        </div>

        <span
          aria-live="polite"
          className={cn(
            'inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium tabular-nums transition-colors',
            timelapseActive
              ? 'border-aurora-violet/40 bg-aurora-violet/15 text-foreground'
              : 'border-border bg-muted/50 text-muted-foreground',
          )}
        >
          {statsLabel}
        </span>

        {stats.truncated && (
          <Badge
            variant="outline"
            className="border-amber-500/35 bg-amber-500/10 text-[11px] font-medium text-amber-700 tabular-nums dark:text-amber-300"
            title="Graph view is capped at 500 recent entities and 2,000 links for smooth interactive performance."
          >
            {stats.loadedNodes < stats.totalNodes
              ? `Showing ${stats.loadedNodes} of ${stats.totalNodes}`
              : stats.loadedEdges < stats.totalEdges
                ? `Showing ${stats.loadedEdges} of ${stats.totalEdges} links`
                : `Showing ${stats.loadedNodes} entities`}
          </Badge>
        )}
      </div>

      {/* Right: Filter Input + Graph Controls */}
      <div className="flex flex-wrap items-center gap-1.5">
        {(expanded || fullscreen) && (
          <>
            <div className="relative w-44 sm:w-52">
              <SearchIcon
                className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground"
                aria-hidden="true"
              />
              <Input
                type="text"
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
                onKeyDown={handleSearchKeyDown}
                placeholder="Filter nodes…"
                aria-label="Filter knowledge graph nodes"
                className="h-7 rounded-lg bg-muted/45 pr-7 pl-7.5 text-xs placeholder:text-muted-foreground/80"
              />
              {searchQuery.length > 0 && (
                <button
                  type="button"
                  onClick={() => onSearchChange('')}
                  aria-label="Clear node filter"
                  title="Clear filter (Esc)"
                  className="absolute top-1/2 right-1.5 flex size-4 -translate-y-1/2 items-center justify-center rounded text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
                >
                  <XIcon className="size-3" aria-hidden="true" />
                </button>
              )}
            </div>

            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!canLocalGraph}
              aria-pressed={localGraph}
              aria-label="Toggle 2-hop local graph focus"
              title={
                !canLocalGraph
                  ? 'Select an entity to focus its 2-hop neighborhood'
                  : localGraph
                    ? 'Exit 2-hop local graph'
                    : 'Focus 2-hop neighborhood around selected entity'
              }
              onClick={onToggleLocalGraph}
              className={cn(localGraph && canLocalGraph && ACTIVE_TOGGLE_CLASSES)}
            >
              <FocusIcon data-icon="inline-start" aria-hidden="true" />
              <span className="hidden sm:inline">Local graph</span>
            </Button>

            <Button
              type="button"
              variant="outline"
              size="sm"
              aria-pressed={hideOrphans}
              aria-label="Hide orphan entities"
              title={
                hideOrphans
                  ? 'Show isolated entities with no links'
                  : 'Hide isolated entities with no links'
              }
              onClick={onToggleHideOrphans}
              className={cn(hideOrphans && ACTIVE_TOGGLE_CLASSES)}
            >
              <EyeOffIcon data-icon="inline-start" aria-hidden="true" />
              <span className="hidden md:inline">Hide orphans</span>
            </Button>

            <Button
              type="button"
              variant="outline"
              size="sm"
              aria-pressed={timelapseActive}
              aria-label={
                timelapseActive ? 'Stop chronological timelapse' : 'Play chronological timelapse'
              }
              title={
                timelapseActive
                  ? 'Stop chronological timelapse'
                  : 'Replay graph growth chronologically'
              }
              onClick={onToggleTimelapse}
              className={cn(timelapseActive && ACTIVE_TOGGLE_CLASSES)}
            >
              {timelapseActive ? (
                <SquareIcon data-icon="inline-start" aria-hidden="true" />
              ) : (
                <PlayIcon data-icon="inline-start" aria-hidden="true" />
              )}
              <span className="hidden md:inline">Timelapse</span>
            </Button>

            <Button
              type="button"
              variant="outline"
              size="sm"
              aria-pressed={mode3d}
              aria-label={mode3d ? 'Switch to 2D graph mode' : 'Switch to 3D graph mode'}
              title={mode3d ? 'Switch to 2D flat projection' : 'Switch to interactive 3D orbit'}
              onClick={onToggle3D}
              className={cn(mode3d && ACTIVE_TOGGLE_CLASSES)}
            >
              <BoxIcon data-icon="inline-start" aria-hidden="true" />
              <span>3D</span>
            </Button>

            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="Reset camera view"
              title="Reset view to fit graph"
              onClick={onResetView}
            >
              <ScanIcon className="size-3.5" aria-hidden="true" />
            </Button>

            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              disabled={refreshing}
              aria-label="Refresh knowledge graph"
              title="Refresh graph from workspace"
              onClick={onRefresh}
            >
              <RefreshCwIcon
                className={cn('size-3.5', refreshing && 'animate-spin')}
                aria-hidden="true"
              />
            </Button>

            <Button
              type="button"
              variant="outline"
              size="sm"
              data-forces-toggle="true"
              aria-expanded={forcesOpen}
              aria-haspopup="dialog"
              aria-label="Display and physics forces settings"
              title="Display colors & physics forces"
              onClick={onToggleForces}
              className={cn(forcesOpen && ACTIVE_TOGGLE_CLASSES)}
            >
              <SlidersHorizontalIcon data-icon="inline-start" aria-hidden="true" />
              <span className="hidden sm:inline">Forces</span>
            </Button>
          </>
        )}

        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          aria-pressed={fullscreen}
          aria-label={fullscreen ? 'Exit fullscreen (Esc or F11)' : 'Fullscreen (F11)'}
          title={fullscreen ? 'Exit fullscreen (Esc / F11)' : 'Fullscreen (F11)'}
          onClick={onToggleFullscreen}
          className={cn(fullscreen && ACTIVE_TOGGLE_CLASSES)}
        >
          {fullscreen ? (
            <Minimize2Icon className="size-3.5" aria-hidden="true" />
          ) : (
            <Maximize2Icon className="size-3.5" aria-hidden="true" />
          )}
        </Button>

        {!fullscreen && (
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-expanded={expanded}
            aria-label={expanded ? 'Collapse knowledge graph' : 'Expand knowledge graph'}
            title={expanded ? 'Collapse knowledge graph' : 'Expand knowledge graph'}
            onClick={onToggleExpanded}
          >
            {expanded ? (
              <ChevronUpIcon className="size-4" aria-hidden="true" />
            ) : (
              <ChevronDownIcon className="size-4" aria-hidden="true" />
            )}
          </Button>
        )}
      </div>

      {/* Anchored popover slot (e.g., DisplayForcesPopover) */}
      {children}
    </div>
  )
}
