import React, { useEffect, useRef, useState } from 'react'
import { AuraBlob } from '@/components/ui/aura-blob'
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
} from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import {
  GitCompareArrows,
  Network,
  PackageOpen,
  PenTool,
  Telescope,
  TextQuote,
} from 'lucide-react'

export function RustinIntelligenceSection(): React.ReactElement {
  const sectionRef = useRef<HTMLElement | null>(null)
  const [isInView, setIsInView] = useState<boolean>(() => {
    if (typeof window !== 'undefined') {
      return window.matchMedia('(prefers-reduced-motion: reduce)').matches
    }
    return false
  })

  useEffect(() => {
    const el = sectionRef.current
    if (!el) return

    // If user prefers reduced motion, show awakened state immediately
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      return
    }

    // High-performance IntersectionObserver triggers GPU transitions without main-thread scroll lag
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[0]
        if (entry) {
          setIsInView(entry.isIntersecting)
        }
      },
      {
        root: null,
        // Start coming to life slightly before reaching center
        rootMargin: '0px 0px -12% 0px',
        threshold: 0.15,
      },
    )

    observer.observe(el)

    return () => {
      observer.disconnect()
    }
  }, [])

  return (
    <section
      id="intelligence"
      ref={sectionRef}
      aria-label="Meet Rustin - Intelligence"
      className="relative overflow-hidden border-b border-border/40 py-20 sm:py-28"
    >
      {/* Background ambient cosmic glow */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 flex items-center justify-center opacity-60"
      >
        <div
          className={`size-64 rounded-full bg-gradient-to-tr from-sky-500/15 via-purple-600/15 to-cyan-400/10 blur-[100px] transition-all duration-1000 ease-out sm:size-[28rem] ${
            isInView ? 'scale-105 opacity-80' : 'scale-90 opacity-25'
          }`}
        />
      </div>

      <div className="container relative mx-auto px-4 sm:px-6">
        <div className="mx-auto flex max-w-5xl flex-col items-center text-center">
          {/* Living Celestial Orb */}
          <div className="relative mb-8 flex items-center justify-center sm:mb-10">
            {/* Outer Orbital Pulse Ring */}
            <div
              aria-hidden="true"
              className={`pointer-events-none absolute size-52 rounded-full border border-sky-400/25 transition-all duration-1000 ease-out sm:size-72 md:size-96 ${
                isInView
                  ? 'scale-100 opacity-60 shadow-[0_0_40px_rgba(56,189,248,0.25)]'
                  : 'scale-90 opacity-20 shadow-none'
              }`}
            />

            {/* Inner Celestial Core Canvas */}
            <div
              className={`relative size-52 transition-all duration-1000 ease-out sm:size-72 md:size-96 ${
                isInView ? 'scale-100 opacity-100' : 'scale-[0.92] opacity-80'
              }`}
              data-testid="landing-rustin-orb"
            >
              <AuraBlob
                variant="hero"
                color="#8b3dff"
                midColor="#38bdf8"
                deepColor="#2fd6ff"
                backgroundColor="transparent"
                speed={0.18}
                gain={2.2}
                warp={0.18}
                thinking={false}
                cursorInteraction={true}
                cursorTilt={0.5}
                adaptiveQuality={true}
                dpr={1.5}
                className="size-full"
              />
            </div>
          </div>

          {/* Title & Narrative: Meet Rustin! */}
          <div
            className={`transition-all duration-1000 ease-out ${
              isInView
                ? 'translate-y-0 opacity-100'
                : 'translate-y-4 opacity-75'
            }`}
          >
            <h2 className="text-3xl font-semibold tracking-tight text-foreground sm:text-4xl md:text-5xl">
              Meet Rustin!
            </h2>
            <p className="mx-auto mt-4 max-w-2xl text-base leading-relaxed text-muted-foreground sm:text-lg">
              The cognitive agent at the heart of CosmoGraph. Co-draws on Discovery Canvas, maps decisions in 2D/3D, runs parallel Deep Research, and packages agent-ready vaults—all with page-level citations.
            </p>
          </div>

          {/* Six Agentic Capability Cards */}
          <div
            className={`mt-12 grid w-full grid-cols-1 gap-5 text-left sm:mt-16 md:grid-cols-2 lg:grid-cols-3 md:gap-6 ${
              isInView
                ? 'translate-y-0 opacity-100'
                : 'translate-y-6 opacity-75'
            } transition-all duration-1000 ease-out`}
          >
            {/* Card 1: Discovery Canvas */}
            <Card className="group/card relative rounded-2xl border-border/70 bg-card/60 p-6 backdrop-blur-md transition-all duration-300 hover:border-border hover:bg-card/85 hover:shadow-[0_8px_30px_rgba(0,0,0,0.15)]">
              <CardHeader className="p-0">
                <div className="flex items-center justify-between">
                  <div className="flex size-10 items-center justify-center rounded-xl border border-border/80 bg-muted/60 text-foreground transition-colors group-hover/card:border-foreground/30 group-hover/card:bg-muted/90">
                    <PenTool className="size-5" />
                  </div>
                  <Badge
                    variant="outline"
                    className="border-border/80 bg-muted/50 text-xs font-medium tracking-wide text-foreground"
                  >
                    Discovery Canvas
                  </Badge>
                </div>
                <CardTitle className="mt-4 text-lg font-semibold tracking-tight text-foreground">
                  Co-Draw Ideas &amp; Architecture
                </CardTitle>
                <CardDescription className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  Sketch on Excalidraw while Rustin builds clean ELK diagrams, reads freehand drawings, and turns trade-offs into agreed decisions.
                </CardDescription>
              </CardHeader>
            </Card>

            {/* Card 2: 2D/3D Knowledge Graph */}
            <Card className="group/card relative rounded-2xl border-border/70 bg-card/60 p-6 backdrop-blur-md transition-all duration-300 hover:border-border hover:bg-card/85 hover:shadow-[0_8px_30px_rgba(0,0,0,0.15)]">
              <CardHeader className="p-0">
                <div className="flex items-center justify-between">
                  <div className="flex size-10 items-center justify-center rounded-xl border border-border/80 bg-muted/60 text-foreground transition-colors group-hover/card:border-foreground/30 group-hover/card:bg-muted/90">
                    <Network className="size-5" />
                  </div>
                  <Badge
                    variant="outline"
                    className="border-border/80 bg-muted/50 text-xs font-medium tracking-wide text-foreground"
                  >
                    2D/3D Graph
                  </Badge>
                </div>
                <CardTitle className="mt-4 text-lg font-semibold tracking-tight text-foreground">
                  Navigate Decisions in 2D &amp; 3D
                </CardTitle>
                <CardDescription className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  Explore Why &amp; What entities with Timelapse playback, 2-hop focus, Architecture Lint, and one-click jumps to source passages.
                </CardDescription>
              </CardHeader>
            </Card>

            {/* Card 3: Deep Research v2 */}
            <Card className="group/card relative rounded-2xl border-border/70 bg-card/60 p-6 backdrop-blur-md transition-all duration-300 hover:border-border hover:bg-card/85 hover:shadow-[0_8px_30px_rgba(0,0,0,0.15)]">
              <CardHeader className="p-0">
                <div className="flex items-center justify-between">
                  <div className="flex size-10 items-center justify-center rounded-xl border border-border/80 bg-muted/60 text-foreground transition-colors group-hover/card:border-foreground/30 group-hover/card:bg-muted/90">
                    <Telescope className="size-5" />
                  </div>
                  <Badge
                    variant="outline"
                    className="border-border/80 bg-muted/50 text-xs font-medium tracking-wide text-foreground"
                  >
                    Deep Research
                  </Badge>
                </div>
                <CardTitle className="mt-4 text-lg font-semibold tracking-tight text-foreground">
                  Parallel Research Swarms
                </CardTitle>
                <CardDescription className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  Clarifies scope, pauses for plan approval, and dispatches parallel sub-agents to compile resumable, exportable reports.
                </CardDescription>
              </CardHeader>
            </Card>

            {/* Card 4: Conflict Recognition & Resolution */}
            <Card className="group/card relative rounded-2xl border-border/70 bg-card/60 p-6 backdrop-blur-md transition-all duration-300 hover:border-border hover:bg-card/85 hover:shadow-[0_8px_30px_rgba(0,0,0,0.15)]">
              <CardHeader className="p-0">
                <div className="flex items-center justify-between">
                  <div className="flex size-10 items-center justify-center rounded-xl border border-border/80 bg-muted/60 text-foreground transition-colors group-hover/card:border-foreground/30 group-hover/card:bg-muted/90">
                    <GitCompareArrows className="size-5" />
                  </div>
                  <Badge
                    variant="outline"
                    className="border-border/80 bg-muted/50 text-xs font-medium tracking-wide text-foreground"
                  >
                    Conflict Match
                  </Badge>
                </div>
                <CardTitle className="mt-4 text-lg font-semibold tracking-tight text-foreground">
                  Catches Clashing Information
                </CardTitle>
                <CardDescription className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  Flags contradicting uploads, duplicates, and superseded choices automatically. Shared graph writes wait for human approval.
                </CardDescription>
              </CardHeader>
            </Card>

            {/* Card 5: Citations */}
            <Card className="group/card relative rounded-2xl border-border/70 bg-card/60 p-6 backdrop-blur-md transition-all duration-300 hover:border-border hover:bg-card/85 hover:shadow-[0_8px_30px_rgba(0,0,0,0.15)]">
              <CardHeader className="p-0">
                <div className="flex items-center justify-between">
                  <div className="flex size-10 items-center justify-center rounded-xl border border-border/80 bg-muted/60 text-foreground transition-colors group-hover/card:border-foreground/30 group-hover/card:bg-muted/90">
                    <TextQuote className="size-5" />
                  </div>
                  <Badge
                    variant="outline"
                    className="border-border/80 bg-muted/50 text-xs font-medium tracking-wide text-foreground"
                  >
                    Citations
                  </Badge>
                </div>
                <CardTitle className="mt-4 text-lg font-semibold tracking-tight text-foreground">
                  Every Answer Backed by Proof
                </CardTitle>
                <CardDescription className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  Zero guesswork. Click any citation to open the exact page, table, or paragraph—and export any answer to PDF or Word.
                </CardDescription>
              </CardHeader>
            </Card>

            {/* Card 6: Project State Vault */}
            <Card className="group/card relative rounded-2xl border-border/70 bg-card/60 p-6 backdrop-blur-md transition-all duration-300 hover:border-border hover:bg-card/85 hover:shadow-[0_8px_30px_rgba(0,0,0,0.15)]">
              <CardHeader className="p-0">
                <div className="flex items-center justify-between">
                  <div className="flex size-10 items-center justify-center rounded-xl border border-border/80 bg-muted/60 text-foreground transition-colors group-hover/card:border-foreground/30 group-hover/card:bg-muted/90">
                    <PackageOpen className="size-5" />
                  </div>
                  <Badge
                    variant="outline"
                    className="border-border/80 bg-muted/50 text-xs font-medium tracking-wide text-foreground"
                  >
                    Agent Vault
                  </Badge>
                </div>
                <CardTitle className="mt-4 text-lg font-semibold tracking-tight text-foreground">
                  Hand Off to Any Coding Agent
                </CardTitle>
                <CardDescription className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  Export your whole project state as a kc.vault.v1 ZIP (AGENTS.md, brief, graph, Mermaid) or import any Markdown vault.
                </CardDescription>
              </CardHeader>
            </Card>
          </div>
        </div>
      </div>
    </section>
  )
}
