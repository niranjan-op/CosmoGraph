import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Clock, RefreshCw } from 'lucide-react'
import {
  BrandGlyph,
  PatternDotGrid,
  PatternRadialHalftone,
} from '../components/patterns/GraphPatterns'
import { Button } from '../components/ui/button'
import type { DailyShutdownInfo } from '../lib/api'

interface DailyShutdownPageProps {
  info: DailyShutdownInfo
  checking: boolean
  onRecheck: () => Promise<boolean>
}

function formatCountdown(targetIso: string): { text: string; remainingMs: number } {
  const targetMs = Date.parse(targetIso)
  if (!Number.isFinite(targetMs)) {
    return { text: '00:00:00', remainingMs: 0 }
  }
  const diffMs = Math.max(0, targetMs - Date.now())
  const totalSec = Math.floor(diffMs / 1000)
  const hrs = Math.floor(totalSec / 3600)
  const mins = Math.floor((totalSec % 3600) / 60)
  const secs = totalSec % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return {
    text: `${pad(hrs)}:${pad(mins)}:${pad(secs)}`,
    remainingMs: diffMs,
  }
}

function formatResetTimes(targetIso: string): { utcLabel: string; localLabel: string } {
  const parsed = new Date(targetIso)
  if (Number.isNaN(parsed.getTime())) {
    return { utcLabel: '00:00 UTC tomorrow', localLabel: 'Midnight UTC' }
  }
  const utcLabel = new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'UTC',
    hour12: false,
  }).format(parsed) + ' UTC'

  const localLabel = new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZoneName: 'short',
  }).format(parsed)

  return { utcLabel, localLabel }
}

function RestingConstellationDiagram(): React.ReactElement {
  return (
    <svg
      viewBox="0 0 280 92"
      fill="none"
      aria-hidden="true"
      className="w-full max-w-[260px] h-auto mx-auto"
    >
      <path
        d="M36 56 L98 26 L168 48 L244 30"
        stroke="rgba(142, 197, 255, 0.28)"
        strokeWidth="1.25"
        strokeDasharray="4 4"
      />
      <path
        d="M98 26 L132 72 L168 48"
        stroke="rgba(129, 140, 248, 0.28)"
        strokeWidth="1.25"
        strokeDasharray="3 4"
      />
      <circle
        cx="36"
        cy="56"
        r="5"
        fill="#15171E"
        stroke="#38BDF8"
        strokeOpacity="0.65"
        strokeWidth="1.5"
      />
      <circle
        cx="98"
        cy="26"
        r="6.5"
        fill="#15171E"
        stroke="#93C5FD"
        strokeOpacity="0.75"
        strokeWidth="1.5"
      />
      <circle
        cx="132"
        cy="72"
        r="4.5"
        fill="#15171E"
        stroke="#818CF8"
        strokeOpacity="0.65"
        strokeWidth="1.5"
      />
      <circle
        cx="168"
        cy="48"
        r="7"
        fill="#15171E"
        stroke="#38BDF8"
        strokeWidth="1.6"
      />
      <circle cx="168" cy="48" r="2.2" fill="#38BDF8" />
      <circle
        cx="244"
        cy="30"
        r="5"
        fill="#15171E"
        stroke="#818CF8"
        strokeOpacity="0.65"
        strokeWidth="1.5"
      />
    </svg>
  )
}

