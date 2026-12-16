import * as React from 'react'
import { useEffect, useRef } from 'react'
import { RotateCcwIcon, SparklesIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { ColorMode, ForceConfig } from './types.ts'

export interface DisplayForcesPopoverProps {
  open: boolean
  onClose: () => void
  colorMode: ColorMode
  onColorModeChange: (m: ColorMode) => void
  forceConfig: ForceConfig
  onForceConfigChange: (patch: Partial<ForceConfig>) => void
  mode3d: boolean
  onResetDefaults: () => void
  onRebloom: () => void
}

const COLOR_MODE_OPTIONS: ReadonlyArray<{ value: ColorMode; label: string }> = [
  { value: 'hierarchy', label: 'Hierarchy' },
  { value: 'type', label: 'Entity Type' },
  { value: 'source', label: 'Source Doc' },
  { value: 'topics', label: 'Topics' },
]

export function DisplayForcesPopover({
  open,
  onClose,
  colorMode,
  onColorModeChange,
  forceConfig,
  onForceConfigChange,
  mode3d,
  onResetDefaults,
  onRebloom,
}: DisplayForcesPopoverProps): React.ReactElement | null {
  const panelRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    if (!open) return undefined

    const handlePointerDown = (e: MouseEvent): void => {
      const target = e.target as HTMLElement | null
      if (!target) return
      if (panelRef.current?.contains(target)) return
      if (target.closest('[data-forces-toggle="true"]')) return
      onClose()
    }

    document.addEventListener('mousedown', handlePointerDown)
    return () => {
      document.removeEventListener('mousedown', handlePointerDown)
    }
  }, [open, onClose])

  if (!open) return null

  return (
    <div
      ref={panelRef}
      role="dialog"
      aria-label="Display and physics forces controls"
      className="absolute top-full right-3 z-30 mt-2 w-72 max-w-[calc(100vw-1.5rem)] rounded-xl border border-border bg-popover/95 p-3.5 text-popover-foreground shadow-xl backdrop-blur-md"
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <span className="text-xs font-semibold tracking-wide text-foreground uppercase">
          Display &amp; Forces
        </span>
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label="Close display and forces popover"
          title="Close (Esc)"
          onClick={onClose}
        >
          <XIcon className="size-3.5" aria-hidden="true" />
        </Button>
      </div>

      {/* Color by 4-way segmented selector */}
      <div className="space-y-1.5">
        <span className="block text-[11px] font-medium text-muted-foreground">
          Color by
        </span>
        <div
          role="radiogroup"
          aria-label="Color entities by"
          className="grid grid-cols-2 gap-1 rounded-lg border border-border/70 bg-muted/45 p-1"
        >
          {COLOR_MODE_OPTIONS.map((option) => {
            const active = colorMode === option.value
            return (
              <button
                key={option.value}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => onColorModeChange(option.value)}
                className={cn(
                  'rounded-md px-2 py-1 text-xs font-medium transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  active
                    ? 'bg-background text-foreground shadow-xs ring-1 ring-border'
                    : 'text-muted-foreground hover:bg-muted/70 hover:text-foreground',
                )}
              >
                {option.label}
              </button>
            )
          })}
        </div>
      </div>

      {/* 3D hierarchy layers toggle */}
      <div className="mt-3.5 rounded-lg border border-border/70 bg-muted/30 px-2.5 py-2">
        <label className="flex cursor-pointer items-start gap-2 select-none">
          <input
            type="checkbox"
            checked={forceConfig.hierarchyTiers}
            onChange={(e) =>
              onForceConfigChange({ hierarchyTiers: e.target.checked })
            }
            className="mt-0.5 size-3.5 rounded border-input accent-sky-500 focus-visible:ring-2 focus-visible:ring-ring"
          />
          <span className="flex flex-col">
            <span className="text-xs font-medium text-foreground">
              3D hierarchy layers
            </span>
            {!mode3d && (
              <span className="text-[11px] text-muted-foreground">
                Applies when 3D mode is active
              </span>
            )}
          </span>
        </label>
      </div>

      {/* Live Physics Range Sliders */}
      <div className="mt-3.5 space-y-3">
        <div className="space-y-1">
          <div className="flex items-center justify-between text-xs">
            <label htmlFor="kg-force-repel" className="text-muted-foreground">
              Repel force
            </label>
            <span className="font-mono text-[11px] font-medium text-foreground tabular-nums">
              {Math.round(forceConfig.repelStrength)}
            </span>
          </div>
          <input
            id="kg-force-repel"
            type="range"
            min={80}
            max={520}
            step={10}
            value={forceConfig.repelStrength}
            onChange={(e) =>
              onForceConfigChange({ repelStrength: Number(e.target.value) })
            }
            className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-muted accent-sky-500 outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </div>

        <div className="space-y-1">
          <div className="flex items-center justify-between text-xs">
            <label htmlFor="kg-force-link" className="text-muted-foreground">
              Link distance
            </label>
            <span className="font-mono text-[11px] font-medium text-foreground tabular-nums">
              {Math.round(forceConfig.linkDistance)}
            </span>
          </div>
          <input
            id="kg-force-link"
            type="range"
            min={60}
            max={220}
            step={4}
            value={forceConfig.linkDistance}
            onChange={(e) =>
              onForceConfigChange({ linkDistance: Number(e.target.value) })
            }
            className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-muted accent-sky-500 outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </div>

        <div className="space-y-1">
          <div className="flex items-center justify-between text-xs">
            <label htmlFor="kg-force-center" className="text-muted-foreground">
              Center pull
            </label>
            <span className="font-mono text-[11px] font-medium text-foreground tabular-nums">
              {forceConfig.centerPull.toFixed(3)}
            </span>
          </div>
          <input
            id="kg-force-center"
            type="range"
            min={0.015}
            max={0.14}
            step={0.005}
            value={forceConfig.centerPull}
            onChange={(e) =>
              onForceConfigChange({ centerPull: Number(e.target.value) })
            }
            className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-muted accent-sky-500 outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
        </div>
      </div>

      {/* Bottom Action Row */}
      <div className="mt-4 flex items-center justify-between gap-2 border-t border-border/80 pt-3">
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onResetDefaults}
          className="flex-1"
          title="Restore default physics force parameters"
        >
          <RotateCcwIcon data-icon="inline-start" aria-hidden="true" />
          <span>Defaults</span>
        </Button>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          onClick={onRebloom}
          className="flex-1"
          title="Inject outward radial impulse and re-settle layout"
        >
          <SparklesIcon data-icon="inline-start" aria-hidden="true" />
          <span>Re-bloom</span>
        </Button>
      </div>
    </div>
  )
}
