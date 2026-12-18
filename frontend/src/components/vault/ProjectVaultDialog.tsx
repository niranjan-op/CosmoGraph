import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  AlertCircleIcon,
  ArchiveIcon,
  CheckCircle2Icon,
  ChevronDownIcon,
  CircleIcon,
  DownloadIcon,
  FileArchiveIcon,
  FolderUpIcon,
  SparklesIcon,
  UploadIcon,
  XIcon,
} from 'lucide-react'
import { CopyButton } from '@/components/shared/CopyButton'
import { GraphLoader } from '@/components/shared/GraphLoader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from '@/components/ui/field'
import { Progress } from '@/components/ui/progress'
import { Separator } from '@/components/ui/separator'
import { Spinner } from '@/components/ui/spinner'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  cancelJobApi,
  downloadProjectVaultApi,
  fetchProjectVaultExportStatusApi,
  fetchProjectVaultImportStatusApi,
  fetchVaultGeneratorPromptApi,
  getEffectiveIdToken,
  startProjectVaultExportApi,
  startProjectVaultImportApi,
  type VaultExportJobStatus,
  type VaultImportJobStatus,
} from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn } from '@/lib/utils'

const MAX_ZIP_BYTES = 25 * 1024 * 1024

const FALLBACK_GENERATOR_PROMPT = `Inspect this project/codebase thoroughly and generate a compressed, machine-readable Markdown Vault folder formatted for CosmoGraph (kc.vault.v1) so a fresh LLM, coding agent, or CosmoGraph's Import Vault (.zip) tool can understand the complete current state of the project and implement it immediately.

Create a single folder <project-slug>-vault/ containing:
- AGENTS.md (project overview, progressive-disclosure reading order, non-negotiable invariants, status rules)
- INDEX.md (table of contents with file paths and counts)
- IMPLEMENTATION_BRIEF.md (architecture overview, constraints, open blockers, phased build checklist)
- graph/summary.md (Mermaid flowchart LR diagram of the What layer)
- graph/why/{decisions,requirements,constraints,assumptions,questions,alternatives}.md (omit empty categories; active first, superseded/rejected under ## Historical)
- graph/what/{modules,data-stores,data-objects,runtimes,external-entities}.md (omit empty categories)
- sources/manifest.md and artifacts/<slug>.md
- vault.json (schema: "kc.vault.v1", project metadata, nodes, edges, artifacts using the 11 node types, 11 edge types, and 6 statuses)

Never include API keys, passwords, or secrets. Compress <project-slug>-vault/ into <project-slug>-vault.zip when finished.`

interface StageStep {
  key: string
  label: string
}

const EXPORT_STEPS_AI: StageStep[] = [
  { key: 'collecting_state', label: 'Collecting project state' },
  { key: 'analyzing_graph', label: 'Running graph analytics & lint' },
  { key: 'rendering_vault', label: 'Rendering Markdown vault' },
  { key: 'synthesizing_brief', label: 'Synthesizing IMPLEMENTATION_BRIEF.md' },
  { key: 'synthesizing_agents_md', label: 'Generating custom AGENTS.md' },
  { key: 'packaging_zip', label: 'Packaging ZIP archive' },
]

const EXPORT_STEPS_FAST: StageStep[] = [
  { key: 'collecting_state', label: 'Collecting project state' },
  { key: 'analyzing_graph', label: 'Running graph analytics & lint' },
  { key: 'rendering_vault', label: 'Rendering Markdown vault' },
  { key: 'packaging_zip', label: 'Packaging ZIP archive' },
]

const IMPORT_STEPS: StageStep[] = [
  { key: 'validating_archive', label: 'Validating ZIP archive' },
  { key: 'parsing_vault', label: 'Parsing vault structure' },
  { key: 'ingesting_documents', label: 'Indexing Markdown documents' },
  { key: 'merging_graph', label: 'Merging knowledge graph & artifacts' },
  { key: 'syncing_graph', label: 'Syncing knowledge graph' },
]

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function formatElapsed(seconds: number): string {
  const mins = Math.floor(seconds / 60)
  const secs = seconds % 60
  return `${mins}:${secs.toString().padStart(2, '0')}`
}

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function readStoredJobId(key: string): string | null {
  try {
    return window.sessionStorage.getItem(key)
  } catch {
    return null
  }
}

