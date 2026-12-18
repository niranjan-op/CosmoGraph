import React, { useRef, useState } from 'react'
import {
  ArrowDown,
  Bot,
  Database,
  FileCode2,
  Network,
  PackageOpen,
  PenTool,
  ShieldCheck,
  Telescope,
} from 'lucide-react'
import { AnimatedBeam } from '@/components/ui/animated-beam'
import { Badge } from '@/components/ui/badge'

interface VaultFileItem {
  id: string
  path: string
  note: string
}

const VAULT_FILES: VaultFileItem[] = [
  {
    id: 'agents',
    path: 'AGENTS.md',
    note: 'Reading order, project invariants, and active status rules tailored for coding agents.',
  },
  {
    id: 'index',
    path: 'INDEX.md',
    note: 'Machine- and human-scannable map of every file, node count, and token budget.',
  },
  {
    id: 'brief',
    path: 'IMPLEMENTATION_BRIEF.md',
    note: 'AI-synthesized architecture brief, non-negotiables, blockers, and phased build checklist.',
  },
  {
    id: 'why',
    path: 'graph/why/*.md',
    note: 'Agreed Decisions, Requirements, Constraints, and Questions—superseded items quarantined.',
  },
  {
    id: 'what',
    path: 'graph/what/*.md',
    note: 'Modules, DataStores, Runtimes, and lint findings with relative cross-file links.',
  },
  {
    id: 'canvas',
    path: 'canvas/*.md',
    note: 'Every Inception and System Design board mirrored as clean Mermaid diagrams.',
  },
  {
    id: 'manifest',
    path: 'vault.json',
    note: 'Versioned kc.vault.v1 manifest for deterministic round-trip import into any project.',
  },
]

const AGENT_TARGETS = [
  'Claude Code',
  'Cursor',
  'Antigravity',
  'Codex',
  'Obsidian Vaults',
]

