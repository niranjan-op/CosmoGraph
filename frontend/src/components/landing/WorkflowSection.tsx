import React, { useRef, useState } from 'react'
import {
  ArrowDown,
  Database,
  FolderPlus,
  MessageSquare,
  PackageOpen,
  PenTool,
  ReceiptText,
  Share2,
} from 'lucide-react'
import { AnimatedBeam } from '@/components/ui/animated-beam'
import { Badge } from '@/components/ui/badge'

/* Real Brand Logos for Box 2: Bring your sources */
function PdfLogo(): React.ReactElement {
  return (
    <svg className="size-7 shrink-0 drop-shadow-sm" viewBox="0 0 32 32" fill="none" aria-label="Adobe PDF">
      <rect width="32" height="32" rx="7" fill="#E5252A" />
      <path
        d="M23.6 17.8c-.8-.8-2.2-.9-3.7-.4-.8-.7-1.7-1.8-2.4-3.1.3-1.4.5-2.8.2-3.6-.4-1.2-1.6-1.5-2.2-.8-.7.8-.6 2.5.2 4.6-.6 1.7-1.5 3.7-2.6 5.4-1.8.8-3.5 1.8-3.8 2.7-.4.9.1 1.8 1.1 1.8 1.4 0 3.3-1.8 5-4.5 1.5-.5 3.1-.9 4.6-1.1 1.5 1.5 2.9 2 3.8 1.6.8-.4.9-1.6-.2-2.7zm-9.3-7.5c.2 0 .4.4.2 1.3-.1.6-.3 1.4-.6 2.2-.4-1.8-.1-3.2.4-3.5zm-3.6 12.3c-.4 0-.6-.3-.4-.7.3-.6 1.4-1.4 2.6-2.1-1.3 1.9-2 2.8-2.2 2.8zm6.4-5.3c.7-.9 1.3-2 1.8-3.1.9.9 1.6 1.7 2.1 2.3-1.3.2-2.6.5-3.9.8zm6.5 1.5c-.3.2-.8.1-1.5-.4.7-.2 1.4-.2 1.7.1.1.1.1.2-.2.3z"
        fill="#FFFFFF"
      />
    </svg>
  )
}

function WordLogo(): React.ReactElement {
  return (
    <svg className="size-7 shrink-0 drop-shadow-sm" viewBox="0 0 32 32" fill="none" aria-label="Microsoft Word">
      <rect width="32" height="32" rx="7" fill="#185ABD" />
      <rect x="13" y="6" width="13" height="20" rx="3" fill="#2870D3" opacity="0.9" />
      <path d="M16 11h7M16 16h7M16 21h5" stroke="#FFFFFF" strokeWidth="1.8" strokeLinecap="round" />
      <rect x="5" y="9" width="14" height="14" rx="3.5" fill="#103F91" />
      <path d="M7.8 12.5l2 7h1.4l1.6-5.2 1.6 5.2h1.4l2-7h-1.6l-1.2 5-1.5-5h-1.4l-1.5 5-1.2-5H7.8z" fill="#FFFFFF" />
    </svg>
  )
}

function PowerPointLogo(): React.ReactElement {
  return (
    <svg className="size-7 shrink-0 drop-shadow-sm" viewBox="0 0 32 32" fill="none" aria-label="Microsoft PowerPoint">
      <rect width="32" height="32" rx="7" fill="#D04423" />
      <rect x="13" y="6" width="13" height="20" rx="3" fill="#E85A36" opacity="0.9" />
      <circle cx="19.5" cy="16" r="3.5" fill="#FFFFFF" opacity="0.35" />
      <path d="M19.5 16L22.5 14A3.5 3.5 0 0 0 16.5 14L19.5 16z" fill="#FFFFFF" />
      <rect x="5" y="9" width="14" height="14" rx="3.5" fill="#A83015" />
      <path d="M9.5 12.5h3.6c1.5 0 2.4.8 2.4 2.1 0 1.4-1 2.2-2.5 2.2h-1.7V20H9.5v-7.5zm1.8 1.4v1.6h1.7c.6 0 1-.3 1-.8 0-.5-.4-.8-1-.8h-1.7z" fill="#FFFFFF" />
    </svg>
  )
}

