import React, { useEffect, useMemo, useState } from 'react'
import {
  AlertCircleIcon,
  BookOpenIcon,
  CheckCircle2Icon,
  CheckIcon,
  ChevronDownIcon,
  ClockIcon,
  CopyIcon,
  CpuIcon,
  DatabaseIcon,
  DownloadIcon,
  FileCodeIcon,
  FileSearchIcon,
  FileTextIcon,
  FileTypeIcon,
  GlobeIcon,
  KeyRoundIcon,
  LayersIcon,
  MessageSquareTextIcon,
  PlusIcon,
  RefreshCwIcon,
  SearchCheckIcon,
  ShieldAlertIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  SquareIcon,
  Trash2Icon,
  TriangleAlertIcon,
} from 'lucide-react'
import { AgentMarkdown } from './AgentMarkdown'
import { PasswordInput } from '../shared/PasswordInput'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '../ui/collapsible'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu'
import { HoverCard, HoverCardContent, HoverCardTrigger } from '../ui/hover-card'
import { Input } from '../ui/input'
import { Progress } from '../ui/progress'
import { Spinner } from '../ui/spinner'
import { Textarea } from '../ui/textarea'
import { Trace, TraceDescription, TraceIcon, TraceLine, TraceTitle } from '../ui/trace'
import {
  ApiError,
  type ArtifactExportFormat,
  type ResearchExportOptions,
  type ResearchRequirement,
  type ResearchRespondPayload,
  type ResearchTaskStatus,
} from '../../lib/api'
import { getResearchSuiteById } from '../../lib/modelCatalog'
import {
  buildResearchReportMarkdownBody,
  formatResearchReportCitations,
  isResearchRunTerminal,
  type MessageCitation,
  type ResearchRunLiveState,
  type WorkspaceDocument,
} from '../../lib/workspaceStore'
import { cn } from '../../lib/utils'

export interface DeepResearchPanelProps {
  theme: 'light' | 'dark'
  liveState: ResearchRunLiveState
  documents: WorkspaceDocument[]
  excludedDocUuids: string[]
  defaultByokModel?: string
  onRespond: (runUuid: string, payload: ResearchRespondPayload) => Promise<void>
  onSubmitKeys: (
    runUuid: string,
    keys: {
      byokKey?: string | null
      serpKey?: string | null
      model?: string | null
      base_url?: string | null
    },
  ) => Promise<void>
  onStop: (runUuid: string) => Promise<void>
  onRefreshRun: (runUuid: string) => Promise<void>
  onInspectCitation: (cit: MessageCitation) => void
  onExportReport?: (
    runUuid: string,
    format: ArtifactExportFormat,
    options?: ResearchExportOptions,
  ) => Promise<void>
}

interface EditableRequirementRow {
  id: string
  text: string
  source: 'question' | 'clarification' | 'user_edit'
  originalText: string
}