function writeStoredJobId(key: string, value: string | null): void {
  try {
    if (value) {
      window.sessionStorage.setItem(key, value)
    } else {
      window.sessionStorage.removeItem(key)
    }
  } catch {
    // Ignore storage unavailability in private browsing
  }
}

function StageProgressPanel({
  title,
  progress,
  stage,
  stageLabel,
  elapsedSec,
  steps,
  cancelling,
  onCancel,
  cancelLabel,
}: {
  title: string
  progress: number
  stage: string
  stageLabel: string
  elapsedSec: number
  steps: StageStep[]
  cancelling: boolean
  onCancel: () => void
  cancelLabel: string
}): React.ReactElement {
  const activeIdx = steps.findIndex((s) => s.key === stage)

  return (
    <div className="flex flex-col gap-4 rounded-lg border border-border bg-muted/30 p-4">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2" role="status" aria-live="polite">
          <Spinner className="size-4 shrink-0 text-aurora-cyan" />
          <p className="truncate text-sm font-medium text-foreground">{stageLabel || title}</p>
        </div>
        <div className="flex shrink-0 items-center gap-3 font-mono text-xs tabular-nums text-muted-foreground">
          <span>{formatElapsed(elapsedSec)}</span>
          <span className="font-semibold text-foreground">{Math.min(100, Math.max(0, progress))}%</span>
        </div>
      </div>

      <Progress
        value={Math.min(100, Math.max(0, progress))}
        aria-label={`${title}: ${stageLabel}`}
        className="h-2 motion-reduce:transition-none"
      />

      <ol className="flex flex-col gap-2">
        {steps.map((step, idx) => {
          const isDone = stage === 'ready' || (activeIdx >= 0 && idx < activeIdx)
          const isActive = step.key === stage
          return (
            <li
              key={step.key}
              className={cn(
                'flex items-center gap-2.5 text-xs',
                isDone && 'text-foreground',
                isActive && 'font-medium text-foreground',
                !isDone && !isActive && 'text-muted-foreground',
              )}
            >
              {isDone ? (
                <CheckCircle2Icon className="size-3.5 shrink-0 text-signal" aria-hidden="true" />
              ) : isActive ? (
                <Spinner className="size-3.5 shrink-0 text-aurora-cyan" />
              ) : (
                <CircleIcon className="size-3.5 shrink-0 text-muted-foreground/50" aria-hidden="true" />
              )}
              <span>{step.label}</span>
            </li>
          )
        })}
      </ol>

      <div className="flex items-center justify-between gap-3 border-t border-border pt-3">
        <p className="text-xs text-muted-foreground">
          Closing this dialog keeps progress running in the background.
        </p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={cancelling}
          onClick={onCancel}
        >
          {cancelling ? <Spinner data-icon="inline-start" /> : <XIcon data-icon="inline-start" />}
          {cancelLabel}
        </Button>
      </div>
    </div>
  )
}

export interface ProjectVaultDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  projectUuid: string
  projectName: string
  initialTab?: 'export' | 'import'
  canImport?: boolean
  executionMode?: 'managed' | 'byok'
  selectedModel?: string
  byokApiKey?: string | null
  theme?: 'dark' | 'light'
  onImported?: () => void | Promise<void>
}