function ExcelLogo(): React.ReactElement {
  return (
    <svg className="size-7 shrink-0 drop-shadow-sm" viewBox="0 0 32 32" fill="none" aria-label="Microsoft Excel">
      <rect width="32" height="32" rx="7" fill="#107C41" />
      <rect x="13" y="6" width="13" height="20" rx="3" fill="#199E55" opacity="0.9" />
      <path d="M16 11h7M16 16h7M16 21h7M19.5 8v16" stroke="#FFFFFF" strokeWidth="1.5" strokeOpacity="0.8" />
      <rect x="5" y="9" width="14" height="14" rx="3.5" fill="#0B562D" />
      <path d="M8.8 12.5l2.4 3.7-2.4 3.8h1.8l1.6-2.5 1.6 2.5h1.8l-2.4-3.8 2.4-3.7h-1.8l-1.6 2.5-1.6-2.5H8.8z" fill="#FFFFFF" />
    </svg>
  )
}

function VaultZipLogo(): React.ReactElement {
  return (
    <svg className="size-7 shrink-0 drop-shadow-sm" viewBox="0 0 32 32" fill="none" aria-label="Markdown & Project Vaults">
      <rect width="32" height="32" rx="7" fill="url(#wfVaultGrad)" />
      <path
        d="M9 11.5L16 8l7 3.5v9L16 24l-7-3.5v-9z"
        stroke="#FFFFFF"
        strokeWidth="1.9"
        strokeLinejoin="round"
      />
      <path d="M9 11.5L16 15l7-3.5M16 15v9" stroke="#FFFFFF" strokeWidth="1.8" strokeLinejoin="round" />
      <defs>
        <linearGradient id="wfVaultGrad" x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop stopColor="#6366f1" />
          <stop offset="1" stopColor="#8b3dff" />
        </linearGradient>
      </defs>
    </svg>
  )
}

function WebLinkLogo(): React.ReactElement {
  return (
    <svg className="size-7 shrink-0 drop-shadow-sm" viewBox="0 0 32 32" fill="none" aria-label="Web & Links">
      <rect width="32" height="32" rx="7" fill="url(#wfLinkGrad)" />
      <path
        d="M13.5 18.5l5-5M15.5 11l1.8-1.8a4 4 0 0 1 5.7 5.7L21.2 16.7a4 4 0 0 1-5.7 0M16.5 21l-1.8 1.8a4 4 0 0 1-5.7-5.7l1.8-1.8a4 4 0 0 1 5.7 0"
        stroke="#FFFFFF"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <defs>
        <linearGradient id="wfLinkGrad" x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop stopColor="#0284c7" />
          <stop offset="1" stopColor="#8b3dff" />
        </linearGradient>
      </defs>
    </svg>
  )
}

interface PromptChipItem {
  id: string
  label: string
  citations: string[]
}

const ASK_CHIPS: PromptChipItem[] = [
  {
    id: 'canvas',
    label: 'Design my architecture',
    citations: ['canvas/arch.md', 'DEC-01 · agreed'],
  },
  {
    id: 'contradicts',
    label: 'What contradicts me?',
    citations: ['spec.pdf · p.4', 'CON-02 · flagged'],
  },
  {
    id: 'research',
    label: 'Run Deep Research',
    citations: ['plan DAG · 4 tasks', 'report.pdf'],
  },
  {
    id: 'vault',
    label: 'Export Agent Vault',
    citations: ['kc.vault.v1 · .zip', 'AGENTS.md'],
  },
]

