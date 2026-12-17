import React, { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import {
  AlertTriangleIcon,
  ArchiveIcon,
  ArrowLeftIcon,
  BookOpenIcon,
  CheckCircle2Icon,
  DatabaseIcon,
  DownloadIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
  FolderUpIcon,
  GitBranchIcon,
  ImageIcon,
  LayersIcon,
  MessageSquareIcon,
  MoonIcon,
  NetworkIcon,
  PlusIcon,
  SearchIcon,
  SunIcon,
  Trash2Icon,
  UploadIcon,
  XIcon,
} from 'lucide-react'
import {
  BrandGlyph,
  PatternDotGrid,
  ScrollProgressIndicator,
} from '../components/patterns/GraphPatterns'
import { ConfirmDialog } from '../components/shared/ConfirmDialog'
import { CopyButton } from '../components/shared/CopyButton'
import { LastUpdatedBadge } from '../components/shared/LastUpdatedBadge'
import { ProjectVaultDialog } from '../components/vault/ProjectVaultDialog'
import { Badge } from '../components/ui/badge'
import { Button } from '../components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../components/ui/dialog'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '../components/ui/empty'
import { Input } from '../components/ui/input'
import { Progress } from '../components/ui/progress'
import { Skeleton } from '../components/ui/skeleton'
import { Spinner } from '../components/ui/spinner'
import { useAuth } from '../lib/auth'
import {
  SUPPORTED_EXTENSIONS,
  addArtifactToKbApi,
  cancelJobApi,
  checkDocumentConflictsApi,
  deleteDocumentApi,
  exportArtifactApi,
  fetchDocumentChunksApi,
  fetchKnowledgeBaseStatsApi,
  fetchProjectArtifactsApi,
  fetchProjectDocumentsApi,
  fetchProjectJobsApi,
  getEffectiveIdToken,
  type ArtifactExportFormat,
  type ArtifactRecord,
  type DocumentChunkRecord,
  type JobStatusRecord,
  type KnowledgeBaseStatsRecord,
} from '../lib/api'
import {
  enqueueWorkspaceDocuments,
  loadWorkspaceState,
  mapApiDocumentToWorkspace,
  runThemeViewTransition,
  saveWorkspaceState,
  setAppTheme,
  subscribeAppTheme,
  syncProjectsWithBackend,
  syncProjectWorkspaceData,
  type WorkspaceDocument,
} from '../lib/workspaceStore'
import { cn } from '../lib/utils'

const LazyKnowledgeGraphSection = React.lazy(
  () => import('../components/knowledge-graph/KnowledgeGraphSection'),
)

type DocCategoryFilter = 'all' | 'document' | 'table' | 'visual'

export function KnowledgeBasePage(): React.ReactElement {
  const { projectId } = useParams<{ projectId: string }>()
  const navigate = useNavigate()
  const { user } = useAuth()

  const [store, setStore] = useState(() => loadWorkspaceState())
  const [loading, setLoading] = useState(true)
  const [pageError, setPageError] = useState<string | null>(null)
  const [statusBanner, setStatusBanner] = useState<{
    kind: 'ok' | 'err'
    text: string
  } | null>(null)

  const [searchQuery, setSearchQuery] = useState('')
  const [categoryFilter, setCategoryFilter] = useState<DocCategoryFilter>('all')

  // Upload & background jobs state
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [uploading, setUploading] = useState(false)
  const [activeJobs, setActiveJobs] = useState<JobStatusRecord[]>([])
  const [cancellingJobId, setCancellingJobId] = useState<string | null>(null)
  const [vaultDialogOpen, setVaultDialogOpen] = useState(false)
  const [vaultInitialTab, setVaultInitialTab] = useState<'export' | 'import'>('export')

  // Passage Inspector modal state
  const [inspectorOpen, setInspectorOpen] = useState(false)
  const [inspectedDoc, setInspectedDoc] = useState<WorkspaceDocument | null>(null)
  const [inspectedChunks, setInspectedChunks] = useState<DocumentChunkRecord[]>([])
  const [loadingChunks, setLoadingChunks] = useState(false)
  const [chunkSearchQuery, setChunkSearchQuery] = useState('')

  // Conflict Check modal state
  const [conflictModalOpen, setConflictModalOpen] = useState(false)
  const [conflictTargetDoc, setConflictTargetDoc] = useState<WorkspaceDocument | null>(null)
  const [conflictItems, setConflictItems] = useState<
    Array<{
      node_uuid: string
      node_name: string
      chunk_id: string
      severity: string
      explanation: string
    }>
  >([])
  const [checkingConflicts, setCheckingConflicts] = useState(false)

  // Delete confirmation modal state
  const [deleteTargetDoc, setDeleteTargetDoc] = useState<WorkspaceDocument | null>(null)
  const [deletingDocId, setDeletingDocId] = useState<string | null>(null)

  // Project artifacts (can be promoted into Knowledge Base)
  const [artifacts, setArtifacts] = useState<ArtifactRecord[]>([])
  const [promotingArtifactId, setPromotingArtifactId] = useState<string | null>(null)

  // Real Knowledge Graph & corpus stats
  const [kbStats, setKbStats] = useState<KnowledgeBaseStatsRecord | null>(null)

  // Interactive Knowledge Graph section state
  const [graphExpanded, setGraphExpanded] = useState(true)
  const [graphRefreshNonce, setGraphRefreshNonce] = useState(0)
  const graphSectionRef = useRef<HTMLDivElement | null>(null)

  const scrollToKnowledgeGraph = (): void => {
    setGraphExpanded(true)
    window.requestAnimationFrame(() => {
      graphSectionRef.current?.scrollIntoView({
        behavior: 'smooth',
        block: 'start',
      })
    })
  }

  const updateStore = (updater: (prev: typeof store) => typeof store): void => {
    setStore((prev) => {
      const next = updater(prev)
      saveWorkspaceState(next)
      return next
    })
  }

  useEffect(() => {
    return subscribeAppTheme((nextTheme) => {
      setStore((prev) =>
        prev.theme === nextTheme ? prev : { ...prev, theme: nextTheme },
      )
    })
  }, [])

  const toggleTheme = (e: React.MouseEvent<HTMLButtonElement>): void => {
    void runThemeViewTransition(e, () => {
      const nextTheme: 'dark' | 'light' =
        store.theme === 'dark' ? 'light' : 'dark'
      const next = { ...store, theme: nextTheme }
      setStore(next)
      saveWorkspaceState(next)
      setAppTheme(nextTheme)
    })
  }

  const project = useMemo(
    () => store.projects.find((p) => p.project_uuid === projectId),
    [store.projects, projectId],
  )

  const allProjectDocuments = useMemo(
    () =>
      store.documents.filter(
        (d) => d.project_uuid === (project?.project_uuid || projectId),
      ),
    [store.documents, project, projectId],
  )

  const readyDocuments = useMemo(
    () => allProjectDocuments.filter((d) => d.status === 'ready'),
    [allProjectDocuments],
  )

  const hasInFlightDocs = useMemo(
    () =>
      allProjectDocuments.some((d) =>
        ['pending', 'uploaded', 'processing'].includes(String(d.status)),
      ),
    [allProjectDocuments],
  )

  // Hydrate project + documents + artifacts from backend
  useEffect(() => {
    if (!projectId) {
      setLoading(false)
      return
    }
    let cancelled = false
    setLoading(true)
    setPageError(null)
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) {
      setLoading(false)
      return
    }

    const loadKbData = async (): Promise<void> => {
      try {
        let currentState = loadWorkspaceState()
        let hasProject = currentState.projects.some(
          (p) => p.project_uuid === projectId,
        )
        if (!hasProject) {
          const mergedProjects = await syncProjectsWithBackend(token, currentState)
          if (cancelled) return
          updateStore((prev) => ({
            ...prev,
            projects: mergedProjects,
          }))
          hasProject = mergedProjects.some((p) => p.project_uuid === projectId)
        }
        if (!hasProject) {
          if (!cancelled) setLoading(false)
          return
        }

        const [
          { documents: mappedDocs, conversations: mappedConvos },
          artList,
          jobList,
          statsData,
        ] = await Promise.all([
          syncProjectWorkspaceData(token, projectId),
          fetchProjectArtifactsApi(token, projectId).catch(() => []),
          fetchProjectJobsApi(token, projectId, true).catch(() => []),
          fetchKnowledgeBaseStatsApi(token, projectId).catch(() => null),
        ])
        if (cancelled) return

        setArtifacts(artList)
        setActiveJobs(jobList)
        setKbStats(statsData)
        updateStore((prev) => ({
          ...prev,
          documents: [
            ...mappedDocs,
            ...prev.documents.filter((d) => d.project_uuid !== projectId),
          ],
          conversations: [
            ...mappedConvos,
            ...prev.conversations.filter((c) => c.project_uuid !== projectId),
          ],
        }))
      } catch (err) {
        if (!cancelled) {
          setPageError(
            err instanceof Error
              ? err.message
              : 'Unable to load Knowledge Base documents.',
          )
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    void loadKbData()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, user?.idToken])

  // Poll while documents or background jobs are active
  useEffect(() => {
    if (!projectId || (!hasInFlightDocs && activeJobs.length === 0)) {
      return undefined
    }
    const token = getEffectiveIdToken(user?.idToken)
    if (!token) return undefined
    let cancelled = false
    const timer = window.setInterval(() => {
      void Promise.all([
        fetchProjectDocumentsApi(token, projectId),
        fetchProjectJobsApi(token, projectId, true).catch(() => []),
        fetchKnowledgeBaseStatsApi(token, projectId).catch(() => null),
      ])
        .then(([apiDocs, jobs, statsData]) => {
          if (cancelled) return
          const mapped = apiDocs.map(mapApiDocumentToWorkspace)
          setActiveJobs(jobs)
          if (statsData) setKbStats(statsData)
          updateStore((prev) => ({
            ...prev,
            documents: [
              ...mapped,
              ...prev.documents.filter((d) => d.project_uuid !== projectId),
            ],
          }))
        })
        .catch(() => { })
    }, 2500)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, hasInFlightDocs, activeJobs.length, user?.idToken])

  // Keep Knowledge Graph synchronized when indexing finishes or graph telemetry changes during polling
  const isPollingCorpus = hasInFlightDocs || activeJobs.length > 0
  const prevGraphSyncRef = useRef<{
    projectId: string | undefined
    hasInFlightDocs: boolean
    isPolling: boolean
    totalNodes: number | null
    totalRelationships: number | null
  }>({
    projectId,
    hasInFlightDocs,
    isPolling: isPollingCorpus,
    totalNodes: kbStats?.total_nodes ?? null,
    totalRelationships: kbStats?.total_relationships ?? null,
  })

  useEffect(() => {
    const prev = prevGraphSyncRef.current
    const currentNodes = kbStats?.total_nodes ?? null
    const currentRels = kbStats?.total_relationships ?? null

    if (prev.projectId !== projectId) {
      prevGraphSyncRef.current = {
        projectId,
        hasInFlightDocs,
        isPolling: isPollingCorpus,
        totalNodes: currentNodes,
        totalRelationships: currentRels,
      }
      return
    }

    const finishedInFlight = prev.hasInFlightDocs && !hasInFlightDocs
    const statsChangedDuringPolling =
      (isPollingCorpus || prev.isPolling) &&
      prev.totalNodes !== null &&
      prev.totalRelationships !== null &&
      currentNodes !== null &&
      currentRels !== null &&
      (prev.totalNodes !== currentNodes || prev.totalRelationships !== currentRels)

    prevGraphSyncRef.current = {
      projectId,
      hasInFlightDocs,
      isPolling: isPollingCorpus,
      totalNodes: currentNodes,
      totalRelationships: currentRels,
    }

    if (finishedInFlight || statsChangedDuringPolling) {
      setGraphRefreshNonce((n) => n + 1)
    }
  }, [
    projectId,
    hasInFlightDocs,
    isPollingCorpus,
    kbStats?.total_nodes,
    kbStats?.total_relationships,
  ])

  const filteredDocuments = useMemo(() => {
    return allProjectDocuments.filter((doc) => {
      if (categoryFilter === 'table' && doc.doc_kind !== 'table') return false
      if (
        categoryFilter === 'visual' &&
        !['architecture_diagram', 'photo', 'screenshot'].includes(doc.doc_kind)
      ) {
        return false
      }
      if (
        categoryFilter === 'document' &&
        ['table', 'architecture_diagram', 'photo', 'screenshot'].includes(
          doc.doc_kind,
        )
      ) {
        return false
      }

      if (!searchQuery.trim()) return true
      const q = searchQuery.trim().toLowerCase()
      return (
        doc.filename.toLowerCase().includes(q) ||
        (doc.description || '').toLowerCase().includes(q)
      )
    })
  }, [allProjectDocuments, categoryFilter, searchQuery])

  const totalPagesIndexed = useMemo(
    () =>
      readyDocuments.reduce((sum, doc) => sum + (doc.page_count || 1), 0),
    [readyDocuments],
  )

  const totalSizeBytes = useMemo(
    () =>
      allProjectDocuments.reduce((sum, doc) => sum + (doc.size_bytes || 0), 0),
    [allProjectDocuments],
  )

  const latestDocUpdatedAt = useMemo(() => {
    if (allProjectDocuments.length === 0) return project?.created_at ?? null
    return allProjectDocuments.reduce<string | null>((latest, doc) => {
      if (!doc.created_at) return latest
      if (!latest || doc.created_at > latest) return doc.created_at
      return latest
    }, project?.created_at ?? null)
  }, [allProjectDocuments, project?.created_at])

  const handleUploadFiles = async (files: FileList | null): Promise<void> => {
    if (!files || files.length === 0 || !project) return
    setUploading(true)
    setStatusBanner(null)
    try {
      const { uploaded, errors } = await enqueueWorkspaceDocuments(
        user?.idToken,
        project.project_uuid,
        Array.from(files),
        (statusText) => setStatusBanner({ kind: 'ok', text: statusText }),
      )

      const token = getEffectiveIdToken(user?.idToken)
      if (token) {
        const [apiDocs, jobs, statsData] = await Promise.all([
          fetchProjectDocumentsApi(token, project.project_uuid).catch(() => null),
          fetchProjectJobsApi(token, project.project_uuid, true).catch(() => null),
          fetchKnowledgeBaseStatsApi(token, project.project_uuid).catch(() => null),
        ])
        if (jobs) setActiveJobs(jobs)
        if (statsData) setKbStats(statsData)
        if (apiDocs) {
          const mapped = apiDocs.map(mapApiDocumentToWorkspace)
          updateStore((prev) => ({
            ...prev,
            documents: [
              ...mapped,
              ...prev.documents.filter(
                (d) => d.project_uuid !== project.project_uuid,
              ),
            ],
          }))
        }
      } else if (uploaded.length > 0) {
        updateStore((prev) => ({
          ...prev,
          documents: [
            ...uploaded,
            ...prev.documents.filter(
              (existing) =>
                !uploaded.some((u) => u.doc_uuid === existing.doc_uuid),
            ),
          ],
        }))
      }

      if (errors.length > 0 && uploaded.length === 0) {
        setStatusBanner({
          kind: 'err',
          text: errors.join(' '),
        })
      } else if (errors.length > 0) {
        setStatusBanner({
          kind: 'err',
          text: `Queued ${uploaded.map((d) => d.filename).join(', ')}. Some files could not be uploaded: ${errors.join(' ')}`,
        })
      } else if (uploaded.length > 0) {
        setStatusBanner({
          kind: 'ok',
          text: `Queued ${uploaded.map((d) => d.filename).join(', ')} for background indexing. Processing continues even if you refresh or leave this page.`,
        })
      }
    } catch (err) {
      setStatusBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Document upload failed.',
      })
    } finally {
      setUploading(false)
    }
  }

  const handleCancelJob = async (jobId: string): Promise<void> => {
    const token = getEffectiveIdToken(user?.idToken)
    if (!token || !project) return
    setCancellingJobId(jobId)
    try {
      await cancelJobApi(token, jobId)
      const [apiDocs, jobs, statsData] = await Promise.all([
        fetchProjectDocumentsApi(token, project.project_uuid).catch(() => null),
        fetchProjectJobsApi(token, project.project_uuid, true).catch(() => []),
        fetchKnowledgeBaseStatsApi(token, project.project_uuid).catch(() => null),
      ])
      setActiveJobs(jobs)
      if (statsData) setKbStats(statsData)
      if (apiDocs) {
        const mapped = apiDocs.map(mapApiDocumentToWorkspace)
        updateStore((prev) => ({
          ...prev,
          documents: [
            ...mapped,
            ...prev.documents.filter(
              (d) => d.project_uuid !== project.project_uuid,
            ),
          ],
        }))
      }
      setStatusBanner({
        kind: 'ok',
        text: 'Cancellation requested for the background indexing job.',
      })
    } catch (err) {
      setStatusBanner({
        kind: 'err',
        text:
          err instanceof Error
            ? err.message
            : 'Unable to cancel background job.',
      })
    } finally {
      setCancellingJobId(null)
    }
  }

  const handleOpenInspector = async (doc: WorkspaceDocument): Promise<void> => {
    if (!project) return
    setInspectedDoc(doc)
    setChunkSearchQuery('')
    setInspectorOpen(true)
    setLoadingChunks(true)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to inspect document passages.')
      const chunks = await fetchDocumentChunksApi(
        token,
        project.project_uuid,
        doc.doc_uuid,
      )
      setInspectedChunks(chunks)
    } catch (err) {
      setStatusBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to load passages.',
      })
      setInspectedChunks([])
    } finally {
      setLoadingChunks(false)
    }
  }

  const handleCheckConflicts = async (doc: WorkspaceDocument): Promise<void> => {
    if (!project) return
    setConflictTargetDoc(doc)
    setConflictItems([])
    setConflictModalOpen(true)
    setCheckingConflicts(true)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to run conflict analysis.')
      const res = await checkDocumentConflictsApi(
        token,
        project.project_uuid,
        doc.doc_uuid,
      )
      setConflictItems(res.conflicts || [])
    } catch (err) {
      setStatusBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Conflict check failed.',
      })
      setConflictModalOpen(false)
    } finally {
      setCheckingConflicts(false)
    }
  }

  const handleConfirmDeleteDocument = async (): Promise<void> => {
    if (!project || !deleteTargetDoc) return
    const target = deleteTargetDoc
    setDeletingDocId(target.doc_uuid)
    setPageError(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required to delete document.')
      await deleteDocumentApi(token, project.project_uuid, target.doc_uuid)
      updateStore((prev) => ({
        ...prev,
        documents: prev.documents.filter((d) => d.doc_uuid !== target.doc_uuid),
        conversations: prev.conversations.map((c) => ({
          ...c,
          excluded_doc_uuids: c.excluded_doc_uuids.filter(
            (id) => id !== target.doc_uuid,
          ),
        })),
      }))
      setDeleteTargetDoc(null)
      setGraphRefreshNonce((n) => n + 1)
      void fetchKnowledgeBaseStatsApi(token, project.project_uuid)
        .then((statsData) => setKbStats(statsData))
        .catch(() => {})
      setStatusBanner({
        kind: 'ok',
        text: `Deleted "${target.filename}" and purged its passages and orphaned entities from Semantic Search and the Knowledge Graph.`,
      })
    } catch (err) {
      setStatusBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to delete document.',
      })
    } finally {
      setDeletingDocId(null)
    }
  }

  const handlePromoteArtifact = async (art: ArtifactRecord): Promise<void> => {
    if (!project) return
    setPromotingArtifactId(art.artifact_uuid)
    setStatusBanner(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required.')
      const docRecord = await addArtifactToKbApi(
        token,
        project.project_uuid,
        art.artifact_uuid,
      )
      const mapped = mapApiDocumentToWorkspace(docRecord)
      updateStore((prev) => ({
        ...prev,
        documents: [
          mapped,
          ...prev.documents.filter((d) => d.doc_uuid !== mapped.doc_uuid),
        ],
      }))
      setGraphRefreshNonce((n) => n + 1)
      void fetchKnowledgeBaseStatsApi(token, project.project_uuid)
        .then((statsData) => setKbStats(statsData))
        .catch(() => {})
      setStatusBanner({
        kind: 'ok',
        text: `Added artifact "${art.title}" (${mapped.filename}) to the Knowledge Base.`,
      })
    } catch (err) {
      setStatusBanner({
        kind: 'err',
        text:
          err instanceof Error
            ? err.message
            : 'Failed to add artifact to Knowledge Base.',
      })
    } finally {
      setPromotingArtifactId(null)
    }
  }

  const handleInstallArtifact = async (
    artifactUuid: string,
    format: ArtifactExportFormat,
  ): Promise<void> => {
    if (!project) return
    try {
      const token = getEffectiveIdToken(user?.idToken)
      if (!token) throw new Error('Authentication required.')
      const { blob, filename } = await exportArtifactApi(
        token,
        project.project_uuid,
        artifactUuid,
        format,
      )
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      setStatusBanner({
        kind: 'ok',
        text: `Installed ${filename}.`,
      })
    } catch (err) {
      setStatusBanner({
        kind: 'err',
        text: err instanceof Error ? err.message : 'Failed to install artifact.',
      })
    }
  }

  const topNodeTypesLabel = useMemo(() => {
    const entries = Object.entries(kbStats?.node_types ?? {})
      .filter(([, count]) => count > 0)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 3)
    if (entries.length === 0) return 'Entities extracted from project sources'
    return entries.map(([label, count]) => `${label} (${count})`).join(' · ')
  }, [kbStats])

  const topRelTypesLabel = useMemo(() => {
    const entries = Object.entries(kbStats?.relationship_types ?? {})
      .filter(([, count]) => count > 0)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 2)
    if (entries.length === 0) {
      return 'Deleting a source purges its passages & graph links'
    }
    return entries
      .map(([label, count]) => `${label.replace(/_/g, ' ').toLowerCase()} (${count})`)
      .join(' · ')
  }, [kbStats])

  const filteredChunks = useMemo(() => {
    if (!chunkSearchQuery.trim()) return inspectedChunks
    const q = chunkSearchQuery.trim().toLowerCase()
    return inspectedChunks.filter(
      (c) =>
        c.text.toLowerCase().includes(q) ||
        c.heading_path.toLowerCase().includes(q) ||
        c.page_label.toLowerCase().includes(q),
    )
  }, [inspectedChunks, chunkSearchQuery])

  if (!project) {
    if (loading) {
      return (
        <div
          data-workspace-theme={store.theme}
          role="status"
          aria-label="Loading Knowledge Base"
          className="flex min-h-screen flex-col bg-background text-foreground"
        >
          <div className="border-b border-border bg-card/90 px-4 py-3 sm:px-6">
            <div className="mx-auto flex max-w-6xl items-center justify-between">
              <Skeleton className="h-5 w-60" />
              <Skeleton className="h-8 w-36" />
            </div>
          </div>
          <main
            id="main-content"
            tabIndex={-1}
            className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-4 py-6 outline-none sm:px-6 sm:py-8"
          >
            <Skeleton className="h-10 w-72" />
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Skeleton className="h-28 rounded-lg" />
              <Skeleton className="h-28 rounded-lg" />
              <Skeleton className="h-28 rounded-lg" />
              <Skeleton className="h-28 rounded-lg" />
            </div>
            <Skeleton className="h-64 w-full rounded-lg" />
            <span className="sr-only">Loading Knowledge Base...</span>
          </main>
        </div>
      )
    }
    return (
      <div
        data-workspace-theme={store.theme}
        className="flex min-h-screen flex-col items-center justify-center bg-background p-6 text-foreground"
      >
        <main id="main-content" tabIndex={-1} className="outline-none">
          <Empty className="max-w-md border border-border bg-card p-8">
            <EmptyHeader>
              <EmptyTitle>Project workspace not found</EmptyTitle>
              <EmptyDescription>
                {pageError ||
                  `No workspace matches UUID "${projectId}". Return to your workspaces dashboard.`}
              </EmptyDescription>
            </EmptyHeader>
            <EmptyContent>
              <Button onClick={() => navigate('/projects')}>
                <ArrowLeftIcon data-icon="inline-start" />
                Back to Workspaces
              </Button>
            </EmptyContent>
          </Empty>
        </main>
      </div>
    )
  }

  return (
    <div
      data-workspace-theme={store.theme}
      className="relative flex min-h-screen flex-col bg-background text-foreground"
    >
      <PatternDotGrid className="pointer-events-none fixed inset-0 opacity-25" />

      {/* Top Navigation Header */}
      <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center justify-between gap-3 border-b border-border bg-card/90 px-4 backdrop-blur-md sm:px-6">
        <ScrollProgressIndicator />
        <nav
          aria-label="Breadcrumb"
          className="flex min-w-0 items-center gap-2 text-sm"
        >
          <Link
            to="/projects"
            className="flex shrink-0 items-center gap-1.5 text-foreground/75 transition-colors hover:text-foreground"
          >
            <BrandGlyph size={20} />
            <span className="font-medium">Workspaces</span>
          </Link>
          <span className="hidden text-muted-foreground/60 select-none sm:inline">/</span>
          <Link
            to={`/projects/${project.project_uuid}`}
            className="hidden max-w-44 truncate font-medium text-foreground/75 transition-colors hover:text-foreground md:inline"
          >
            {project.name}
          </Link>
          <span className="hidden text-muted-foreground/60 select-none md:inline">/</span>
          <span className="flex min-w-0 items-center gap-1.5 font-semibold text-foreground">
            <DatabaseIcon className="size-4 shrink-0 text-primary" />
            <span className="truncate">Knowledge Base</span>
          </span>
        </nav>

        <div className="flex shrink-0 items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              setVaultInitialTab('export')
              setVaultDialogOpen(true)
            }}
            data-testid="kc-kb-vault-btn"
          >
            <ArchiveIcon data-icon="inline-start" />
            <span className="hidden sm:inline">Project Vault</span>
          </Button>

          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => navigate(`/projects/${project.project_uuid}`)}
            data-testid="kc-kb-back-to-chat-btn"
          >
            <MessageSquareIcon data-icon="inline-start" />
            <span>Back to Agent Chat</span>
          </Button>

          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={toggleTheme}
            aria-label={
              store.theme === 'dark'
                ? 'Switch workspace to light mode'
                : 'Switch workspace to dark mode'
            }
          >
            {store.theme === 'dark' ? <SunIcon /> : <MoonIcon />}
          </Button>
        </div>
      </header>

      {/* Main Content */}
      <main
        id="main-content"
        tabIndex={-1}
        className="relative z-10 mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-4 py-6 outline-none sm:px-6 sm:py-8"
      >
        {/* Page Title + Upload Action Header */}
        <section
          aria-labelledby="kb-page-heading"
          className="flex flex-col justify-between gap-4 border-b border-border pb-6 sm:flex-row sm:items-end"
        >
          <div className="flex flex-col gap-2">
            <h1
              id="kb-page-heading"
              className="text-2xl font-semibold tracking-tight text-foreground sm:text-3xl"
            >
              Project Knowledge Base
            </h1>
            <p className="max-w-2xl text-[15px] leading-relaxed text-foreground/80">
              Manage all uploaded documents for{' '}
              <strong className="font-semibold text-foreground">
                {project.name}
              </strong>
              , inspect indexed page and paragraph passages (
              <span className="rounded bg-muted px-1.5 py-0.5 text-[13px] font-medium text-foreground">
                p. X, ¶ Y
              </span>
              ), and keep Semantic Search and the Knowledge Graph synchronized.
            </p>
            <LastUpdatedBadge date={latestDocUpdatedAt} label="Corpus updated" />
          </div>

          <div className="flex flex-wrap shrink-0 items-center gap-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                setVaultInitialTab('import')
                setVaultDialogOpen(true)
              }}
              data-testid="kc-kb-import-vault-btn"
            >
              <FolderUpIcon data-icon="inline-start" />
              <span>Import Vault (.zip)</span>
            </Button>

            <input
              ref={fileInputRef}
              type="file"
              multiple
              className="sr-only"
              onChange={(e) => {
                void handleUploadFiles(e.target.files)
                e.target.value = ''
              }}
            />
            <Button
              type="button"
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
              data-testid="kc-kb-upload-btn"
            >
              {uploading || hasInFlightDocs ? (
                <>
                  <Spinner className="size-4" />
                  <span>Indexing Documents...</span>
                </>
              ) : (
                <>
                  <UploadIcon data-icon="inline-start" />
                  <span>Upload Documents</span>
                </>
              )}
            </Button>
          </div>
        </section>

        {/* Status Banner */}
        {statusBanner && (
          <div
            role="status"
            className={cn(
              'flex items-center justify-between gap-3 rounded-lg border px-4 py-3 text-sm leading-snug',
              statusBanner.kind === 'ok'
                ? 'border-primary/40 bg-primary/10 text-foreground'
                : 'border-destructive/40 bg-destructive/10 text-destructive',
            )}
          >
            <div className="flex items-center gap-2.5">
              {statusBanner.kind === 'ok' ? (
                <CheckCircle2Icon className="size-4 shrink-0 text-primary" />
              ) : (
                <AlertTriangleIcon className="size-4 shrink-0 text-destructive" />
              )}
              <span>{statusBanner.text}</span>
            </div>
            <button
              type="button"
              onClick={() => setStatusBanner(null)}
              className="shrink-0 text-foreground/70 hover:text-foreground"
              aria-label="Dismiss notification"
            >
              <XIcon className="size-4" />
            </button>
          </div>
        )}

        {/* Corpus & Knowledge Graph Telemetry Strip */}
        <section
          aria-label="Knowledge Base Telemetry"
          className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
        >
          <div className="flex flex-col justify-between gap-3 rounded-xl border border-border bg-card p-5 shadow-2xs">
            <div className="flex items-center justify-between text-[13px] font-medium text-foreground/80">
              <span>Uploaded Documents</span>
              <FileTextIcon className="size-4 text-primary" />
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-2xl font-semibold tracking-tight text-foreground tabular-nums">
                {kbStats ? kbStats.ready_documents : readyDocuments.length}{' '}
                <span className="text-sm font-normal text-foreground/70">
                  / {project.max_docs}
                </span>
              </span>
              <span className="text-xs font-medium text-foreground/75 tabular-nums">
                {Math.round(
                  ((kbStats ? kbStats.ready_documents : readyDocuments.length) /
                    Math.max(1, project.max_docs)) *
                    100,
                )}
                % capacity
              </span>
            </div>
            <Progress
              value={Math.min(
                100,
                Math.round(
                  ((kbStats ? kbStats.ready_documents : readyDocuments.length) /
                    Math.max(1, project.max_docs)) *
                    100,
                ),
              )}
            />
          </div>

          <div className="flex flex-col justify-between gap-3 rounded-xl border border-border bg-card p-5 shadow-2xs">
            <div className="flex items-center justify-between text-[13px] font-medium text-foreground/80">
              <span>Indexed Passages &amp; Pages</span>
              <BookOpenIcon className="size-4 text-primary" />
            </div>
            <div className="flex items-baseline justify-between gap-2">
              <span
                className="text-2xl font-semibold tracking-tight text-foreground tabular-nums"
                data-testid="kc-kb-total-passages"
              >
                {kbStats ? kbStats.total_passages.toLocaleString() : totalPagesIndexed.toLocaleString()}{' '}
                <span className="text-sm font-normal text-foreground/70">
                  {kbStats ? 'passages' : 'pages'}
                </span>
              </span>
              <span className="text-xs font-medium text-foreground/75 tabular-nums">
                {((kbStats ? kbStats.total_size_bytes : totalSizeBytes) / 1024).toFixed(1)} KB
              </span>
            </div>
            <span className="text-[13px] leading-snug text-foreground/75 tabular-nums">
              {kbStats ? kbStats.total_pages : totalPagesIndexed} pages · Page &amp; paragraph citations active
            </span>
          </div>

          <button
            type="button"
            onClick={scrollToKnowledgeGraph}
            title="Jump to Knowledge Graph"
            className="flex w-full cursor-pointer flex-col justify-between gap-3 rounded-xl border border-border bg-card p-5 text-left shadow-2xs transition-colors hover:border-primary/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span className="flex w-full items-center justify-between text-[13px] font-medium text-foreground/80">
              <span>Knowledge Graph Nodes</span>
              <NetworkIcon className="size-4 text-primary" />
            </span>
            <span className="flex w-full items-baseline justify-between gap-2">
              <span
                className="text-2xl font-semibold tracking-tight text-foreground tabular-nums"
                data-testid="kc-kb-total-nodes"
              >
                {(kbStats?.total_nodes ?? 0).toLocaleString()}{' '}
                <span className="text-sm font-normal text-foreground/70">
                  nodes
                </span>
              </span>
              <Badge
                variant="secondary"
                className="border border-border/80 px-2 py-0.5 text-xs font-medium text-foreground/90 tabular-nums"
              >
                {kbStats?.node_types_count ?? 0}{' '}
                {(kbStats?.node_types_count ?? 0) === 1 ? 'type' : 'types'}
              </Badge>
            </span>
            <span className="line-clamp-1 text-[13px] leading-snug text-foreground/75">
              {topNodeTypesLabel}
            </span>
          </button>

          <button
            type="button"
            onClick={scrollToKnowledgeGraph}
            title="Jump to Knowledge Graph"
            className="flex w-full cursor-pointer flex-col justify-between gap-3 rounded-xl border border-border bg-card p-5 text-left shadow-2xs transition-colors hover:border-primary/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span className="flex w-full items-center justify-between text-[13px] font-medium text-foreground/80">
              <span>Graph Relationships</span>
              <GitBranchIcon className="size-4 text-primary" />
            </span>
            <span className="flex w-full items-baseline justify-between gap-2">
              <span
                className="text-2xl font-semibold tracking-tight text-foreground tabular-nums"
                data-testid="kc-kb-total-relationships"
              >
                {(kbStats?.total_relationships ?? 0).toLocaleString()}{' '}
                <span className="text-sm font-normal text-foreground/70">
                  links
                </span>
              </span>
              <Badge
                variant="secondary"
                className="border border-border/80 px-2 py-0.5 text-xs font-medium capitalize text-foreground/90"
              >
                {kbStats?.graph_status === 'synced' ? 'Synced' : 'Indexed Memory'}
              </Badge>
            </span>
            <span className="line-clamp-1 text-[13px] leading-snug text-foreground/75">
              {topRelTypesLabel}
            </span>
          </button>
        </section>

        {/* Interactive Knowledge Graph */}
        <div ref={graphSectionRef} className="scroll-mt-20">
          <React.Suspense
            fallback={<Skeleton className="h-[560px] w-full rounded-xl" />}
          >
            <LazyKnowledgeGraphSection
              projectId={project.project_uuid}
              idToken={user?.idToken}
              theme={store.theme}
              refreshNonce={graphRefreshNonce}
              expanded={graphExpanded}
              onExpandedChange={setGraphExpanded}
              onInspectDocument={(docUuid) => {
                const target = allProjectDocuments.find(
                  (d) => d.doc_uuid === docUuid,
                )
                if (target && target.status === 'ready') {
                  void handleOpenInspector(target)
                }
              }}
            />
          </React.Suspense>
        </div>

        {/* Filter & Search Toolbar */}
        <section
          aria-label="Filter and search documents"
          className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center"
        >
          <div className="relative flex-1 sm:max-w-sm">
            <label htmlFor="kb-doc-search" className="sr-only">
              Search uploaded documents
            </label>
            <SearchIcon className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-foreground/65" />
            <Input
              id="kb-doc-search"
              type="search"
              placeholder="Filter by filename or summary..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="h-10 pl-9 text-sm text-foreground placeholder:text-muted-foreground"
            />
          </div>

          <div
            role="group"
            aria-label="Filter documents by category"
            className="flex flex-wrap items-center gap-2"
          >
            {(
              [
                { id: 'all', label: `All (${allProjectDocuments.length})` },
                { id: 'document', label: 'Documents' },
                { id: 'table', label: 'Tables & CSV' },
                { id: 'visual', label: 'Diagrams & Images' },
              ] as const
            ).map((tab) => (
              <Button
                key={tab.id}
                type="button"
                variant={categoryFilter === tab.id ? 'default' : 'outline'}
                size="sm"
                onClick={() => setCategoryFilter(tab.id)}
                className="shrink-0 text-[13px] font-medium tabular-nums"
              >
                {tab.label}
              </Button>
            ))}
          </div>
        </section>

        {/* Uploaded Documents Table (Responsive Table Pattern) */}
        <section aria-labelledby="kb-documents-table-heading">
          <h2 id="kb-documents-table-heading" className="sr-only">
            Uploaded Project Documents
          </h2>

          {filteredDocuments.length === 0 ? (
            <div
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                void handleUploadFiles(e.dataTransfer.files)
              }}
            >
              <Empty className="border border-dashed border-border bg-card/50 py-12">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <DatabaseIcon />
                  </EmptyMedia>
                  <EmptyTitle>
                    {allProjectDocuments.length === 0
                      ? 'No documents in this Knowledge Base yet'
                      : 'No documents match your filter'}
                  </EmptyTitle>
                  <EmptyDescription>
                    {allProjectDocuments.length === 0
                      ? `Drag and drop files here (${SUPPORTED_EXTENSIONS.join(', ')}) or click Upload Documents to index passages with page and paragraph citations.`
                      : 'Try clearing your search query or switching the category filter.'}
                  </EmptyDescription>
                </EmptyHeader>
                {allProjectDocuments.length === 0 && (
                  <EmptyContent>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={() => fileInputRef.current?.click()}
                    >
                      <PlusIcon data-icon="inline-start" />
                      Select Files to Upload
                    </Button>
                  </EmptyContent>
                )}
              </Empty>
            </div>
          ) : (
            <div
              role="region"
              tabIndex={0}
              aria-labelledby="kb-documents-table-heading"
              className="kb-table-wrapper overflow-x-hidden rounded-xl border border-border bg-card shadow-2xs"
            >
              <table
                className="kb-responsive-table w-full border-collapse text-left text-sm"
                data-testid="kc-kb-documents-table"
              >
                <caption className="sr-only">
                  Uploaded documents in {project.name}
                </caption>
                <thead>
                  <tr className="border-b border-border bg-muted/50 text-xs font-semibold uppercase tracking-wide text-foreground/75">
                    <th scope="col" className="px-4 py-3.5 font-semibold">
                      Document &amp; Summary
                    </th>
                    <th scope="col" className="px-3.5 py-3.5 font-semibold">
                      Kind
                    </th>
                    <th scope="col" className="px-3.5 py-3.5 font-semibold">
                      Pages
                    </th>
                    <th scope="col" className="px-3.5 py-3.5 font-semibold">
                      Size
                    </th>
                    <th scope="col" className="px-3.5 py-3.5 font-semibold">
                      Status
                    </th>
                    <th scope="col" className="px-4 py-3.5 text-right font-semibold">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/80">
                  {filteredDocuments.map((doc) => {
                    const DocIcon =
                      doc.doc_kind === 'architecture_diagram' ||
                        doc.doc_kind === 'photo' ||
                        doc.doc_kind === 'screenshot'
                        ? ImageIcon
                        : doc.doc_kind === 'table'
                          ? FileSpreadsheetIcon
                          : FileTextIcon
                    const matchingJob = activeJobs.find(
                      (j) =>
                        j.type === 'ingest' &&
                        (j.doc_uuid === doc.doc_uuid ||
                          j.payload?.doc_uuid === doc.doc_uuid),
                    )
                    const isInFlight = ['pending', 'uploaded', 'processing'].includes(
                      String(doc.status),
                    )
                    const isCancelling = Boolean(
                      matchingJob &&
                      (cancellingJobId === matchingJob.job_id ||
                        matchingJob.cancel_requested),
                    )
                    const statusLabel =
                      doc.status === 'ready'
                        ? 'Indexed & Synced'
                        : isCancelling
                          ? 'Cancelling...'
                          : (
                            matchingJob?.stage ||
                            matchingJob?.status ||
                            doc.status
                          ).replace(/_/g, ' ')

                    return (
                      <tr
                        key={doc.doc_uuid}
                        className="transition-colors hover:bg-muted/30"
                      >
                        <th
                          scope="row"
                          className="max-w-md px-4 py-4 align-top font-normal"
                        >
                          <div className="flex items-start gap-2.5">
                            <DocIcon className="mt-0.5 size-4 shrink-0 text-primary" />
                            <div className="flex min-w-0 flex-col gap-1">
                              <button
                                type="button"
                                disabled={doc.status !== 'ready'}
                                onClick={() => void handleOpenInspector(doc)}
                                title={doc.filename}
                                className="line-clamp-2 text-left text-[14px] font-semibold leading-snug text-foreground underline-offset-2 [overflow-wrap:anywhere] hover:text-primary hover:underline disabled:cursor-default disabled:no-underline"
                              >
                                {doc.filename}
                              </button>
                              <span className="line-clamp-2 text-[13px] leading-relaxed text-foreground/75 [overflow-wrap:anywhere]">
                                {doc.description || 'Indexed source document'}
                              </span>
                            </div>
                          </div>
                        </th>
                        <td
                          data-label="Kind"
                          className="whitespace-nowrap px-3.5 py-4 align-top text-[13.5px] capitalize text-foreground/80"
                        >
                          {doc.doc_kind.replace(/_/g, ' ')}
                        </td>
                        <td
                          data-label="Pages"
                          className="whitespace-nowrap px-3.5 py-4 align-top text-[13.5px] font-medium text-foreground tabular-nums"
                        >
                          {doc.page_count ? `pp. 1–${doc.page_count}` : 'p. 1'}
                        </td>
                        <td
                          data-label="Size"
                          className="whitespace-nowrap px-3.5 py-4 align-top text-[13.5px] text-foreground/80 tabular-nums"
                        >
                          {(doc.size_bytes / 1024).toFixed(1)} KB
                        </td>
                        <td
                          data-label="Status"
                          className="whitespace-nowrap px-3.5 py-4 align-top"
                        >
                          <Badge
                            variant={
                              doc.status === 'ready' ? 'secondary' : 'outline'
                            }
                            className="inline-flex items-center gap-1.5 border border-border/80 px-2.5 py-1 text-xs font-medium capitalize text-foreground/95"
                          >
                            {isInFlight && <Spinner className="size-3" />}
                            <span>{statusLabel}</span>
                          </Badge>
                        </td>
                        <td
                          data-actions="true"
                          className="whitespace-nowrap px-4 py-4 text-right align-top"
                        >
                          <div className="flex items-center justify-end gap-2">
                            {isInFlight && matchingJob ? (
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                disabled={isCancelling}
                                onClick={() =>
                                  void handleCancelJob(matchingJob.job_id)
                                }
                                className="h-8 px-2.5 text-[13px] font-medium text-destructive hover:bg-destructive/10 hover:text-destructive"
                              >
                                {isCancelling ? 'Cancelling...' : 'Cancel Job'}
                              </Button>
                            ) : (
                              <>
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={doc.status !== 'ready'}
                                  onClick={() => void handleOpenInspector(doc)}
                                  className="h-8 px-2.5 text-[13px] font-medium"
                                  title="Inspect indexed passages with page and paragraph numbers"
                                >
                                  <BookOpenIcon data-icon="inline-start" />
                                  Passages
                                </Button>
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  disabled={doc.status !== 'ready'}
                                  onClick={() => void handleCheckConflicts(doc)}
                                  className="h-8 px-2.5 text-[13px] font-medium text-foreground/85 hover:text-foreground"
                                  title="Check for contradictions against existing project decisions"
                                >
                                  Conflicts
                                </Button>
                              </>
                            )}
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon-sm"
                              onClick={() => setDeleteTargetDoc(doc)}
                              aria-label={`Delete ${doc.filename}`}
                              title="Delete from Knowledge Base, Semantic Search, and Knowledge Graph"
                              className="text-foreground/70 hover:text-destructive"
                            >
                              <Trash2Icon />
                            </Button>
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* Project Artifacts Section (Promote to Knowledge Base or Install) */}
        {artifacts.length > 0 && (
          <section
            aria-labelledby="kb-artifacts-heading"
            className="flex flex-col gap-3.5 border-t border-border pt-6"
          >
            <div className="flex flex-col gap-1">
              <h2
                id="kb-artifacts-heading"
                className="flex items-center gap-2 text-lg font-semibold text-foreground"
              >
                <LayersIcon className="size-4 text-primary" />
                <span>Synthesized Project Artifacts ({artifacts.length})</span>
              </h2>
              <p className="text-sm text-foreground/75">
                Promote any generated artifact into the project Knowledge Base so future answers cite its sections and paragraphs, or install it locally.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
              {artifacts.map((art) => {
                const preferredFmt = (art.preferred_format || art.format || '').toLowerCase()
                return (
                  <div
                    key={art.artifact_uuid}
                    className="flex flex-col justify-between gap-3 rounded-xl border border-border bg-card p-4 shadow-2xs"
                  >
                    <div className="flex flex-col gap-1.5">
                      <div className="flex items-center justify-between gap-2">
                        {preferredFmt ? (
                          <Badge
                            variant="secondary"
                            className="border border-border/80 px-2 py-0.5 text-xs font-medium uppercase text-foreground/90"
                          >
                            .{preferredFmt}
                          </Badge>
                        ) : (
                          <span className="text-xs font-medium text-foreground/70">
                            Artifact
                          </span>
                        )}
                        <span className="text-xs font-medium text-foreground/75 tabular-nums">
                          v{art.current_version}
                        </span>
                      </div>
                      <h3 className="line-clamp-2 text-[15px] font-semibold leading-snug text-foreground">
                        {art.title}
                      </h3>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 border-t border-border/70 pt-3">
                      <Button
                        type="button"
                        variant="secondary"
                        size="xs"
                        disabled={promotingArtifactId === art.artifact_uuid}
                        onClick={() => void handlePromoteArtifact(art)}
                        className="h-7 px-2.5 text-xs font-medium"
                      >
                        <DatabaseIcon data-icon="inline-start" />
                        Add to KB
                      </Button>
                      {(
                        [
                          { format: 'txt', label: '.TXT' },
                          { format: 'md', label: 'MD' },
                          { format: 'pdf', label: 'PDF' },
                          { format: 'docx', label: 'DOCX' },
                        ] as const
                      ).map((opt, idx) => (
                        <Button
                          key={opt.format}
                          type="button"
                          variant={preferredFmt === opt.format ? 'secondary' : 'outline'}
                          size="xs"
                          onClick={() =>
                            void handleInstallArtifact(art.artifact_uuid, opt.format)
                          }
                          className="h-7 px-2.5 text-xs font-medium"
                        >
                          {idx === 0 && <DownloadIcon data-icon="inline-start" />}
                          {opt.label}
                        </Button>
                      ))}
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        )}
      </main>

      {/* DIALOG 1: Passage Inspector (`p. X, ¶ Y`) */}
      <Dialog open={inspectorOpen} onOpenChange={setInspectorOpen}>
        <DialogContent
          data-workspace-theme={store.theme}
          className="flex max-h-[88vh] flex-col sm:max-w-3xl"
        >
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base font-semibold text-foreground">
              <BookOpenIcon className="size-4 text-primary" />
              <span className="truncate">
                {inspectedDoc?.filename || 'Document Passages'}
              </span>
            </DialogTitle>
            <DialogDescription className="text-sm text-foreground/75">
              Every indexed passage is tagged with its exact page and paragraph coordinates (
              <span className="rounded bg-muted px-1 py-0.5 text-xs font-medium text-foreground">
                p. X, ¶ Y
              </span>
              ) for verifiable citations.
            </DialogDescription>
          </DialogHeader>

          <div className="relative">
            <label htmlFor="kb-chunk-filter" className="sr-only">
              Filter passages
            </label>
            <SearchIcon className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-foreground/65" />
            <Input
              id="kb-chunk-filter"
              type="search"
              placeholder="Filter passages by text, section heading, or page (e.g. p. 2, ¶ 1)..."
              value={chunkSearchQuery}
              onChange={(e) => setChunkSearchQuery(e.target.value)}
              className="h-9 pl-9 text-sm text-foreground"
            />
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto rounded-lg border border-border bg-background/60 p-3">
            {loadingChunks ? (
              <div
                role="status"
                aria-label="Loading indexed passages"
                className="flex flex-col gap-2.5"
              >
                {[0, 1, 2].map((idx) => (
                  <div
                    key={idx}
                    className="flex flex-col gap-2 rounded-lg border border-border/80 bg-card p-3.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <Skeleton className="h-4 w-44" />
                      <Skeleton className="h-4 w-24" />
                    </div>
                    <Skeleton className="h-12 w-full" />
                  </div>
                ))}
                <span className="sr-only">Loading indexed passages...</span>
              </div>
            ) : filteredChunks.length === 0 ? (
              <p className="py-8 text-center text-sm text-foreground/75">
                No passages match your filter.
              </p>
            ) : (
              <div className="flex flex-col gap-3">
                {filteredChunks.map((chunk) => (
                  <div
                    key={chunk.chunk_id}
                    className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs">
                        <Badge
                          variant="secondary"
                          className="border border-border/80 px-2 py-0.5 text-xs font-medium text-foreground tabular-nums"
                        >
                          {chunk.page_label}
                        </Badge>
                        <span className="font-semibold text-foreground">
                          {chunk.heading_path || 'Document Root'}
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-xs text-foreground/70 tabular-nums">
                          Passage #{chunk.ordinal + 1} · {chunk.kind}
                        </span>
                        <CopyButton
                          value={`"${chunk.text}" — ${inspectedDoc?.filename || 'Document'} (${chunk.page_label})`}
                          ariaLabel={`Copy passage ${chunk.ordinal + 1}`}
                        />
                      </div>
                    </div>
                    <p className="whitespace-pre-wrap text-[14.5px] leading-[1.65] text-foreground">
                      {chunk.text}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setInspectorOpen(false)}
            >
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* DIALOG 2: Conflict Analysis */}
      <Dialog open={conflictModalOpen} onOpenChange={setConflictModalOpen}>
        <DialogContent
          data-workspace-theme={store.theme}
          className="sm:max-w-lg"
        >
          <DialogHeader>
            <DialogTitle>Architectural Conflict Check</DialogTitle>
            <DialogDescription>
              Checking <strong>{conflictTargetDoc?.filename}</strong> against active project decisions and specifications.
            </DialogDescription>
          </DialogHeader>

          <div className="max-h-80 overflow-y-auto py-2">
            {checkingConflicts ? (
              <div className="flex items-center justify-center gap-2 py-10 text-sm text-foreground/75">
                <Spinner className="size-4 text-primary" />
                <span>Comparing passages against project decisions...</span>
              </div>
            ) : conflictItems.length === 0 ? (
              <div className="flex items-center gap-2.5 rounded-lg border border-primary/30 bg-primary/10 p-4 text-sm leading-relaxed text-foreground">
                <CheckCircle2Icon className="size-4 shrink-0 text-primary" />
                <span>
                  No contradictions detected between{' '}
                  <strong>{conflictTargetDoc?.filename}</strong> and existing project decisions.
                </span>
              </div>
            ) : (
              <div className="flex flex-col gap-2.5">
                {conflictItems.map((item, idx) => (
                  <div
                    key={idx}
                    className="flex flex-col gap-1.5 rounded-lg border border-destructive/40 bg-destructive/5 p-3.5 text-sm"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-foreground">
                        {item.node_name}
                      </span>
                      <Badge
                        variant="outline"
                        className="text-xs font-medium capitalize text-destructive"
                      >
                        {item.severity}
                      </Badge>
                    </div>
                    <p className="leading-relaxed text-foreground/80">{item.explanation}</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setConflictModalOpen(false)}
            >
              Close
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <ProjectVaultDialog
        open={vaultDialogOpen}
        onOpenChange={setVaultDialogOpen}
        projectUuid={project.project_uuid}
        projectName={project.name}
        initialTab={vaultInitialTab}
        canImport={project.role !== 'view'}
        theme={store.theme}
        onImported={async () => {
          const token = getEffectiveIdToken(user?.idToken)
          if (!token) return
          const [apiDocs, statsData, artsData] = await Promise.all([
            fetchProjectDocumentsApi(token, project.project_uuid).catch(() => null),
            fetchKnowledgeBaseStatsApi(token, project.project_uuid).catch(() => null),
            fetchProjectArtifactsApi(token, project.project_uuid).catch(() => null),
          ])
          if (statsData) setKbStats(statsData)
          if (artsData) setArtifacts(artsData)
          if (apiDocs) {
            const mapped = apiDocs.map(mapApiDocumentToWorkspace)
            setStore((prev) => {
              const next = {
                ...prev,
                documents: [
                  ...mapped,
                  ...prev.documents.filter((d) => d.project_uuid !== project.project_uuid),
                ],
              }
              saveWorkspaceState(next)
              return next
            })
          }
          setGraphRefreshNonce((n) => n + 1)
          setStatusBanner({
            kind: 'ok',
            text: 'Vault imported into the Knowledge Base and Knowledge Graph.',
          })
        }}
      />

      {/* DIALOG 3: Confirm Cascade Document Deletion */}
      <ConfirmDialog
        open={Boolean(deleteTargetDoc)}
        onOpenChange={(open) => {
          if (!open) setDeleteTargetDoc(null)
        }}
        title="Delete Document from Knowledge Base"
        description={
          <>
            Deleting <strong>{deleteTargetDoc?.filename}</strong> permanently removes its indexed passages from Semantic Search and prunes its orphaned entities and relationships from the Knowledge Graph.
          </>
        }
        confirmLabel="Delete from Knowledge Base"
        variant="destructive"
        loading={Boolean(deletingDocId)}
        theme={store.theme}
        confirmTestId="kc-confirm-delete-doc-btn"
        onConfirm={handleConfirmDeleteDocument}
      />
    </div>
  )
}

export default KnowledgeBasePage
