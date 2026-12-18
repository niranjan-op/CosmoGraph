import React, { useEffect, useState } from 'react'
import { Share2Icon, Trash2Icon, UsersIcon } from 'lucide-react'
import { ModelTiersSettings } from './ModelTiersSettings'
import { UserProfileSettings } from './UserProfileSettings'
import { CopyButton } from '../shared/CopyButton'
import { PasswordInput } from '../shared/PasswordInput'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import { Checkbox } from '../ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/dialog'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '../ui/field'
import { Input } from '../ui/input'
import { Progress } from '../ui/progress'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../ui/tabs'
import { Textarea } from '../ui/textarea'
import { ToggleGroup, ToggleGroupItem } from '../ui/toggle-group'
import {
  deleteProjectApi,
  fetchUsageSummaryApi,
  updateProjectApi,
  updateProjectDescriptionApi,
  updateSearchLimitsApi,
  type ModelSetsResponse,
  type UsageSummaryRecord,
} from '@/lib/api'
import { cn } from '@/lib/utils'
import {
  API_KEY_TTL_DAYS,
  MANAGED_SEARCHES_PER_USER_PER_DAY,
  getLlmByokKey,
  getSerpApiKey,
  loadSearchLimits,
  loadWorkspaceState,
  removeProjectFromState,
  saveProjectLocalMeta,
  saveSearchLimits,
  saveWorkspaceState,
  setLlmByokKey,
  setSerpApiKey,
  validateSearchLimits,
  type ExecutionMode,
  type SearchLimits,
} from '@/lib/workspaceStore'

export type WorkspaceSettingsTab = 'general' | 'profile' | 'models' | 'quotas' | 'keys'

export interface WorkspaceCapacityInfo {
  role: string
  membersCount: number
  maxMembers: number
  docsCount: number
  maxDocs: number
  conversationsCount: number
  artifactsCount: number
  dailyLlmCalls?: number
  dailyUploads?: number
}

export interface WorkspaceSettingsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  tab: WorkspaceSettingsTab
  onTabChange: (tab: WorkspaceSettingsTab) => void
  theme: 'light' | 'dark'
  idToken: string | null
  projectId: string | null
  projectName: string
  projectDescription?: string
  projectMemory?: string
  projectMemoryEnabled?: boolean
  projectCapacity?: WorkspaceCapacityInfo | null
  usageSummary?: UsageSummaryRecord | null
  onUsageSummaryLoaded?: (summary: UsageSummaryRecord) => void
  executionMode?: ExecutionMode
  onExecutionModeChange?: (mode: ExecutionMode) => void
  /** Optional Appearance section (rendered on Project Workspace; omitted on Discovery Canvas). */
  appearanceSection?: React.ReactNode
  onOpenManageAccess?: () => void
  onRenameProject?: (nextName: string) => Promise<void>
  onProjectDetailsSaved?: (details: {
    name: string
    description: string
    memory: string
    memory_enabled: boolean
  }) => void
  onDeletedProject: () => void
  onModelSetsUpdated?: (sets: ModelSetsResponse) => void
  onKeysAndLimitsSaved?: (info: {
    hasSerpKey: boolean
    hasByokKey: boolean
    limits: SearchLimits
  }) => void
  onError?: (message: string | null) => void
}

function formatCompactNumber(value: number): string {
  if (!Number.isFinite(value)) return '0'
  if (Math.abs(value) >= 1_000_000) {
    return `${(value / 1_000_000).toFixed(1)}M`
  }
  if (Math.abs(value) >= 10_000) {
    return `${(value / 1_000).toFixed(1)}k`
  }
  return value.toLocaleString()
}

function formatByteSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let val = bytes
  let idx = 0
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024
    idx += 1
  }
  return `${val >= 10 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`
}

function formatUsageWindowLabel(windowName: string): string {
  switch (windowName) {
    case 'daily':
      return 'Daily'
    case 'hourly':
      return 'Hourly'
    case 'monthly':
      return 'Monthly'
    case 'concurrent':
      return 'Active'
    case 'total':
      return 'All-time'
    default:
      return windowName
  }
}

