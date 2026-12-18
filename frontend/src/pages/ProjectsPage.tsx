import React, { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import {
  ArrowUpRightIcon,
  CheckCircle2Icon,
  FileTextIcon,
  FolderKanbanIcon,
  LayoutGridIcon,
  LogOutIcon,
  MessageSquareIcon,
  MoonIcon,
  PenToolIcon,
  PlusIcon,
  RefreshCwIcon,
  SearchIcon,
  SunIcon,
  Trash2Icon,
  UserPlusIcon,
  UsersIcon,
} from 'lucide-react'
import {
  BrandGlyph,
  PatternDotGrid,
  ScrollProgressIndicator,
} from '../components/patterns/GraphPatterns'
import { ConfirmDialog } from '../components/shared/ConfirmDialog'
import { CopyButton } from '../components/shared/CopyButton'
import { GraphLoader } from '../components/shared/GraphLoader'
import { InviteNotificationsPopover } from '../components/sharing/InviteNotificationsPopover'
import { Avatar, AvatarFallback } from '../components/ui/avatar'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '../components/ui/card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../components/ui/dialog'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '../components/ui/empty'
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from '../components/ui/field'
import { Input } from '../components/ui/input'
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from '../components/ui/input-group'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../components/ui/select'
import { Separator } from '../components/ui/separator'
import { Skeleton } from '../components/ui/skeleton'
import { Spinner } from '../components/ui/spinner'
import { Textarea } from '../components/ui/textarea'
import { ApiError, deleteProjectApi, getEffectiveIdToken } from '../lib/api'
import { invalidateQueryTag } from '../lib/queryCache'
import { useAuth } from '../lib/auth'
import {
  focusFirstInvalidField,
  validateRequired,
} from '../lib/formValidation'
import {
  createWorkspaceProject,
  loadWorkspaceState,
  removeProjectFromState,
  runThemeViewTransition,
  saveWorkspaceState,
  setAppTheme,
  subscribeAppTheme,
  syncProjectsWithBackend,
  type InviteRole,
  type WorkspaceProject,
} from '../lib/workspaceStore'
import { cn } from '../lib/utils'

export function ProjectsPage(): React.ReactElement {
  const {
    user,
    backendOnline,
    refreshBackendHealth,
    signOutWorkspace,
  } = useAuth()
  const navigate = useNavigate()

  const [store, setStore] = useState(() => loadWorkspaceState())
  const [searchQuery, setSearchQuery] = useState('')
  const [roleFilter, setRoleFilter] = useState<'all' | 'owner' | 'edit' | 'view'>('all')
  const [syncing, setSyncing] = useState(false)
  const [hasInitialSynced, setHasInitialSynced] = useState(false)
  const [syncError, setSyncError] = useState<string | null>(null)
  const [statusMessage, setStatusMessage] = useState<string | null>(null)

  // Delete Project Confirmation state
  const [projectToDelete, setProjectToDelete] = useState<WorkspaceProject | null>(null)
  const [deletingProjectId, setDeletingProjectId] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  // New Project Workspace Dialog state
  const [createDialogOpen, setCreateDialogOpen] = useState(false)
  const [projectName, setProjectName] = useState('')
  const [projectDescription, setProjectDescription] = useState('')
  const [createTouched, setCreateTouched] = useState({ name: false, description: false })
  const [createSubmitted, setCreateSubmitted] = useState(false)
  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState<InviteRole>('edit')
  const [stagedInvites, setStagedInvites] = useState<{ email: string; role: InviteRole }[]>([])
  const [inviteError, setInviteError] = useState<string | null>(null)
  const [createError, setCreateError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const createFormRef = useRef<HTMLFormElement | null>(null)
  const projectNameErrId = useId()
  const projectDescErrId = useId()
  const inviteErrId = useId()
  const maxMembers = 4

  // Sync projects with backend if available
  const handleSyncProjects = async (force = false): Promise<void> => {
    setSyncing(true)
    setSyncError(null)
    try {
      if (force) {
        invalidateQueryTag('global:projects')
      }
      void refreshBackendHealth()
      const mergedProjects = await syncProjectsWithBackend(user?.idToken, store)
      const next = { ...store, projects: mergedProjects }
      setStore(next)
      saveWorkspaceState(next)
    } catch (err) {
      setSyncError(
        err instanceof Error
          ? err.message
          : 'Unable to sync projects with the backend.',
      )
    } finally {
      setSyncing(false)
      setHasInitialSynced(true)
    }
  }

  useEffect(() => {
    void handleSyncProjects()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.idToken])

  useEffect(() => {
    return subscribeAppTheme((nextTheme) => {
      setStore((prev) =>
        prev.theme === nextTheme ? prev : { ...prev, theme: nextTheme },
      )
    })
  }, [])

  const toggleTheme = (e: React.MouseEvent<HTMLButtonElement>): void => {
    void runThemeViewTransition(e, () => {
      const nextTheme: 'dark' | 'light' = store.theme === 'dark' ? 'light' : 'dark'
      const next = { ...store, theme: nextTheme }
      setStore(next)
      saveWorkspaceState(next)
      setAppTheme(nextTheme)
    })
  }

  const handleAddCollaborator = (): void => {
    setInviteError(null)
    const trimmed = inviteEmail.trim().toLowerCase()
    if (!trimmed) return
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed)) {
      setInviteError('Enter a valid collaborator email address.')
      return
    }
    const maxAdditional = Math.max(0, maxMembers - 1)
    if (stagedInvites.length >= maxAdditional) {
      setInviteError(`Maximum ${maxMembers} members per project (owner + ${maxAdditional} collaborators).`)
      return
    }
    if (stagedInvites.some((item) => item.email === trimmed)) {
      setInviteError('Collaborator already added to this project.')
      return
    }
    setStagedInvites((prev) => [...prev, { email: trimmed, role: inviteRole }])
    setInviteEmail('')
  }

  const handleRemoveCollaborator = (email: string): void => {
    setStagedInvites((prev) => prev.filter((item) => item.email !== email))
    setInviteError(null)
  }

  const resetCreateForm = (): void => {
    setProjectName('')
    setProjectDescription('')
    setCreateTouched({ name: false, description: false })
    setCreateSubmitted(false)
    setInviteEmail('')
    setInviteRole('edit')
    setStagedInvites([])
    setInviteError(null)
    setCreateError(null)
  }

  const projectNameError =
    createTouched.name || createSubmitted
      ? validateRequired(projectName, 'Project title')
      : null
  const projectDescError =
    createTouched.description || createSubmitted
      ? validateRequired(projectDescription, 'Description')
      : null

  const handleCreateWorkspace = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault()
    setCreateSubmitted(true)

    const nErr = validateRequired(projectName, 'Project title')
    const dErr = validateRequired(projectDescription, 'Description')
    if (nErr || dErr) {
      window.requestAnimationFrame(() =>
        focusFirstInvalidField(createFormRef.current),
      )
      return
    }

    setCreating(true)
    setCreateError(null)
    try {
      const createdProject: WorkspaceProject = await createWorkspaceProject(
        user?.idToken,
        user?.uid || 'dev_user_1',
        {
          name: projectName,
          description: projectDescription,
          invites: stagedInvites,
        },
      )

      const nextState = {
        ...store,
        projects: [createdProject, ...store.projects],
      }
      setStore(nextState)
      saveWorkspaceState(nextState)
      setCreateDialogOpen(false)
      resetCreateForm()
      setStatusMessage(`Workspace "${createdProject.name}" created.`)
      window.setTimeout(() => {
        navigate(`/projects/${createdProject.project_uuid}`)
      }, 450)
    } catch (err) {
      setCreateError(
        err instanceof Error
          ? err.message
          : 'Unable to create project workspace.',
      )
    } finally {
      setCreating(false)
    }
  }

  const handleConfirmDeleteProject = async (): Promise<void> => {
    if (!projectToDelete) return
    const target = projectToDelete
    setDeletingProjectId(target.project_uuid)
    setDeleteError(null)
    setStatusMessage(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (token && backendOnline) {
        try {
          await deleteProjectApi(token, target.project_uuid)
        } catch (err) {
          // If already deleted on backend (404), proceed to clean up local cache
          if (!(err instanceof ApiError && err.status === 404)) {
            throw err
          }
        }
      } else if (token) {
        // Attempt backend delete even if health flag is stale; fall back only if strictly offline local preview
        try {
          await deleteProjectApi(token, target.project_uuid)
        } catch (err) {
          if (err instanceof ApiError && err.status !== 404) {
            throw err
          }
        }
      }

      setStore((prev) => {
        const nextState = removeProjectFromState(prev, target.project_uuid)
        saveWorkspaceState(nextState)
        return nextState
      })
      setProjectToDelete(null)
      setStatusMessage(`Workspace "${target.name}" deleted.`)
    } catch (err) {
      setDeleteError(
        err instanceof Error ? err.message : 'Unable to delete project workspace.',
      )
    } finally {
      setDeletingProjectId(null)
    }
  }

  const filteredProjects = useMemo(() => {
    return store.projects.filter((project) => {
      const matchesRole = roleFilter === 'all' || project.role === roleFilter
      if (!matchesRole) return false
      if (!searchQuery.trim()) return true
      const q = searchQuery.toLowerCase()
      return (
        project.name.toLowerCase().includes(q) ||
        project.description.toLowerCase().includes(q) ||
        project.project_uuid.toLowerCase().includes(q)
      )
    })
  }, [store.projects, searchQuery, roleFilter])

  const userInitials = useMemo(() => {
    if (!user?.displayName && !user?.email) return 'KC'
    const source = user.displayName || user.email
    return source.slice(0, 2).toUpperCase()
  }, [user])

  return (
    <div
      data-workspace-theme={store.theme}
      className="relative min-h-dvh bg-background text-foreground"
    >
      <PatternDotGrid id="dashboard-dot-grid" className="opacity-[0.04] pointer-events-none" />

      {/* Top Navigation Header */}
      <header className="pt-safe sticky top-0 z-30 border-b border-border bg-sidebar/95 backdrop-blur-md">
        {(syncing || Boolean(deletingProjectId) || creating) && (
          <GraphLoader
            variant="bar"
            label={
              deletingProjectId
                ? 'Deleting workspace'
                : creating
                  ? 'Creating workspace'
                  : 'Syncing workspaces'
            }
            className="absolute inset-x-0 bottom-0 z-40"
          />
        )}
        <ScrollProgressIndicator />
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-2 px-3 sm:gap-4 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            <Link
              to="/"
              aria-label="CosmoGraph Home"
              className="flex shrink-0 items-center gap-2 text-[15px] font-semibold tracking-tight text-foreground transition-opacity hover:opacity-90 sm:gap-2.5"
            >
              <BrandGlyph size={24} />
              <span className="hidden sm:inline">CosmoGraph</span>
            </Link>
            <Separator orientation="vertical" className="hidden h-5 bg-border sm:block" />
            <div className="inline-flex items-center gap-0.5 rounded-lg border border-border/80 bg-muted/60 p-0.5">
              <span
                aria-current="page"
                className="inline-flex h-7 items-center gap-1.5 rounded-md bg-background px-2.5 text-xs font-medium text-foreground shadow-2xs ring-1 ring-border/70"
              >
                <FolderKanbanIcon className="size-3.5" aria-hidden="true" />
                <span>Workspaces</span>
              </span>
              <Link
                to="/boards"
                data-testid="kc-projects-boards-nav"
                className="inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground"
              >
                <LayoutGridIcon className="size-3.5 text-cyan-500" aria-hidden="true" />
                <span>Boards</span>
              </Link>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2 sm:gap-2.5">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void handleSyncProjects(true)}
              disabled={syncing}
              title="Sync workspaces with cloud backend"
              className="h-9 gap-2 border-border bg-card px-3 text-[13px] font-medium text-foreground hover:bg-secondary hover:text-foreground"
            >
              <RefreshCwIcon
                data-icon="inline-start"
                className={cn('size-3.5 text-foreground/80', syncing && 'animate-spin')}
              />
              <span className="hidden sm:inline">
                {backendOnline ? 'Synced' : 'Local Preview'}
              </span>
              <span
                className={cn(
                  'size-2 rounded-full',
                  backendOnline ? 'bg-emerald-400' : 'bg-amber-400',
                )}
              />
            </Button>

            <InviteNotificationsPopover
              theme={store.theme}
              onInviteAccepted={() => handleSyncProjects(true)}
            />

            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={toggleTheme}
              aria-label={
                store.theme === 'dark'
                  ? 'Switch to light theme'
                  : 'Switch to dark theme'
              }
              title={
                store.theme === 'dark'
                  ? 'Switch to light theme'
                  : 'Switch to dark theme'
              }
              className="rounded-lg text-foreground/80 hover:bg-card hover:text-foreground"
            >
              {store.theme === 'dark' ? <SunIcon /> : <MoonIcon />}
            </Button>

            <Link
              to="/profile"
              aria-label="Open profile and settings"
              title="Profile & Settings"
              data-testid="kc-projects-profile-link"
              className="flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 transition-colors hover:border-foreground/30 hover:bg-accent/50"
            >
              <Avatar className="size-6">
                <AvatarFallback className="bg-secondary text-xs font-semibold text-foreground">
                  {userInitials}
                </AvatarFallback>
              </Avatar>
              <span className="hidden max-w-44 truncate text-[13px] font-medium text-foreground/85 sm:inline">
                {user?.email || 'dev_user_1@kc.local'}
              </span>
            </Link>

            {user ? (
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
            ) : (
              <Button asChild variant="outline" size="sm" className="h-9 border-border bg-card text-[13px] font-medium text-foreground">
                <Link to="/login">Sign in</Link>
              </Button>
            )}
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main
        id="main-content"
        tabIndex={-1}
        className="relative z-10 mx-auto flex max-w-7xl flex-col gap-7 px-4 py-8 outline-none sm:px-6 lg:px-8"
      >
        {/* Page Heading + New Project Trigger */}
        <div className="flex flex-col justify-between gap-4 border-b border-border/80 pb-6 sm:flex-row sm:items-end">
          <div className="flex flex-col gap-2">
            <h1 className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl">
              Project workspaces
            </h1>
            <p className="max-w-2xl text-[15px] leading-relaxed text-foreground/80">
              Select a workspace to query uploaded documents, filter active sources per conversation, and inspect the decision graph.
            </p>
          </div>

          <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
            <Button
              asChild
              variant="outline"
              size="default"
              className="h-10 w-full gap-2 rounded-lg border-border bg-card px-4 text-sm font-semibold text-foreground hover:bg-muted sm:w-auto"
              data-testid="kc-start-discovery-canvas-btn"
            >
              <Link to="/canvas/new">
                <PenToolIcon data-icon="inline-start" />
                Discovery Canvas
              </Link>
            </Button>

            <Dialog
              open={createDialogOpen}
              onOpenChange={(open) => {
                setCreateDialogOpen(open)
                if (!open) resetCreateForm()
              }}
            >
              <DialogTrigger asChild>
                <Button size="default" className="h-10 w-full gap-2 rounded-lg bg-primary px-4 text-sm font-semibold text-primary-foreground shadow-xs hover:bg-primary/90 sm:w-auto">
                  <PlusIcon data-icon="inline-start" className="size-4" />
                  New Project Workspace
                </Button>
              </DialogTrigger>

              <DialogContent
                data-workspace-theme={store.theme}
                className="max-h-[90dvh] w-[calc(100vw-1.5rem)] overflow-y-auto border-border bg-popover p-6 shadow-elevated sm:max-w-xl"
              >
                <form
                  ref={createFormRef}
                  noValidate
                  onSubmit={(e) => void handleCreateWorkspace(e)}
                  className="flex flex-col gap-5"
                >
                  <DialogHeader className="gap-1.5">
                    <DialogTitle className="text-xl font-semibold tracking-tight text-foreground">
                      Create a project workspace
                    </DialogTitle>
                    <DialogDescription className="text-sm leading-relaxed text-foreground/80">
                      Create your project workspace and configure collaborator access.
                    </DialogDescription>
                  </DialogHeader>

                  <FieldGroup className="gap-4">
                    <Field data-invalid={Boolean(projectNameError) || undefined}>
                      <FieldLabel
                        htmlFor="project-name-input"
                        className="text-sm font-medium text-foreground"
                      >
                        Project Title
                      </FieldLabel>
                      <Input
                        id="project-name-input"
                        required
                        placeholder="e.g., Payments Migration"
                        value={projectName}
                        aria-invalid={projectNameError ? 'true' : 'false'}
                        aria-describedby={
                          projectNameError ? projectNameErrId : undefined
                        }
                        onBlur={() =>
                          setCreateTouched((prev) => ({ ...prev, name: true }))
                        }
                        onChange={(e) => setProjectName(e.target.value)}
                        className="h-10 border-border bg-card text-sm text-foreground placeholder:text-foreground/50 focus-visible:border-primary"
                      />
                      {projectNameError && (
                        <FieldError id={projectNameErrId}>
                          {projectNameError}
                        </FieldError>
                      )}
                    </Field>

                    <Field data-invalid={Boolean(projectDescError) || undefined}>
                      <FieldLabel
                        htmlFor="project-description-input"
                        className="text-sm font-medium text-foreground"
                      >
                        Description
                      </FieldLabel>
                      <Textarea
                        id="project-description-input"
                        required
                        rows={3}
                        placeholder="Workspace overview and goals..."
                        value={projectDescription}
                        aria-invalid={projectDescError ? 'true' : 'false'}
                        aria-describedby={
                          projectDescError ? projectDescErrId : undefined
                        }
                        onBlur={() =>
                          setCreateTouched((prev) => ({
                            ...prev,
                            description: true,
                          }))
                        }
                        onChange={(e) => setProjectDescription(e.target.value)}
                        className="border-border bg-card text-sm text-foreground placeholder:text-foreground/50 focus-visible:border-primary"
                      />
                      <FieldDescription className="text-[13px] leading-relaxed text-foreground/75">
                        Shown on the workspace card so collaborators understand the project focus.
                      </FieldDescription>
                      {projectDescError && (
                        <FieldError id={projectDescErrId}>
                          {projectDescError}
                        </FieldError>
                      )}
                    </Field>

                    <Field data-invalid={Boolean(inviteError) || undefined}>
                      <div className="flex items-center justify-between">
                        <FieldLabel
                          htmlFor="collaborator-email-input"
                          className="text-sm font-medium text-foreground"
                        >
                          Add Collaborators
                        </FieldLabel>
                        <span className="text-[13px] font-medium text-foreground/80 tabular-nums">
                          {1 + stagedInvites.length} / {maxMembers} members
                        </span>
                      </div>

                      <div className="flex flex-col gap-2 sm:flex-row">
                        <Input
                          id="collaborator-email-input"
                          type="email"
                          placeholder="colleague@company.com"
                          value={inviteEmail}
                          aria-invalid={inviteError ? 'true' : 'false'}
                          aria-describedby={inviteError ? inviteErrId : undefined}
                          onChange={(e) => {
                            setInviteEmail(e.target.value)
                            if (inviteError) setInviteError(null)
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') {
                              e.preventDefault()
                              handleAddCollaborator()
                            }
                          }}
                          className="h-10 flex-1 border-border bg-card text-sm text-foreground placeholder:text-foreground/50 focus-visible:border-primary"
                        />
                        <Select
                          value={inviteRole}
                          onValueChange={(val) => setInviteRole(val as InviteRole)}
                        >
                          <SelectTrigger className="h-10 w-full border-border bg-card text-[13px] font-medium text-foreground sm:w-32" aria-label="Collaborator role">
                            <SelectValue placeholder="Role" />
                          </SelectTrigger>
                          <SelectContent data-workspace-theme={store.theme}>
                            <SelectGroup>
                              <SelectItem value="edit" className="text-[13px] font-medium">Can Edit</SelectItem>
                              <SelectItem value="view" className="text-[13px] font-medium">Can View</SelectItem>
                            </SelectGroup>
                          </SelectContent>
                        </Select>
                        <Button
                          type="button"
                          variant="secondary"
                          size="default"
                          onClick={handleAddCollaborator}
                          className="h-10 border border-border bg-secondary px-3.5 text-[13px] font-medium text-foreground hover:bg-secondary/80"
                        >
                          <UserPlusIcon data-icon="inline-start" />
                          Add
                        </Button>
                      </div>

                      {inviteError && (
                        <FieldError id={inviteErrId} className="text-[13px]">
                          {inviteError}
                        </FieldError>
                      )}

                      <FieldDescription className="text-[13px] leading-relaxed text-foreground/75">
                        Invite up to 3 collaborators by email with Edit or View access.
                      </FieldDescription>

                      {stagedInvites.length > 0 && (
                        <div className="mt-2 flex flex-col gap-2 rounded-lg border border-border bg-card p-3">
                          {stagedInvites.map((inv) => (
                            <div
                              key={inv.email}
                              className="flex items-center justify-between gap-2 rounded-md border border-border/80 bg-muted/50 px-3 py-2 text-[13px]"
                            >
                              <div className="flex min-w-0 items-center gap-2.5">
                                <span className="truncate font-medium text-foreground">
                                  {inv.email}
                                </span>
                                <Badge variant="secondary" className="border border-border/80 px-2 py-0.5 text-xs font-medium capitalize text-foreground">
                                  {inv.role === 'edit' ? 'Editor' : 'Viewer'}
                                </Badge>
                              </div>
                              <Button
                                type="button"
                                variant="ghost"
                                size="icon-xs"
                                onClick={() => handleRemoveCollaborator(inv.email)}
                                aria-label={`Remove ${inv.email}`}
                                className="text-foreground/75 hover:text-destructive"
                              >
                                <Trash2Icon className="size-3.5" />
                              </Button>
                            </div>
                          ))}
                        </div>
                      )}
                    </Field>

                    {/* Workspace Terms & Conditions */}
                    <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-4 text-[13px] text-foreground/80">
                      <span className="text-sm font-semibold text-foreground">
                        Workspace quotas &amp; limits
                      </span>
                      <ul className="flex list-disc flex-col gap-1.5 pl-4 text-[13px] leading-relaxed text-foreground/80">
                        <li>Up to 4 members per workspace (1 owner + 3 collaborators)</li>
                        <li>Up to 50 documents (5 MB max per file)</li>
                        <li>25 daily file uploads with semantic search and knowledge graph indexing</li>
                      </ul>
                    </div>
                    {createError && (
                      <div
                        role="alert"
                        className="rounded-lg border border-destructive/40 bg-destructive/10 px-3.5 py-2.5 text-[13px] font-medium text-destructive"
                      >
                        {createError}
                      </div>
                    )}
                  </FieldGroup>

                  <DialogFooter className="flex-col-reverse gap-2 pt-2 sm:flex-row">
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => setCreateDialogOpen(false)}
                      className="h-10 border-border bg-card px-4 text-sm font-medium text-foreground hover:bg-secondary"
                    >
                      Cancel
                    </Button>
                    <Button type="submit" disabled={creating} className="h-10 bg-primary px-4 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
                      {creating && <Spinner data-icon="inline-start" />}
                      <span>
                        {creating ? 'Creating Workspace...' : 'Create & Open Workspace'}
                      </span>
                    </Button>
                  </DialogFooter>
                </form>
              </DialogContent>
            </Dialog>
          </div>
        </div>

        {statusMessage && (
          <div
            role="status"
            className="kc-fade-in-smooth flex items-center justify-between gap-2.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-3 text-sm font-medium text-foreground"
          >
            <div className="flex items-center gap-2.5">
              <CheckCircle2Icon className="size-4 shrink-0 text-emerald-400" aria-hidden="true" />
              <span>{statusMessage}</span>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => setStatusMessage(null)}
              className="text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </Button>
          </div>
        )}

        {deleteError && (
          <div
            role="alert"
            className="kc-fade-in-smooth flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm font-medium text-destructive"
          >
            <span>{deleteError}</span>
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={() => setDeleteError(null)}
              className="text-xs text-destructive hover:bg-destructive/15"
            >
              Dismiss
            </Button>
          </div>
        )}

        {syncError && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-3 text-sm font-medium text-destructive"
          >
            <span>{syncError}</span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void handleSyncProjects(true)}
              className="h-8 border-destructive/40 bg-transparent px-3 text-[13px] font-medium text-destructive hover:bg-destructive/15"
            >
              Retry sync
            </Button>
          </div>
        )}

        {/* Search & Role Filter Bar */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <InputGroup className="h-10 w-full rounded-lg border border-border bg-card shadow-xs focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/25 sm:max-w-md">
            <InputGroupAddon align="inline-start" className="pl-3">
              <SearchIcon className="size-4 text-foreground/70" />
            </InputGroupAddon>
            <InputGroupInput
              placeholder="Search workspaces by title or description..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              aria-label="Search workspaces"
              className="h-10 border-0 bg-transparent text-sm text-foreground placeholder:text-foreground/55 focus-visible:border-0 focus-visible:ring-0"
            />
            {searchQuery && (
              <InputGroupAddon align="inline-end" className="pr-2">
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  className="rounded px-2 py-0.5 text-xs font-medium text-foreground/80 hover:bg-muted hover:text-foreground"
                  aria-label="Clear search"
                >
                  Clear
                </button>
              </InputGroupAddon>
            )}
          </InputGroup>

          <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-border bg-card p-1">
            {(['all', 'owner', 'edit', 'view'] as const).map((role) => {
              const count =
                role === 'all'
                  ? store.projects.length
                  : store.projects.filter((p) => p.role === role).length
              const isActive = roleFilter === role
              const label =
                role === 'all'
                  ? 'All Workspaces'
                  : role === 'owner'
                    ? 'Owner'
                    : role === 'edit'
                      ? 'Editor'
                      : 'Viewer'

              return (
                <button
                  key={role}
                  type="button"
                  onClick={() => setRoleFilter(role)}
                  className={cn(
                    'flex items-center gap-2 rounded-md px-3 py-1.5 text-[13px] font-medium transition-all',
                    isActive
                      ? 'border border-border bg-secondary text-foreground shadow-xs'
                      : 'border border-transparent text-foreground/75 hover:bg-muted/60 hover:text-foreground',
                  )}
                >
                  <span>{label}</span>
                  <span
                    className={cn(
                      'rounded-full px-2 py-0.5 text-xs font-medium tabular-nums',
                      isActive
                        ? 'bg-primary/15 text-primary'
                        : 'bg-muted text-foreground/80',
                    )}
                  >
                    {count}
                  </span>
                </button>
              )
            })}
          </div>
        </div>

        {/* Workspaces Grid */}
        {syncing && !hasInitialSynced && store.projects.length === 0 ? (
          <div
            role="status"
            aria-label="Loading project workspaces"
            className="flex flex-col gap-5"
          >
            <div className="flex items-center justify-between">
              <GraphLoader variant="inline" label="Syncing your project workspaces…" />
            </div>
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
              {[0, 1, 2].map((idx) => (
                <div
                  key={idx}
                  className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5"
                >
                  <div className="flex items-center justify-between">
                    <Skeleton className="h-5 w-16" />
                    <Skeleton className="h-4 w-24" />
                  </div>
                  <div className="flex flex-col gap-2">
                    <Skeleton className="h-5 w-44" />
                    <Skeleton className="h-9 w-full" />
                  </div>
                  <Skeleton className="h-10 w-full rounded-lg" />
                  <div className="flex items-center justify-between border-t border-border/60 pt-3">
                    <Skeleton className="h-4 w-28" />
                    <Skeleton className="h-4 w-24" />
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : filteredProjects.length === 0 ? (
          <Empty className="my-8 rounded-xl border border-dashed border-border bg-card/80 py-16 shadow-xs">
            <EmptyHeader>
              <EmptyMedia variant="icon" className="size-11 rounded-xl border border-border bg-secondary text-primary">
                <FolderKanbanIcon className="size-5" />
              </EmptyMedia>
              <EmptyTitle className="text-lg font-semibold text-foreground">No matching workspaces</EmptyTitle>
              <EmptyDescription className="max-w-md text-[14px] leading-relaxed text-foreground/80">
                {searchQuery
                  ? `No workspaces found matching "${searchQuery}". Clear your search or change the filter.`
                  : 'Create a new project workspace to upload documents, invite collaborators, and start querying with source-scoped citations.'}
              </EmptyDescription>
            </EmptyHeader>
            <EmptyContent className="mt-3 flex flex-wrap items-center justify-center gap-2.5">
              <Button asChild variant="outline" className="h-10 px-4 text-sm font-semibold">
                <Link to="/canvas/new">
                  <PenToolIcon data-icon="inline-start" />
                  Start Discovery Canvas
                </Link>
              </Button>
              <Button onClick={() => setCreateDialogOpen(true)} className="h-10 bg-primary px-4 text-sm font-semibold text-primary-foreground hover:bg-primary/90">
                <PlusIcon data-icon="inline-start" />
                New Project Workspace
              </Button>
            </EmptyContent>
          </Empty>
        ) : (
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
            {filteredProjects.map((project) => {
              const projectDocs = store.documents.filter(
                (d) => d.project_uuid === project.project_uuid,
              )
              const projectConvos = store.conversations.filter(
                (c) => c.project_uuid === project.project_uuid,
              )
              const docCount =
                projectDocs.length > 0 ? projectDocs.length : (project.doc_count ?? 0)
              const convoCount =
                projectConvos.length > 0 ? projectConvos.length : (project.convo_count ?? 0)
              const memberCount = project.member_count ?? 1

              return (
                <Card
                  key={project.project_uuid}
                  className="group relative flex flex-col justify-between rounded-xl border border-border bg-card p-0 shadow-card transition-all duration-200 hover:border-primary/60 hover:bg-[color-mix(in_oklab,var(--card),var(--primary)_4%)] hover:shadow-elevated"
                >
                  <CardHeader className="flex flex-col gap-3 p-5">
                    <div className="flex items-center justify-between gap-2">
                      {project.role === 'owner' ? (
                        <span className="inline-flex items-center gap-1.5 rounded-md border border-primary/40 bg-primary/15 px-2.5 py-0.5 text-xs font-semibold text-primary">
                          <span className="size-1.5 rounded-full bg-primary" />
                          Owner
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 rounded-md border border-border bg-secondary px-2.5 py-0.5 text-xs font-medium text-foreground/90">
                          {project.role === 'edit' ? 'Editor' : 'Viewer'}
                        </span>
                      )}
                      <span className="text-[13px] font-medium text-foreground/75 tabular-nums">
                        {new Date(project.created_at).toLocaleDateString(undefined, {
                          month: 'short',
                          day: 'numeric',
                          year: 'numeric',
                        })}
                      </span>
                    </div>

                    <div className="flex flex-col gap-1.5">
                      <CardTitle className="text-base font-semibold leading-snug tracking-tight text-foreground transition-colors group-hover:text-primary">
                        <Link
                          to={`/projects/${project.project_uuid}`}
                          className="rounded-xl after:absolute after:inset-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                        >
                          {project.name}
                        </Link>
                      </CardTitle>

                      <CardDescription className="line-clamp-2 min-h-[2.625rem] text-[14px] leading-relaxed text-foreground/80">
                        {project.description || 'No description provided.'}
                      </CardDescription>
                    </div>
                  </CardHeader>

                  <CardContent className="px-5 pb-4 pt-0">
                    <div className="rounded-lg border border-border/80 bg-muted/70 px-3 py-2.5">
                      <div className="grid grid-cols-3 gap-2 text-[13px]">
                        <div className="flex items-center gap-1.5" title="Uploaded documents">
                          <FileTextIcon className="size-3.5 shrink-0 text-sky-400" />
                          <span className="truncate font-semibold text-foreground tabular-nums">
                            {docCount}{' '}
                            <span className="font-normal text-foreground/75">
                              {docCount === 1 ? 'doc' : 'docs'}
                            </span>
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5" title="Conversations in project">
                          <MessageSquareIcon className="size-3.5 shrink-0 text-indigo-400" />
                          <span className="truncate font-semibold text-foreground tabular-nums">
                            {convoCount}{' '}
                            <span className="font-normal text-foreground/75">
                              {convoCount === 1 ? 'chat' : 'chats'}
                            </span>
                          </span>
                        </div>
                        <div className="flex items-center gap-1.5" title="Team members">
                          <UsersIcon className="size-3.5 shrink-0 text-emerald-400" />
                          <span className="truncate font-semibold text-foreground tabular-nums">
                            {memberCount}{' '}
                            <span className="font-normal text-foreground/75">
                              {memberCount === 1 ? 'member' : 'members'}
                            </span>
                          </span>
                        </div>
                      </div>
                    </div>
                  </CardContent>

                  <CardFooter className="flex items-center justify-between border-t border-border/80 bg-transparent px-5 py-3.5 text-[13px]">
                    <div className="relative z-10 flex items-center gap-1.5">
                      <span className="text-[13px] font-medium text-foreground/75">
                        Shared workspace
                      </span>
                      <CopyButton
                        value={
                          typeof window !== 'undefined'
                            ? `${window.location.origin}/projects/${project.project_uuid}`
                            : `/projects/${project.project_uuid}`
                        }
                        ariaLabel={`Copy link to ${project.name}`}
                      />
                      {project.role === 'owner' && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-xs"
                          disabled={deletingProjectId === project.project_uuid}
                          aria-label={`Delete workspace ${project.name}`}
                          title="Delete workspace"
                          data-testid={`kc-delete-project-${project.project_uuid}`}
                          onClick={(e) => {
                            e.preventDefault()
                            e.stopPropagation()
                            setDeleteError(null)
                            setProjectToDelete(project)
                          }}
                          className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                        >
                          {deletingProjectId === project.project_uuid ? (
                            <Spinner className="size-3.5 text-destructive" />
                          ) : (
                            <Trash2Icon className="size-3.5" />
                          )}
                        </Button>
                      )}
                    </div>
                    <span className="inline-flex items-center gap-1 text-[13px] font-semibold text-primary transition-transform group-hover:translate-x-0.5">
                      Open Workspace
                      <ArrowUpRightIcon className="size-3.5" />
                    </span>
                  </CardFooter>
                </Card>
              )
            })}
          </div>
        )}
      </main>

      <ConfirmDialog
        open={Boolean(projectToDelete)}
        onOpenChange={(open) => {
          if (!open) {
            setProjectToDelete(null)
          }
        }}
        title={
          projectToDelete
            ? `Delete "${projectToDelete.name}"?`
            : 'Delete workspace?'
        }
        description={
          projectToDelete ? (
            <span>
              This will permanently remove{' '}
              <strong className="font-semibold text-foreground">
                {projectToDelete.name}
              </strong>{' '}
              along with its uploaded documents, conversations, discovery canvases, and
              knowledge graph. This action cannot be undone.
            </span>
          ) : (
            'This action cannot be undone.'
          )
        }
        confirmLabel="Delete Workspace"
        cancelLabel="Cancel"
        variant="destructive"
        loading={Boolean(deletingProjectId)}
        theme={store.theme}
        confirmTestId="kc-confirm-delete-project-btn"
        onConfirm={handleConfirmDeleteProject}
      />
    </div>
  )
}
export default ProjectsPage