function formatResetTimestamp(iso?: string | null): string {
  if (!iso) return 'the next reset window'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

function taskStatusBadgeClass(status: ResearchTaskStatus): string {
  switch (status) {
    case 'complete':
      return 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300'
    case 'running':
      return 'border-primary/40 bg-primary/10 text-primary'
    case 'partial':
      return 'border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300'
    case 'failed':
    case 'blocked':
      return 'border-destructive/40 bg-destructive/10 text-destructive'
    default:
      return 'border-border bg-muted/60 text-muted-foreground'
  }
}

function runStatusLabel(
  status: ResearchRunLiveState['run']['status'],
  hasPendingInterrupt: boolean,
  hasResumeAfter: boolean,
): { label: string; tone: string } {
  if (hasPendingInterrupt) {
    return {
      label: 'Action needed',
      tone: 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300',
    }
  }
  switch (status) {
    case 'drafting':
      return {
        label: 'Planning',
        tone: 'border-primary/40 bg-primary/10 text-primary',
      }
    case 'awaiting_input':
      return {
        label: 'Action needed',
        tone: 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300',
      }
    case 'running':
      return {
        label: 'Researching',
        tone: 'border-primary/40 bg-primary/10 text-primary',
      }
    case 'paused':
      return {
        label: hasResumeAfter ? 'Waiting for reset' : 'Paused',
        tone: 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300',
      }
    case 'completed':
      return {
        label: 'Completed',
        tone: 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
      }
    case 'cancelled':
      return {
        label: 'Stopped',
        tone: 'border-border bg-muted text-muted-foreground',
      }
    case 'failed':
      return {
        label: 'Failed',
        tone: 'border-destructive/40 bg-destructive/10 text-destructive',
      }
  }
}

function formatDurationShort(totalSeconds: number): string {
  const sec = Math.max(0, Math.round(totalSeconds))
  if (sec < 60) return `${sec}s`
  const mins = Math.floor(sec / 60)
  const rem = sec % 60
  return rem > 0 ? `${mins}m ${rem}s` : `${mins}m`
}

function parseIsoMs(iso?: string | null): number | null {
  if (!iso) return null
  const ms = Date.parse(iso)
  return Number.isFinite(ms) ? ms : null
}

function computeResearchProgress(
  liveState: ResearchRunLiveState,
  nowMs: number,
): {
  percent: number
  stageLabel: string
  etaLabel: string
  elapsedLabel: string | null
  visible: boolean
} {
  const { run, events, tasks } = liveState
  if (run.status === 'cancelled' || run.status === 'failed') {
    return { percent: 0, stageLabel: '', etaLabel: '', elapsedLabel: null, visible: false }
  }

  const createdMs = parseIsoMs(run.created_at)
  const approvedMs = parseIsoMs(run.approved_at)
  const finishedMs = parseIsoMs(run.finished_at)
  const pending = run.pending_interrupt

  if (run.status === 'completed') {
    const startRef = approvedMs ?? createdMs
    const totalSec =
      startRef !== null && finishedMs !== null ? Math.max(1, (finishedMs - startRef) / 1000) : null
    return {
      percent: 100,
      stageLabel: 'Research report ready',
      etaLabel: totalSec !== null ? `Completed in ${formatDurationShort(totalSec)}` : 'Completed',
      elapsedLabel: null,
      visible: true,
    }
  }

  const eventKinds = new Set(events.map((e) => e.kind))
  const taskArr = Object.values(tasks)
  const totalTasks = taskArr.length
  const doneTasks = taskArr.filter(
    (t) => t.status !== 'pending' && t.status !== 'running',
  ).length
  const runningTasks = taskArr.filter((t) => t.status === 'running').length

  // Waiting on user input
  if (pending) {
    if (pending.type === 'clarify') {
      return {
        percent: 12,
        stageLabel: 'Waiting for clarification',
        etaLabel: 'Paused for your input',
        elapsedLabel: null,
        visible: true,
      }
    }
    if (pending.type === 'approve_plan') {
      const plannedCount = pending.tasks.length || totalTasks || 1
      // Baseline estimate: ~22s per planned task (parallelism factored in) + ~25s for report & verification
      const estRunSec = Math.max(30, Math.round(plannedCount * 22 + 25))
      return {
        percent: 25,
        stageLabel: 'Waiting for plan approval',
        etaLabel: `Est. ~${formatDurationShort(estRunSec)} to run ${plannedCount} task${plannedCount === 1 ? '' : 's'}`,
        elapsedLabel: null,
        visible: true,
      }
    }
    if (pending.type === 'resolve_conflicts') {
      const taskFrac = totalTasks > 0 ? doneTasks / totalTasks : 0.7
      return {
        percent: Math.round(25 + taskFrac * 55),
        stageLabel: 'Conflicting sources found, waiting for resolution',
        etaLabel: 'Paused for your input',
        elapsedLabel: null,
        visible: true,
      }
    }
    return {
      percent: totalTasks > 0 ? Math.round(25 + (doneTasks / totalTasks) * 55) : 30,
      stageLabel: 'Paused, action needed',
      etaLabel: 'Waiting for your input',
      elapsedLabel: null,
      visible: true,
    }
  }

  if (run.status === 'paused') {
    return {
      percent: totalTasks > 0 ? Math.round(25 + (doneTasks / totalTasks) * 55) : 30,
      stageLabel: run.resume_after ? 'Paused until daily capacity reset' : 'Paused',
      etaLabel: run.resume_after ? `Resumes ${formatResetTimestamp(run.resume_after)}` : 'Paused',
      elapsedLabel: null,
      visible: true,
    }
  }

  // Active planning phase (before plan approval)
  if (run.status === 'drafting') {
    const elapsedSec = createdMs !== null ? Math.max(0, (nowMs - createdMs) / 1000) : 0
    let percent = 6
    let stageLabel = 'Analysing question...'
    let estRemaining = 24
    if (eventKinds.has('plan_validated') || eventKinds.has('plan_created')) {
      percent = 22
      stageLabel = 'Validating research plan...'
      estRemaining = 8
    } else if (eventKinds.has('requirements_extracted')) {
      percent = 17
      stageLabel = 'Drafting research plan...'
      estRemaining = 14
    } else if (eventKinds.has('analyse_completed')) {
      percent = 12
      stageLabel = 'Extracting requirements...'
      estRemaining = 18
    }
    const etaSec = Math.max(5, estRemaining - Math.min(elapsedSec * 0.35, estRemaining - 5))
    return {
      percent,
      stageLabel,
      etaLabel: `Est. ~${formatDurationShort(etaSec)} for plan`,
      elapsedLabel: elapsedSec >= 2 ? `${formatDurationShort(elapsedSec)} elapsed` : null,
      visible: true,
    }
  }

  // Active execution phase (running)
  const execStartMs = approvedMs ?? createdMs
  const elapsedSec = execStartMs !== null ? Math.max(0, (nowMs - execStartMs) / 1000) : 0
  const elapsedLabel = elapsedSec >= 2 ? `${formatDurationShort(elapsedSec)} elapsed` : null

  if (eventKinds.has('report_polished')) {
    return {
      percent: 97,
      stageLabel: 'Finalizing & saving document...',
      etaLabel: 'Est. < 5s left',
      elapsedLabel,
      visible: true,
    }
  }
  if (eventKinds.has('report_verified')) {
    return {
      percent: 93,
      stageLabel: 'Formatting & polishing document...',
      etaLabel: 'Est. ~10s left',
      elapsedLabel,
      visible: true,
    }
  }
  if (eventKinds.has('report_drafted')) {
    return {
      percent: 88,
      stageLabel: 'Verifying report citations...',
      etaLabel: 'Est. ~18s left',
      elapsedLabel,
      visible: true,
    }
  }

  const allTasksDone = totalTasks > 0 && doneTasks >= totalTasks && runningTasks === 0
  if (allTasksDone) {
    return {
      percent: 83,
      stageLabel: 'Drafting final research document...',
      etaLabel: 'Est. ~25s left',
      elapsedLabel,
      visible: true,
    }
  }

  const effectiveTotal = Math.max(totalTasks, 1)
  // Give partial credit for currently running tasks so the bar advances smoothly during waves.
  const effectiveDone = Math.min(effectiveTotal, doneTasks + runningTasks * 0.35)
  const percent = Math.min(80, Math.max(28, Math.round(25 + (effectiveDone / effectiveTotal) * 55)))
  const remainingTasks = Math.max(0, effectiveTotal - doneTasks)

  // Blend observed per-task pace with a conservative prior (~24s/task + 25s report/verify)
  const observedPace = doneTasks > 0 && elapsedSec > 4 ? elapsedSec / doneTasks : null
  const perTaskSec = observedPace !== null ? observedPace * 0.65 + 24 * 0.35 : 24
  const rawEta = remainingTasks * perTaskSec + 25 - (runningTasks > 0 ? Math.min(elapsedSec * 0.25, 15) : 0)
  const etaLabel =
    rawEta <= 12
      ? 'Wrapping up…'
      : `Est. ~${formatDurationShort(Math.min(rawEta, 1800))} left`

  const stageLabel =
    totalTasks > 0
      ? `Researching (${doneTasks}/${totalTasks} task${totalTasks === 1 ? '' : 's'} complete)`
      : 'Running research agents...'

  return { percent, stageLabel, etaLabel, elapsedLabel, visible: true }
}

function nextRequirementId(rows: EditableRequirementRow[]): string {
  let maxNum = 0
  for (const r of rows) {
    const m = /^R(\d+)$/i.exec(r.id.trim())
    if (m) {
      const n = Number.parseInt(m[1], 10)
      if (Number.isFinite(n)) maxNum = Math.max(maxNum, n)
    }
  }
  return `R${maxNum + 1}`
}

export function DeepResearchPanel({
  theme,
  liveState,
  documents,
  excludedDocUuids,
  defaultByokModel,
  onRespond,
  onSubmitKeys,
  onStop,
  onRefreshRun,
  onInspectCitation,
  onExportReport,
}: DeepResearchPanelProps): React.ReactElement {
  const {
    run,
    wave,
    tasks,
    clarifications,
    evidenceCount,
    verifiedFindingsCount,
    traceSteps,
    errorMessage,
  } = liveState
  const pending = run.pending_interrupt
  const isTerminal = isResearchRunTerminal(run.status)
  const suiteMeta = getResearchSuiteById(run.model_set)

  // Clarify form state (keyed to current clarify prompt so it resets cleanly without effect setState)
  const clarifyQuestions = useMemo(
    () => (pending?.type === 'clarify' ? pending.questions : []),
    [pending],
  )
  const clarifyKey = useMemo(
    () => (pending?.type === 'clarify' ? clarifyQuestions.join('|') : ''),
    [pending, clarifyQuestions],
  )
  const [clarifyDraft, setClarifyDraft] = useState<{
    key: string
    answers: string[]
  }>({ key: '', answers: [] })
  const clarifyAnswers = useMemo(
    () =>
      clarifyDraft.key === clarifyKey
        ? clarifyDraft.answers
        : clarifyQuestions.map(() => ''),
    [clarifyDraft, clarifyKey, clarifyQuestions],
  )
  const updateClarifyAnswer = (idx: number, val: string) => {
    const base =
      clarifyDraft.key === clarifyKey
        ? clarifyDraft.answers
        : clarifyQuestions.map(() => '')
    const next = [...base]
    next[idx] = val
    setClarifyDraft({ key: clarifyKey, answers: next })
  }

  // Plan approval form state (keyed to current plan snapshot)
  const approveReqs = useMemo(
    () => (pending?.type === 'approve_plan' ? pending.requirements : []),
    [pending],
  )
  const approveKey = useMemo(
    () =>
      pending?.type === 'approve_plan'
        ? approveReqs.map((r) => `${r.id}:${r.text}`).join('|')
        : '',
    [pending, approveReqs],
  )
  const baseEditableReqs = useMemo<EditableRequirementRow[]>(
    () =>
      approveReqs.map((r) => ({
        id: r.id,
        text: r.text,
        source: r.source,
        originalText: r.text,
      })),
    [approveReqs],
  )
  const [planDraft, setPlanDraft] = useState<{
    key: string
    reqs: EditableRequirementRow[]
    note: string
  }>({ key: '', reqs: [], note: '' })
  const editableReqs =
    planDraft.key === approveKey ? planDraft.reqs : baseEditableReqs
  const planNote = planDraft.key === approveKey ? planDraft.note : ''
  const updateEditableReqs = (
    updater: (prev: EditableRequirementRow[]) => EditableRequirementRow[],
  ) => {
    setPlanDraft((prev) => {
      const currentReqs = prev.key === approveKey ? prev.reqs : baseEditableReqs
      const currentNote = prev.key === approveKey ? prev.note : ''
      return {
        key: approveKey,
        reqs: updater(currentReqs),
        note: currentNote,
      }
    })
  }
  const updatePlanNote = (nextNote: string) => {
    setPlanDraft((prev) => ({
      key: approveKey,
      reqs: prev.key === approveKey ? prev.reqs : baseEditableReqs,
      note: nextNote,
    }))
  }

  const hasPlanEdits = useMemo(() => {
    if (pending?.type !== 'approve_plan') return false
    if (planNote.trim().length > 0) return true
    if (editableReqs.length !== pending.requirements.length) return true
    return editableReqs.some((row, idx) => {
      const orig = pending.requirements[idx]
      return !orig || orig.id !== row.id || orig.text.trim() !== row.text.trim()
    })
  }, [pending, editableReqs, planNote])

  // Keys-required form state (memory only, cleared on submit)
  const [reenterByokKey, setReenterByokKey] = useState('')
  const [reenterSerpKey, setReenterSerpKey] = useState('')
  const [reenterModel, setReenterModel] = useState(defaultByokModel || '')
  const [reenterBaseUrl, setReenterBaseUrl] = useState('')

  // Conflict-resolution form state (keyed to current conflict list)
  const pendingConflicts = useMemo(
    () => (pending?.type === 'resolve_conflicts' ? pending.conflicts : []),
    [pending],
  )
  const conflictKey = useMemo(
    () => (pending?.type === 'resolve_conflicts' ? pendingConflicts.join('|') : ''),
    [pending, pendingConflicts],
  )
  const [conflictDraft, setConflictDraft] = useState<{
    key: string
    priority: string
    resolutions: string[]
  }>({ key: '', priority: '', resolutions: [] })
  const conflictPriority = conflictDraft.key === conflictKey ? conflictDraft.priority : ''
  const conflictResolutions = useMemo(
    () =>
      conflictDraft.key === conflictKey
        ? conflictDraft.resolutions
        : pendingConflicts.map(() => ''),
    [conflictDraft, conflictKey, pendingConflicts],
  )
  const updateConflictPriority = (val: string) => {
    setConflictDraft((prev) => ({
      key: conflictKey,
      priority: val,
      resolutions: prev.key === conflictKey ? prev.resolutions : pendingConflicts.map(() => ''),
    }))
  }
  const updateConflictResolution = (idx: number, val: string) => {
    setConflictDraft((prev) => {
      const base = prev.key === conflictKey ? prev.resolutions : pendingConflicts.map(() => '')
      const next = [...base]
      next[idx] = val
      return {
        key: conflictKey,
        priority: prev.key === conflictKey ? prev.priority : '',
        resolutions: next,
      }
    })
  }

  // Report copy / download state
  const [copiedReport, setCopiedReport] = useState(false)
  const [exportingFormat, setExportingFormat] = useState<ArtifactExportFormat | null>(null)
  const [exportOptionsOpen, setExportOptionsOpen] = useState(false)
  const [exportVariant, setExportVariant] = useState<'clean' | 'audit'>('clean')
  const [exportIncludeRefs, setExportIncludeRefs] = useState(false)
  const [exportAuthor, setExportAuthor] = useState('')
  const [exportOrganization, setExportOrganization] = useState('')
  const [exportVersion, setExportVersion] = useState('')
  useEffect(() => {
    if (!copiedReport) return
    const timer = window.setTimeout(() => setCopiedReport(false), 2000)
    return () => window.clearTimeout(timer)
  }, [copiedReport])

  // Action submission + error feedback (keyed to run phase so stale errors clear automatically)
  const [submittingAction, setSubmittingAction] = useState<string | null>(null)
  const [stopping, setStopping] = useState(false)
  const errorPhaseKey = `${run.status}:${pending?.type ?? ''}`
  const [actionErrorState, setActionErrorState] = useState<{
    key: string
    error: {
      kind: 'error' | 'quota' | 'conflict'
      message: string
      resetsAt?: string | null
    } | null
  }>({ key: '', error: null })
  const actionError =
    actionErrorState.key === errorPhaseKey ? actionErrorState.error : null
  const setActionError = (
    error: {
      kind: 'error' | 'quota' | 'conflict'
      message: string
      resetsAt?: string | null
    } | null,
  ) => {
    setActionErrorState({ key: errorPhaseKey, error })
  }
  const [traceOpen, setTraceOpen] = useState(!isTerminal)
  const [clarificationsOpenOverride, setClarificationsOpenOverride] = useState<boolean | null>(null)
  const clarificationsOpen =
    clarificationsOpenOverride ?? (run.status === 'drafting' || run.status === 'awaiting_input')

  const taskList = useMemo(() => {
    const ordered = Object.values(tasks)
    ordered.sort((a, b) => {
      const na = Number.parseInt(a.task_id.replace(/\D/g, ''), 10)
      const nb = Number.parseInt(b.task_id.replace(/\D/g, ''), 10)
      if (Number.isFinite(na) && Number.isFinite(nb) && na !== nb) return na - nb
      return a.task_id.localeCompare(b.task_id)
    })
    return ordered
  }, [tasks])

  const reportCitations = useMemo(
    () => formatResearchReportCitations(run.report, documents),
    [run.report, documents],
  )
  const reportMarkdown = useMemo(
    () => (run.report ? buildResearchReportMarkdownBody(run.report) : ''),
    [run.report],
  )

  const statusMeta = runStatusLabel(
    run.status,
    Boolean(pending),
    Boolean(run.resume_after),
  )

  const handleActionError = (err: unknown, fallback: string) => {
    if (err instanceof ApiError) {
      if (err.status === 402) {
        setActionError({
          kind: 'quota',
          message: err.message || 'Monthly Deep Research quota has been reached.',
          resetsAt: err.resetsAt,
        })
        return
      }
      if (err.status === 409) {
        setActionError({
          kind: 'conflict',
          message:
            err.message || 'This plan was already approved or the run state changed.',
        })
        void onRefreshRun(run.run_uuid)
        return
      }
      setActionError({ kind: 'error', message: err.message || fallback })
      return
    }
    setActionError({
      kind: 'error',
      message: err instanceof Error ? err.message : fallback,
    })
  }

  const submitRespond = async (actionKey: string, payload: ResearchRespondPayload) => {
    setSubmittingAction(actionKey)
    setActionError(null)
    try {
      await onRespond(run.run_uuid, payload)
    } catch (err) {
      handleActionError(err, 'Failed to submit response.')
    } finally {
      setSubmittingAction(null)
    }
  }

  const handleClarifySubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    await submitRespond('clarify_submit', {
      answers: clarifyAnswers.map((a) => a.trim()),
    })
  }

  const handlePlanEditSubmit = async () => {
    const cleaned: ResearchRequirement[] = editableReqs
      .map((row) => ({
        id: row.id,
        text: row.text.trim(),
        source:
          row.text.trim() !== row.originalText.trim()
            ? ('user_edit' as const)
            : row.source,
      }))
      .filter((row) => row.text.length > 0)

    if (cleaned.length === 0) {
      setActionError({
        kind: 'error',
        message: 'Keep at least one non-empty requirement before re-planning.',
      })
      return
    }

    await submitRespond('plan_edit', {
      action: 'edit',
      requirements: cleaned,
      note: planNote.trim() || undefined,
    })
  }

  const handleKeysSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (run.mode === 'byok' && !reenterByokKey.trim()) {
      setActionError({
        kind: 'error',
        message: 'Enter your LLM API key to resume this BYOK Deep Research run.',
      })
      return
    }
    setSubmittingAction('keys')
    setActionError(null)
    try {
      await onSubmitKeys(run.run_uuid, {
        byokKey: reenterByokKey.trim() || null,
        serpKey: reenterSerpKey.trim() || null,
        model: reenterModel.trim() || null,
        base_url: reenterBaseUrl.trim() || null,
      })
      setReenterByokKey('')
      setReenterSerpKey('')
    } catch (err) {
      handleActionError(err, 'Failed to resume run with provided keys.')
    } finally {
      setSubmittingAction(null)
    }
  }

  const handleStopClick = async () => {
    setStopping(true)
    setActionError(null)
    try {
      await onStop(run.run_uuid)
    } catch (err) {
      handleActionError(err, 'Failed to stop Deep Research run.')
    } finally {
      setStopping(false)
    }
  }

  const showActiveSpinner =
    !isTerminal && !pending && !(run.status === 'paused' && run.resume_after)

  const [nowMs, setNowMs] = useState(() => Date.now())
  useEffect(() => {
    if (!showActiveSpinner) return
    const id = window.setInterval(() => setNowMs(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [showActiveSpinner])

  const progress = useMemo(
    () => computeResearchProgress(liveState, nowMs),
    [liveState, nowMs],
  )

  const handleResolveConflictsSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    const pairs = pendingConflicts
      .map((conflict, idx) => ({
        conflict,
        resolution: (conflictResolutions[idx] ?? '').trim(),
      }))
      .filter((item) => item.resolution.length > 0)
    const priority = conflictPriority.trim()
    if (!priority && pairs.length === 0) {
      await submitRespond('conflicts_proceed', { action: 'proceed' })
      return
    }
    await submitRespond('conflicts_submit', {
      ...(pairs.length > 0 ? { resolutions: pairs } : {}),
      ...(priority ? { source_priority: priority } : {}),
    })
  }

  const handleCopyReport = () => {
    const text =
      exportVariant === 'audit'
        ? run.report?.markdown || reportMarkdown
        : run.report?.deliverable_markdown || reportMarkdown || run.report?.markdown
    if (!text) return
    navigator.clipboard
      .writeText(text)
      .then(() => setCopiedReport(true))
      .catch(() =>
        setActionError({
          kind: 'error',
          message: 'Clipboard access was blocked. Select the report text and copy it manually.',
        }),
      )
  }

  const handleExportReportClick = async (format: ArtifactExportFormat) => {
    if (!onExportReport) return
    setExportingFormat(format)
    setActionError(null)
    try {
      await onExportReport(run.run_uuid, format, {
        variant: exportVariant,
        includeReferences: exportVariant === 'clean' ? exportIncludeRefs : true,
        author: exportAuthor.trim() || undefined,
        organization: exportOrganization.trim() || undefined,
        version: exportVersion.trim() || undefined,
      })
    } catch (err) {
      handleActionError(err, `Failed to download report as ${format.toUpperCase()}.`)
    } finally {
      setExportingFormat(null)
    }
  }

  return (
    <section
      aria-label="Deep Research Run"
      data-testid={`kc-deep-research-panel-${run.run_uuid}`}
      data-research-status={run.status}
      data-interrupt-type={pending?.type ?? ''}
      className="flex w-full flex-col gap-3.5 rounded-2xl border border-border bg-card/80 p-4 text-sm text-foreground shadow-xs"
    >
      {/* Header Bar */}
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
            <SparklesIcon aria-hidden="true" className="size-4 text-primary" />
            <span>Deep Research</span>
          </span>
          <Badge variant="outline" className={cn('text-[11px] font-medium', statusMeta.tone)}>
            {showActiveSpinner && <Spinner className="mr-1 size-3" />}
            {statusMeta.label}
          </Badge>
          {run.mode === 'byok' ? (
            <Badge
              variant="outline"
              className="border-violet-500/35 bg-violet-500/10 font-mono text-[10px] text-violet-700 dark:text-violet-300"
            >
              BYOK
            </Badge>
          ) : suiteMeta ? (
            <Badge variant="secondary" className="font-mono text-[10px]">
              {suiteMeta.label}
            </Badge>
          ) : null}
          {wave > 0 && (
            <Badge
              variant="outline"
              data-testid="kc-research-wave-badge"
              className="font-mono text-[10px] tabular-nums"
            >
              Wave {wave}
            </Badge>
          )}
          {(evidenceCount > 0 || verifiedFindingsCount > 0) && (
            <Badge
              variant="outline"
              data-testid="kc-research-evidence-badge"
              className="font-mono text-[10px] tabular-nums text-muted-foreground"
            >
              <FileSearchIcon aria-hidden="true" className="mr-1 size-3 text-primary" />
              {evidenceCount} evidence
              {verifiedFindingsCount > 0 ? ` · ${verifiedFindingsCount} verified` : ''}
            </Badge>
          )}
        </div>

        {!isTerminal && (
          <Button
            type="button"
            variant="destructive"
            size="xs"
            data-testid="kc-research-stop-btn"
            disabled={stopping}
            onClick={() => void handleStopClick()}
            className="h-7 shrink-0 text-xs"
          >
            <SquareIcon data-icon="inline-start" aria-hidden="true" className="size-3 fill-current" />
            {stopping ? 'Stopping...' : 'Stop'}
          </Button>
        )}
      </header>

      {/* Progress Bar & Estimated Time */}
      {progress.visible && (
        <div
          data-testid="kc-research-progress"
          className="flex flex-col gap-1.5 rounded-xl border border-border/70 bg-muted/25 px-3 py-2.5 text-xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-medium text-foreground">{progress.stageLabel}</span>
            <div className="flex items-center gap-2 font-mono text-[11px] tabular-nums text-muted-foreground">
              {progress.elapsedLabel && <span>{progress.elapsedLabel}</span>}
              <span data-testid="kc-research-eta" className="text-foreground/85">
                {progress.etaLabel}
              </span>
              <span data-testid="kc-research-percent" className="font-semibold text-primary">
                {progress.percent}%
              </span>
            </div>
          </div>
          <Progress
            value={progress.percent}
            aria-label="Deep research progress"
            className="h-1.5"
          />
        </div>
      )}

      {/* Action / HTTP 402 / HTTP 409 Error Notice */}
      {actionError && (
        <div
          role="alert"
          data-testid={`kc-research-error-${actionError.kind}`}
          className={cn(
            'flex items-start gap-2.5 rounded-xl border px-3.5 py-2.5 text-xs leading-relaxed',
            actionError.kind === 'quota'
              ? 'border-amber-500/40 bg-amber-500/10 text-amber-900 dark:text-amber-200'
              : actionError.kind === 'conflict'
                ? 'border-primary/35 bg-primary/10 text-foreground'
                : 'border-destructive/40 bg-destructive/10 text-destructive',
          )}
        >
          <AlertCircleIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <div className="flex flex-col gap-1">
            <span className="font-medium">{actionError.message}</span>
            {actionError.kind === 'quota' && actionError.resetsAt && (
              <span data-testid="kc-research-quota-reset" className="font-mono text-[11px]">
                Next monthly quota reset: {formatResetTimestamp(actionError.resetsAt)}
              </span>
            )}
          </div>
        </div>
      )}

      {/* Answered Clarifying Questions */}
      {clarifications.length > 0 && pending?.type !== 'clarify' && (
        <Collapsible
          open={clarificationsOpen}
          onOpenChange={setClarificationsOpenOverride}
          data-testid="kc-research-clarifications-answered"
          className="rounded-xl border border-border/80 bg-muted/20 px-3.5 py-2.5"
        >
          <CollapsibleTrigger asChild>
            <button
              type="button"
              data-testid="kc-research-clarifications-toggle"
              className="flex w-full items-center justify-between gap-2 rounded-md text-left text-xs font-medium text-foreground transition-colors hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span className="inline-flex items-center gap-2">
                <MessageSquareTextIcon aria-hidden="true" className="size-3.5 shrink-0 text-primary" />
                <span>Clarifications answered</span>
                <Badge variant="secondary" className="h-5 px-1.5 font-mono text-[10px] tabular-nums">
                  {clarifications.length}
                </Badge>
              </span>
              <ChevronDownIcon
                aria-hidden="true"
                className={cn(
                  'size-3.5 shrink-0 text-muted-foreground motion-safe:transition-transform motion-safe:duration-150',
                  clarificationsOpen && 'rotate-180',
                )}
              />
            </button>
          </CollapsibleTrigger>
          <CollapsibleContent className="pt-2.5">
            <dl className="flex flex-col divide-y divide-border/60 border-t border-border/60">
              {clarifications.map((item, idx) => (
                <div
                  key={`clarify-ans-${idx}`}
                  data-testid={`kc-research-clarification-item-${idx}`}
                  className="flex flex-col gap-1 py-2.5 first:pt-2.5 last:pb-0.5"
                >
                  {item.question && (
                    <dt className="text-xs font-medium leading-snug text-muted-foreground">
                      {clarifications.length > 1 ? `${idx + 1}. ${item.question}` : item.question}
                    </dt>
                  )}
                  <dd className="whitespace-pre-wrap text-xs leading-relaxed text-foreground">
                    {item.answer}
                  </dd>
                </div>
              ))}
            </dl>
          </CollapsibleContent>
        </Collapsible>
      )}

      {/* Live Task Progress Grid (shown during & after execution when tasks exist) */}
      {taskList.length > 0 && pending?.type !== 'approve_plan' && (
        <div
          data-testid="kc-research-tasks-progress"
          className="flex flex-col gap-2 rounded-xl border border-border/80 bg-muted/20 p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-medium text-foreground">
              Research Tasks ({taskList.filter((t) => t.status === 'complete').length}/{taskList.length} complete)
            </span>
            {wave > 0 && (
              <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                Wave {wave} · {evidenceCount} evidence items
              </span>
            )}
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {taskList.map((task) => (
              <div
                key={task.task_id}
                data-testid={`kc-research-task-${task.task_id}`}
                className="flex flex-col gap-1 rounded-lg border border-border/70 bg-background/80 px-2.5 py-2 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="font-mono text-[11px] font-semibold text-foreground">
                      {task.task_id}
                    </span>
                    {task.owns && task.owns.length > 0 && (
                      <span className="truncate font-mono text-[10px] text-muted-foreground">
                        {task.owns.join(', ')}
                      </span>
                    )}
                  </div>
                  <Badge
                    variant="outline"
                    className={cn(
                      'h-5 shrink-0 px-1.5 font-mono text-[10px] capitalize',
                      taskStatusBadgeClass(task.status),
                    )}
                  >
                    {task.status === 'running' && <Spinner className="mr-1 size-2.5" />}
                    {task.status}
                  </Badge>
                </div>
                {(task.specialty || task.objective) && (
                  <p className="line-clamp-2 text-[11px] leading-snug text-muted-foreground">
                    {task.objective || task.specialty}
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-2 text-[10px] text-muted-foreground">
                  {task.verified_findings !== undefined && (
                    <span className="font-mono tabular-nums">
                      {task.verified_findings} verified
                    </span>
                  )}
                  {task.escalated && (
                    <Badge variant="outline" className="h-4 px-1 font-mono text-[9px]">
                      Escalated
                    </Badge>
                  )}
                  {task.status === 'running' && task.last_tool && (
                    <span className="truncate">{task.last_tool}</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* INTERRUPT 1: Clarify Questions (0–5 questions + Skip) */}
      {pending?.type === 'clarify' && (
        <form
          onSubmit={(e) => void handleClarifySubmit(e)}
          data-testid="kc-research-clarify-form"
          className="flex flex-col gap-3 rounded-xl border border-primary/35 bg-background/90 p-3.5"
        >
          <div className="flex flex-col gap-0.5">
            <h4 className="text-sm font-semibold text-foreground">
              Clarify research scope
            </h4>
            <p className="text-xs text-muted-foreground">
              Answer any of these questions to sharpen the research plan, or skip to continue with defaults.
            </p>
          </div>

          <div className="flex flex-col gap-3">
            {pending.questions.slice(0, 5).map((q, idx) => (
              <div key={`clarify-q-${idx}`} className="flex flex-col gap-1.5">
                <label
                  htmlFor={`dr-clarify-${run.run_uuid}-${idx}`}
                  className="text-xs font-medium leading-snug text-foreground"
                >
                  {idx + 1}. {q}
                </label>
                <Input
                  id={`dr-clarify-${run.run_uuid}-${idx}`}
                  data-testid={`kc-clarify-input-${idx}`}
                  placeholder="Your answer (optional)..."
                  value={clarifyAnswers[idx] ?? ''}
                  disabled={submittingAction !== null}
                  onChange={(e) => updateClarifyAnswer(idx, e.target.value)}
                  className="text-xs"
                />
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid="kc-clarify-skip-btn"
              disabled={submittingAction !== null}
              onClick={() => void submitRespond('clarify_skip', { action: 'skip' })}
            >
              {submittingAction === 'clarify_skip' ? 'Skipping...' : 'Skip'}
            </Button>
            <Button
              type="submit"
              size="sm"
              data-testid="kc-clarify-submit-btn"
              disabled={submittingAction !== null}
            >
              {submittingAction === 'clarify_submit' ? 'Submitting...' : 'Submit answers'}
            </Button>
          </div>
        </form>
      )}

      {/* INTERRUPT 2: Plan Approval (Editable requirements, note, read-only tasks, violations, quota notice) */}
      {pending?.type === 'approve_plan' && (
        <div
          data-testid="kc-research-approve-panel"
          className="flex flex-col gap-4 rounded-xl border border-primary/35 bg-background/90 p-3.5"
        >
          <div className="flex flex-col gap-1">
            <h4 className="text-sm font-semibold text-foreground">
              Review &amp; approve research plan
            </h4>
            <p className="text-xs leading-relaxed text-muted-foreground">
              Verify that the extracted requirements cover everything you need. You can edit, add, or remove requirements and re-plan before approving.
            </p>
          </div>

          {/* Validation Warnings */}
          {pending.violations && pending.violations.length > 0 && (
            <div
              role="alert"
              data-testid="kc-plan-violations"
              className="flex flex-col gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-900 dark:text-amber-200"
            >
              <div className="flex items-center gap-1.5 font-semibold">
                <TriangleAlertIcon aria-hidden="true" className="size-4 shrink-0" />
                <span>
                  Plan validation warnings ({pending.violations.length})
                </span>
              </div>
              <ul className="flex list-disc flex-col gap-1 pl-4">
                {pending.violations.map((v, idx) => (
                  <li key={`viol-${idx}`}>
                    <span className="font-mono font-semibold uppercase text-[10px]">
                      [{v.rule}]
                    </span>{' '}
                    {v.detail}
                    {(v.task_ids.length > 0 || v.requirement_ids.length > 0) && (
                      <span className="ml-1 font-mono text-[10px] opacity-80">
                        ({[...v.requirement_ids, ...v.task_ids].join(', ')})
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Editable Requirements */}
          <div className="flex flex-col gap-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-foreground">
                Requirements ({editableReqs.length})
              </span>
              <Button
                type="button"
                variant="outline"
                size="xs"
                data-testid="kc-plan-add-req-btn"
                disabled={submittingAction !== null}
                onClick={() =>
                  updateEditableReqs((prev) => [
                    ...prev,
                    {
                      id: nextRequirementId(prev),
                      text: '',
                      source: 'user_edit',
                      originalText: '',
                    },
                  ])
                }
                className="h-7 text-[11px]"
              >
                <PlusIcon data-icon="inline-start" aria-hidden="true" />
                Add requirement
              </Button>
            </div>
            <div className="flex flex-col gap-2">
              {editableReqs.map((req, idx) => (
                <div
                  key={req.id}
                  data-testid={`kc-plan-req-row-${req.id}`}
                  className="flex items-center gap-2"
                >
                  <Badge
                    variant="secondary"
                    className="h-7 shrink-0 px-2 font-mono text-[11px]"
                  >
                    {req.id}
                  </Badge>
                  <Input
                    aria-label={`Requirement ${req.id}`}
                    data-testid={`kc-plan-req-input-${idx}`}
                    value={req.text}
                    placeholder="Describe what the research report must establish..."
                    disabled={submittingAction !== null}
                    onChange={(e) => {
                      const val = e.target.value
                      updateEditableReqs((prev) =>
                        prev.map((item, i) =>
                          i === idx ? { ...item, text: val } : item,
                        ),
                      )
                    }}
                    className="h-8 flex-1 text-xs"
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    aria-label={`Remove requirement ${req.id}`}
                    data-testid={`kc-plan-remove-req-${idx}`}
                    disabled={submittingAction !== null || editableReqs.length <= 1}
                    onClick={() =>
                      updateEditableReqs((prev) => prev.filter((_, i) => i !== idx))
                    }
                    className="shrink-0 text-muted-foreground hover:text-destructive"
                  >
                    <Trash2Icon aria-hidden="true" className="size-3.5" />
                  </Button>
                </div>
              ))}
            </div>
          </div>

          {/* Free-text Planner Note */}
          <div className="flex flex-col gap-1.5">
            <label
              htmlFor={`dr-plan-note-${run.run_uuid}`}
              className="text-xs font-semibold text-foreground"
            >
              Note for re-planning (optional)
            </label>
            <Textarea
              id={`dr-plan-note-${run.run_uuid}`}
              data-testid="kc-plan-note-input"
              rows={2}
              placeholder="Add constraints, focus areas, or corrections if you want the orchestrator to re-plan..."
              value={planNote}
              disabled={submittingAction !== null}
              onChange={(e) => updatePlanNote(e.target.value)}
              className="text-xs"
            />
          </div>

          {/* Read-only Planned Task List */}
          <div className="flex flex-col gap-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-foreground">
                Planned sub-agent tasks ({pending.tasks.length}, read-only)
              </span>
              <span className="text-[11px] text-muted-foreground">
                Tasks update automatically when you re-plan
              </span>
            </div>
            <div
              data-testid="kc-plan-tasks-list"
              className="flex flex-col gap-2"
            >
              {pending.tasks.map((task) => (
                <div
                  key={task.task_id}
                  data-testid={`kc-plan-task-${task.task_id}`}
                  className="flex flex-col gap-1.5 rounded-lg border border-border/80 bg-muted/25 p-2.5 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant="outline" className="font-mono text-[10px]">
                        {task.task_id}
                      </Badge>
                      <span className="font-medium text-foreground">
                        {task.specialty}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                      {task.owns.map((rid) => (
                        <Badge
                          key={rid}
                          variant="secondary"
                          className="h-4 px-1.5 font-mono text-[10px]"
                        >
                          {rid}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  <p className="text-xs leading-snug text-foreground/85">
                    {task.objective}
                  </p>
                  <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] text-muted-foreground">
                    {task.tools.length > 0 && <span>Tools: {task.tools.join(', ')}</span>}
                    {task.depends_on.length > 0 && (
                      <span>Depends on: {task.depends_on.join(', ')}</span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Monthly Quota Notice */}
          <div
            data-testid="kc-plan-quota-notice"
            className="flex items-start gap-2 rounded-lg border border-border bg-muted/35 px-3 py-2 text-xs text-foreground/85"
          >
            <LayersIcon aria-hidden="true" className="mt-0.5 size-3.5 shrink-0 text-primary" />
            <span>
              {run.mode === 'managed'
                ? "Approving this plan consumes this month's Deep Research run (1 run/month). If the run fails before producing a report, your quota is refunded automatically."
                : 'BYOK mode: approving this plan runs on your personal API key and does not consume your managed monthly Deep Research quota.'}
            </span>
          </div>

          {/* Action Row */}
          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            {hasPlanEdits ? (
              <span className="text-[11px] text-muted-foreground">
                Save your edits to re-plan before approving.
              </span>
            ) : (
              <span />
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant={hasPlanEdits ? 'default' : 'outline'}
                size="sm"
                data-testid="kc-plan-edit-btn"
                disabled={submittingAction !== null || !hasPlanEdits}
                onClick={() => void handlePlanEditSubmit()}
              >
                <RefreshCwIcon data-icon="inline-start" aria-hidden="true" className="size-3.5" />
                {submittingAction === 'plan_edit'
                  ? 'Re-planning...'
                  : 'Save edits & re-plan'}
              </Button>
              <Button
                type="button"
                variant={hasPlanEdits ? 'outline' : 'default'}
                size="sm"
                data-testid="kc-plan-approve-btn"
                disabled={submittingAction !== null || hasPlanEdits}
                onClick={() => void submitRespond('plan_approve', { action: 'approve' })}
              >
                <CheckCircle2Icon data-icon="inline-start" aria-hidden="true" className="size-3.5" />
                {submittingAction === 'plan_approve'
                  ? 'Approving...'
                  : 'Approve plan'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* INTERRUPT 2.5: Conflicting Sources Resolution */}
      {pending?.type === 'resolve_conflicts' && (
        <form
          onSubmit={(e) => void handleResolveConflictsSubmit(e)}
          data-testid="kc-research-conflicts-form"
          className="flex flex-col gap-3 rounded-xl border border-amber-500/40 bg-amber-500/5 p-3.5 text-xs"
        >
          <div className="flex items-start gap-2">
            <ShieldAlertIcon
              aria-hidden="true"
              className="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400"
            />
            <div className="flex flex-col gap-0.5">
              <h4 className="text-sm font-semibold text-foreground">
                Conflicting information found ({pending.conflicts.length})
              </h4>
              <p className="leading-relaxed text-muted-foreground">
                Specify your preferred order of relevance or clarify how to resolve these conflicts before Deep Research resumes.
              </p>
            </div>
          </div>

          <div className="flex flex-col gap-1.5">
            <label
              htmlFor={`dr-conflict-priority-${run.run_uuid}`}
              className="text-xs font-medium text-foreground"
            >
              Order of relevance / source priority (applies across conflicts)
            </label>
            <Input
              id={`dr-conflict-priority-${run.run_uuid}`}
              data-testid="kc-conflict-priority-input"
              placeholder="e.g. Prioritize design-v2.pdf over older notes, or prefer uploaded docs over web sources..."
              value={conflictPriority}
              disabled={submittingAction !== null}
              onChange={(e) => updateConflictPriority(e.target.value)}
              className="text-xs"
            />
          </div>

          <div className="flex flex-col gap-2.5">
            {pending.conflicts.map((conflict, idx) => (
              <div
                key={`pending-conflict-${idx}`}
                className="flex flex-col gap-1.5 rounded-lg border border-border/80 bg-background/85 p-2.5"
              >
                <p className="text-xs font-medium leading-snug text-foreground">
                  {idx + 1}. {conflict}
                </p>
                <Input
                  aria-label={`Resolution for conflict ${idx + 1}`}
                  data-testid={`kc-conflict-resolution-input-${idx}`}
                  placeholder="Optional specific ruling for this conflict..."
                  value={conflictResolutions[idx] ?? ''}
                  disabled={submittingAction !== null}
                  onChange={(e) => updateConflictResolution(idx, e.target.value)}
                  className="h-8 text-xs"
                />
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid="kc-conflict-proceed-btn"
              disabled={submittingAction !== null}
              onClick={() => void submitRespond('conflicts_proceed', { action: 'proceed' })}
            >
              {submittingAction === 'conflicts_proceed'
                ? 'Resuming...'
                : 'Proceed (note conflicts in report)'}
            </Button>
            <Button
              type="submit"
              size="sm"
              data-testid="kc-conflict-submit-btn"
              disabled={submittingAction !== null}
            >
              {submittingAction === 'conflicts_submit' ? 'Applying...' : 'Apply & resume'}
            </Button>
          </div>
        </form>
      )}

      {/* INTERRUPT 3: Cap-hit Prompt (global vs run_budget) */}
      {pending?.type === 'cap_hit' && (
        <div
          role="alert"
          data-testid="kc-research-cap-hit-prompt"
          data-cap-reason={pending.reason}
          className="flex flex-col gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-foreground"
        >
          <div className="flex items-start gap-2">
            <ClockIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <div className="flex flex-col gap-1">
              <h4 className="text-sm font-semibold text-foreground">
                {pending.reason === 'global'
                  ? 'Daily workspace capacity reached'
                  : 'Per-run research budget reached'}
              </h4>
              <p className="leading-relaxed text-foreground/85">
                {pending.reason === 'global'
                  ? `The app's global daily LLM budget was reached mid-run. You can generate a report now from verified findings collected so far, or wait for the daily reset (${formatResetTimestamp(pending.resets_at)}) to resume automatically.`
                  : 'This run reached its per-run LLM call budget. Generate the final report now from verified findings collected so far (unfinished requirements will be listed as evidence gaps).'}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-end gap-2">
            {pending.reason === 'global' && pending.options.includes('wait') && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                data-testid="kc-cap-wait-btn"
                disabled={submittingAction !== null}
                onClick={() => void submitRespond('cap_wait', { action: 'wait' })}
              >
                {submittingAction === 'cap_wait'
                  ? 'Scheduling...'
                  : `Wait for daily reset (${formatResetTimestamp(pending.resets_at)})`}
              </Button>
            )}
            <Button
              type="button"
              size="sm"
              data-testid="kc-cap-report-now-btn"
              disabled={submittingAction !== null}
              onClick={() =>
                void submitRespond('cap_report_now', { action: 'report_now' })
              }
            >
              {submittingAction === 'cap_report_now'
                ? 'Writing report...'
                : 'Write report now'}
            </Button>
          </div>
        </div>
      )}

      {/* Paused waiting for daily reset (after choosing 'wait') */}
      {run.status === 'paused' && !pending && run.resume_after && (
        <div
          role="status"
          data-testid="kc-research-waiting-reset"
          className="flex items-center gap-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 px-3.5 py-2.5 text-xs text-foreground"
        >
          <ClockIcon aria-hidden="true" className="size-4 shrink-0 text-amber-600 dark:text-amber-400" />
          <span>
            Paused for daily capacity reset. This run will resume automatically after{' '}
            <strong className="font-semibold">
              {formatResetTimestamp(run.resume_after)}
            </strong>
            .
          </span>
        </div>
      )}

      {/* INTERRUPT 4: Keys-required Prompt (BYOK / user SerpApi after server restart) */}
      {pending?.type === 'keys_required' && (
        <form
          onSubmit={(e) => void handleKeysSubmit(e)}
          data-testid="kc-research-keys-prompt"
          className="flex flex-col gap-3 rounded-xl border border-violet-500/40 bg-violet-500/5 p-3.5 text-xs"
        >
          <div className="flex items-start gap-2">
            <KeyRoundIcon
              aria-hidden="true"
              className="mt-0.5 size-4 shrink-0 text-violet-600 dark:text-violet-400"
            />
            <div className="flex flex-col gap-1">
              <h4 className="text-sm font-semibold text-foreground">
                Re-enter API keys to resume
              </h4>
              <p className="leading-relaxed text-muted-foreground">
                Your keys are never stored on disk, in checkpoints, or in browser storage. Re-enter them in memory to resume this run from its last checkpoint.
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {run.mode === 'byok' && (
              <div className="flex flex-col gap-1.5 sm:col-span-2">
                <label
                  htmlFor={`dr-keys-byok-${run.run_uuid}`}
                  className="text-xs font-medium text-foreground"
                >
                  LLM API Key (required, memory only)
                </label>
                <PasswordInput
                  id={`dr-keys-byok-${run.run_uuid}`}
                  data-testid="kc-keys-byok-input"
                  autoComplete="off"
                  showLabel="Show LLM API key"
                  hideLabel="Hide LLM API key"
                  placeholder="Paste your LLM API key..."
                  value={reenterByokKey}
                  disabled={submittingAction !== null}
                  onChange={(e) => setReenterByokKey(e.target.value)}
                />
              </div>
            )}

            {run.mode === 'byok' && (
              <>
                <div className="flex flex-col gap-1.5">
                  <label
                    htmlFor={`dr-keys-model-${run.run_uuid}`}
                    className="text-xs font-medium text-foreground"
                  >
                    Model ID (optional)
                  </label>
                  <Input
                    id={`dr-keys-model-${run.run_uuid}`}
                    data-testid="kc-keys-model-input"
                    placeholder="e.g. gemini-3.1-pro-preview"
                    value={reenterModel}
                    disabled={submittingAction !== null}
                    onChange={(e) => setReenterModel(e.target.value)}
                    className="text-xs"
                  />
                </div>
                <div className="flex flex-col gap-1.5">
                  <label
                    htmlFor={`dr-keys-baseurl-${run.run_uuid}`}
                    className="text-xs font-medium text-foreground"
                  >
                    Base URL (optional)
                  </label>
                  <Input
                    id={`dr-keys-baseurl-${run.run_uuid}`}
                    data-testid="kc-keys-baseurl-input"
                    placeholder="https://openrouter.ai/api/v1"
                    value={reenterBaseUrl}
                    disabled={submittingAction !== null}
                    onChange={(e) => setReenterBaseUrl(e.target.value)}
                    className="text-xs"
                  />
                </div>
              </>
            )}

            {(run.web_enabled || run.mode !== 'byok') && (
              <div className="flex flex-col gap-1.5 sm:col-span-2">
                <label
                  htmlFor={`dr-keys-serp-${run.run_uuid}`}
                  className="text-xs font-medium text-foreground"
                >
                  SerpApi Key ({run.web_enabled ? 'recommended for web search' : 'optional'}, memory only)
                </label>
                <PasswordInput
                  id={`dr-keys-serp-${run.run_uuid}`}
                  data-testid="kc-keys-serp-input"
                  autoComplete="off"
                  showLabel="Show SerpApi key"
                  hideLabel="Hide SerpApi key"
                  placeholder="Paste your SerpApi key..."
                  value={reenterSerpKey}
                  disabled={submittingAction !== null}
                  onChange={(e) => setReenterSerpKey(e.target.value)}
                />
              </div>
            )}
          </div>

          <div className="flex justify-end pt-1">
            <Button
              type="submit"
              size="sm"
              data-testid="kc-keys-submit-btn"
              disabled={submittingAction !== null}
            >
              {submittingAction === 'keys' ? 'Resuming...' : 'Resume with keys'}
            </Button>
          </div>
        </form>
      )}

      {/* Collapsible Live Trace */}
      {traceSteps.length > 0 && (
        <Collapsible open={traceOpen} onOpenChange={setTraceOpen}>
          <CollapsibleTrigger asChild>
            <button
              type="button"
              className="flex w-full items-center justify-between rounded-lg px-1.5 py-1 text-left text-xs font-medium text-muted-foreground transition-colors hover:bg-accent/50 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span>
                Activity trace ({traceSteps.length} step{traceSteps.length === 1 ? '' : 's'})
              </span>
              <ChevronDownIcon
                aria-hidden="true"
                className={cn(
                  'size-3.5 transition-transform duration-150',
                  traceOpen && 'rotate-180',
                )}
              />
            </button>
          </CollapsibleTrigger>
          <CollapsibleContent className="pt-2">
            <Trace>
              {traceSteps.map((step) => {
                const StepIcon =
                  step.kind === 'rag_hybrid'
                    ? SearchCheckIcon
                    : step.kind === 'graph_query'
                      ? DatabaseIcon
                      : step.kind === 'web_search'
                        ? GlobeIcon
                        : CpuIcon
                return (
                  <TraceLine key={step.id} status={step.status}>
                    <TraceIcon>
                      {step.status === 'running' ? (
                        <Spinner className="size-3.5" />
                      ) : (
                        <StepIcon />
                      )}
                    </TraceIcon>
                    <TraceTitle>{step.title}</TraceTitle>
                    {step.description && (
                      <TraceDescription>{step.description}</TraceDescription>
                    )}
                  </TraceLine>
                )
              })}
            </Trace>
          </CollapsibleContent>
        </Collapsible>
      )}

      {/* Failed / Cancelled State */}
      {run.status === 'failed' && (
        <div
          role="alert"
          data-testid="kc-research-failed-banner"
          className="flex items-start gap-2 rounded-xl border border-destructive/40 bg-destructive/10 px-3.5 py-2.5 text-xs text-destructive"
        >
          <AlertCircleIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <div className="flex flex-col gap-0.5">
            <span className="font-semibold">Deep research run failed</span>
            <span>
              {errorMessage || 'An unexpected error occurred during research.'}
              {run.quota_refunded_at
                ? ' Your monthly Deep Research quota was refunded.'
                : ''}
            </span>
          </div>
        </div>
      )}

      {run.status === 'cancelled' && (
        <div
          role="status"
          data-testid="kc-research-cancelled-banner"
          className="rounded-xl border border-border bg-muted/40 px-3.5 py-2.5 text-xs text-muted-foreground"
        >
          Deep research stopped by user.
        </div>
      )}

      {/* Final Report + Download Actions + Citations + Evidence Gaps + Conflicts */}
      {run.status === 'completed' && run.report && (
        <div
          data-testid="kc-research-final-report"
          className="flex flex-col gap-4 border-t border-border/70 pt-3"
        >
          <div className="flex flex-col gap-2 rounded-lg border border-border/60 bg-muted/20 px-2.5 py-2 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
                {run.report.artifact_uuid && (
                  <Badge
                    variant="secondary"
                    data-testid="kc-research-saved-doc-badge"
                    className="font-mono text-[10px]"
                  >
                    Saved to Documents
                  </Badge>
                )}
                <span>
                  {exportVariant === 'clean'
                    ? 'Clean deliverable (submission-ready)'
                    : 'Annotated audit copy (with sources & gaps)'}
                </span>
              </div>
              <div className="flex items-center gap-1" role="group" aria-label="Research report actions">
                <Button
                  type="button"
                  variant="ghost"
                  size="xs"
                  data-testid="kc-research-copy-btn"
                  onClick={handleCopyReport}
                >
                  {copiedReport ? (
                    <CheckIcon data-icon="inline-start" aria-hidden="true" className="size-3.5" />
                  ) : (
                    <CopyIcon data-icon="inline-start" aria-hidden="true" className="size-3.5" />
                  )}
                  {copiedReport ? 'Copied' : 'Copy'}
                </Button>
                {onExportReport && (
                  <>
                    <Button
                      type="button"
                      variant={exportOptionsOpen ? 'secondary' : 'ghost'}
                      size="xs"
                      data-testid="kc-research-export-options-btn"
                      aria-expanded={exportOptionsOpen}
                      onClick={() => setExportOptionsOpen((prev) => !prev)}
                    >
                      <SlidersHorizontalIcon data-icon="inline-start" aria-hidden="true" className="size-3.5" />
                      Options
                    </Button>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          data-testid="kc-research-download-btn"
                          disabled={exportingFormat !== null}
                        >
                          {exportingFormat ? (
                            <Spinner data-icon="inline-start" className="size-3" />
                          ) : (
                            <DownloadIcon data-icon="inline-start" aria-hidden="true" className="size-3.5" />
                          )}
                          {exportingFormat
                            ? `Preparing .${exportingFormat}...`
                            : 'Download doc'}
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" data-workspace-theme={theme}>
                        <DropdownMenuGroup>
                          <DropdownMenuItem
                            data-testid="kc-research-download-pdf"
                            onSelect={() => void handleExportReportClick('pdf')}
                          >
                            <FileTextIcon aria-hidden="true" />
                            Download as PDF (.pdf)
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            data-testid="kc-research-download-docx"
                            onSelect={() => void handleExportReportClick('docx')}
                          >
                            <FileTypeIcon aria-hidden="true" />
                            Download as Word (.docx)
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            data-testid="kc-research-download-md"
                            onSelect={() => void handleExportReportClick('md')}
                          >
                            <FileCodeIcon aria-hidden="true" />
                            Download as Markdown (.md)
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            data-testid="kc-research-download-txt"
                            onSelect={() => void handleExportReportClick('txt')}
                          >
                            <FileTextIcon aria-hidden="true" />
                            Download as Plain Text (.txt)
                          </DropdownMenuItem>
                        </DropdownMenuGroup>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </>
                )}
              </div>
            </div>

            {exportOptionsOpen && onExportReport && (
              <div
                data-testid="kc-research-export-options-panel"
                className="flex flex-col gap-2.5 border-t border-border/60 pt-2.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="inline-flex rounded-md border border-border bg-background p-0.5">
                    <button
                      type="button"
                      data-testid="kc-export-variant-clean"
                      onClick={() => setExportVariant('clean')}
                      className={cn(
                        'rounded px-2 py-1 text-[11px] font-medium transition-colors',
                        exportVariant === 'clean'
                          ? 'bg-primary text-primary-foreground'
                          : 'text-muted-foreground hover:text-foreground',
                      )}
                    >
                      Clean deliverable
                    </button>
                    <button
                      type="button"
                      data-testid="kc-export-variant-audit"
                      onClick={() => setExportVariant('audit')}
                      className={cn(
                        'rounded px-2 py-1 text-[11px] font-medium transition-colors',
                        exportVariant === 'audit'
                          ? 'bg-primary text-primary-foreground'
                          : 'text-muted-foreground hover:text-foreground',
                      )}
                    >
                      Annotated audit copy
                    </button>
                  </div>

                  {exportVariant === 'clean' && (
                    <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-muted-foreground">
                      <input
                        type="checkbox"
                        data-testid="kc-export-include-refs"
                        checked={exportIncludeRefs}
                        onChange={(e) => setExportIncludeRefs(e.target.checked)}
                        className="size-3.5 rounded border-border accent-primary"
                      />
                      <span>Include References section</span>
                    </label>
                  )}
                </div>

                {exportVariant === 'clean' && (
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <Input
                      type="text"
                      value={exportAuthor}
                      onChange={(e) => setExportAuthor(e.target.value)}
                      placeholder="Author (optional)"
                      aria-label="Document author"
                      data-testid="kc-export-author-input"
                      maxLength={120}
                      className="h-7 bg-background text-xs"
                    />
                    <Input
                      type="text"
                      value={exportOrganization}
                      onChange={(e) => setExportOrganization(e.target.value)}
                      placeholder="Organization (optional)"
                      aria-label="Organization"
                      data-testid="kc-export-org-input"
                      maxLength={120}
                      className="h-7 bg-background text-xs"
                    />
                    <Input
                      type="text"
                      value={exportVersion}
                      onChange={(e) => setExportVersion(e.target.value)}
                      placeholder="Version, e.g. 1.0 (optional)"
                      aria-label="Document version"
                      data-testid="kc-export-version-input"
                      maxLength={40}
                      className="h-7 bg-background text-xs"
                    />
                  </div>
                )}
              </div>
            )}
          </div>

          <AgentMarkdown content={reportMarkdown} />

          {/* Evidence Gaps */}
          {run.report.evidence_gaps && run.report.evidence_gaps.length > 0 && (
            <div
              data-testid="kc-research-evidence-gaps"
              className="flex flex-col gap-2 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs"
            >
              <div className="flex items-center gap-1.5 font-semibold text-amber-900 dark:text-amber-200">
                <TriangleAlertIcon aria-hidden="true" className="size-4 shrink-0" />
                <span>Evidence gaps ({run.report.evidence_gaps.length})</span>
              </div>
              <ul className="flex list-disc flex-col gap-1 pl-4 text-foreground/85">
                {run.report.evidence_gaps.map((gap, idx) => (
                  <li key={`gap-${idx}`}>{gap}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Conflicts */}
          {run.report.conflicts && run.report.conflicts.length > 0 && (
            <div
              data-testid="kc-research-conflicts"
              className="flex flex-col gap-2 rounded-xl border border-destructive/35 bg-destructive/5 p-3.5 text-xs"
            >
              <div className="flex items-center gap-1.5 font-semibold text-destructive">
                <ShieldAlertIcon aria-hidden="true" className="size-4 shrink-0" />
                <span>Conflicts ({run.report.conflicts.length})</span>
              </div>
              <ul className="flex list-disc flex-col gap-1 pl-4 text-foreground/85">
                {run.report.conflicts.map((conflict, idx) => (
                  <li key={`conflict-${idx}`}>{conflict}</li>
                ))}
              </ul>
            </div>
          )}

          {/* Interactive Citations */}
          {reportCitations.length > 0 && (
            <div
              data-testid="kc-research-citations"
              className="flex flex-col gap-2 border-t border-border/60 pt-3"
            >
              <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <BookOpenIcon aria-hidden="true" className="size-3.5 text-primary" />
                <span>Verified citations ({reportCitations.length})</span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {reportCitations.map((cit) => {
                  const isCurrentlyExcluded =
                    cit.doc_uuid && excludedDocUuids.includes(cit.doc_uuid)
                  return (
                    <HoverCard key={cit.citation_id} openDelay={150} closeDelay={100}>
                      <HoverCardTrigger asChild>
                        <Button
                          type="button"
                          variant="secondary"
                          size="xs"
                          onClick={() => onInspectCitation(cit)}
                          className="font-mono text-[11px] tabular-nums"
                        >
                          [{cit.rank}] {cit.filename} · {cit.page_label}
                        </Button>
                      </HoverCardTrigger>
                      <HoverCardContent
                        data-workspace-theme={theme}
                        align="start"
                        className="flex w-80 flex-col gap-2 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-semibold text-foreground">
                            {cit.filename}
                          </span>
                          <Badge variant="outline" className="font-mono text-[10px]">
                            {cit.page_label}
                          </Badge>
                        </div>
                        <div className="font-mono text-[11px] text-muted-foreground">
                          {cit.heading_path}
                        </div>
                        {cit.excerpt && (
                          <blockquote className="border-l-2 border-primary/50 pl-2.5 italic text-muted-foreground">
                            &ldquo;{cit.excerpt}&rdquo;
                          </blockquote>
                        )}
                        {isCurrentlyExcluded && (
                          <p className="font-mono text-[11px] text-destructive">
                            Note: This source is currently unticked in the right sidebar.
                          </p>
                        )}
                      </HoverCardContent>
                    </HoverCard>
                  )
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
