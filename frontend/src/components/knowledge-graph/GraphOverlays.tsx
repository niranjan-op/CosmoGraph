import * as React from 'react'
import { useEffect, useMemo, useRef } from 'react'
import { Rotate3dIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { resolveNodeColor } from './spriteCache.ts'
import type { ColorMaps } from './spriteCache.ts'
import { TIER_NAMES } from './types.ts'
import type { ColorMode, GraphNode, GraphThemePalette } from './types.ts'

export interface GraphOverlaysProps {
  visibleNodes: GraphNode[]
  colorMode: ColorMode
  onCycleColorMode: () => void
  palette: GraphThemePalette
  colorMaps: ColorMaps
  topicNames: Map<number, string>
  mode3d: boolean
  autoSpin: boolean
  onToggleAutoSpin: () => void
  yawDeg: number
  pitchDeg: number
  onYawDegChange: (deg: number) => void
  onPitchDegChange: (deg: number) => void
  inspectorOpen?: boolean
  reducedMotion?: boolean
}

interface LegendItem {
  key: string
  label: string
  color: string
  count: number
}

const COLOR_MODE_LABELS: Record<ColorMode, string> = {
  hierarchy: 'Hierarchy',
  type: 'Entity Type',
  source: 'Source Doc',
  topics: 'Topics',
}

const MAX_LEGEND_ITEMS = 6

function wrapDegrees(deg: number): number {
  let wrapped = ((((deg + 180) % 360) + 360) % 360) - 180
  if (wrapped === -180 && deg > 0) wrapped = 180
  return Math.round(wrapped)
}

function clampTilt(deg: number): number {
  return Math.round(Math.max(-82, Math.min(82, deg)))
}

export function GraphOverlays({
  visibleNodes,
  colorMode,
  onCycleColorMode,
  palette,
  colorMaps,
  topicNames,
  mode3d,
  autoSpin,
  onToggleAutoSpin,
  yawDeg,
  pitchDeg,
  onYawDegChange,
  onPitchDegChange,
  inspectorOpen = false,
  reducedMotion = false,
}: GraphOverlaysProps): React.ReactElement {
  const rotateWheelRef = useRef<HTMLDivElement | null>(null)
  const tiltWheelRef = useRef<HTMLDivElement | null>(null)

  const yawRef = useRef(yawDeg)
  const pitchRef = useRef(pitchDeg)
  const onYawChangeRef = useRef(onYawDegChange)
  const onPitchChangeRef = useRef(onPitchDegChange)

  useEffect(() => {
    yawRef.current = yawDeg
    pitchRef.current = pitchDeg
    onYawChangeRef.current = onYawDegChange
    onPitchChangeRef.current = onPitchDegChange
  }, [yawDeg, pitchDeg, onYawDegChange, onPitchDegChange])

  // Non-passive wheel listeners on Rotate and Tilt scrubbers so hover scrolling
  // nudges orbit angles without scrolling the page or triggering canvas zoom.
  useEffect(() => {
    if (!mode3d) return undefined

    const rotateEl = rotateWheelRef.current
    const tiltEl = tiltWheelRef.current

    const handleRotateWheel = (e: WheelEvent): void => {
      e.preventDefault()
      e.stopPropagation()
      const delta = e.deltaY !== 0 ? e.deltaY : e.deltaX
      if (delta === 0) return
      const step = delta < 0 ? 10 : -10
      const next = wrapDegrees(yawRef.current + step)
      yawRef.current = next
      onYawChangeRef.current(next)
    }

    const handleTiltWheel = (e: WheelEvent): void => {
      e.preventDefault()
      e.stopPropagation()
      const delta = e.deltaY !== 0 ? e.deltaY : e.deltaX
      if (delta === 0) return
      const step = delta < 0 ? 6 : -6
      const next = clampTilt(pitchRef.current + step)
      pitchRef.current = next
      onPitchChangeRef.current(next)
    }

    rotateEl?.addEventListener('wheel', handleRotateWheel, { passive: false })
    tiltEl?.addEventListener('wheel', handleTiltWheel, { passive: false })

    return () => {
      rotateEl?.removeEventListener('wheel', handleRotateWheel)
      tiltEl?.removeEventListener('wheel', handleTiltWheel)
    }
  }, [mode3d])

  const { legendItems, extraCount } = useMemo(() => {
    if (visibleNodes.length === 0) {
      return { legendItems: [] as LegendItem[], extraCount: 0 }
    }

    if (colorMode === 'hierarchy') {
      const byTier = new Map<number, { count: number; sample: GraphNode }>()
      for (const node of visibleNodes) {
        const entry = byTier.get(node.tier)
        if (entry) {
          entry.count++
        } else {
          byTier.set(node.tier, { count: 1, sample: node })
        }
      }
      const items: LegendItem[] = []
      for (let tier = 0; tier <= 3; tier++) {
        const entry = byTier.get(tier)
        if (!entry) continue
        items.push({
          key: `tier-${tier}`,
          label: TIER_NAMES[tier],
          color: resolveNodeColor(entry.sample, 'hierarchy', palette, colorMaps),
          count: entry.count,
        })
      }
      return { legendItems: items, extraCount: 0 }
    }

    if (colorMode === 'type') {
      const byType = new Map<string, { count: number; sample: GraphNode }>()
      for (const node of visibleNodes) {
        const entry = byType.get(node.type)
        if (entry) {
          entry.count++
        } else {
          byType.set(node.type, { count: 1, sample: node })
        }
      }
      const sorted = [...byType.entries()].sort(
        (a, b) => b[1].count - a[1].count || a[0].localeCompare(b[0]),
      )
      const shown = sorted.slice(0, MAX_LEGEND_ITEMS).map(([type, info]) => ({
        key: `type-${type}`,
        label: type,
        color: resolveNodeColor(info.sample, 'type', palette, colorMaps),
        count: info.count,
      }))
      return {
        legendItems: shown,
        extraCount: Math.max(0, sorted.length - MAX_LEGEND_ITEMS),
      }
    }

    if (colorMode === 'source') {
      const bySource = new Map<
        string,
        { label: string; count: number; sample: GraphNode }
      >()
      for (const node of visibleNodes) {
        const key = node.primarySourceDocId ?? '__project_memory__'
        const entry = bySource.get(key)
        if (entry) {
          entry.count++
        } else {
          bySource.set(key, {
            label: node.primarySourceDocName,
            count: 1,
            sample: node,
          })
        }
      }
      const sorted = [...bySource.entries()].sort(
        (a, b) =>
          b[1].count - a[1].count || a[1].label.localeCompare(b[1].label),
      )
      const shown = sorted.slice(0, MAX_LEGEND_ITEMS).map(([key, info]) => ({
        key: `src-${key}`,
        label: info.label,
        color: resolveNodeColor(info.sample, 'source', palette, colorMaps),
        count: info.count,
      }))
      return {
        legendItems: shown,
        extraCount: Math.max(0, sorted.length - MAX_LEGEND_ITEMS),
      }
    }

    // colorMode === 'topics'
    const byComm = new Map<number, { count: number; sample: GraphNode }>()
    let orphanEntry: { count: number; sample: GraphNode } | null = null

    for (const node of visibleNodes) {
      if (node.community < 0) {
        if (orphanEntry) {
          orphanEntry.count++
        } else {
          orphanEntry = { count: 1, sample: node }
        }
      } else {
        const entry = byComm.get(node.community)
        if (entry) {
          entry.count++
        } else {
          byComm.set(node.community, { count: 1, sample: node })
        }
      }
    }

    const sortedCommunities = [...byComm.entries()].sort(
      (a, b) => b[1].count - a[1].count || a[0] - b[0],
    )

    const allTopicItems: LegendItem[] = sortedCommunities.map(([comm, info]) => ({
      key: `topic-${comm}`,
      label: topicNames.get(comm) ?? `Topic ${comm + 1}`,
      color: resolveNodeColor(info.sample, 'topics', palette, colorMaps),
      count: info.count,
    }))

    if (orphanEntry) {
      allTopicItems.push({
        key: 'topic-orphans',
        label: 'Orphans',
        color: resolveNodeColor(orphanEntry.sample, 'topics', palette, colorMaps),
        count: orphanEntry.count,
      })
    }

    return {
      legendItems: allTopicItems.slice(0, MAX_LEGEND_ITEMS),
      extraCount: Math.max(0, allTopicItems.length - MAX_LEGEND_ITEMS),
    }
  }, [visibleNodes, colorMode, palette, colorMaps, topicNames])

  return (
    <div className="pointer-events-none absolute inset-0 z-10 flex items-end justify-between gap-3 p-3">
      {/* Bottom-left Legend Card */}
      {legendItems.length > 0 ? (
        <div className="pointer-events-auto max-w-[215px] rounded-xl border border-border/80 bg-card/85 px-3 py-2.5 shadow-lg backdrop-blur-md">
          <button
            type="button"
            onClick={onCycleColorMode}
            title="Click to cycle color mode"
            aria-label={`Legend color mode: ${COLOR_MODE_LABELS[colorMode]}. Click to cycle.`}
            className="mb-1.5 flex w-full items-center justify-between gap-2 text-left text-[11px] font-semibold tracking-wide text-foreground transition-colors hover:text-aurora-cyan focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span>{COLOR_MODE_LABELS[colorMode]} ▾</span>
          </button>

          <ul className="space-y-1">
            {legendItems.map((item) => (
              <li
                key={item.key}
                className="flex items-center justify-between gap-2.5 text-[11px] leading-tight"
              >
                <span className="flex min-w-0 items-center gap-1.5">
                  <span
                    className="size-2.5 shrink-0 rounded-full ring-1 ring-black/15 dark:ring-white/15"
                    style={{ backgroundColor: item.color }}
                    aria-hidden="true"
                  />
                  <span className="truncate text-foreground/90" title={item.label}>
                    {item.label}
                  </span>
                </span>
                <span className="shrink-0 font-mono text-[10px] text-muted-foreground tabular-nums">
                  {item.count}
                </span>
              </li>
            ))}
            {extraCount > 0 && (
              <li className="pt-0.5 text-[10px] font-medium text-muted-foreground">
                +{extraCount} more
              </li>
            )}
          </ul>
        </div>
      ) : (
        <div />
      )}

      {/* Bottom-right 3D Orbit Dock (ONLY when mode3d === true) */}
      {mode3d && (
        <div
          className={cn(
            'pointer-events-auto flex flex-wrap items-center gap-2.5 rounded-xl border border-border/80 bg-card/85 px-3 py-2 shadow-lg backdrop-blur-md transition-[margin] duration-200',
            inspectorOpen && 'sm:mr-96',
          )}
          aria-label="3D orbit camera controls"
        >
          <Button
            type="button"
            variant="outline"
            size="xs"
            disabled={reducedMotion}
            aria-pressed={autoSpin && !reducedMotion}
            aria-label={
              reducedMotion
                ? 'Turntable auto-spin disabled due to reduced motion preference'
                : autoSpin
                  ? 'Stop turntable auto-spin'
                  : 'Start turntable auto-spin'
            }
            title={
              reducedMotion
                ? 'Auto-spin is disabled while reduced motion is enabled'
                : 'Toggle 3D turntable auto-spin (Space)'
            }
            onClick={onToggleAutoSpin}
            className={cn(
              autoSpin &&
                !reducedMotion &&
                'border-aurora-cyan/45 bg-aurora-cyan/15 text-foreground hover:bg-aurora-cyan/20',
            )}
          >
            <Rotate3dIcon
              data-icon="inline-start"
              className={cn(autoSpin && !reducedMotion && 'text-aurora-cyan')}
              aria-hidden="true"
            />
            <span>Spin</span>
          </Button>

          <div
            ref={rotateWheelRef}
            title="Scroll wheel over slider to rotate ±10°"
            className="flex items-center gap-1.5"
          >
            <label
              htmlFor="kg-orbit-rotate"
              className="text-[11px] font-medium text-muted-foreground select-none"
            >
              Rotate
            </label>
            <input
              id="kg-orbit-rotate"
              type="range"
              min={-180}
              max={180}
              step={1}
              value={wrapDegrees(yawDeg)}
              onChange={(e) => onYawDegChange(Number(e.target.value))}
              aria-label="Rotate 3D camera yaw in degrees"
              className="h-1.5 w-20 cursor-pointer appearance-none rounded-full bg-muted accent-sky-500 outline-none focus-visible:ring-2 focus-visible:ring-ring sm:w-24"
            />
            <span className="w-8 text-right font-mono text-[10px] text-muted-foreground tabular-nums">
              {wrapDegrees(yawDeg)}°
            </span>
          </div>

          <div
            ref={tiltWheelRef}
            title="Scroll wheel over slider to tilt ±6°"
            className="flex items-center gap-1.5"
          >
            <label
              htmlFor="kg-orbit-tilt"
              className="text-[11px] font-medium text-muted-foreground select-none"
            >
              Tilt
            </label>
            <input
              id="kg-orbit-tilt"
              type="range"
              min={-82}
              max={82}
              step={1}
              value={clampTilt(pitchDeg)}
              onChange={(e) => onPitchDegChange(Number(e.target.value))}
              aria-label="Tilt 3D camera pitch in degrees"
              className="h-1.5 w-16 cursor-pointer appearance-none rounded-full bg-muted accent-sky-500 outline-none focus-visible:ring-2 focus-visible:ring-ring sm:w-20"
            />
            <span className="w-7 text-right font-mono text-[10px] text-muted-foreground tabular-nums">
              {clampTilt(pitchDeg)}°
            </span>
          </div>
        </div>
      )}
    </div>
  )
}