export function VaultFlowSection(): React.ReactElement {
  const [selectedFileId, setSelectedFileId] = useState<string>(
    VAULT_FILES[0].id,
  )

  const activeFile =
    VAULT_FILES.find((item) => item.id === selectedFileId) ?? VAULT_FILES[0]

  const containerRef = useRef<HTMLDivElement>(null)
  const projectBoxRef = useRef<HTMLDivElement>(null)
  const vaultBoxRef = useRef<HTMLDivElement>(null)
  const agentsBoxRef = useRef<HTMLDivElement>(null)

  return (
    <section
      id="vault"
      aria-labelledby="vault-heading"
      className="border-b border-border/40 py-16 md:py-24"
    >
      <div className="container max-w-[1320px]">
        <div className="mx-auto mb-10 max-w-2xl text-center">
          <Badge
            variant="outline"
            className="h-6 border-border bg-card/80 px-3 text-xs font-medium text-foreground backdrop-blur-md"
          >
            Project State Vault
          </Badge>
          <h2
            id="vault-heading"
            className="mt-2 text-2xl font-semibold tracking-tight text-foreground sm:text-4xl"
          >
            From project brain to coding agent—and back.
          </h2>
        </div>

        {/* 3-Box Visual Round-Trip Diagram matching WorkflowSection aesthetic */}
        <div ref={containerRef} className="relative w-full py-2">
          <div className="relative z-10 grid grid-cols-1 items-center gap-7 lg:grid-cols-12 lg:gap-10">
            {/* Box 1: CosmoGraph Project State */}
            <div className="flex flex-col justify-center lg:col-span-4">
              <div
                ref={projectBoxRef}
                className="flex flex-col gap-3 rounded-2xl border border-border bg-card/95 p-5 backdrop-blur-xl shadow-xl"
              >
                <div className="text-center">
                  <span className="text-xs font-semibold uppercase tracking-wider text-foreground/80">
                    Your CosmoGraph Project
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-2.5">
                  <div className="flex items-center gap-2.5 rounded-xl border border-border bg-muted/40 p-3">
                    <PenTool className="size-4 shrink-0 text-foreground" />
                    <span className="text-xs font-medium text-foreground">
                      Discovery Canvas
                    </span>
                  </div>
                  <div className="flex items-center gap-2.5 rounded-xl border border-border bg-muted/40 p-3">
                    <Network className="size-4 shrink-0 text-foreground" />
                    <span className="text-xs font-medium text-foreground">
                      2D/3D Graph
                    </span>
                  </div>
                  <div className="flex items-center gap-2.5 rounded-xl border border-border bg-muted/40 p-3">
                    <Database className="size-4 shrink-0 text-foreground" />
                    <span className="text-xs font-medium text-foreground">
                      Docs &amp; Diagrams
                    </span>
                  </div>
                  <div className="flex items-center gap-2.5 rounded-xl border border-border bg-muted/40 p-3">
                    <Telescope className="size-4 shrink-0 text-foreground" />
                    <span className="text-xs font-medium text-foreground">
                      Deep Research
                    </span>
                  </div>
                </div>

                <p className="flex items-center justify-center gap-1.5 pt-1 text-center text-xs text-muted-foreground">
                  <ShieldCheck className="size-3.5 shrink-0 text-foreground/80" />
                  <span>Private chats excluded · Secrets scrubbed</span>
                </p>
              </div>
              <div
                aria-hidden="true"
                className="flex justify-center pt-4 text-muted-foreground/60 lg:hidden"
              >
                <ArrowDown className="size-4" />
              </div>
            </div>

            {/* Box 2: Interactive kc.vault.v1 ZIP Package */}
            <div className="flex flex-col justify-center lg:col-span-4">
              <div
                ref={vaultBoxRef}
                className="flex flex-col gap-3.5 rounded-2xl border border-border bg-card/95 p-5 backdrop-blur-xl shadow-xl"
              >
                <div className="flex items-center gap-3">
                  <div className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/60 text-foreground">
                    <PackageOpen size={26} strokeWidth={1.6} />
                  </div>
                  <div>
                    <h3 className="text-base font-semibold text-foreground">
                      kc.vault.v1 (.zip)
                    </h3>
                    <p className="text-xs text-muted-foreground">
                      Click a file to inspect
                    </p>
                  </div>
                </div>

                <div
                  className="grid grid-cols-2 gap-1.5"
                  role="tablist"
                  aria-label="Project State Vault files"
                >
                  {VAULT_FILES.map((file) => {
                    const isSelected = file.id === activeFile.id
                    const isWide = file.id === 'brief'
                    return (
                      <button
                        key={file.id}
                        type="button"
                        role="tab"
                        aria-selected={isSelected}
                        onClick={() => setSelectedFileId(file.id)}
                        className={`flex min-h-9 cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-left font-mono text-[11px] transition-colors ${
                          isWide ? 'col-span-2' : ''
                        } ${
                          isSelected
                            ? 'border-primary/50 bg-secondary text-foreground'
                            : 'border-border bg-muted/40 text-muted-foreground hover:border-primary/30 hover:text-foreground'
                        }`}
                      >
                        <FileCode2 className="size-3 shrink-0" />
                        <span className="truncate">{file.path}</span>
                      </button>
                    )
                  })}
                </div>

                <p
                  className="rounded-xl border border-border bg-muted/40 px-3 py-2 text-xs leading-relaxed text-muted-foreground"
                  aria-live="polite"
                >
                  <span className="font-mono font-medium text-foreground">
                    {activeFile.path}:
                  </span>{' '}
                  {activeFile.note}
                </p>
              </div>
              <div
                aria-hidden="true"
                className="flex justify-center pt-4 text-muted-foreground/60 lg:hidden"
              >
                <ArrowDown className="size-4" />
              </div>
            </div>

            {/* Box 3: Coding Agents & External Vaults */}
            <div className="flex flex-col justify-center lg:col-span-4">
              <div
                ref={agentsBoxRef}
                className="flex flex-col gap-3.5 rounded-2xl border border-border bg-card/95 p-5 backdrop-blur-xl shadow-xl"
              >
                <div className="flex items-center gap-3">
                  <div className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/60 text-foreground">
                    <Bot size={26} strokeWidth={1.6} />
                  </div>
                  <div>
                    <h3 className="text-base font-semibold text-foreground">
                      Coding agents &amp; vaults
                    </h3>
                    <p className="text-xs text-muted-foreground">
                      Export to ship · Import any repo vault
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap gap-2">
                  {AGENT_TARGETS.map((target) => (
                    <span
                      key={target}
                      className="rounded-lg border border-border bg-muted/50 px-2.5 py-1 text-xs font-medium text-foreground/90"
                    >
                      {target}
                    </span>
                  ))}
                </div>

                <p className="text-xs leading-relaxed text-muted-foreground">
                  Copy the built-in Vault-Generator Prompt into any coding agent
                  to turn an existing repo into an import-ready vault.
                </p>
              </div>
            </div>
          </div>

          {/* Bidirectional Animated Beams (desktop only) */}
          <div className="hidden lg:block">
            <AnimatedBeam
              containerRef={containerRef}
              fromRef={projectBoxRef}
              toRef={vaultBoxRef}
              fromAnchor="right"
              toAnchor="left"
              curvature={-12}
              duration={4.0}
            />
            <AnimatedBeam
              containerRef={containerRef}
              fromRef={vaultBoxRef}
              toRef={projectBoxRef}
              fromAnchor="left"
              toAnchor="right"
              curvature={12}
              duration={4.4}
              delay={0.8}
              reverse
            />
            <AnimatedBeam
              containerRef={containerRef}
              fromRef={vaultBoxRef}
              toRef={agentsBoxRef}
              fromAnchor="right"
              toAnchor="left"
              curvature={-12}
              duration={4.0}
              delay={0.4}
            />
            <AnimatedBeam
              containerRef={containerRef}
              fromRef={agentsBoxRef}
              toRef={vaultBoxRef}
              fromAnchor="left"
              toAnchor="right"
              curvature={12}
              duration={4.4}
              delay={1.2}
              reverse
            />
          </div>
        </div>
      </div>
    </section>
  )
}