export function ProjectVaultDialog({
  open,
  onOpenChange,
  projectUuid,
  projectName,
  initialTab = 'export',
  canImport = true,
  executionMode = 'managed',
  selectedModel,
  byokApiKey,
  theme,
  onImported,
}: ProjectVaultDialogProps): React.ReactElement {
  const { user } = useAuth()
  const aiCheckboxId = useId()
  const researchCheckboxId = useId()
  const convoCheckboxId = useId()
  const fileInputId = useId()
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const [tabOverride, setTabOverride] = useState<'export' | 'import' | null>(null)
  const activeTab = tabOverride ?? initialTab

  const handleOpenChange = (nextOpen: boolean): void => {
    if (!nextOpen) {
      setTabOverride(null)
    }
    onOpenChange(nextOpen)
  }

  // Export state
  const [includeAiSynthesis, setIncludeAiSynthesis] = useState(true)
  const [includeResearch, setIncludeResearch] = useState(true)
  const [includeConversations, setIncludeConversations] = useState(false)
  const [exportJob, setExportJob] = useState<VaultExportJobStatus | null>(null)
  const [exportError, setExportError] = useState<string | null>(null)
  const [exportStarting, setExportStarting] = useState(false)
  const [exportCancelling, setExportCancelling] = useState(false)
  const [downloadingZip, setDownloadingZip] = useState(false)
  const [exportElapsed, setExportElapsed] = useState(0)
  const autoDownloadedJobRef = useRef<string | null>(null)

  // Import state
  const [generatorPrompt, setGeneratorPrompt] = useState<string>(FALLBACK_GENERATOR_PROMPT)
  const [promptPreviewOpen, setPromptPreviewOpen] = useState(false)
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [dragActive, setDragActive] = useState(false)
  const [fileValidationError, setFileValidationError] = useState<string | null>(null)
  const [importJob, setImportJob] = useState<VaultImportJobStatus | null>(null)
  const [importError, setImportError] = useState<string | null>(null)
  const [importStarting, setImportStarting] = useState(false)
  const [importCancelling, setImportCancelling] = useState(false)
  const [importElapsed, setImportElapsed] = useState(0)
  const notifiedImportJobRef = useRef<string | null>(null)

  const exportStorageKey = `kc_vault_export_job:${projectUuid}`
  const importStorageKey = `kc_vault_import_job:${projectUuid}`

  // Load preset generator prompt from backend when dialog opens
  useEffect(() => {
    if (!open) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    const controller = new AbortController()
    void fetchVaultGeneratorPromptApi(token)
      .then((res) => {
        if (!controller.signal.aborted && res.prompt) {
          setGeneratorPrompt(res.prompt)
        }
      })
      .catch(() => {
        // Keep built-in fallback prompt cleanly
      })
    return () => {
      controller.abort()
    }
  }, [open, user?.idToken])

  // Resume any in-flight job stored in sessionStorage when dialog opens
  useEffect(() => {
    if (!open || !projectUuid) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return

    const savedExportId = readStoredJobId(exportStorageKey)
    if (savedExportId && !exportJob) {
      void fetchProjectVaultExportStatusApi(token, projectUuid, savedExportId)
        .then((status) => {
          setExportJob(status)
          if (status.status !== 'queued' && status.status !== 'running') {
            writeStoredJobId(exportStorageKey, null)
          }
        })
        .catch(() => writeStoredJobId(exportStorageKey, null))
    }

    const savedImportId = readStoredJobId(importStorageKey)
    if (savedImportId && !importJob) {
      void fetchProjectVaultImportStatusApi(token, projectUuid, savedImportId)
        .then((status) => {
          setImportJob(status)
          if (status.status !== 'queued' && status.status !== 'running') {
            writeStoredJobId(importStorageKey, null)
          }
        })
        .catch(() => writeStoredJobId(importStorageKey, null))
    }
  }, [open, projectUuid, user?.idToken, exportStorageKey, importStorageKey, exportJob, importJob])

  const isExportRunning =
    exportJob !== null && (exportJob.status === 'queued' || exportJob.status === 'running')
  const isImportRunning =
    importJob !== null && (importJob.status === 'queued' || importJob.status === 'running')

  // Elapsed timer for running export
  useEffect(() => {
    if (!isExportRunning) return
    const id = window.setInterval(() => setExportElapsed((prev) => prev + 1), 1000)
    return () => window.clearInterval(id)
  }, [isExportRunning])

  // Elapsed timer for running import
  useEffect(() => {
    if (!isImportRunning) return
    const id = window.setInterval(() => setImportElapsed((prev) => prev + 1), 1000)
    return () => window.clearInterval(id)
  }, [isImportRunning])

  const triggerDownload = useCallback(
    async (jobId: string): Promise<void> => {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) return
      setDownloadingZip(true)
      setExportError(null)
      try {
        const downloaded = await downloadProjectVaultApi(token, projectUuid, jobId)
        triggerBlobDownload(downloaded.blob, downloaded.filename)
      } catch (err) {
        setExportError(err instanceof Error ? err.message : 'Unable to download vault archive.')
      } finally {
        setDownloadingZip(false)
      }
    },
    [projectUuid, user?.idToken],
  )

  // Poll export status every 1s while running
  useEffect(() => {
    if (!open || !exportJob || !isExportRunning) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return

    const controller = new AbortController()
    const timer = window.setInterval(() => {
      void fetchProjectVaultExportStatusApi(token, projectUuid, exportJob.job_id)
        .then((next) => {
          if (controller.signal.aborted) return
          setExportJob(next)
          if (next.status !== 'queued' && next.status !== 'running') {
            writeStoredJobId(exportStorageKey, null)
            if (next.status === 'succeeded' && autoDownloadedJobRef.current !== next.job_id) {
              autoDownloadedJobRef.current = next.job_id
              void triggerDownload(next.job_id)
            }
          }
        })
        .catch((err) => {
          if (controller.signal.aborted) return
          setExportError(err instanceof Error ? err.message : 'Lost connection while checking export status.')
        })
    }, 1000)

    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [open, exportJob, isExportRunning, projectUuid, user?.idToken, exportStorageKey, triggerDownload])

  // Poll import status every 1s while running
  useEffect(() => {
    if (!open || !importJob || !isImportRunning) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return

    const controller = new AbortController()
    const timer = window.setInterval(() => {
      void fetchProjectVaultImportStatusApi(token, projectUuid, importJob.job_id)
        .then((next) => {
          if (controller.signal.aborted) return
          setImportJob(next)
          if (next.status !== 'queued' && next.status !== 'running') {
            writeStoredJobId(importStorageKey, null)
            if (next.status === 'succeeded' && notifiedImportJobRef.current !== next.job_id) {
              notifiedImportJobRef.current = next.job_id
              void onImported?.()
            }
          }
        })
        .catch((err) => {
          if (controller.signal.aborted) return
          setImportError(err instanceof Error ? err.message : 'Lost connection while checking import status.')
        })
    }, 1000)

    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [open, importJob, isImportRunning, projectUuid, user?.idToken, importStorageKey, onImported])

  const handleStartExport = async (): Promise<void> => {
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      setExportError('Sign in to export this project vault.')
      return
    }
    setExportError(null)
    setExportElapsed(0)
    setExportStarting(true)
    autoDownloadedJobRef.current = null
    try {
      const effectiveMode =
        executionMode === 'byok' && Boolean(byokApiKey?.trim()) ? 'byok' : 'managed'
      const started = await startProjectVaultExportApi(token, projectUuid, {
        include_ai_synthesis: includeAiSynthesis,
        include_research: includeResearch,
        include_conversations: includeConversations,
        mode: effectiveMode,
        model: effectiveMode === 'byok' ? selectedModel : undefined,
        byokKey: effectiveMode === 'byok' ? byokApiKey : null,
      })
      setExportJob(started)
      writeStoredJobId(exportStorageKey, started.job_id)
    } catch (err) {
      setExportError(err instanceof Error ? err.message : 'Failed to start project vault export.')
    } finally {
      setExportStarting(false)
    }
  }

  const handleCancelExport = async (): Promise<void> => {
    if (!exportJob) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    setExportCancelling(true)
    try {
      await cancelJobApi(token, exportJob.job_id)
      const latest = await fetchProjectVaultExportStatusApi(token, projectUuid, exportJob.job_id)
      setExportJob(latest)
      if (latest.status !== 'queued' && latest.status !== 'running') {
        writeStoredJobId(exportStorageKey, null)
      }
    } catch (err) {
      setExportError(err instanceof Error ? err.message : 'Could not cancel vault export.')
    } finally {
      setExportCancelling(false)
    }
  }

  const validateAndSelectFile = (file: File | null): void => {
    setFileValidationError(null)
    setImportError(null)
    if (!file) {
      setSelectedFile(null)
      return
    }
    if (!file.name.toLowerCase().endsWith('.zip')) {
      setSelectedFile(null)
      setFileValidationError('Select a .zip archive containing Markdown files or a CosmoGraph vault.')
      return
    }
    if (file.size > MAX_ZIP_BYTES) {
      setSelectedFile(null)
      setFileValidationError('Archive exceeds the 25 MB upload limit.')
      return
    }
    setSelectedFile(file)
  }

  const handleStartImport = async (): Promise<void> => {
    if (!canImport) return
    if (!selectedFile) {
      setFileValidationError('Choose a .zip vault archive to import.')
      return
    }
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      setImportError('Sign in to import a vault archive.')
      return
    }
    setImportError(null)
    setImportElapsed(0)
    setFileValidationError(null)
    setImportStarting(true)
    notifiedImportJobRef.current = null
    try {
      const effectiveMode =
        executionMode === 'byok' && Boolean(byokApiKey?.trim()) ? 'byok' : 'managed'
      const started = await startProjectVaultImportApi(token, projectUuid, selectedFile, {
        mode: effectiveMode,
        model: effectiveMode === 'byok' ? selectedModel : undefined,
        byokKey: effectiveMode === 'byok' ? byokApiKey : null,
      })
      setImportJob(started)
      writeStoredJobId(importStorageKey, started.job_id)
    } catch (err) {
      setImportError(err instanceof Error ? err.message : 'Failed to start vault import.')
    } finally {
      setImportStarting(false)
    }
  }

  const handleCancelImport = async (): Promise<void> => {
    if (!importJob) return
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return
    setImportCancelling(true)
    try {
      await cancelJobApi(token, importJob.job_id)
      const latest = await fetchProjectVaultImportStatusApi(token, projectUuid, importJob.job_id)
      setImportJob(latest)
      if (latest.status !== 'queued' && latest.status !== 'running') {
        writeStoredJobId(importStorageKey, null)
      }
    } catch (err) {
      setImportError(err instanceof Error ? err.message : 'Could not cancel vault import.')
    } finally {
      setImportCancelling(false)
    }
  }

  const activeExportSteps = useMemo(
    () => (exportJob?.include_ai_synthesis ?? includeAiSynthesis ? EXPORT_STEPS_AI : EXPORT_STEPS_FAST),
    [exportJob?.include_ai_synthesis, includeAiSynthesis],
  )

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        data-workspace-theme={theme}
        className="max-h-[88vh] overflow-y-auto overscroll-contain border-border bg-card text-foreground sm:max-w-xl"
      >
        {(isExportRunning || isImportRunning) && (
          <GraphLoader
            variant="bar"
            label={isExportRunning ? 'Exporting project vault' : 'Importing project vault'}
            className="absolute inset-x-0 top-0"
          />
        )}
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-base font-semibold">
            <ArchiveIcon className="size-4 shrink-0 text-aurora-cyan" aria-hidden="true" />
            <span>Project vault</span>
            <Badge variant="secondary" className="font-mono text-[11px] font-normal">
              kc.vault.v1
            </Badge>
          </DialogTitle>
          <DialogDescription>
            Export <span className="font-medium text-foreground">{projectName}</span> as a compressed Markdown vault for coding agents and fresh LLMs, or import an existing vault archive.
          </DialogDescription>
        </DialogHeader>

        <Tabs
          value={activeTab}
          onValueChange={(val) => setTabOverride(val === 'import' ? 'import' : 'export')}
          className="flex flex-col gap-4"
        >
          <TabsList className="grid w-full grid-cols-2">
            <TabsTrigger value="export">
              <DownloadIcon data-icon="inline-start" aria-hidden="true" />
              Export vault
            </TabsTrigger>
            <TabsTrigger value="import">
              <FolderUpIcon data-icon="inline-start" aria-hidden="true" />
              Import vault
            </TabsTrigger>
          </TabsList>

          {/* EXPORT TAB */}
          <TabsContent value="export" className="flex flex-col gap-4">
            {isExportRunning && exportJob ? (
              <StageProgressPanel
                title="Exporting project vault"
                progress={exportJob.progress}
                stage={exportJob.stage}
                stageLabel={exportJob.stage_label}
                elapsedSec={exportElapsed}
                steps={activeExportSteps}
                cancelling={exportCancelling}
                onCancel={() => void handleCancelExport()}
                cancelLabel="Cancel export"
              />
            ) : exportJob?.status === 'succeeded' && exportJob.result ? (
              <div className="flex flex-col gap-4 rounded-lg border border-border bg-muted/25 p-4" aria-live="polite">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-start gap-2.5">
                    <CheckCircle2Icon className="mt-0.5 size-4 shrink-0 text-signal" aria-hidden="true" />
                    <div className="flex flex-col gap-1">
                      <p className="text-sm font-medium text-foreground">Vault archive ready</p>
                      <p className="font-mono text-xs text-muted-foreground">
                        {exportJob.result.filename}
                      </p>
                    </div>
                  </div>
                  <Badge variant="secondary" className="font-mono tabular-nums">
                    {formatBytes(exportJob.result.size_bytes)}
                  </Badge>
                </div>

                <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Files</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {exportJob.result.file_count}
                    </p>
                  </div>
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Graph nodes</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {exportJob.result.stats?.node_count ?? 0}
                    </p>
                  </div>
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Edges</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {exportJob.result.stats?.edge_count ?? 0}
                    </p>
                  </div>
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Artifacts</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {exportJob.result.stats?.artifact_count ?? 0}
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={exportJob.result.ai_synthesized?.custom_agents_md ? 'default' : 'outline'}>
                    {exportJob.result.ai_synthesized?.custom_agents_md
                      ? 'Custom AGENTS.md generated'
                      : 'Deterministic AGENTS.md'}
                  </Badge>
                  {exportJob.result.ai_synthesized?.implementation_brief && (
                    <Badge variant="secondary">IMPLEMENTATION_BRIEF.md included</Badge>
                  )}
                </div>

                {exportJob.result.warnings && exportJob.result.warnings.length > 0 && (
                  <div className="flex flex-col gap-1 rounded-md border border-border bg-muted/40 p-3 text-xs text-muted-foreground">
                    <p className="font-medium text-foreground">Notes during synthesis</p>
                    <ul className="flex list-disc flex-col gap-1 pl-4">
                      {exportJob.result.warnings.map((w, idx) => (
                        <li key={idx}>{w}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {exportError && (
                  <p role="alert" className="text-xs text-destructive">
                    {exportError}
                  </p>
                )}

                <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setExportJob(null)
                      setExportError(null)
                    }}
                  >
                    New export
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    disabled={downloadingZip}
                    onClick={() => void triggerDownload(exportJob.job_id)}
                  >
                    {downloadingZip ? (
                      <Spinner data-icon="inline-start" />
                    ) : (
                      <DownloadIcon data-icon="inline-start" />
                    )}
                    Download ZIP
                  </Button>
                </div>
              </div>
            ) : (
              <div className="flex flex-col gap-4">
                {(exportError || exportJob?.status === 'failed' || exportJob?.status === 'dead' || exportJob?.status === 'cancelled') && (
                  <div
                    role="alert"
                    className="flex items-start gap-2.5 rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive"
                  >
                    <AlertCircleIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                    <div className="flex flex-col gap-1">
                      <p className="font-medium">
                        {exportJob?.status === 'cancelled'
                          ? 'Export cancelled'
                          : 'Export did not complete'}
                      </p>
                      <p className="text-destructive/90">
                        {exportError || exportJob?.error || 'Try again or switch to deterministic mode.'}
                      </p>
                    </div>
                  </div>
                )}

                <div className="rounded-lg border border-border bg-muted/20 px-3.5 py-3 text-xs leading-relaxed text-muted-foreground">
                  Always packs <span className="font-mono text-foreground">AGENTS.md</span>,{' '}
                  <span className="font-mono text-foreground">INDEX.md</span>,{' '}
                  <span className="font-mono text-foreground">vault.json</span>, the Why/What knowledge graph, architecture lint, source summaries, extracted Mermaid diagrams, and latest artifacts.
                </div>

                <FieldSet>
                  <FieldLegend variant="label">Export options</FieldLegend>
                  <FieldGroup>
                    <Field orientation="horizontal">
                      <Checkbox
                        id={aiCheckboxId}
                        checked={includeAiSynthesis}
                        onCheckedChange={(checked) => setIncludeAiSynthesis(checked === true)}
                      />
                      <FieldContent>
                        <FieldLabel htmlFor={aiCheckboxId} className="flex items-center gap-1.5">
                          <SparklesIcon className="size-3.5 text-aurora-cyan" aria-hidden="true" />
                          Generate AI implementation brief & custom AGENTS.md
                        </FieldLabel>
                        <FieldDescription>
                          Runs 2 grounded model calls (~15–45s) to write{' '}
                          <span className="font-mono">IMPLEMENTATION_BRIEF.md</span> and a project-specific{' '}
                          <span className="font-mono">AGENTS.md</span>. Uncheck for an instant deterministic export (0 LLM calls).
                        </FieldDescription>
                      </FieldContent>
                    </Field>

                    <Field orientation="horizontal">
                      <Checkbox
                        id={researchCheckboxId}
                        checked={includeResearch}
                        onCheckedChange={(checked) => setIncludeResearch(checked === true)}
                      />
                      <FieldContent>
                        <FieldLabel htmlFor={researchCheckboxId}>
                          Include completed Deep Research reports
                        </FieldLabel>
                        <FieldDescription>
                          Adds clean Markdown deliverables under <span className="font-mono">research/</span>.
                        </FieldDescription>
                      </FieldContent>
                    </Field>

                    <Field orientation="horizontal">
                      <Checkbox
                        id={convoCheckboxId}
                        checked={includeConversations}
                        onCheckedChange={(checked) => setIncludeConversations(checked === true)}
                      />
                      <FieldContent>
                        <FieldLabel htmlFor={convoCheckboxId}>
                          Include shared conversation summaries
                        </FieldLabel>
                        <FieldDescription>
                          Adds compacted summaries of shared team chats under{' '}
                          <span className="font-mono">conversations/</span>. Private chats are never exported.
                        </FieldDescription>
                      </FieldContent>
                    </Field>
                  </FieldGroup>
                </FieldSet>

                <div className="flex items-center justify-end gap-2 pt-1">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => onOpenChange(false)}
                  >
                    Close
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    disabled={exportStarting}
                    onClick={() => void handleStartExport()}
                  >
                    {exportStarting ? (
                      <Spinner data-icon="inline-start" />
                    ) : (
                      <DownloadIcon data-icon="inline-start" />
                    )}
                    {includeAiSynthesis ? 'Export AI vault' : 'Export deterministic vault'}
                  </Button>
                </div>
              </div>
            )}
          </TabsContent>

          {/* IMPORT TAB */}
          <TabsContent value="import" className="flex flex-col gap-4">
            {/* Preset prompt copy block */}
            <div className="flex flex-col gap-3 rounded-lg border border-border bg-muted/25 p-3.5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex min-w-0 flex-1 flex-col gap-1">
                  <p className="text-sm font-medium text-foreground">
                    Generate a vault from any repo or coding agent
                  </p>
                  <p className="text-xs leading-relaxed text-muted-foreground">
                    Paste this preset prompt into Claude Code, Cursor, Codex, or Antigravity to generate a structured Markdown Vault folder and zip it for import.
                  </p>
                </div>
                <CopyButton
                  value={generatorPrompt}
                  label="Copy prompt"
                  copiedLabel="Prompt copied"
                  showLabel
                  variant="secondary"
                  size="sm"
                />
              </div>

              <Collapsible open={promptPreviewOpen} onOpenChange={setPromptPreviewOpen}>
                <CollapsibleTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="xs"
                    className="w-fit text-muted-foreground hover:text-foreground"
                  >
                    <ChevronDownIcon
                      data-icon="inline-start"
                      className={cn(
                        'transition-transform motion-reduce:transition-none',
                        promptPreviewOpen && 'rotate-180',
                      )}
                    />
                    {promptPreviewOpen ? 'Hide prompt preview' : 'Preview generator prompt'}
                  </Button>
                </CollapsibleTrigger>
                <CollapsibleContent className="pt-2">
                  <pre className="max-h-52 overflow-y-auto rounded-md border border-border bg-background/80 p-3 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-muted-foreground">
                    {generatorPrompt}
                  </pre>
                </CollapsibleContent>
              </Collapsible>
            </div>

            <Separator />

            {isImportRunning && importJob ? (
              <StageProgressPanel
                title="Importing vault archive"
                progress={importJob.progress}
                stage={importJob.stage}
                stageLabel={importJob.stage_label}
                elapsedSec={importElapsed}
                steps={IMPORT_STEPS}
                cancelling={importCancelling}
                onCancel={() => void handleCancelImport()}
                cancelLabel="Cancel import"
              />
            ) : importJob?.status === 'succeeded' && importJob.result ? (
              <div className="flex flex-col gap-4 rounded-lg border border-border bg-muted/25 p-4" aria-live="polite">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <CheckCircle2Icon className="size-4 shrink-0 text-signal" aria-hidden="true" />
                    <p className="text-sm font-medium text-foreground">Vault imported into project</p>
                  </div>
                  <Badge variant="secondary">
                    {importJob.result.vault_kind === 'kc_vault_v1'
                      ? 'CosmoGraph Vault'
                      : 'Markdown Vault'}
                  </Badge>
                </div>

                <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-5">
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Indexed</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {importJob.result.files_ingested}
                    </p>
                  </div>
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Skipped</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {importJob.result.files_skipped}
                    </p>
                  </div>
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Nodes</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {importJob.result.nodes_merged}
                    </p>
                  </div>
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Edges</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {importJob.result.edges_merged}
                    </p>
                  </div>
                  <div className="rounded-md border border-border bg-background/60 px-2.5 py-2">
                    <p className="text-muted-foreground">Artifacts</p>
                    <p className="font-mono text-sm font-semibold tabular-nums text-foreground">
                      {importJob.result.artifacts_restored}
                    </p>
                  </div>
                </div>

                {importJob.result.warnings && importJob.result.warnings.length > 0 && (
                  <div className="flex flex-col gap-1 rounded-md border border-border bg-muted/40 p-3 text-xs text-muted-foreground">
                    <p className="font-medium text-foreground">Import notes</p>
                    <ul className="flex list-disc flex-col gap-1 pl-4">
                      {importJob.result.warnings.slice(0, 6).map((w, idx) => (
                        <li key={idx}>{w}</li>
                      ))}
                    </ul>
                  </div>
                )}

                <div className="flex items-center justify-end gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      setImportJob(null)
                      setSelectedFile(null)
                      setImportError(null)
                    }}
                  >
                    Import another
                  </Button>
                  <Button type="button" size="sm" onClick={() => onOpenChange(false)}>
                    Done
                  </Button>
                </div>
              </div>
            ) : (
              <div className="flex flex-col gap-3">
                {!canImport && (
                  <div className="rounded-lg border border-border bg-muted/30 p-3 text-xs text-muted-foreground">
                    You have view-only access to this project. Ask an owner or editor to import a vault archive.
                  </div>
                )}

                {(importError || importJob?.status === 'failed' || importJob?.status === 'dead' || importJob?.status === 'cancelled') && (
                  <div
                    role="alert"
                    className="flex items-start gap-2.5 rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive"
                  >
                    <AlertCircleIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                    <div className="flex flex-col gap-1">
                      <p className="font-medium">
                        {importJob?.status === 'cancelled'
                          ? 'Import cancelled'
                          : 'Import failed'}
                      </p>
                      <p className="text-destructive/90">
                        {importError || importJob?.error || 'Check the ZIP archive and try again.'}
                      </p>
                    </div>
                  </div>
                )}

                <Field data-invalid={Boolean(fileValidationError) || undefined} data-disabled={!canImport || undefined}>
                  <FieldLabel htmlFor={fileInputId}>Upload vault archive (.zip)</FieldLabel>
                  <label
                    htmlFor={fileInputId}
                    onDragOver={(e) => {
                      e.preventDefault()
                      if (canImport) setDragActive(true)
                    }}
                    onDragLeave={() => setDragActive(false)}
                    onDrop={(e) => {
                      e.preventDefault()
                      setDragActive(false)
                      if (!canImport) return
                      const dropped = e.dataTransfer.files?.[0] ?? null
                      validateAndSelectFile(dropped)
                    }}
                    className={cn(
                      'flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border bg-muted/20 px-4 py-6 text-center transition-colors motion-reduce:transition-none',
                      'focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50',
                      dragActive && 'border-aurora-cyan bg-accent/30',
                      !canImport && 'cursor-not-allowed opacity-50',
                    )}
                  >
                    <input
                      ref={fileInputRef}
                      id={fileInputId}
                      type="file"
                      accept=".zip,application/zip"
                      disabled={!canImport}
                      aria-invalid={Boolean(fileValidationError) || undefined}
                      className="sr-only"
                      onChange={(e) => {
                        validateAndSelectFile(e.target.files?.[0] ?? null)
                        e.target.value = ''
                      }}
                    />
                    <FileArchiveIcon className="size-6 text-muted-foreground" aria-hidden="true" />
                    {selectedFile ? (
                      <div className="flex flex-col items-center gap-0.5">
                        <p className="font-mono text-xs font-medium text-foreground">
                          {selectedFile.name}
                        </p>
                        <p className="font-mono text-xs tabular-nums text-muted-foreground">
                          {formatBytes(selectedFile.size)} · Click or drop to replace
                        </p>
                      </div>
                    ) : (
                      <div className="flex flex-col items-center gap-0.5">
                        <p className="text-sm font-medium text-foreground">
                          Drop a .zip vault here or click to browse
                        </p>
                        <p className="text-xs text-muted-foreground">
                          Supports CosmoGraph vaults (<span className="font-mono">kc.vault.v1</span>) and external Markdown / Claude vaults up to 25 MB
                        </p>
                      </div>
                    )}
                  </label>
                  {fileValidationError && <FieldError>{fileValidationError}</FieldError>}
                </Field>

                <div className="flex items-center justify-end gap-2 pt-1">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => onOpenChange(false)}
                  >
                    Close
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    disabled={!canImport || !selectedFile || importStarting}
                    onClick={() => void handleStartImport()}
                  >
                    {importStarting ? (
                      <Spinner data-icon="inline-start" />
                    ) : (
                      <UploadIcon data-icon="inline-start" />
                    )}
                    Import vault
                  </Button>
                </div>
              </div>
            )}
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  )
}