export function WorkflowSection(): React.ReactElement {
  const [selectedChipId, setSelectedChipId] = useState<string>(ASK_CHIPS[0].id)

  const activeChip =
    ASK_CHIPS.find((chip) => chip.id === selectedChipId) ?? ASK_CHIPS[0]

  // Refs for @magicui/animated-beam connections
  const containerRef = useRef<HTMLDivElement>(null)
  const step1Ref = useRef<HTMLDivElement>(null)
  const sourcesBoxRef = useRef<HTMLDivElement>(null)
  const brainBoxRef = useRef<HTMLDivElement>(null)
  const askRustinRef = useRef<HTMLDivElement>(null)
  const citationsBoxRef = useRef<HTMLDivElement>(null)

  return (
    <section id="pipeline" className="py-12 md:py-16">
      <div className="container max-w-[1400px]">
        {/* Minimal Section Header */}
        <div className="mx-auto mb-8 max-w-2xl text-center">
          <Badge
            variant="outline"
            className="h-6 border-border bg-card/80 px-3 text-xs font-medium text-foreground backdrop-blur-md"
          >
            How It Works
          </Badge>
          <h2 className="mt-2 text-2xl font-semibold tracking-tight text-foreground sm:text-4xl">
            From blank canvas and scattered files to cited answers &amp; agent vaults.
          </h2>
        </div>

        {/* Open Flowchart Stage — Separate Boxes with Large Logos & Minimal Text */}
        <div ref={containerRef} className="relative w-full py-4">
          <div className="relative z-10 grid grid-cols-1 items-center gap-7 lg:grid-cols-12 lg:gap-10">
            {/* ================================================================
                BOX 1 (2 cols): START A PROJECT
               ================================================================ */}
            <div className="flex flex-col justify-center lg:col-span-2">
              <div
                ref={step1Ref}
                className="flex flex-col items-center rounded-2xl border border-border bg-card/95 p-5 text-center backdrop-blur-xl shadow-xl"
              >
                <div className="flex items-center gap-2">
                  <div className="flex size-12 items-center justify-center rounded-xl border border-border bg-muted/60 text-foreground">
                    <FolderPlus size={24} strokeWidth={1.6} />
                  </div>
                  <div className="flex size-12 items-center justify-center rounded-xl border border-border bg-muted/60 text-foreground">
                    <PenTool size={24} strokeWidth={1.6} />
                  </div>
                </div>
                <h3 className="mt-4 text-lg font-semibold text-foreground">
                  Start or sketch
                </h3>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                  Open a workspace or co-draw on Discovery Canvas
                </p>
              </div>
              <div
                aria-hidden="true"
                className="flex justify-center pt-4 text-muted-foreground/60 lg:hidden"
              >
                <ArrowDown className="size-4" />
              </div>
            </div>

            {/* ================================================================
                BOX 2 (3 cols): BRING YOUR SOURCES (All Sources Clubbed in One Box)
               ================================================================ */}
            <div className="flex flex-col justify-center lg:col-span-3">
              <div
                ref={sourcesBoxRef}
                className="flex flex-col items-center rounded-2xl border border-border bg-card/95 p-5 text-center backdrop-blur-xl shadow-xl"
              >
                {/* Grid of Real Brand Source Logos */}
                <div className="grid grid-cols-3 gap-2.5">
                  <span
                    title="Adobe PDF (.pdf)"
                    className="flex size-12 items-center justify-center rounded-xl border border-border/80 bg-muted/40 transition-transform hover:scale-105 shadow-xs"
                  >
                    <PdfLogo />
                  </span>
                  <span
                    title="Microsoft Word (.docx)"
                    className="flex size-12 items-center justify-center rounded-xl border border-border/80 bg-muted/40 transition-transform hover:scale-105 shadow-xs"
                  >
                    <WordLogo />
                  </span>
                  <span
                    title="Microsoft PowerPoint (.pptx)"
                    className="flex size-12 items-center justify-center rounded-xl border border-border/80 bg-muted/40 transition-transform hover:scale-105 shadow-xs"
                  >
                    <PowerPointLogo />
                  </span>
                  <span
                    title="Microsoft Excel (.xlsx, .csv)"
                    className="flex size-12 items-center justify-center rounded-xl border border-border/80 bg-muted/40 transition-transform hover:scale-105 shadow-xs"
                  >
                    <ExcelLogo />
                  </span>
                  <span
                    title="Import CosmoGraph, Claude, or Obsidian Vault (.zip)"
                    className="flex size-12 items-center justify-center rounded-xl border border-border/80 bg-muted/40 transition-transform hover:scale-105 shadow-xs"
                  >
                    <VaultZipLogo />
                  </span>
                  <span
                    title="Diagrams, Notes & Web (.md, .png, .html)"
                    className="flex size-12 items-center justify-center rounded-xl border border-border/80 bg-muted/40 transition-transform hover:scale-105 shadow-xs"
                  >
                    <WebLinkLogo />
                  </span>
                </div>

                <h3 className="mt-4 text-lg font-semibold text-foreground">
                  Bring sources &amp; vaults
                </h3>
                <p className="mt-1 text-xs text-muted-foreground">
                  Docs, diagrams, or Markdown vaults
                </p>
                <p className="mt-2 rounded-lg border border-border bg-muted/50 px-3 py-1.5 text-xs font-medium text-foreground/80">
                  .pdf · .docx · .pptx · .xlsx · .md · .png · .zip
                </p>
              </div>
              <div
                aria-hidden="true"
                className="flex justify-center pt-4 text-muted-foreground/60 lg:hidden"
              >
                <ArrowDown className="size-4" />
              </div>
            </div>

            {/* ================================================================
                BOX 3 (3 cols): PROJECT BRAIN (Knowledge Graph + Semantic Search)
               ================================================================ */}
            <div className="flex flex-col justify-center lg:col-span-3">
              <div
                ref={brainBoxRef}
                className="flex flex-col gap-4 rounded-2xl border border-border bg-card/95 p-5 backdrop-blur-xl shadow-xl"
              >
                <div className="text-center">
                  <span className="text-xs font-semibold uppercase tracking-wider text-foreground/80">
                    Your Project Brain
                  </span>
                </div>

                {/* Section A: Knowledge Graph (Enlarged Graph Logo) */}
                <div className="flex items-center gap-4 rounded-xl border border-border bg-muted/40 p-3.5">
                  <div className="flex size-16 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/60 text-foreground">
                    <Share2 size={40} strokeWidth={1.5} />
                  </div>
                  <div className="text-left">
                    <h3 className="text-base font-semibold text-foreground">
                      2D/3D Knowledge Graph
                    </h3>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      Maps Why &amp; What entities, Timelapse &amp; Lint
                    </p>
                  </div>
                </div>

                {/* Section B: Hybrid Search (Enlarged Memory Logo) */}
                <div className="flex items-center gap-4 rounded-xl border border-border bg-muted/40 p-3.5">
                  <div className="flex size-16 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/60 text-foreground">
                    <Database size={40} strokeWidth={1.5} />
                  </div>
                  <div className="text-left">
                    <h3 className="text-base font-semibold text-foreground">
                      Hybrid Search
                    </h3>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      Local vectors + BM25 on every passage
                    </p>
                  </div>
                </div>
              </div>
              <div
                aria-hidden="true"
                className="flex justify-center pt-4 text-muted-foreground/60 lg:hidden"
              >
                <ArrowDown className="size-4" />
              </div>
            </div>

            {/* ================================================================
                COL 4 (4 cols): ASK RUSTIN -> GET ANSWERS WITH CITATIONS
               ================================================================ */}
            <div className="flex flex-col gap-7 lg:col-span-4">
              {/* Box 4: Ask Rustin */}
              <div
                ref={askRustinRef}
                className="rounded-2xl border border-border bg-card/95 p-5 backdrop-blur-xl shadow-xl"
              >
                <div className="flex items-center gap-3.5">
                  <div className="flex size-14 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/60 text-foreground">
                    <MessageSquare size={32} strokeWidth={1.6} />
                  </div>
                  <div>
                    <h3 className="text-lg font-semibold text-foreground">
                      Ask Rustin
                    </h3>
                    <p className="text-xs text-muted-foreground">
                      Click a question below
                    </p>
                  </div>
                </div>

                {/* 4 Prompt Chips */}
                <div
                  className="mt-3.5 grid grid-cols-1 gap-2 min-[400px]:grid-cols-2"
                  role="tablist"
                  aria-label="Ask Rustin prompt chips"
                >
                  {ASK_CHIPS.map((chip) => {
                    const isSelected = chip.id === activeChip.id
                    return (
                      <button
                        key={chip.id}
                        type="button"
                        role="tab"
                        aria-selected={isSelected}
                        onClick={() => setSelectedChipId(chip.id)}
                        className={`min-h-11 cursor-pointer rounded-xl border px-3 py-2 text-left text-xs font-medium leading-tight transition-colors ${isSelected
                            ? 'border-primary/50 bg-secondary text-foreground'
                            : 'border-border bg-muted/40 text-muted-foreground hover:border-primary/30 hover:text-foreground'
                          }`}
                      >
                        {chip.label}
                      </button>
                    )
                  })}
                </div>
              </div>

              <div
                aria-hidden="true"
                className="flex justify-center -my-3 text-muted-foreground/60 lg:hidden"
              >
                <ArrowDown className="size-4" />
              </div>

              {/* Box 5: Cited Answers, Reports & Agent Vaults */}
              <div
                ref={citationsBoxRef}
                className="rounded-2xl border border-border bg-card/95 p-5 backdrop-blur-xl shadow-xl"
              >
                <div className="flex items-center gap-3.5">
                  <div className="flex size-14 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/60 text-foreground">
                    {activeChip.id === 'vault' ? (
                      <PackageOpen size={30} strokeWidth={1.6} />
                    ) : (
                      <ReceiptText size={30} strokeWidth={1.6} />
                    )}
                  </div>
                  <div>
                    <h3 className="text-lg font-semibold text-foreground">
                      Cited answers &amp; exports
                    </h3>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      Verify on the page · Export PDF, DOCX, or Vault
                    </p>
                  </div>
                </div>

                <div
                  className="mt-3.5 flex flex-wrap gap-2"
                  aria-live="polite"
                >
                  {activeChip.citations.map((cit) => (
                    <span
                      key={cit}
                      className="rounded-lg border border-border bg-muted/60 px-2.5 py-1 font-mono text-xs text-foreground"
                    >
                      [{cit}]
                    </span>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* ==================================================================
              @magicui/animated-beam ARROWS BETWEEN THE SEPARATE BOXES
             ================================================================== */}
          <div className="hidden lg:block">
            {/* Box 1 (Start a project) -> Box 2 (Bring your sources) */}
            <AnimatedBeam
              containerRef={containerRef}
              fromRef={step1Ref}
              toRef={sourcesBoxRef}
              fromAnchor="right"
              toAnchor="left"
              curvature={0}
              duration={3.8}
            />

            {/* Box 2 (Bring your sources) -> Box 3 (Your Project Brain) */}
            <AnimatedBeam
              containerRef={containerRef}
              fromRef={sourcesBoxRef}
              toRef={brainBoxRef}
              fromAnchor="right"
              toAnchor="left"
              curvature={0}
              duration={4.0}
              delay={0.4}
            />

            {/* Box 3 (Your Project Brain) -> Box 4 (Ask Rustin) */}
            <AnimatedBeam
              containerRef={containerRef}
              fromRef={brainBoxRef}
              toRef={askRustinRef}
              fromAnchor="right"
              toAnchor="left"
              curvature={18}
              duration={4.2}
              delay={0.8}
            />

            {/* Box 4 (Ask Rustin) -> Box 5 (Get answers with citations) */}
            <AnimatedBeam
              containerRef={containerRef}
              fromRef={askRustinRef}
              toRef={citationsBoxRef}
              fromAnchor="bottom"
              toAnchor="top"
              curvature={0}
              duration={3.4}
              delay={1.1}
            />
          </div>
        </div>
      </div>
    </section>
  )
}
