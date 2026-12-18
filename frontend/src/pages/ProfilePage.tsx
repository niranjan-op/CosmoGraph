import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import {
  ActivityIcon,
  ArrowUpRightIcon,
  CalendarIcon,
  CrownIcon,
  FolderKanbanIcon,
  KeyRoundIcon,
  LayoutGridIcon,
  LogOutIcon,
  MoonIcon,
  PaletteIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  SparklesIcon,
  SunIcon,
  Trash2Icon,
  UserIcon,
} from 'lucide-react'
import { BrandGlyph, PatternDotGrid } from '@/components/patterns/GraphPatterns'
import { ModelTiersSettings } from '@/components/settings/ModelTiersSettings'
import { UserProfileSettings } from '@/components/settings/UserProfileSettings'
import { ConfirmDialog } from '@/components/shared/ConfirmDialog'
import { PasswordInput } from '@/components/shared/PasswordInput'
import { InviteNotificationsPopover } from '@/components/sharing/InviteNotificationsPopover'
import { AuraBlob } from '@/components/ui/aura-blob'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Field, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Orb } from '@/components/ui/orb'
import { Progress } from '@/components/ui/progress'
import { Separator } from '@/components/ui/separator'
import {
  fetchAuthMeApi,
  fetchUsageSummaryApi,
  getEffectiveIdToken,
  leaveProjectApi,
  updateSearchLimitsApi,
  type AuthMeApiRecord,
  type UsageSummaryRecord,
  type UserProfile,
} from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn } from '@/lib/utils'
import {
  API_KEY_TTL_DAYS,
  getAgentOrbStyle,
  getAppTheme,
  getLlmByokKey,
  getSerpApiKey,
  loadWorkspaceState,
  runThemeViewTransition,
  saveWorkspaceState,
  setAgentOrbStyle,
  setAppTheme,
  setLlmByokKey,
  setSerpApiKey,
  subscribeAgentOrbStyle,
  subscribeApiKeys,
  subscribeAppTheme,
  syncProjectsWithBackend,
  type AgentOrbStyle,
  type MemberRole,
  type WorkspaceProject,
} from '@/lib/workspaceStore'

type ProfileSection = 'profile' | 'workspaces' | 'usage' | 'models' | 'appearance'

const SECTION_ITEMS: Array<{
  id: ProfileSection
  label: string
  description: string
  icon: React.ComponentType<{ className?: string }>
}> = [
  {
    id: 'profile',
    label: 'Profile & AI Context',
    description: 'Identity, profession, interests & expertise',
    icon: UserIcon,
  },
  {
    id: 'workspaces',
    label: 'Workspaces & Roles',
    description: 'Owned & shared projects and access roles',
    icon: FolderKanbanIcon,
  },
  {
    id: 'usage',
    label: 'Usage & Quotas',
    description: 'Daily limits, tokens, parsers & research',
    icon: ActivityIcon,
  },
  {
    id: 'models',
    label: 'AI Models & Keys',
    description: 'Model tiers, BYOK OpenRouter & SerpApi',
    icon: KeyRoundIcon,
  },
  {
    id: 'appearance',
    label: 'Appearance & Session',
    description: 'Theme, AI orb style & account session',
    icon: PaletteIcon,
  },
]

function formatCompact(n: number): string {
  if (!Number.isFinite(n)) return '0'
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}k`
  return n.toLocaleString()
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes >= 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${bytes} B`
}

function initialsFrom(nameOrEmail: string): string {
  const clean = (nameOrEmail || '').trim()
  if (!clean) return 'U'
  const parts = clean.split(/[\s@._-]+/).filter(Boolean)
  if (parts.length >= 2) return `${parts[0][0]}${parts[1][0]}`.toUpperCase()
  return clean.slice(0, 2).toUpperCase()
}