export function DailyShutdownPage({
  info,
  checking,
  onRecheck,
}: DailyShutdownPageProps): React.ReactElement {
  const [countdown, setCountdown] = useState<{ text: string; remainingMs: number }>(() =>
    formatCountdown(info.resets_at),
  )
  const [statusFeedback, setStatusFeedback] = useState<string | null>(null)
  const autoCheckedRef = useRef(false)

  useEffect(() => {
    autoCheckedRef.current = false
    const interval = window.setInterval(() => {
      const next = formatCountdown(info.resets_at)
      setCountdown(next)
      if (next.remainingMs === 0 && !autoCheckedRef.current) {
        autoCheckedRef.current = true
        void onRecheck()
      }
    }, 1000)
    return () => window.clearInterval(interval)
  }, [info.resets_at, onRecheck])

  const { utcLabel, localLabel } = useMemo(
    () => formatResetTimes(info.resets_at),
    [info.resets_at],
  )

  const handleCheck = async (): Promise<void> => {
    setStatusFeedback(null)
    const stillShutdown = await onRecheck()
    if (stillShutdown) {
      setStatusFeedback(
        `Still paused for today. Service automatically resumes at ${utcLabel} (${localLabel}).`,
      )
    }
  }

  return (
    <main
      id="main-content"
      className="relative flex min-h-dvh w-full items-center justify-center overflow-hidden bg-[#000000] px-4 py-8 text-[#fafafa] sm:px-6 sm:py-12"
      style={{
        fontFamily: 'var(--font-sans)',
      }}
    >
      <div className="pointer-events-none fixed inset-0 overflow-hidden" aria-hidden="true">
        <PatternDotGrid id="kc-shutdown-dots" className="opacity-30" />
        <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 w-[720px] max-w-[140vw] opacity-25">
          <PatternRadialHalftone />
        </div>
      </div>

      <section
        aria-labelledby="shutdown-heading"
        className="relative z-10 w-full max-w-[600px] rounded-xl border border-[#242429] bg-[#0a0a0c]/95 px-6 py-8 shadow-elevated backdrop-blur-md sm:px-10 sm:py-10"
      >
        <div className="mb-7 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <BrandGlyph size={28} />
            <span className="text-[15px] font-semibold tracking-tight text-[#fafafa]">
              CosmoGraph
            </span>
          </div>
          <span
            className="inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium tracking-wide"
            style={{
              backgroundColor: 'rgba(56, 189, 248, 0.1)',
              borderColor: 'rgba(56, 189, 248, 0.35)',
              color: '#93C5FD',
            }}
          >
            <span
              className="h-1.5 w-1.5 rounded-full"
              style={{ backgroundColor: '#38BDF8' }}
            />
            Daily limit reached
          </span>
        </div>

        <div className="mb-6">
          <RestingConstellationDiagram />
        </div>

        <div className="mb-8 flex flex-col gap-3 text-center">
          <h1
            id="shutdown-heading"
            className="text-3xl font-semibold tracking-tight text-[#fafafa] sm:text-4xl"
          >
            Resting until tomorrow.
          </h1>
          <p className="mx-auto max-w-[46ch] text-[15px] leading-relaxed text-[#fafafa]/80">
            {info.message}
          </p>
        </div>

        <div className="mb-6 grid grid-cols-1 gap-4 rounded-lg border border-[#242429] bg-[#111115] p-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1">
            <div className="flex items-center gap-1.5 text-xs font-medium text-[#fafafa]/75">
              <Clock className="size-3.5 text-[#38BDF8]" />
              <span>Resets in</span>
            </div>
            <div className="text-2xl font-semibold tracking-tight text-[#fafafa] tabular-nums">
              {countdown.text}
            </div>
          </div>

          <div className="flex flex-col gap-1 sm:border-l sm:border-[#242429] sm:pl-4">
            <div className="text-xs font-medium text-[#fafafa]/75">
              Next window
            </div>
            <div className="text-[15px] font-semibold text-[#93C5FD] tabular-nums">
              {utcLabel}
            </div>
            <div className="text-[13px] text-[#fafafa]/75">
              {localLabel}
            </div>
          </div>
        </div>

        <div className="flex flex-col items-center gap-3">
          <Button
            type="button"
            onClick={() => void handleCheck()}
            disabled={checking}
            className="h-10 w-full min-w-[200px] cursor-pointer text-sm sm:w-auto"
            style={{
              backgroundColor: '#38BDF8',
              color: '#050507',
              fontWeight: 600,
            }}
          >
            <RefreshCw className={`mr-2 h-4 w-4 ${checking ? 'animate-spin' : ''}`} />
            {checking ? 'Checking availability…' : 'Check Availability'}
          </Button>

          <p
            role="status"
            aria-live="polite"
            className="min-h-[1.25rem] text-center text-[13px] leading-relaxed text-[#fafafa]/75"
          >
            {statusFeedback ||
              'All AI requests, document uploads, web search, and workspace endpoints are paused until the daily reset.'}
          </p>
        </div>
      </section>
    </main>
  )
}