export function WorkspaceSettingsDialog({
  open,
  onOpenChange,
  tab,
  onTabChange,
  theme,
  idToken,
  projectId,
  projectName,
  projectDescription,
  projectMemory,
  projectMemoryEnabled,
  projectCapacity,
  usageSummary: externalUsageSummary,
  onUsageSummaryLoaded,
  executionMode,
  onExecutionModeChange,
  appearanceSection,
  onOpenManageAccess,
  onRenameProject,
  onProjectDetailsSaved,
  onDeletedProject,
  onModelSetsUpdated,
  onKeysAndLimitsSaved,
  onError,
}: WorkspaceSettingsDialogProps): React.ReactElement {
  const [settingsNameDraft, setSettingsNameDraft] = useState(projectName)
  const [settingsDescDraft, setSettingsDescDraft] = useState(projectDescription ?? '')
  const [settingsMemoryDraft, setSettingsMemoryDraft] = useState(projectMemory ?? '')
  const [settingsMemoryEnabled, setSettingsMemoryEnabled] = useState(
    projectMemoryEnabled !== false,
  )
  const [savingGeneral, setSavingGeneral] = useState(false)
  const [generalSavedNote, setGeneralSavedNote] = useState<{
    kind: 'ok' | 'err'
    text: string
  } | null>(null)

  const [serpKeyDraft, setSerpKeyDraft] = useState(() => getSerpApiKey() || '')
  const [savedSerpKeyPresent, setSavedSerpKeyPresent] = useState(() => Boolean(getSerpApiKey()))
  const [llmByokKeyDraft, setLlmByokKeyDraft] = useState(() => getLlmByokKey() || '')
  const [searchLimitsDraft, setSearchLimitsDraft] = useState<SearchLimits>(() => loadSearchLimits())
  const [savingKeys, setSavingKeys] = useState(false)
  const [searchSettingsMessage, setSearchSettingsMessage] = useState<{
    kind: 'ok' | 'err'
    text: string
  } | null>(null)

  const [localUsageSummary, setLocalUsageSummary] = useState<UsageSummaryRecord | null>(
    externalUsageSummary ?? null,
  )
  const [deleteConfirmInput, setDeleteConfirmInput] = useState('')
  const [deletingProject, setDeletingProject] = useState(false)

  const usageSummary = externalUsageSummary ?? localUsageSummary
  const vertexSearchEnabled = Boolean(usageSummary?.web_search_status?.vertex_enabled)
  const openrouterSearchEnabled = Boolean(usageSummary?.web_search_status?.openrouter_enabled)
  const managedWebSearchEnabled = vertexSearchEnabled || openrouterSearchEnabled

  // Resolve capacity from explicit prop or cached workspaceStore project record
  const resolvedCapacity: WorkspaceCapacityInfo | null = (() => {
    if (projectCapacity) return projectCapacity
    if (!projectId) return null
    const cached = loadWorkspaceState()
    const match = cached.projects.find((p) => p.project_uuid === projectId)
    if (!match) return null
    return {
      role: match.role,
      membersCount:
        (match.member_count ?? 1) +
        (match.pending_invite_count ?? match.invites?.length ?? 0),
      maxMembers: match.max_members,
      docsCount: cached.documents.filter((d) => d.project_uuid === projectId).length,
      maxDocs: match.max_docs,
      conversationsCount: cached.conversations.filter((c) => c.project_uuid === projectId).length,
      artifactsCount: 0,
      dailyLlmCalls: match.daily_llm_calls,
      dailyUploads: match.daily_uploads,
    }
  })()

  useEffect(() => {
    if (!open) return
    const cachedStore = projectId ? loadWorkspaceState() : null
    const cachedProject = cachedStore?.projects.find((p) => p.project_uuid === projectId)

    setSettingsNameDraft(projectName)
    setSettingsDescDraft(projectDescription ?? cachedProject?.description ?? '')
    setSettingsMemoryDraft(projectMemory ?? cachedProject?.memory ?? '')
    setSettingsMemoryEnabled(
      projectMemoryEnabled !== undefined
        ? projectMemoryEnabled
        : cachedProject?.memory_enabled !== false,
    )
    setGeneralSavedNote(null)

    const activeSerp = getSerpApiKey() || ''
    setSerpKeyDraft(activeSerp)
    setSavedSerpKeyPresent(Boolean(activeSerp))
    setLlmByokKeyDraft(getLlmByokKey() || '')
    setSearchLimitsDraft(loadSearchLimits())
    setSearchSettingsMessage(null)
    setDeleteConfirmInput('')

    if (!idToken) return
    let cancelled = false
    void fetchUsageSummaryApi(idToken)
      .then((summary) => {
        if (cancelled) return
        setLocalUsageSummary(summary)
        onUsageSummaryLoaded?.(summary)
        if (summary.search_limits) {
          saveSearchLimits(summary.search_limits)
          setSearchLimitsDraft(summary.search_limits)
        }
      })
      .catch(() => {
        // Non-blocking when opening Settings
      })
    return () => {
      cancelled = true
    }
  }, [
    idToken,
    onUsageSummaryLoaded,
    open,
    projectDescription,
    projectId,
    projectMemory,
    projectMemoryEnabled,
    projectName,
  ])

  const handleOpenChange = (nextOpen: boolean): void => {
    if (!nextOpen) {
      onTabChange('general')
    }
    onOpenChange(nextOpen)
  }

  const handleSaveGeneralAndMemory = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    if (!projectId) return
    const cleanName = settingsNameDraft.trim()
    if (!cleanName) return
    const cleanDesc = settingsDescDraft.trim()
    if (cleanDesc.length > 2000) {
      const msg = 'Project description must be at most 2,000 characters.'
      setGeneralSavedNote({ kind: 'err', text: msg })
      onError?.(msg)
      return
    }
    const cleanMemory = settingsMemoryDraft.trim()

    setSavingGeneral(true)
    setGeneralSavedNote(null)
    onError?.(null)
    try {
      if (!idToken) {
        throw new Error('Authentication required to update project details.')
      }
      if (cleanName !== projectName) {
        if (onRenameProject) {
          await onRenameProject(cleanName)
        } else {
          await updateProjectApi(idToken, projectId, cleanName)
        }
      }
      const initialDesc = (projectDescription ?? '').trim()
      if (cleanDesc !== initialDesc) {
        await updateProjectDescriptionApi(idToken, projectId, cleanDesc || null)
      }
      saveProjectLocalMeta(projectId, {
        description: cleanDesc,
        memory: cleanMemory,
        memory_enabled: settingsMemoryEnabled,
      })

      onProjectDetailsSaved?.({
        name: cleanName,
        description: cleanDesc,
        memory: cleanMemory,
        memory_enabled: settingsMemoryEnabled,
      })
      setGeneralSavedNote({ kind: 'ok', text: 'Project details and description saved.' })
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to save project settings.'
      setGeneralSavedNote({ kind: 'err', text: msg })
      onError?.(msg)
    } finally {
      setSavingGeneral(false)
    }
  }

  const handleSaveSearchAndApiSettings = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    const validationErr = validateSearchLimits(searchLimitsDraft)
    if (validationErr) {
      setSearchSettingsMessage({ kind: 'err', text: validationErr })
      return
    }
    setSavingKeys(true)
    setSearchSettingsMessage(null)
    try {
      if (!idToken) {
        throw new Error('Authentication required to save search limits.')
      }
      const cleanSerp = serpKeyDraft.trim()
      const cleanByok = llmByokKeyDraft.trim()
      setSerpApiKey(cleanSerp || null)
      setSavedSerpKeyPresent(Boolean(cleanSerp))
      setSerpKeyDraft(cleanSerp)
      setLlmByokKey(cleanByok || null)
      setLlmByokKeyDraft(cleanByok)
      if (cleanByok && onExecutionModeChange) {
        onExecutionModeChange('byok')
      }
      const savedLimits = await updateSearchLimitsApi(idToken, {
        serp_per_hour: searchLimitsDraft.serp_per_hour,
        serp_per_day: searchLimitsDraft.serp_per_day,
        serp_per_month: searchLimitsDraft.serp_per_month,
      })
      saveSearchLimits(savedLimits)
      setSearchLimitsDraft(savedLimits)
      onKeysAndLimitsSaved?.({
        hasSerpKey: Boolean(cleanSerp),
        hasByokKey: Boolean(cleanByok),
        limits: savedLimits,
      })
      setSearchSettingsMessage({
        kind: 'ok',
        text: cleanSerp
          ? `SerpApi key saved locally (${API_KEY_TTL_DAYS}-day browser TTL) and rate limits synced to backend.`
          : 'Search rate limits synced to backend; no personal SerpApi key saved.',
      })
    } catch (err) {
      setSearchSettingsMessage({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to save search limits.',
      })
    } finally {
      setSavingKeys(false)
    }
  }

  const isDeleteConfirmMatch = Boolean(
    projectId &&
      projectName &&
      (deleteConfirmInput.trim() === projectName ||
        deleteConfirmInput.trim() === `"${projectName}"`),
  )

  const handleDeleteProjectWorkspace = async (): Promise<void> => {
    if (!projectId || !isDeleteConfirmMatch) return
    setDeletingProject(true)
    onError?.(null)
    try {
      if (!idToken) {
        throw new Error('Authentication required to delete project workspace.')
      }
      await deleteProjectApi(idToken, projectId)
      const current = loadWorkspaceState()
      const nextState = removeProjectFromState(current, projectId)
      saveWorkspaceState(nextState)
      onOpenChange(false)
      onDeletedProject()
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to delete project workspace.'
      setGeneralSavedNote({ kind: 'err', text: msg })
      onError?.(msg)
    } finally {
      setDeletingProject(false)
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent
        data-workspace-theme={theme}
        className="max-h-[90dvh] w-[calc(100vw-1.5rem)] overflow-y-auto border-border bg-card font-sans text-foreground sm:max-w-2xl"
      >
        <DialogHeader className="gap-1.5">
          <DialogTitle className="text-xl font-semibold tracking-tight text-foreground">
            Workspace Settings
          </DialogTitle>
          <DialogDescription className="text-sm leading-relaxed text-foreground/80">
            {appearanceSection
              ? 'Manage workspace details, sharing, appearance, live usage quotas, and API keys.'
              : 'Manage workspace details, sharing, live usage quotas, model tiers, and API keys.'}
          </DialogDescription>
        </DialogHeader>

        <Tabs
          value={tab}
          onValueChange={(val) => onTabChange(val as WorkspaceSettingsTab)}
          className="w-full"
        >
          <TabsList className="flex h-auto w-full flex-wrap gap-1 bg-muted/60 p-1 sm:grid sm:grid-cols-5">
            <TabsTrigger
              value="general"
              data-testid="kc-settings-tab-general"
              className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
            >
              General
            </TabsTrigger>
            <TabsTrigger
              value="profile"
              data-testid="kc-settings-tab-profile"
              className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
            >
              Profile
            </TabsTrigger>
            <TabsTrigger
              value="models"
              data-testid="kc-settings-tab-models"
              className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
            >
              Model Tiers
            </TabsTrigger>
            <TabsTrigger
              value="quotas"
              data-testid="kc-settings-tab-quotas"
              className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
            >
              Quotas
            </TabsTrigger>
            <TabsTrigger
              value="keys"
              data-testid="kc-settings-tab-keys"
              className="flex-1 text-xs font-medium text-foreground/75 data-[state=active]:bg-card data-[state=active]:text-foreground sm:text-sm"
            >
              Search &amp; Keys
            </TabsTrigger>
          </TabsList>

          {/* TAB 1: General (Details, Sharing, Optional Appearance, Delete Workspace) */}
          <TabsContent value="general" className="mt-5 flex flex-col gap-6">
            {projectId ? (
              <form
                onSubmit={(e) => void handleSaveGeneralAndMemory(e)}
                className="flex flex-col gap-4"
              >
                <FieldGroup className="gap-4">
                  <Field className="gap-1.5">
                    <FieldLabel
                      htmlFor="settings-project-name"
                      className="text-sm font-medium text-foreground"
                    >
                      Workspace Name
                    </FieldLabel>
                    <Input
                      id="settings-project-name"
                      required
                      value={settingsNameDraft}
                      onChange={(e) => {
                        setSettingsNameDraft(e.target.value)
                        setGeneralSavedNote(null)
                      }}
                      className="text-sm text-foreground"
                    />
                  </Field>

                  <Field className="gap-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <FieldLabel
                        htmlFor="settings-project-desc"
                        className="text-sm font-medium text-foreground"
                      >
                        Project Description
                      </FieldLabel>
                      <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                        {settingsDescDraft.length.toLocaleString()}/2,000
                      </span>
                    </div>
                    <Textarea
                      id="settings-project-desc"
                      data-testid="kc-settings-project-desc"
                      rows={3}
                      maxLength={2000}
                      placeholder="Describe this project's domain, goals, or scope (injected into agent context)..."
                      value={settingsDescDraft}
                      onChange={(e) => {
                        setSettingsDescDraft(e.target.value)
                        setGeneralSavedNote(null)
                      }}
                      className="text-sm text-foreground"
                    />
                  </Field>

                  <Field className="gap-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <FieldLabel
                        htmlFor="settings-project-memory"
                        className="text-sm font-medium text-foreground"
                      >
                        Workspace Notes
                      </FieldLabel>
                      <div className="flex items-center gap-2">
                        <Checkbox
                          id="settings-memory-enabled"
                          checked={settingsMemoryEnabled}
                          onCheckedChange={(checked) => {
                            setSettingsMemoryEnabled(checked === true)
                            setGeneralSavedNote(null)
                          }}
                        />
                        <FieldLabel
                          htmlFor="settings-memory-enabled"
                          className="cursor-pointer text-xs font-medium text-foreground/80"
                        >
                          Enabled
                        </FieldLabel>
                      </div>
                    </div>
                    <Textarea
                      id="settings-project-memory"
                      rows={3}
                      disabled={!settingsMemoryEnabled}
                      placeholder="Standing notes, domain terminology, or conventions for this workspace..."
                      value={settingsMemoryDraft}
                      onChange={(e) => {
                        setSettingsMemoryDraft(e.target.value)
                        setGeneralSavedNote(null)
                      }}
                      className="text-sm text-foreground"
                    />
                  </Field>
                </FieldGroup>

                <div className="flex flex-wrap items-center justify-between gap-3">
                  {generalSavedNote ? (
                    <p
                      className={cn(
                        'text-sm font-medium',
                        generalSavedNote.kind === 'err' ? 'text-destructive' : 'text-primary',
                      )}
                    >
                      {generalSavedNote.text}
                    </p>
                  ) : (
                    <span />
                  )}
                  <Button
                    type="submit"
                    size="sm"
                    disabled={
                      savingGeneral ||
                      !settingsNameDraft.trim() ||
                      resolvedCapacity?.role === 'view'
                    }
                    className="text-sm font-medium"
                  >
                    {resolvedCapacity?.role === 'view'
                      ? 'Read-Only (Viewer)'
                      : savingGeneral
                        ? 'Saving…'
                        : 'Save Changes'}
                  </Button>
                </div>
              </form>
            ) : (
              <p className="text-sm text-muted-foreground">
                Start a project first to customize workspace details, sharing, and notes.
              </p>
            )}

            {/* Section 2: Sharing */}
            {projectId && (
              <div className="flex flex-col gap-3 border-t border-border pt-5">
                <div className="flex flex-col gap-0.5">
                  <h3 className="text-sm font-semibold text-foreground">Sharing</h3>
                  <p className="text-[13px] leading-relaxed text-foreground/75">
                    {resolvedCapacity
                      ? `Share this workspace link or invite collaborators (${resolvedCapacity.membersCount} of ${resolvedCapacity.maxMembers} seats used).`
                      : 'Share this workspace link with collaborators.'}
                  </p>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/25 px-3.5 py-3">
                  <div className="flex items-center gap-2.5">
                    <Share2Icon className="size-4 shrink-0 text-primary" />
                    <span className="text-sm font-medium text-foreground">
                      Workspace link &amp; collaborators
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <CopyButton
                      value={
                        typeof window !== 'undefined'
                          ? `${window.location.origin}/projects/${projectId}`
                          : `/projects/${projectId}`
                      }
                      label="Copy share link"
                      copiedLabel="Link copied"
                      showLabel
                    />
                    {onOpenManageAccess && (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => {
                          onOpenChange(false)
                          onOpenManageAccess()
                        }}
                        className="text-xs font-medium"
                      >
                        <UsersIcon data-icon="inline-start" />
                        Manage Access
                      </Button>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* Section 3: Optional Appearance (Project Workspace only) */}
            {appearanceSection}

            {/* Section 4: Delete Workspace (Owner-only) */}
            {projectId && idToken && (!resolvedCapacity || resolvedCapacity.role === 'owner') && (
              <div className="flex flex-col gap-3.5 border-t border-border pt-5">
                <div className="flex flex-col gap-4 rounded-xl border border-destructive/45 bg-destructive/8 p-4">
                  <div className="flex flex-col gap-1">
                    <h3 className="text-sm font-semibold text-destructive">Delete Workspace</h3>
                    <p className="text-[13px] leading-relaxed text-foreground/80">
                      Deleting{' '}
                      <strong className="font-semibold text-foreground">
                        &quot;{projectName}&quot;
                      </strong>{' '}
                      permanently removes its uploaded documents, indexed passages, knowledge graph
                      entities, boards, and conversation history.
                    </p>
                  </div>

                  <Field className="gap-1.5">
                    <FieldLabel
                      htmlFor="delete-project-confirm-input"
                      className="text-sm font-medium text-foreground"
                    >
                      Type{' '}
                      <span className="font-semibold text-foreground">
                        &quot;{projectName}&quot;
                      </span>{' '}
                      to confirm deletion
                    </FieldLabel>
                    <Input
                      id="delete-project-confirm-input"
                      type="text"
                      placeholder={projectName}
                      value={deleteConfirmInput}
                      onChange={(e) => setDeleteConfirmInput(e.target.value)}
                      className="text-sm text-foreground placeholder:text-foreground/45"
                    />
                  </Field>

                  <div className="flex justify-end">
                    <Button
                      type="button"
                      variant="destructive"
                      size="sm"
                      disabled={!isDeleteConfirmMatch || deletingProject}
                      onClick={() => void handleDeleteProjectWorkspace()}
                      className="text-sm font-medium"
                    >
                      <Trash2Icon data-icon="inline-start" />
                      {deletingProject ? 'Deleting…' : 'Delete Workspace'}
                    </Button>
                  </div>
                </div>
              </div>
            )}
          </TabsContent>

          {/* TAB 2: User Profile */}
          <TabsContent value="profile" className="mt-5">
            <UserProfileSettings theme={theme} idToken={idToken} active={open && tab === 'profile'} />
          </TabsContent>

          {/* TAB 3: Deep Research Model Tiers */}
          <TabsContent value="models" className="mt-5">
            <ModelTiersSettings
              theme={theme}
              idToken={idToken}
              active={open && tab === 'models'}
              onModelSetsUpdated={onModelSetsUpdated}
            />
          </TabsContent>

          {/* TAB 4: Live Usage & Quotas */}
          <TabsContent value="quotas" className="mt-5 flex flex-col gap-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-col gap-0.5">
                <h3 className="text-base font-semibold tracking-tight text-foreground">
                  Your Usage &amp; Limits
                </h3>
                <p className="text-[13px] text-foreground/75">
                  Live tracked consumption across AI queries, tokens, search, research, and storage.
                </p>
              </div>
              <Badge
                variant="secondary"
                className="px-2.5 py-1 text-xs font-medium text-foreground"
              >
                {usageSummary?.day ? `UTC ${usageSummary.day}` : 'Daily UTC Reset'}
              </Badge>
            </div>

            {/* Key Totals Overview Grid */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                <span className="text-xs font-medium text-foreground/75">LLM Calls Today</span>
                <span className="text-lg font-semibold tabular-nums text-foreground">
                  {(usageSummary?.daily_used.llm_call ?? 0).toLocaleString()}
                  <span className="text-xs font-normal text-foreground/65">
                    {' '}
                    /{' '}
                    {(
                      usageSummary?.daily_limits.llm_call ??
                      resolvedCapacity?.dailyLlmCalls ??
                      50
                    ).toLocaleString()}
                  </span>
                </span>
                <span className="text-xs text-foreground/65 tabular-nums">
                  Total:{' '}
                  {formatCompactNumber(
                    usageSummary?.totals?.llm_calls ?? usageSummary?.daily_used.llm_call ?? 0,
                  )}
                </span>
              </div>

              <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                <span className="text-xs font-medium text-foreground/75">LLM Tokens</span>
                <span className="text-lg font-semibold tabular-nums text-foreground">
                  {formatCompactNumber(
                    usageSummary?.totals?.llm_total_tokens ??
                      usageSummary?.daily_used.llm_total_tokens ??
                      0,
                  )}
                </span>
                <span className="text-xs text-foreground/65 tabular-nums">
                  Today: {formatCompactNumber(usageSummary?.daily_used.llm_total_tokens ?? 0)}
                </span>
              </div>

              <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                <span className="text-xs font-medium text-foreground/75">Web Searches</span>
                <span className="text-lg font-semibold tabular-nums text-foreground">
                  {(
                    (usageSummary?.daily_used.web_search ?? 0) +
                    (usageSummary?.daily_used.serp_search ?? 0)
                  ).toLocaleString()}
                  <span className="text-xs font-normal text-foreground/65">
                    {' '}
                    /{' '}
                    {(() => {
                      const managedLimit =
                        usageSummary?.daily_limits.web_search ?? MANAGED_SEARCHES_PER_USER_PER_DAY
                      const serpLimit =
                        usageSummary?.daily_limits.serp_search !== undefined
                          ? usageSummary.daily_limits.serp_search
                          : searchLimitsDraft.serp_per_day
                      return serpLimit === null
                        ? 'Unlimited'
                        : (managedLimit + serpLimit).toLocaleString()
                    })()}
                  </span>
                </span>
                <span className="text-xs text-foreground/65 tabular-nums">
                  Total:{' '}
                  {formatCompactNumber(
                    (usageSummary?.totals?.web_searches ?? 0) +
                      (usageSummary?.totals?.serp_searches ?? 0),
                  )}
                </span>
              </div>

              {(() => {
                const drRes = usageSummary?.resources?.find((r) => r.key === 'deep_research')
                const monthlyUsed = drRes?.used ?? 0
                const monthlyLimit = drRes?.limit ?? 1
                const drWindowLabel = formatUsageWindowLabel(drRes?.window ?? 'monthly')
                return (
                  <div
                    data-testid="kc-usage-deep-research-card"
                    className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-xs font-medium text-foreground/75">Deep Research</span>
                      <span className="rounded border border-border bg-card px-1 py-0.5 text-[10px] font-medium text-foreground/70">
                        {drWindowLabel}
                      </span>
                    </div>
                    <span className="text-lg font-semibold tabular-nums text-foreground">
                      {monthlyUsed.toLocaleString()}
                      <span className="text-xs font-normal text-foreground/65">
                        {' '}
                        / {monthlyLimit.toLocaleString()}
                      </span>
                    </span>
                    <span className="text-xs text-foreground/65 tabular-nums">
                      Active: {drRes?.active_used ?? usageSummary?.totals?.active_research_runs ?? 0}{' '}
                      · Total:{' '}
                      {drRes?.total_used ?? usageSummary?.totals?.deep_research_runs ?? 0}
                    </span>
                  </div>
                )
              })()}
            </div>

            {/* Detailed Per-Resource Tracked Usage & Limits */}
            <div className="flex flex-col gap-3 rounded-xl border border-border bg-muted/20 p-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold text-foreground">
                  Account Usage Breakdown
                </span>
                <span className="text-xs font-medium text-foreground/70">
                  Actual usage vs. limit
                </span>
              </div>

              {usageSummary?.resources && usageSummary.resources.length > 0 ? (
                <div className="flex flex-col gap-3.5">
                  {usageSummary.resources.map((res) => {
                    const isBytes = res.unit === 'bytes'
                    const usedText = isBytes
                      ? formatByteSize(res.used)
                      : res.used.toLocaleString()
                    const limitText =
                      res.limit !== null && res.limit !== undefined
                        ? isBytes
                          ? formatByteSize(res.limit)
                          : res.limit.toLocaleString()
                        : null
                    const pct =
                      res.limit && res.limit > 0
                        ? Math.min(100, Math.round((res.used / res.limit) * 100))
                        : null
                    const secondaryBits: string[] = []
                    if (res.total_used !== undefined && res.window !== 'total') {
                      secondaryBits.push(
                        `All-time: ${isBytes ? formatByteSize(res.total_used) : res.total_used.toLocaleString()}`,
                      )
                    }
                    if (
                      res.input_used !== undefined &&
                      res.output_used !== undefined &&
                      (res.input_used > 0 || res.output_used > 0)
                    ) {
                      secondaryBits.push(
                        `In ${formatCompactNumber(res.input_used)} · Out ${formatCompactNumber(res.output_used)}`,
                      )
                    } else if (
                      res.total_input_used !== undefined &&
                      res.total_output_used !== undefined &&
                      (res.total_input_used > 0 || res.total_output_used > 0)
                    ) {
                      secondaryBits.push(
                        `In ${formatCompactNumber(res.total_input_used)} · Out ${formatCompactNumber(res.total_output_used)}`,
                      )
                    }
                    if (res.active_used !== undefined && res.active_used > 0) {
                      secondaryBits.push(`Active now: ${res.active_used.toLocaleString()}`)
                    }
                    if (res.today_used !== undefined && res.window === 'total') {
                      secondaryBits.push(`Today: ${res.today_used.toLocaleString()}`)
                    }
                    if (res.max_file_bytes) {
                      secondaryBits.push(`Max ${formatByteSize(res.max_file_bytes)}/file`)
                    }
                    if (res.max_per_conversation) {
                      secondaryBits.push(`Max ${res.max_per_conversation}/chat`)
                    }

                    return (
                      <div key={res.key} className="flex flex-col gap-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="text-[13px] font-medium text-foreground">
                              {res.label}
                            </span>
                            <span className="rounded-md border border-border bg-card px-1.5 py-0.5 text-[11px] font-medium text-foreground/75">
                              {formatUsageWindowLabel(res.window)}
                            </span>
                          </div>
                          <span className="text-[13px] font-semibold tabular-nums text-foreground">
                            {usedText}
                            {limitText !== null ? (
                              <span className="font-normal text-foreground/70">
                                {' '}
                                / {limitText}
                                {!isBytes && res.unit ? ` ${res.unit}` : ''}
                              </span>
                            ) : !isBytes && res.unit ? (
                              <span className="font-normal text-foreground/70"> {res.unit}</span>
                            ) : null}
                          </span>
                        </div>
                        {pct !== null && <Progress value={pct} />}
                        {secondaryBits.length > 0 && (
                          <span className="text-xs text-foreground/65 tabular-nums">
                            {secondaryBits.join(' · ')}
                          </span>
                        )}
                      </div>
                    )
                  })}
                </div>
              ) : (
                <div className="flex flex-col gap-3.5">
                  {[
                    {
                      label: 'Daily AI Queries',
                      used: usageSummary?.daily_used.llm_call ?? 0,
                      limit:
                        usageSummary?.daily_limits.llm_call ??
                        resolvedCapacity?.dailyLlmCalls ??
                        50,
                      unit: 'calls',
                    },
                    {
                      label: 'Daily Document Uploads',
                      used: usageSummary?.daily_used.doc_upload ?? 0,
                      limit:
                        usageSummary?.daily_limits.doc_upload ??
                        resolvedCapacity?.dailyUploads ??
                        10,
                      unit: 'uploads',
                    },
                    {
                      label: 'Managed Web Searches',
                      used: usageSummary?.daily_used.web_search ?? 0,
                      limit:
                        usageSummary?.daily_limits.web_search ?? MANAGED_SEARCHES_PER_USER_PER_DAY,
                      unit: 'searches',
                    },
                    {
                      label: 'SerpApi Searches (Daily)',
                      used: usageSummary?.daily_used.serp_search ?? 0,
                      limit:
                        usageSummary?.daily_limits.serp_search !== undefined
                          ? usageSummary.daily_limits.serp_search
                          : searchLimitsDraft.serp_per_day,
                      unit: 'searches',
                    },
                    {
                      label: 'Deep Research Runs (Monthly)',
                      used: 0,
                      limit: 1,
                      unit: 'runs',
                    },
                  ].map((row) => (
                    <div key={row.label} className="flex flex-col gap-1.5">
                      <div className="flex items-center justify-between text-[13px]">
                        <span className="font-medium text-foreground">{row.label}</span>
                        <span className="font-semibold tabular-nums text-foreground">
                          {row.used.toLocaleString()}{' '}
                          <span className="font-normal text-foreground/70">
                            {row.limit === null
                              ? `/ Unlimited ${row.unit}`
                              : `/ ${row.limit.toLocaleString()} ${row.unit}`}
                          </span>
                        </span>
                      </div>
                      {row.limit !== null && (
                        <Progress
                          value={Math.min(
                            100,
                            Math.round((row.used / Math.max(1, row.limit)) * 100),
                          )}
                        />
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Current Workspace Capacity */}
            {resolvedCapacity && (
              <div className="flex flex-col gap-3 rounded-xl border border-border bg-muted/20 p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-foreground">This Workspace</span>
                  <Badge
                    variant="secondary"
                    className="px-2 py-0.5 text-xs font-medium capitalize text-foreground"
                  >
                    {resolvedCapacity.role}
                  </Badge>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-[13px]">
                      <span className="font-medium text-foreground/85">Team Members</span>
                      <span className="font-semibold tabular-nums text-foreground">
                        {resolvedCapacity.membersCount} / {resolvedCapacity.maxMembers}
                      </span>
                    </div>
                    <Progress
                      value={Math.min(
                        100,
                        Math.round(
                          (resolvedCapacity.membersCount /
                            Math.max(1, resolvedCapacity.maxMembers)) *
                            100,
                        ),
                      )}
                    />
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-[13px]">
                      <span className="font-medium text-foreground/85">Workspace Documents</span>
                      <span className="font-semibold tabular-nums text-foreground">
                        {resolvedCapacity.docsCount} / {resolvedCapacity.maxDocs}
                      </span>
                    </div>
                    <Progress
                      value={Math.min(
                        100,
                        Math.round(
                          (resolvedCapacity.docsCount / Math.max(1, resolvedCapacity.maxDocs)) *
                            100,
                        ),
                      )}
                    />
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-4 border-t border-border/70 pt-2.5 text-xs font-medium text-foreground/75 tabular-nums">
                  <span>{resolvedCapacity.conversationsCount} conversations</span>
                  <span>{resolvedCapacity.artifactsCount} artifacts saved</span>
                  {usageSummary?.totals?.storage_bytes !== undefined && (
                    <span>{formatByteSize(usageSummary.totals.storage_bytes)} total uploaded</span>
                  )}
                </div>
              </div>
            )}

            <div className="flex flex-col gap-2 rounded-xl border border-border bg-muted/20 p-4 text-[13px] leading-relaxed text-foreground/80">
              <span className="text-sm font-semibold text-foreground">Quota Rules</span>
              <ul className="flex list-disc flex-col gap-1.5 pl-4">
                <li>
                  Metered actions check your personal allowance first, then workspace limits.
                </li>
                <li>
                  {savedSerpKeyPresent
                    ? 'Your personal SerpApi key saved locally in this browser powers Web Search, Discovery Canvas research, and Deep Research.'
                    : managedWebSearchEnabled
                      ? `Managed web search (${openrouterSearchEnabled ? 'OpenRouter built-in' : 'Vertex grounded'}) includes up to ${MANAGED_SEARCHES_PER_USER_PER_DAY} searches per user per day. Add a personal SerpApi key in Search & Keys to use your own quota.`
                      : 'Add a personal SerpApi key — or switch to BYOK with an OpenRouter key (with credits) — in Search & Keys to enable live Web Search.'}
                </li>
                <li>
                  Deep Research managed quota is{' '}
                  <strong className="font-semibold text-foreground">1 run per month</strong>,
                  consumed when you approve a plan and refunded automatically if a run fails before
                  producing a report.
                </li>
                <li>
                  Switch to <strong className="font-semibold text-foreground">BYOK</strong> with
                  your own API key for unlimited interactive chat and BYOK Deep Research runs.
                </li>
              </ul>
            </div>
          </TabsContent>

          {/* TAB 5: Web Search (SerpApi) & BYOK LLM Keys */}
          <TabsContent value="keys" className="mt-5">
            <form
              onSubmit={(e) => void handleSaveSearchAndApiSettings(e)}
              className="flex flex-col gap-5"
            >
              <FieldGroup className="gap-4">
                {executionMode && onExecutionModeChange && (
                  <Field className="gap-1.5">
                    <FieldLabel className="text-sm font-medium text-foreground">
                      Execution Mode
                    </FieldLabel>
                    <ToggleGroup
                      type="single"
                      variant="outline"
                      size="sm"
                      spacing={0}
                      value={executionMode}
                      onValueChange={(val) => {
                        if (val === 'managed' || val === 'byok') {
                          onExecutionModeChange(val)
                        }
                      }}
                    >
                      <ToggleGroupItem value="managed">Managed (Free Tier)</ToggleGroupItem>
                      <ToggleGroupItem value="byok">BYOK (Your API Key)</ToggleGroupItem>
                    </ToggleGroup>
                    <FieldDescription className="text-xs leading-relaxed text-foreground/75">
                      BYOK routes LLM turns through your personal API key below instead of managed
                      quota.
                    </FieldDescription>
                  </Field>
                )}

                <Field className="gap-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <FieldLabel
                      htmlFor="settings-serp-key"
                      className="text-sm font-medium text-foreground"
                    >
                      SerpApi Web Search Key
                    </FieldLabel>
                    <Badge
                      variant={
                        serpKeyDraft.trim() !== (getSerpApiKey() || '')
                          ? 'secondary'
                          : savedSerpKeyPresent
                            ? 'default'
                            : 'outline'
                      }
                      className="px-2 py-0.5 text-xs font-medium"
                    >
                      {serpKeyDraft.trim() !== (getSerpApiKey() || '')
                        ? 'Unsaved (click Save)'
                        : savedSerpKeyPresent
                          ? `Saved (${API_KEY_TTL_DAYS}d Local)`
                          : 'Not Set'}
                    </Badge>
                  </div>
                  <PasswordInput
                    id="settings-serp-key"
                    autoComplete="off"
                    showLabel="Show SerpApi key"
                    hideLabel="Hide SerpApi key"
                    placeholder="Paste your SerpApi key..."
                    value={serpKeyDraft}
                    onChange={(e) => {
                      setSerpKeyDraft(e.target.value)
                      setSearchSettingsMessage(null)
                    }}
                  />
                  <FieldDescription className="text-xs leading-relaxed text-foreground/75">
                    Used in both Managed and BYOK modes for Web Search, Discovery Canvas research,
                    and Deep Research. Saved locally in this browser for {API_KEY_TTL_DAYS} days,
                    never stored in our server database.
                  </FieldDescription>
                </Field>

                <Field className="gap-2">
                  <div className="flex items-center justify-between gap-2">
                    <FieldLabel className="text-sm font-medium text-foreground">
                      SerpApi Rate Limits (Optional)
                    </FieldLabel>
                    <button
                      type="button"
                      onClick={() => {
                        setSearchLimitsDraft({
                          serp_per_hour: null,
                          serp_per_day: null,
                          serp_per_month: null,
                        })
                        setSearchSettingsMessage(null)
                      }}
                      className="text-xs font-medium text-foreground/70 underline-offset-2 hover:text-foreground hover:underline"
                    >
                      Uncap all
                    </button>
                  </div>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <div className="flex flex-col gap-1.5">
                      <FieldLabel
                        htmlFor="serp-limit-hour"
                        className="text-xs font-medium text-foreground/80"
                      >
                        Per Hour
                      </FieldLabel>
                      <Input
                        id="serp-limit-hour"
                        type="number"
                        min={0}
                        placeholder="Unlimited"
                        aria-invalid={searchSettingsMessage?.kind === 'err' ? 'true' : 'false'}
                        value={
                          searchLimitsDraft.serp_per_hour === null ||
                          Number.isNaN(searchLimitsDraft.serp_per_hour)
                            ? ''
                            : searchLimitsDraft.serp_per_hour
                        }
                        onChange={(e) => {
                          const raw = e.target.value.trim()
                          setSearchLimitsDraft((prev) => ({
                            ...prev,
                            serp_per_hour: raw === '' ? null : Number(raw),
                          }))
                          setSearchSettingsMessage(null)
                        }}
                        className="text-sm text-foreground"
                      />
                    </div>

                    <div className="flex flex-col gap-1.5">
                      <FieldLabel
                        htmlFor="serp-limit-day"
                        className="text-xs font-medium text-foreground/80"
                      >
                        Per Day
                      </FieldLabel>
                      <Input
                        id="serp-limit-day"
                        type="number"
                        min={0}
                        placeholder="Unlimited"
                        aria-invalid={searchSettingsMessage?.kind === 'err' ? 'true' : 'false'}
                        value={
                          searchLimitsDraft.serp_per_day === null ||
                          Number.isNaN(searchLimitsDraft.serp_per_day)
                            ? ''
                            : searchLimitsDraft.serp_per_day
                        }
                        onChange={(e) => {
                          const raw = e.target.value.trim()
                          setSearchLimitsDraft((prev) => ({
                            ...prev,
                            serp_per_day: raw === '' ? null : Number(raw),
                          }))
                          setSearchSettingsMessage(null)
                        }}
                        className="text-sm text-foreground"
                      />
                    </div>

                    <div className="flex flex-col gap-1.5">
                      <FieldLabel
                        htmlFor="serp-limit-month"
                        className="text-xs font-medium text-foreground/80"
                      >
                        Per Month
                      </FieldLabel>
                      <Input
                        id="serp-limit-month"
                        type="number"
                        min={0}
                        placeholder="Unlimited"
                        aria-invalid={searchSettingsMessage?.kind === 'err' ? 'true' : 'false'}
                        value={
                          searchLimitsDraft.serp_per_month === null ||
                          Number.isNaN(searchLimitsDraft.serp_per_month)
                            ? ''
                            : searchLimitsDraft.serp_per_month
                        }
                        onChange={(e) => {
                          const raw = e.target.value.trim()
                          setSearchLimitsDraft((prev) => ({
                            ...prev,
                            serp_per_month: raw === '' ? null : Number(raw),
                          }))
                          setSearchSettingsMessage(null)
                        }}
                        className="text-sm text-foreground"
                      />
                    </div>
                  </div>
                  <FieldDescription className="text-xs leading-relaxed text-foreground/75">
                    Set custom hourly, daily, or monthly search caps, or leave any box empty for
                    unlimited searches. Repeated queries are cached for 24 hours.
                  </FieldDescription>
                </Field>

                <Field className="gap-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <FieldLabel
                      htmlFor="settings-byok-key"
                      className="text-sm font-medium text-foreground"
                    >
                      Personal LLM API Key (BYOK)
                    </FieldLabel>
                    <Badge
                      variant="outline"
                      className="px-2 py-0.5 text-xs font-medium text-foreground/80"
                    >
                      {API_KEY_TTL_DAYS}d Local
                    </Badge>
                  </div>
                  <PasswordInput
                    id="settings-byok-key"
                    autoComplete="off"
                    showLabel="Show API key"
                    hideLabel="Hide API key"
                    placeholder="sk-or-... or AIza..."
                    value={llmByokKeyDraft}
                    onChange={(e) => {
                      setLlmByokKeyDraft(e.target.value)
                      setSearchSettingsMessage(null)
                    }}
                  />
                  <FieldDescription className="text-xs leading-relaxed text-foreground/75">
                    Saved locally in this browser for {API_KEY_TTL_DAYS} days (never stored in our
                    server database). Used whenever BYOK mode is active.
                  </FieldDescription>
                </Field>
              </FieldGroup>

              {searchSettingsMessage && (
                <p
                  className={cn(
                    'text-sm font-medium',
                    searchSettingsMessage.kind === 'ok' ? 'text-primary' : 'text-destructive',
                  )}
                >
                  {searchSettingsMessage.text}
                </p>
              )}

              <DialogFooter>
                <Button
                  type="submit"
                  size="sm"
                  disabled={savingKeys}
                  className="text-sm font-medium"
                >
                  {savingKeys ? 'Saving…' : 'Save Search & API Settings'}
                </Button>
              </DialogFooter>
            </form>
          </TabsContent>
        </Tabs>
      </DialogContent>
    </Dialog>
  )
}