export function ProfilePage(): React.ReactElement {
  const { user, loading: authLoading, signOutWorkspace } = useAuth()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()

  const rawTab = searchParams.get('tab') as ProfileSection | null
  const activeSection: ProfileSection =
    rawTab && SECTION_ITEMS.some((s) => s.id === rawTab) ? rawTab : 'profile'

  const [theme, setTheme] = useState<'dark' | 'light'>(() => getAppTheme())
  const [orbStyle, setOrbStyle] = useState<AgentOrbStyle>(() => getAgentOrbStyle())
  const [account, setAccount] = useState<AuthMeApiRecord | null>(null)
  const [projects, setProjects] = useState<WorkspaceProject[]>(() => loadWorkspaceState().projects)
  const [usage, setUsage] = useState<UsageSummaryRecord | null>(null)
  const [loadingData, setLoadingData] = useState(false)
  const [roleFilter, setRoleFilter] = useState<'all' | MemberRole>('all')
  const [leaveTarget, setLeaveTarget] = useState<WorkspaceProject | null>(null)
  const [leavingProject, setLeavingProject] = useState(false)
  const [workspaceActionError, setWorkspaceActionError] = useState<string | null>(null)

  // Device-local BYOK + SerpApi keys & limits
  const [llmKeyDraft, setLlmKeyDraft] = useState(() => getLlmByokKey() || '')
  const [serpKeyDraft, setSerpKeyDraft] = useState(() => getSerpApiKey() || '')
  const [serpHourDraft, setSerpHourDraft] = useState('')
  const [serpDayDraft, setSerpDayDraft] = useState('')
  const [serpMonthDraft, setSerpMonthDraft] = useState('')
  const [savingKeys, setSavingKeys] = useState(false)
  const [keysNote, setKeysNote] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null)

  const idToken = user ? getEffectiveIdToken(user.idToken) : ''

  useEffect(() => {
    const unsubTheme = subscribeAppTheme(setTheme)
    const unsubOrb = subscribeAgentOrbStyle(setOrbStyle)
    const unsubKeys = subscribeApiKeys(() => {
      setLlmKeyDraft(getLlmByokKey() || '')
      setSerpKeyDraft(getSerpApiKey() || '')
    })
    return () => {
      unsubTheme()
      unsubOrb()
      unsubKeys()
    }
  }, [])

  const loadAccountData = useCallback(async () => {
    if (!idToken) return
    setLoadingData(true)
    try {
      const currentStore = loadWorkspaceState()
      const [meRes, usageRes, syncedProjects] = await Promise.all([
        fetchAuthMeApi(idToken).catch(() => null),
        fetchUsageSummaryApi(idToken).catch(() => null),
        syncProjectsWithBackend(user?.idToken, currentStore).catch(() => currentStore.projects),
      ])
      if (meRes) setAccount(meRes)
      if (usageRes) {
        setUsage(usageRes)
        setSerpHourDraft(
          usageRes.search_limits?.serp_per_hour != null
            ? String(usageRes.search_limits.serp_per_hour)
            : '',
        )
        setSerpDayDraft(
          usageRes.search_limits?.serp_per_day != null
            ? String(usageRes.search_limits.serp_per_day)
            : '',
        )
        setSerpMonthDraft(
          usageRes.search_limits?.serp_per_month != null
            ? String(usageRes.search_limits.serp_per_month)
            : '',
        )
      }
      setProjects(syncedProjects)
      saveWorkspaceState({ ...currentStore, projects: syncedProjects })
    } finally {
      setLoadingData(false)
    }
  }, [idToken, user?.idToken])

  useEffect(() => {
    if (!authLoading && !user) {
      navigate('/login?next=%2Fprofile', { replace: true })
      return
    }
    if (idToken) {
      void loadAccountData()
    }
  }, [authLoading, idToken, loadAccountData, navigate, user])

  const selectSection = (section: ProfileSection) => {
    setSearchParams(section === 'profile' ? {} : { tab: section }, { replace: true })
  }

  const toggleTheme = (e: React.MouseEvent<HTMLElement>) => {
    void runThemeViewTransition(e, () => {
      const next: 'dark' | 'light' = theme === 'dark' ? 'light' : 'dark'
      setTheme(next)
      setAppTheme(next)
    })
  }

  const handleSelectTheme = (next: 'dark' | 'light', e: React.MouseEvent<HTMLElement>) => {
    if (next === theme) return
    void runThemeViewTransition(e, () => {
      setTheme(next)
      setAppTheme(next)
    })
  }

  const handleSelectOrb = (style: AgentOrbStyle) => {
    setOrbStyle(style)
    setAgentOrbStyle(style)
  }

  const handleSaveKeysAndLimits = async (e: React.FormEvent) => {
    e.preventDefault()
    setSavingKeys(true)
    setKeysNote(null)
    try {
      setLlmByokKey(llmKeyDraft.trim() || null)
      setSerpApiKey(serpKeyDraft.trim() || null)

      const parseOptInt = (v: string): number | null => {
        const t = v.trim()
        if (!t) return null
        const parsed = Number.parseInt(t, 10)
        if (!Number.isFinite(parsed) || parsed < 0) {
          throw new Error('Search limits must be non-negative whole numbers.')
        }
        return parsed
      }

      if (idToken) {
        await updateSearchLimitsApi(idToken, {
          serp_per_hour: parseOptInt(serpHourDraft),
          serp_per_day: parseOptInt(serpDayDraft),
          serp_per_month: parseOptInt(serpMonthDraft),
        })
      }
      setKeysNote({
        kind: 'ok',
        text: `Keys saved locally on this device (${API_KEY_TTL_DAYS}-day expiry) and search limits synced.`,
      })
    } catch (err) {
      setKeysNote({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to save key settings.',
      })
    } finally {
      setSavingKeys(false)
    }
  }

  const handleClearLocalKeys = () => {
    setLlmByokKey(null)
    setSerpApiKey(null)
    setLlmKeyDraft('')
    setSerpKeyDraft('')
    setKeysNote({ kind: 'ok', text: 'Cleared OpenRouter BYOK and SerpApi keys from this browser.' })
  }

  const handleConfirmLeaveProject = async () => {
    if (!leaveTarget || !idToken) return
    setLeavingProject(true)
    setWorkspaceActionError(null)
    try {
      await leaveProjectApi(idToken, leaveTarget.project_uuid)
      const remaining = projects.filter((p) => p.project_uuid !== leaveTarget.project_uuid)
      setProjects(remaining)
      const cur = loadWorkspaceState()
      saveWorkspaceState({ ...cur, projects: remaining })
      setLeaveTarget(null)
    } catch (err) {
      setWorkspaceActionError(err instanceof Error ? err.message : 'Failed to leave workspace.')
    } finally {
      setLeavingProject(false)
    }
  }

  const roleCounts = useMemo(() => {
    let owner = 0
    let edit = 0
    let view = 0
    for (const p of projects) {
      if (p.role === 'owner') owner += 1
      else if (p.role === 'edit') edit += 1
      else view += 1
    }
    return { all: projects.length, owner, edit, view }
  }, [projects])

  const filteredProjects = useMemo(
    () => (roleFilter === 'all' ? projects : projects.filter((p) => p.role === roleFilter)),
    [projects, roleFilter],
  )

  const displayName =
    account?.display_name || user?.displayName || user?.email?.split('@')[0] || 'Account'
  const email = account?.email || user?.email || ''
  const planLabel = (account?.plan || 'free').toUpperCase()
  const memberSince = account?.created_at
    ? new Date(account.created_at).toLocaleDateString(undefined, {
        month: 'short',
        year: 'numeric',
      })
    : null

  const orbColors: [string, string, string] =
    theme === 'dark'
      ? ['#38bdf8', '#818cf8', '#0284c7']
      : ['#0284c7', '#6366f1', '#0369a1']

  return (
    <div
      data-workspace-theme={theme}
      className="relative min-h-dvh bg-background font-sans text-foreground"
    >
      <div className="pointer-events-none fixed inset-0 overflow-hidden opacity-25">
        <PatternDotGrid />
      </div>

      {/* Top Header */}
      <header className="sticky top-0 z-30 border-b border-border/80 bg-background/85 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <Link
              to="/"
              aria-label="CosmoGraph Home"
              className="flex shrink-0 items-center gap-2 text-[15px] font-semibold tracking-tight text-foreground transition-opacity hover:opacity-90"
            >
              <BrandGlyph size={24} />
              <span className="hidden sm:inline">CosmoGraph</span>
            </Link>
            <Separator orientation="vertical" className="hidden h-5 bg-border sm:block" />
            <div className="inline-flex items-center gap-0.5 rounded-lg border border-border/80 bg-muted/60 p-0.5">
              <Link
                to="/projects"
                className="inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground"
              >
                <FolderKanbanIcon className="size-3.5" />
                <span>Workspaces</span>
              </Link>
              <Link
                to="/boards"
                className="inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground"
              >
                <LayoutGridIcon className="size-3.5 text-cyan-500" />
                <span>Boards</span>
              </Link>
              <span
                aria-current="page"
                className="inline-flex h-7 items-center gap-1.5 rounded-md bg-background px-2.5 text-xs font-medium text-foreground shadow-2xs ring-1 ring-border/70"
              >
                <UserIcon className="size-3.5 text-primary" />
                <span>Profile</span>
              </span>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              disabled={loadingData}
              onClick={() => void loadAccountData()}
              aria-label="Refresh profile data"
              title="Refresh profile data"
              className="text-foreground/80 hover:bg-card hover:text-foreground"
            >
              <RefreshCwIcon className={cn('size-4', loadingData && 'animate-spin')} />
            </Button>

            <InviteNotificationsPopover
              theme={theme}
              onInviteAccepted={() => loadAccountData()}
            />

            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={toggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
              className="rounded-lg text-foreground/80 hover:bg-card hover:text-foreground"
            >
              {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
            </Button>

            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={async () => {
                await signOutWorkspace()
                navigate('/login')
              }}
              aria-label="Sign out"
              title="Sign out"
              className="text-foreground/80 hover:bg-card hover:text-foreground"
            >
              <LogOutIcon />
            </Button>
          </div>
        </div>
      </header>

      <main className="relative z-10 mx-auto flex max-w-6xl flex-col gap-6 px-4 py-7 sm:px-6 lg:px-8">
        {/* Identity Hero Card */}
        <section className="flex flex-col justify-between gap-5 rounded-2xl border border-border bg-card/90 p-5 shadow-xs sm:flex-row sm:items-center sm:p-6">
          <div className="flex min-w-0 items-center gap-4">
            <Avatar className="size-14 shrink-0 border border-primary/35">
              <AvatarFallback className="bg-primary/12 text-base font-semibold text-primary">
                {initialsFrom(displayName || email)}
              </AvatarFallback>
            </Avatar>
            <div className="flex min-w-0 flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="truncate text-xl font-semibold tracking-tight text-foreground sm:text-2xl">
                  {displayName}
                </h1>
                <Badge variant="secondary" className="px-2 py-0.5 text-[11px] font-semibold">
                  {planLabel} PLAN
                </Badge>
              </div>
              <p className="truncate text-sm text-foreground/75">{email}</p>
              {memberSince && (
                <div className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                  <CalendarIcon className="size-3.5" />
                  <span>Member since {memberSince}</span>
                </div>
              )}
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2.5 sm:shrink-0">
            <div className="flex flex-col gap-0.5 rounded-xl border border-border/80 bg-muted/30 px-3.5 py-2.5">
              <span className="text-[11px] font-medium text-muted-foreground">Workspaces</span>
              <span className="text-lg font-semibold tabular-nums text-foreground">
                {projects.length}
              </span>
              <span className="text-[11px] text-foreground/70">
                {roleCounts.owner} owned · {roleCounts.edit + roleCounts.view} shared
              </span>
            </div>
            <div className="flex flex-col gap-0.5 rounded-xl border border-border/80 bg-muted/30 px-3.5 py-2.5">
              <span className="text-[11px] font-medium text-muted-foreground">LLM Today</span>
              <span className="text-lg font-semibold tabular-nums text-foreground">
                {(usage?.daily_used.llm_call ?? 0).toLocaleString()}
              </span>
              <span className="text-[11px] text-foreground/70">
                of {(usage?.daily_limits.llm_call ?? 50).toLocaleString()} calls
              </span>
            </div>
            <div className="flex flex-col gap-0.5 rounded-xl border border-border/80 bg-muted/30 px-3.5 py-2.5">
              <span className="text-[11px] font-medium text-muted-foreground">Documents</span>
              <span className="text-lg font-semibold tabular-nums text-foreground">
                {formatCompact(usage?.totals?.documents_uploaded ?? 0)}
              </span>
              <span className="text-[11px] text-foreground/70">
                {formatCompact(usage?.totals?.messages ?? 0)} messages
              </span>
            </div>
          </div>
        </section>

        {/* Two-column Hub Layout */}
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[240px_1fr]">
          {/* Section Navigation */}
          <nav aria-label="Profile sections" className="flex gap-1.5 overflow-x-auto pb-1 lg:flex-col lg:overflow-visible lg:pb-0">
            {SECTION_ITEMS.map((item) => {
              const Icon = item.icon
              const isActive = activeSection === item.id
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => selectSection(item.id)}
                  className={cn(
                    'flex shrink-0 items-center gap-2.5 rounded-xl border px-3.5 py-2.5 text-left transition-colors lg:w-full',
                    isActive
                      ? 'border-primary/45 bg-primary/10 text-foreground shadow-2xs'
                      : 'border-transparent bg-transparent text-foreground/75 hover:border-border/80 hover:bg-card/70 hover:text-foreground',
                  )}
                >
                  <Icon
                    className={cn(
                      'size-4 shrink-0',
                      isActive ? 'text-primary' : 'text-foreground/65',
                    )}
                  />
                  <div className="flex min-w-0 flex-col">
                    <span className="truncate text-sm font-medium">{item.label}</span>
                    <span className="hidden truncate text-[11px] text-muted-foreground lg:block">
                      {item.description}
                    </span>
                  </div>
                </button>
              )
            })}
          </nav>

          {/* Active Section Card */}
          <section className="flex min-w-0 flex-col gap-5 rounded-2xl border border-border bg-card/95 p-5 shadow-xs sm:p-6">
            {/* 1. PROFILE & AI CONTEXT */}
            {activeSection === 'profile' && (
              <div className="flex flex-col gap-4">
                <div className="flex flex-col gap-1 border-b border-border/70 pb-4">
                  <div className="flex items-center gap-2">
                    <SparklesIcon className="size-4 text-primary" />
                    <h2 className="text-base font-semibold tracking-tight text-foreground">
                      Profile &amp; AI Context
                    </h2>
                  </div>
                  <p className="text-[13px] leading-relaxed text-foreground/75">
                    Your display name syncs across shared workspaces and invitations. Your
                    profession, interests, and expertise matrix help CosmoGraph tailor technical
                    depth and analogies to your background.
                  </p>
                </div>
                <UserProfileSettings
                  theme={theme}
                  idToken={idToken || null}
                  active={activeSection === 'profile'}
                  onProfileSaved={(saved: UserProfile) => {
                    if (saved.name) {
                      setAccount((prev) =>
                        prev ? { ...prev, display_name: saved.name ?? prev.display_name } : prev,
                      )
                    }
                  }}
                />
              </div>
            )}

            {/* 2. WORKSPACES & ROLES */}
            {activeSection === 'workspaces' && (
              <div className="flex flex-col gap-4">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border/70 pb-4">
                  <div className="flex flex-col gap-1">
                    <h2 className="text-base font-semibold tracking-tight text-foreground">
                      Workspaces &amp; Roles
                    </h2>
                    <p className="text-[13px] text-foreground/75">
                      Review every project you own or collaborate in, along with your RBAC role.
                    </p>
                  </div>
                  <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-muted/40 p-0.5">
                    {(['all', 'owner', 'edit', 'view'] as const).map((role) => (
                      <button
                        key={role}
                        type="button"
                        onClick={() => setRoleFilter(role)}
                        className={cn(
                          'rounded-md px-2.5 py-1 text-xs font-medium capitalize transition-colors',
                          roleFilter === role
                            ? 'bg-background text-foreground shadow-2xs'
                            : 'text-muted-foreground hover:text-foreground',
                        )}
                      >
                        {role === 'all'
                          ? `All (${roleCounts.all})`
                          : role === 'owner'
                            ? `Owner (${roleCounts.owner})`
                            : role === 'edit'
                              ? `Editor (${roleCounts.edit})`
                              : `Viewer (${roleCounts.view})`}
                      </button>
                    ))}
                  </div>
                </div>

                {workspaceActionError && (
                  <p role="alert" className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs font-medium text-destructive">
                    {workspaceActionError}
                  </p>
                )}

                {filteredProjects.length === 0 ? (
                  <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border py-12 text-center">
                    <FolderKanbanIcon className="size-6 text-muted-foreground" />
                    <p className="text-sm font-medium text-foreground">No workspaces in this view</p>
                    <Button asChild variant="outline" size="sm" className="mt-1">
                      <Link to="/projects">Browse Workspaces</Link>
                    </Button>
                  </div>
                ) : (
                  <div className="flex flex-col gap-2.5">
                    {filteredProjects.map((proj) => (
                      <div
                        key={proj.project_uuid}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border/80 bg-muted/20 px-4 py-3"
                      >
                        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <Link
                              to={`/projects/${proj.project_uuid}`}
                              className="truncate text-sm font-semibold text-foreground hover:text-primary"
                            >
                              {proj.name}
                            </Link>
                            <Badge
                              variant={proj.role === 'owner' ? 'secondary' : 'outline'}
                              className="gap-1 px-2 py-0.5 text-[11px] font-medium"
                            >
                              {proj.role === 'owner' && <CrownIcon className="size-3 text-primary" />}
                              {proj.role === 'owner'
                                ? 'Owner'
                                : proj.role === 'edit'
                                  ? 'Editor'
                                  : 'Viewer'}
                            </Badge>
                          </div>
                          <span className="text-xs text-muted-foreground">
                            {(proj.member_count ?? 1)}{' '}
                            {(proj.member_count ?? 1) === 1 ? 'member' : 'members'} ·{' '}
                            {proj.doc_count ?? 0} docs · {proj.convo_count ?? 0} chats
                          </span>
                        </div>

                        <div className="flex shrink-0 items-center gap-2">
                          {proj.role !== 'owner' && (
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => setLeaveTarget(proj)}
                              className="h-8 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive"
                            >
                              Leave
                            </Button>
                          )}
                          <Button asChild variant="outline" size="sm" className="h-8 gap-1 text-xs">
                            <Link to={`/projects/${proj.project_uuid}`}>
                              Open
                              <ArrowUpRightIcon className="size-3.5" />
                            </Link>
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* 3. USAGE & QUOTAS */}
            {activeSection === 'usage' && (
              <div className="flex flex-col gap-5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/70 pb-4">
                  <div className="flex flex-col gap-1">
                    <h2 className="text-base font-semibold tracking-tight text-foreground">
                      Live Usage &amp; Quotas
                    </h2>
                    <p className="text-[13px] text-foreground/75">
                      Real-time tracked consumption across AI queries, documents, web search, and
                      deep research.
                    </p>
                  </div>
                  <Badge variant="secondary" className="px-2.5 py-1 text-xs font-medium">
                    {usage?.day ? `UTC ${usage.day}` : 'Daily UTC Reset'}
                  </Badge>
                </div>

                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                    <span className="text-xs font-medium text-foreground/75">LLM Calls Today</span>
                    <span className="text-lg font-semibold tabular-nums text-foreground">
                      {(usage?.daily_used.llm_call ?? 0).toLocaleString()}
                      <span className="text-xs font-normal text-foreground/65">
                        {' '}
                        / {(usage?.daily_limits.llm_call ?? 50).toLocaleString()}
                      </span>
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      {formatCompact(usage?.totals?.llm_calls ?? 0)} lifetime
                    </span>
                  </div>
                  <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                    <span className="text-xs font-medium text-foreground/75">Uploads Today</span>
                    <span className="text-lg font-semibold tabular-nums text-foreground">
                      {(usage?.daily_used.doc_upload ?? 0).toLocaleString()}
                      <span className="text-xs font-normal text-foreground/65">
                        {' '}
                        / {(usage?.daily_limits.doc_upload ?? 10).toLocaleString()}
                      </span>
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      {formatBytes(usage?.totals?.storage_bytes ?? 0)} stored
                    </span>
                  </div>
                  <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                    <span className="text-xs font-medium text-foreground/75">Web Searches</span>
                    <span className="text-lg font-semibold tabular-nums text-foreground">
                      {(usage?.daily_used.web_search ?? 0).toLocaleString()}
                      <span className="text-xs font-normal text-foreground/65">
                        {' '}
                        / {(usage?.daily_limits.web_search ?? 15).toLocaleString()}
                      </span>
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      {usage?.web_search_status?.openrouter_enabled
                        ? 'OpenRouter enabled'
                        : usage?.web_search_status?.vertex_enabled
                          ? 'Vertex enabled'
                          : 'BYOK / SerpApi'}
                    </span>
                  </div>
                  <div className="flex flex-col gap-1 rounded-xl border border-border bg-muted/25 p-3.5">
                    <span className="text-xs font-medium text-foreground/75">Total Tokens</span>
                    <span className="text-lg font-semibold tabular-nums text-foreground">
                      {formatCompact(
                        usage?.totals?.llm_total_tokens ??
                          (usage?.totals?.llm_input_tokens ?? 0) +
                            (usage?.totals?.llm_output_tokens ?? 0),
                      )}
                    </span>
                    <span className="text-[11px] text-muted-foreground">
                      {formatCompact(usage?.totals?.llm_input_tokens ?? 0)} in ·{' '}
                      {formatCompact(usage?.totals?.llm_output_tokens ?? 0)} out
                    </span>
                  </div>
                </div>

                {usage?.resources && usage.resources.length > 0 && (
                  <div className="flex flex-col gap-2.5">
                    <span className="text-xs font-semibold uppercase tracking-wider text-foreground/75">
                      Resource Allowances
                    </span>
                    <div className="flex flex-col gap-2.5">
                      {usage.resources.map((res) => {
                        const pct =
                          res.limit && res.limit > 0
                            ? Math.min(100, Math.round((res.used / res.limit) * 100))
                            : 0
                        return (
                          <div
                            key={res.key}
                            className="flex flex-col gap-1.5 rounded-xl border border-border/80 bg-muted/20 p-3.5"
                          >
                            <div className="flex items-center justify-between gap-2 text-xs">
                              <span className="font-medium text-foreground">{res.label}</span>
                              <span className="tabular-nums text-foreground/80">
                                {res.used.toLocaleString()}
                                {res.limit != null
                                  ? ` / ${res.limit.toLocaleString()} ${res.unit}`
                                  : ` ${res.unit}`}
                              </span>
                            </div>
                            {res.limit != null && <Progress value={pct} className="h-1.5" />}
                            {res.window && (
                              <span className="text-[11px] capitalize text-muted-foreground">
                                Window: {res.window}
                              </span>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* 4. AI MODELS & KEYS */}
            {activeSection === 'models' && (
              <div className="flex flex-col gap-6">
                <div className="flex flex-col gap-1 border-b border-border/70 pb-4">
                  <h2 className="text-base font-semibold tracking-tight text-foreground">
                    AI Models &amp; Device Keys
                  </h2>
                  <p className="text-[13px] text-foreground/75">
                    Configure Deep Research model tiers and store personal BYOK / SerpApi keys
                    locally in this browser (never saved to the server database).
                  </p>
                </div>

                <ModelTiersSettings
                  theme={theme}
                  idToken={idToken || null}
                  active={activeSection === 'models'}
                />

                <Separator />

                <form onSubmit={(e) => void handleSaveKeysAndLimits(e)} className="flex flex-col gap-4">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-foreground">
                      Device-Local API Keys &amp; Search Limits
                    </span>
                    <Badge variant="outline" className="text-[11px]">
                      Stored in browser only
                    </Badge>
                  </div>

                  <FieldGroup className="gap-4">
                    <Field className="gap-1.5">
                      <FieldLabel htmlFor="profile-byok-key" className="text-xs font-medium">
                        OpenRouter / LLM BYOK API Key
                      </FieldLabel>
                      <PasswordInput
                        id="profile-byok-key"
                        value={llmKeyDraft}
                        onChange={(e) => setLlmKeyDraft(e.target.value)}
                        placeholder="sk-or-v1-..."
                        autoComplete="off"
                      />
                      <span className="text-[11px] text-muted-foreground">
                        Used in BYOK mode for unlimited chat, Deep Research, and OpenRouter built-in
                        web search (billed to your OpenRouter credits).
                      </span>
                    </Field>

                    <Field className="gap-1.5">
                      <FieldLabel htmlFor="profile-serp-key" className="text-xs font-medium">
                        SerpApi Key (Optional — takes priority over OpenRouter/Vertex search)
                      </FieldLabel>
                      <PasswordInput
                        id="profile-serp-key"
                        value={serpKeyDraft}
                        onChange={(e) => setSerpKeyDraft(e.target.value)}
                        placeholder="Your SerpApi private key"
                        autoComplete="off"
                      />
                    </Field>

                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                      <Field className="gap-1.5">
                        <FieldLabel htmlFor="profile-serp-hour" className="text-xs font-medium">
                          SerpApi / hour
                        </FieldLabel>
                        <Input
                          id="profile-serp-hour"
                          type="number"
                          min={0}
                          placeholder="Uncapped"
                          value={serpHourDraft}
                          onChange={(e) => setSerpHourDraft(e.target.value)}
                          className="h-9 text-sm"
                        />
                      </Field>
                      <Field className="gap-1.5">
                        <FieldLabel htmlFor="profile-serp-day" className="text-xs font-medium">
                          SerpApi / day
                        </FieldLabel>
                        <Input
                          id="profile-serp-day"
                          type="number"
                          min={0}
                          placeholder="Uncapped"
                          value={serpDayDraft}
                          onChange={(e) => setSerpDayDraft(e.target.value)}
                          className="h-9 text-sm"
                        />
                      </Field>
                      <Field className="gap-1.5">
                        <FieldLabel htmlFor="profile-serp-month" className="text-xs font-medium">
                          SerpApi / month
                        </FieldLabel>
                        <Input
                          id="profile-serp-month"
                          type="number"
                          min={0}
                          placeholder="Uncapped"
                          value={serpMonthDraft}
                          onChange={(e) => setSerpMonthDraft(e.target.value)}
                          className="h-9 text-sm"
                        />
                      </Field>
                    </div>
                  </FieldGroup>

                  {keysNote && (
                    <p
                      className={cn(
                        'text-xs font-medium',
                        keysNote.kind === 'err' ? 'text-destructive' : 'text-primary',
                      )}
                    >
                      {keysNote.text}
                    </p>
                  )}

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={handleClearLocalKeys}
                      className="text-xs text-destructive hover:bg-destructive/10 hover:text-destructive"
                    >
                      <Trash2Icon data-icon="inline-start" />
                      Clear Local Keys
                    </Button>
                    <Button type="submit" size="sm" disabled={savingKeys}>
                      {savingKeys ? 'Saving…' : 'Save Keys & Limits'}
                    </Button>
                  </div>
                </form>
              </div>
            )}

            {/* 5. APPEARANCE & SESSION */}
            {activeSection === 'appearance' && (
              <div className="flex flex-col gap-6">
                <div className="flex flex-col gap-1 border-b border-border/70 pb-4">
                  <h2 className="text-base font-semibold tracking-tight text-foreground">
                    Appearance &amp; Session
                  </h2>
                  <p className="text-[13px] text-foreground/75">
                    Personalize surface theme, AI presence visuals, and manage your active session.
                  </p>
                </div>

                {/* Theme Picker */}
                <div className="flex flex-col gap-2.5">
                  <span className="text-sm font-semibold text-foreground">Surface Theme</span>
                  <div className="grid grid-cols-2 gap-3">
                    {(['dark', 'light'] as const).map((modeOption) => {
                      const active = theme === modeOption
                      return (
                        <button
                          key={modeOption}
                          type="button"
                          onClick={(e) => handleSelectTheme(modeOption, e)}
                          className={cn(
                            'flex items-center justify-between gap-3 rounded-xl border p-3.5 text-left transition-colors',
                            active
                              ? 'border-primary bg-primary/10 ring-1 ring-primary/35'
                              : 'border-border bg-muted/20 hover:border-foreground/30',
                          )}
                        >
                          <div className="flex items-center gap-2.5">
                            {modeOption === 'dark' ? (
                              <MoonIcon className="size-4 text-primary" />
                            ) : (
                              <SunIcon className="size-4 text-primary" />
                            )}
                            <span className="text-sm font-medium capitalize text-foreground">
                              {modeOption} Mode
                            </span>
                          </div>
                          {active && (
                            <Badge variant="secondary" className="text-[11px] text-primary">
                              Active
                            </Badge>
                          )}
                        </button>
                      )
                    })}
                  </div>
                </div>

                {/* AI Orb Style */}
                <div className="flex flex-col gap-2.5">
                  <span className="text-sm font-semibold text-foreground">AI Presence Style</span>
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <button
                      type="button"
                      onClick={() => handleSelectOrb('sphere')}
                      className={cn(
                        'flex flex-col items-start gap-3 rounded-xl border p-4 text-left transition-colors',
                        orbStyle === 'sphere'
                          ? 'border-primary bg-primary/10 ring-1 ring-primary/35'
                          : 'border-border bg-muted/20 hover:border-foreground/30',
                      )}
                    >
                      <div className="flex w-full items-center justify-between">
                        <span className="text-sm font-semibold text-foreground">
                          Celestial Sphere
                        </span>
                        {orbStyle === 'sphere' && (
                          <Badge variant="secondary" className="text-[11px] text-primary">
                            Active
                          </Badge>
                        )}
                      </div>
                      <div className="mx-auto flex size-16 items-center justify-center">
                        <AuraBlob
                          variant="hero"
                          color={orbColors[0]}
                          midColor={orbColors[1]}
                          deepColor={orbColors[2]}
                          backgroundColor="transparent"
                          className="size-full"
                        />
                      </div>
                    </button>

                    <button
                      type="button"
                      onClick={() => handleSelectOrb('ring')}
                      className={cn(
                        'flex flex-col items-start gap-3 rounded-xl border p-4 text-left transition-colors',
                        orbStyle === 'ring'
                          ? 'border-primary bg-primary/10 ring-1 ring-primary/35'
                          : 'border-border bg-muted/20 hover:border-foreground/30',
                      )}
                    >
                      <div className="flex w-full items-center justify-between">
                        <span className="text-sm font-semibold text-foreground">Fluid Ring</span>
                        {orbStyle === 'ring' && (
                          <Badge variant="secondary" className="text-[11px] text-primary">
                            Active
                          </Badge>
                        )}
                      </div>
                      <div className="mx-auto flex size-16 items-center justify-center">
                        <Orb
                          variant="hero"
                          colors={orbColors}
                          backgroundColor="transparent"
                          intro={false}
                          className="size-full"
                        />
                      </div>
                    </button>
                  </div>
                </div>

                {/* Session Info */}
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-muted/20 p-4">
                  <div className="flex items-center gap-2.5">
                    <ShieldCheckIcon className="size-4 shrink-0 text-primary" />
                    <div className="flex flex-col gap-0.5">
                      <span className="text-sm font-medium text-foreground">Active Session</span>
                      <span className="text-xs text-muted-foreground">
                        Signed in as {email} (
                        {user?.mode === 'firebase'
                          ? 'Firebase Auth'
                          : user?.mode === 'emulator'
                            ? 'Firebase Emulator'
                            : user?.mode === 'demo'
                              ? 'Demo Mode'
                              : 'Local Dev'}
                        )
                      </span>
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={async () => {
                      await signOutWorkspace()
                      navigate('/login')
                    }}
                  >
                    <LogOutIcon data-icon="inline-start" />
                    Sign Out
                  </Button>
                </div>
              </div>
            )}
          </section>
        </div>
      </main>

      <ConfirmDialog
        open={leaveTarget !== null}
        onOpenChange={(open) => {
          if (!open) setLeaveTarget(null)
        }}
        theme={theme}
        variant="destructive"
        loading={leavingProject}
        title={leaveTarget ? `Leave "${leaveTarget.name}"?` : 'Leave workspace?'}
        description="You will immediately lose access to this shared workspace unless an Owner invites you again."
        confirmLabel="Leave Workspace"
        onConfirm={() => void handleConfirmLeaveProject()}
      />
    </div>
  )
}
