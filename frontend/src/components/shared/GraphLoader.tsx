import React from 'react'
import { cn } from '@/lib/utils'

export interface GraphLoaderProps {
  variant?: 'stage' | 'inline' | 'bar'
  label?: string
  sublabel?: string
  size?: 'sm' | 'md' | 'lg'
  className?: string
}

/**
 * Knowledge-graph-inspired smooth loading indicators:
 * - `stage`: Centered animated constellation SVG with flowing edges for full-page / panel loads.
 * - `inline`: Compact 3-node connected signal wave for chat waiting, drawers, and inline fetches.
 * - `bar`: Razor-thin 2px sliding indeterminate rail for headers, canvases, and dialogs.
 */
export function GraphLoader({
  variant = 'stage',
  label,
  sublabel,
  size = 'md',
  className,
}: GraphLoaderProps): React.ReactElement {
  if (variant === 'bar') {
    return (
      <div
        role="status"
        aria-label={label || 'Loading'}
        className={cn('kc-loading-rail pointer-events-none', className)}
      >
        <div className="kc-loading-rail-primary" />
        <div className="kc-loading-rail-secondary" />
        <span className="sr-only">{label || 'Loading'}</span>
      </div>
    )
  }

  if (variant === 'inline') {
    return (
      <div
        role="status"
        aria-live="polite"
        className={cn(
          'kc-fade-in-smooth inline-flex items-center gap-2.5 text-sm text-muted-foreground',
          className,
        )}
      >
        <svg
          width="34"
          height="12"
          viewBox="0 0 34 12"
          fill="none"
          aria-hidden="true"
          className="shrink-0 text-primary"
        >
          <line
            x1="5"
            y1="6"
            x2="17"
            y2="6"
            stroke="currentColor"
            strokeOpacity="0.28"
            strokeWidth="1.25"
          />
          <line
            x1="17"
            y1="6"
            x2="29"
            y2="6"
            stroke="currentColor"
            strokeOpacity="0.28"
            strokeWidth="1.25"
          />
          <circle
            cx="5"
            cy="6"
            r="2.4"
            fill="currentColor"
            className="kc-signal-dot"
            style={{ animationDelay: '0ms' }}
          />
          <circle
            cx="17"
            cy="6"
            r="2.4"
            fill="currentColor"
            className="kc-signal-dot"
            style={{ animationDelay: '180ms' }}
          />
          <circle
            cx="29"
            cy="6"
            r="2.4"
            fill="currentColor"
            className="kc-signal-dot"
            style={{ animationDelay: '360ms' }}
          />
        </svg>
        {label && <span className="font-medium text-foreground/85">{label}</span>}
        {!label && <span className="sr-only">Loading</span>}
      </div>
    )
  }

  const glyphSize = size === 'sm' ? 52 : size === 'lg' ? 88 : 68

  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        'kc-fade-in-smooth flex flex-col items-center justify-center gap-3 text-center',
        className,
      )}
    >
      <svg
        width={glyphSize}
        height={Math.round((glyphSize * 64) / 88)}
        viewBox="0 0 88 64"
        fill="none"
        aria-hidden="true"
        className="text-primary"
      >
        {/* Subtle compass orbit */}
        <circle
          cx="44"
          cy="32"
          r="27"
          stroke="currentColor"
          strokeOpacity="0.14"
          strokeWidth="1"
          strokeDasharray="3 4"
          className="kc-graph-loader-orbit"
        />

        {/* Static structural network edges */}
        <g stroke="currentColor" strokeOpacity="0.2" strokeWidth="1.2">
          <line x1="18" y1="42" x2="36" y2="18" />
          <line x1="36" y1="18" x2="66" y2="20" />
          <line x1="36" y1="18" x2="54" y2="46" />
          <line x1="18" y1="42" x2="54" y2="46" />
          <line x1="54" y1="46" x2="66" y2="20" />
        </g>

        {/* Flowing luminous signal paths */}
        <g stroke="currentColor" strokeWidth="1.5" strokeLinecap="round">
          <path
            d="M18 42 L36 18"
            className="kc-graph-loader-edge"
            style={{ animationDelay: '0ms' }}
          />
          <path
            d="M36 18 L66 20"
            className="kc-graph-loader-edge"
            style={{ animationDelay: '280ms' }}
          />
          <path
            d="M36 18 L54 46"
            className="kc-graph-loader-edge"
            style={{ animationDelay: '460ms' }}
          />
          <path
            d="M54 46 L66 20"
            className="kc-graph-loader-edge"
            style={{ animationDelay: '700ms' }}
          />
          <path
            d="M18 42 L54 46"
            className="kc-graph-loader-edge"
            style={{ animationDelay: '920ms' }}
          />
        </g>

        {/* Staggered breathing graph nodes */}
        <circle
          cx="18"
          cy="42"
          r="3.5"
          fill="var(--background)"
          stroke="currentColor"
          strokeWidth="1.8"
          className="kc-graph-loader-node"
          style={{ animationDelay: '0ms' }}
        />
        <circle
          cx="36"
          cy="18"
          r="4.5"
          fill="var(--background)"
          stroke="currentColor"
          strokeWidth="2"
          className="kc-graph-loader-node"
          style={{ animationDelay: '220ms' }}
        />
        <circle
          cx="66"
          cy="20"
          r="3.6"
          fill="var(--background)"
          stroke="currentColor"
          strokeWidth="1.8"
          className="kc-graph-loader-node"
          style={{ animationDelay: '440ms' }}
        />
        <circle
          cx="54"
          cy="46"
          r="4"
          fill="var(--background)"
          stroke="currentColor"
          strokeWidth="1.8"
          className="kc-graph-loader-node"
          style={{ animationDelay: '660ms' }}
        />
        <circle
          cx="36"
          cy="18"
          r="1.6"
          fill="currentColor"
          className="kc-graph-loader-node"
          style={{ animationDelay: '220ms' }}
        />
      </svg>

      {(label || sublabel) && (
        <div className="flex flex-col items-center gap-0.5">
          {label && (
            <p className="text-sm font-medium tracking-tight text-foreground">
              {label}
            </p>
          )}
          {sublabel && (
            <p className="text-xs text-muted-foreground">{sublabel}</p>
          )}
        </div>
      )}
      {!label && <span className="sr-only">Loading</span>}
    </div>
  )
}
