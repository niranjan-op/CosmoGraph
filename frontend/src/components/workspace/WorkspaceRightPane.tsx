import React from 'react'
import { Link } from 'react-router'
import {
  ArrowUpRightIcon,
  ChevronDownIcon,
  CompassIcon,
  DatabaseIcon,
  DownloadIcon,
  EyeIcon,
  FileCodeIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
  ImageIcon,
  LayersIcon,
  PlusIcon,
  SparklesIcon,
  Trash2Icon,
  UploadIcon,
  XIcon,
} from 'lucide-react'
import { VisitedResourcesPane } from '@/components/shared/VisitedResourcesPane'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { Spinner } from '@/components/ui/spinner'
import {
  SUPPORTED_EXTENSIONS,
  type ArtifactExportFormat,
  type ArtifactRecord,
  type JobStatusRecord,
} from '@/lib/api'
import { cn } from '@/lib/utils'
import type { VisitedResourceItem, WorkspaceDocument } from '@/lib/workspaceStore'

export type RightSidebarTab = 'sources' | 'referred' | 'artifacts'

export interface WorkspaceRightPaneProps {
  projectUuid: string
  maxDocs: number
  theme: 'dark' | 'light'
  activeTab: RightSidebarTab
  onTabChange: (tab: RightSidebarTab) => void
  fileInputRef: React.RefObject<HTMLInputElement | null>
  uploadingDoc: boolean
  hasInFlightDocs: boolean
  uploadBanner: { kind: 'ok' | 'err'; text: string } | null
  onDismissUploadBanner: () => void
  onUploadFiles: (files: FileList | null) => void
  projectDocuments: WorkspaceDocument[]
  inFlightProjectDocuments: WorkspaceDocument[]
  includedDocuments: WorkspaceDocument[]
  excludedDocUuids: string[]
  onSelectAllSources: () => void
  onClearAllSources: () => void
  onToggleSourceDocument: (docUuid: string, included: boolean) => void
  onInspectDocument: (doc: WorkspaceDocument) => void
  onRequestDeleteDocument: (doc: WorkspaceDocument) => void
  activeJobs: JobStatusRecord[]
  cancellingJobId: string | null
  onCancelBackgroundJob: (jobId: string) => void

  // Artifacts props
  projectArtifacts: ArtifactRecord[]
  artifactBanner: {
    kind: 'ok' | 'err'
    text: string
    artifact?: { uuid: string; title: string; format: ArtifactExportFormat }
  } | null
  onDismissArtifactBanner: () => void
  onOpenCreateArtifact: () => void
  onPreviewArtifact: (artifactUuid: string) => void
  onDownloadArtifact: (artifactUuid: string, format: ArtifactExportFormat) => void
  onPromoteArtifactToKb: (artifact: ArtifactRecord) => void
  onRequestDeleteArtifact: (artifact: ArtifactRecord) => void
  promotingArtifactId: string | null
  exportingArtifactKey: string | null

  // Visited / referred resources props
  visitedResources: VisitedResourceItem[]
  onInspectVisitedDocument?: (resource: VisitedResourceItem) => void
}

export function WorkspaceRightPane({
  projectUuid,
  maxDocs,
  theme,
  activeTab,
  onTabChange,
  fileInputRef,
  uploadingDoc,
  hasInFlightDocs,
  uploadBanner,
  onDismissUploadBanner,
  onUploadFiles,
  projectDocuments,
  inFlightProjectDocuments,
  includedDocuments,
  excludedDocUuids,
  onSelectAllSources,
  onClearAllSources,
  onToggleSourceDocument,
  onInspectDocument,
  onRequestDeleteDocument,
  activeJobs,
  cancellingJobId,
  onCancelBackgroundJob,
  projectArtifacts,
  artifactBanner,
  onDismissArtifactBanner,
  onOpenCreateArtifact,
  onPreviewArtifact,
  onDownloadArtifact,
  onPromoteArtifactToKb,
  onRequestDeleteArtifact,
  promotingArtifactId,
  exportingArtifactKey,
  visitedResources,
  onInspectVisitedDocument,
}: WorkspaceRightPaneProps): React.ReactElement {
  const activeArtifactJobs = activeJobs.filter((j) => j.type === 'artifact')

  return (
    <div className="flex h-full min-h-0 w-full flex-col bg-sidebar text-sidebar-foreground [container-type:inline-size]">
      {/* Sidebar Segmented Toggle Header (`Sources | Referred | Artifacts`) */}
      <div className="flex shrink-0 flex-col gap-2 border-b border-border/80 px-3.5 py-2.5">
        <div
          role="tablist"
          aria-label="Right sidebar mode"
          className="grid grid-cols-3 gap-0.5 rounded-lg border border-border/80 bg-muted/60 p-0.5"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'sources'}
            data-testid="kc-sidebar-tab-sources"
            onClick={() => onTabChange('sources')}
            className={cn(
              'flex h-7 items-center justify-center gap-1 rounded-md px-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              activeTab === 'sources'
                ? 'bg-background text-foreground shadow-2xs ring-1 ring-border/70'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            <DatabaseIcon className="size-3.5 shrink-0" aria-hidden="true" />
            <span className="truncate">Sources</span>
            <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
              {projectDocuments.length}
            </span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'referred'}
            data-testid="kc-sidebar-tab-referred"
            onClick={() => onTabChange('referred')}
            className={cn(
              'flex h-7 items-center justify-center gap-1 rounded-md px-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              activeTab === 'referred'
                ? 'bg-background text-foreground shadow-2xs ring-1 ring-border/70'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            <CompassIcon className="size-3.5 shrink-0" aria-hidden="true" />
            <span className="truncate">Referred</span>
            <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
              {visitedResources.length}
            </span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'artifacts'}
            data-testid="kc-sidebar-tab-artifacts"
            onClick={() => onTabChange('artifacts')}
            className={cn(
              'flex h-7 items-center justify-center gap-1 rounded-md px-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              activeTab === 'artifacts'
                ? 'bg-background text-foreground shadow-2xs ring-1 ring-border/70'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {activeArtifactJobs.length > 0 ? (
              <Spinner className="size-3.5 shrink-0" />
            ) : (
              <LayersIcon className="size-3.5 shrink-0" aria-hidden="true" />
            )}
            <span className="truncate">Artifacts</span>
            <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
              {projectArtifacts.length}
            </span>
          </button>
        </div>

        {activeTab === 'artifacts' && (
          <div className="flex items-center justify-between gap-2 pt-0.5">
            <span className="min-w-0 truncate text-xs text-muted-foreground">
              Workspace documents
            </span>
            <Button
              type="button"
              variant="secondary"
              size="xs"
              data-testid="kc-open-create-artifact-btn"
              onClick={onOpenCreateArtifact}
              className="h-7 shrink-0 px-2.5 text-xs font-medium"
            >
              <PlusIcon data-icon="inline-start" aria-hidden="true" />
              New
            </Button>
          </div>
        )}
      </div>

      {activeTab === 'sources' ? (
        <>
          {/* Compact Upload Dropzone (`POST /upload`) */}
          <div className="shrink-0 border-b border-border/80 px-3.5 py-3">
            <input
              ref={fileInputRef}
              type="file"
              multiple
              className="sr-only"
              onChange={(e) => {
                onUploadFiles(e.target.files)
                e.target.value = ''
              }}
            />

            <div
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                onUploadFiles(e.dataTransfer.files)
              }}
              className="flex items-center justify-between gap-2.5 rounded-lg border border-dashed border-border/90 bg-card/50 px-3 py-2.5 transition-colors hover:border-primary/60 hover:bg-card/80"
            >
              <div className="flex min-w-0 items-center gap-2.5">
                <div className="flex size-7 shrink-0 items-center justify-center rounded-md bg-muted text-primary">
                  {uploadingDoc || hasInFlightDocs ? (
                    <Spinner className="size-3.5" />
                  ) : (
                    <UploadIcon className="size-3.5" aria-hidden="true" />
                  )}
                </div>
                <div className="flex min-w-0 flex-col">
                  <span className="truncate text-xs font-medium text-foreground">
                    {uploadingDoc || hasInFlightDocs
                      ? 'Indexing sources…'
                      : 'Drop or add sources'}
                  </span>
                  <span
                    title={SUPPORTED_EXTENSIONS.join(', ')}
                    className="truncate text-[11px] text-muted-foreground"
                  >
                    PDF, DOCX, MD, CSV · Max 5 MB
                  </span>
                </div>
              </div>
              <Button
                type="button"
                variant="secondary"
                size="xs"
                disabled={uploadingDoc}
                onClick={() => fileInputRef.current?.click()}
                className="h-7 shrink-0 px-2.5 text-xs font-medium"
              >
                <PlusIcon data-icon="inline-start" aria-hidden="true" />
                Add
              </Button>
            </div>

            {uploadBanner && (
              <div
                role="status"
                className={cn(
                  'mt-2 flex items-center justify-between gap-2 rounded-md border px-2.5 py-2 text-xs leading-snug',
                  uploadBanner.kind === 'ok'
                    ? 'border-primary/30 bg-primary/10 text-foreground'
                    : 'border-destructive/40 bg-destructive/10 text-destructive',
                )}
              >
                <span className="line-clamp-2 min-w-0 [overflow-wrap:anywhere]">
                  {uploadBanner.text}
                </span>
                <button
                  type="button"
                  onClick={onDismissUploadBanner}
                  className="shrink-0 text-muted-foreground hover:text-foreground"
                  aria-label="Dismiss upload message"
                >
                  <XIcon className="size-3.5" aria-hidden="true" />
                </button>
              </div>
            )}
          </div>

          {/* Source Selection Controls Header (`conversation_excluded_sources`) */}
          <div className="flex shrink-0 items-center justify-between border-b border-border bg-muted/25 px-3.5 py-2">
            <span className="text-xs font-medium text-foreground tabular-nums">
              Included: {includedDocuments.length} of {projectDocuments.length}
            </span>
            <div className="flex items-center gap-1">
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={onSelectAllSources}
                disabled={excludedDocUuids.length === 0}
                className="h-7 px-2 text-xs font-medium text-foreground/85 hover:text-foreground disabled:text-muted-foreground/50"
              >
                All
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={onClearAllSources}
                disabled={includedDocuments.length === 0}
                className="h-7 px-2 text-xs font-medium text-foreground/85 hover:text-foreground disabled:text-muted-foreground/50"
              >
                None
              </Button>
            </div>
          </div>

          {/* Uploaded Documents List with Checkboxes */}
          <div className="flex min-w-0 flex-1 flex-col gap-2.5 overflow-x-hidden overflow-y-auto p-3">
            {inFlightProjectDocuments.length > 0 && (
              <div
                data-testid="kc-sources-processing-queue"
                className="flex min-w-0 flex-col gap-1.5 rounded-lg border border-primary/30 bg-primary/5 p-2.5"
              >
                <div className="flex items-center justify-between text-xs font-medium text-primary">
                  <span className="flex items-center gap-1.5">
                    <Spinner className="size-3.5" />
                    Processing ({inFlightProjectDocuments.length})
                  </span>
                  <span className="text-[11px] text-foreground/70">
                    Background
                  </span>
                </div>
                <div className="flex min-w-0 flex-col gap-1.5">
                  {inFlightProjectDocuments.map((doc) => {
                    const matchingJob = activeJobs.find(
                      (j) =>
                        j.type === 'ingest' &&
                        (j.doc_uuid === doc.doc_uuid ||
                          j.payload?.doc_uuid === doc.doc_uuid),
                    )
                    const stageLabel =
                      matchingJob?.stage || matchingJob?.status || doc.status
                    const isCancelling = Boolean(
                      matchingJob &&
                        (cancellingJobId === matchingJob.job_id ||
                          matchingJob.cancel_requested),
                    )
                    return (
                      <div
                        key={doc.doc_uuid}
                        className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-border bg-card px-2.5 py-2 text-xs"
                      >
                        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <span
                            title={doc.filename}
                            className="truncate font-medium text-foreground"
                          >
                            {doc.filename}
                          </span>
                          <span className="text-[11px] capitalize text-foreground/70">
                            {isCancelling
                              ? 'Cancelling...'
                              : stageLabel.replace(/_/g, ' ')}
                          </span>
                        </div>
                        {matchingJob && (
                          <Button
                            type="button"
                            variant="ghost"
                            size="xs"
                            disabled={isCancelling}
                            onClick={() => onCancelBackgroundJob(matchingJob.job_id)}
                            className="h-7 shrink-0 px-2 text-xs font-medium text-destructive hover:bg-destructive/10 hover:text-destructive"
                          >
                            Cancel
                          </Button>
                        )}
                      </div>
                    )
                  })}
                </div>
              </div>
            )}

            {projectDocuments.length === 0 &&
            inFlightProjectDocuments.length === 0 ? (
              <Empty className="border border-dashed border-border bg-card/30 py-8">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <FileTextIcon aria-hidden="true" />
                  </EmptyMedia>
                  <EmptyTitle className="text-sm">No sources uploaded</EmptyTitle>
                  <EmptyDescription className="text-xs">
                    Upload PDFs, Markdown notes, tables, or architecture diagrams
                    above to ground agent answers and populate the graph.
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : projectDocuments.length === 0 ? null : (
              <div
                role="group"
                aria-label="Uploaded source documents"
                className="flex min-w-0 flex-col gap-1.5"
              >
                {projectDocuments.map((doc) => {
                  const isIncluded = !excludedDocUuids.includes(doc.doc_uuid)
                  const checkboxId = `source-check-${doc.doc_uuid}`
                  const DocIcon =
                    doc.doc_kind === 'architecture_diagram' ||
                    doc.doc_kind === 'photo' ||
                    doc.doc_kind === 'screenshot'
                      ? ImageIcon
                      : doc.doc_kind === 'table'
                        ? FileSpreadsheetIcon
                        : FileTextIcon

                  return (
                    <div
                      key={doc.doc_uuid}
                      className={cn(
                        'group relative flex w-full min-w-0 items-center gap-2 rounded-md border px-2.5 py-2 transition-colors',
                        isIncluded
                          ? 'border-border/80 bg-card text-foreground hover:border-primary/50'
                          : 'border-border/40 bg-muted/20 text-muted-foreground opacity-65 hover:opacity-95',
                      )}
                    >
                      <Checkbox
                        id={checkboxId}
                        checked={isIncluded}
                        onCheckedChange={(checked) =>
                          onToggleSourceDocument(doc.doc_uuid, checked === true)
                        }
                        className="shrink-0"
                      />
                      <label
                        htmlFor={checkboxId}
                        title={doc.filename}
                        className="flex min-w-0 flex-1 cursor-pointer items-center gap-1.5 text-[13px] font-medium leading-snug text-foreground"
                      >
                        <DocIcon
                          className="size-3.5 shrink-0 text-primary"
                          aria-hidden="true"
                        />
                        <span className="truncate">{doc.filename}</span>
                      </label>

                      <div className="flex shrink-0 items-center gap-0.5 opacity-100 transition-opacity focus-within:opacity-100 [@media(hover:hover)]:opacity-0 [@media(hover:hover)]:group-hover:opacity-100">
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-xs"
                          onClick={() => onInspectDocument(doc)}
                          aria-label={`Inspect passages in ${doc.filename}`}
                          title="Inspect passages"
                        >
                          <EyeIcon aria-hidden="true" />
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-xs"
                          onClick={() => onRequestDeleteDocument(doc)}
                          aria-label={`Remove ${doc.filename}`}
                          title="Delete document from Knowledge Base & Knowledge Graph"
                          className="hover:text-destructive"
                        >
                          <Trash2Icon aria-hidden="true" />
                        </Button>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>

          {/* Sidebar Footer: Quota + Full Knowledge Base Link */}
          <div className="flex shrink-0 items-center justify-between gap-2 border-t border-border bg-card/70 px-3.5 py-2.5 text-xs text-foreground/80">
            <span className="font-mono text-[11px] text-muted-foreground tabular-nums">
              {projectDocuments.length} / {maxDocs} docs
            </span>
            <Button
              asChild
              variant="ghost"
              size="xs"
              className="h-6 px-2 text-xs font-medium text-primary hover:text-primary"
            >
              <Link
                to={`/projects/${projectUuid}/knowledge-base`}
                data-testid="kc-open-kb-page-btn"
              >
                <span>Manage full KB</span>
                <ArrowUpRightIcon data-icon="inline-end" aria-hidden="true" />
              </Link>
            </Button>
          </div>
        </>
      ) : activeTab === 'referred' ? (
        <VisitedResourcesPane
          resources={visitedResources}
          onInspectDocument={onInspectVisitedDocument}
          emptyDescription="Web pages, blocked links, document passages, and graph entities checked by the agent in this conversation appear here."
        />
      ) : (
        /* ARTIFACTS TAB PANEL */
        <>
          <div className="shrink-0 border-b border-border p-3.5">
            <div className="flex flex-col gap-2.5 rounded-lg border border-border bg-card/80 p-3.5">
              <div className="flex items-start justify-between gap-2">
                <div className="flex flex-col gap-1">
                  <span className="text-[13.5px] font-semibold text-foreground">
                    Project artifacts
                  </span>
                  <span className="text-xs leading-relaxed text-foreground/75">
                    Create documents in .txt, .md, .pdf, or .docx format.
                    Download them locally or add them to your Knowledge Base.
                  </span>
                </div>
                <FileCodeIcon
                  className="size-4 shrink-0 text-primary"
                  aria-hidden="true"
                />
              </div>
              <Button
                type="button"
                variant="default"
                size="sm"
                onClick={onOpenCreateArtifact}
                className="mt-0.5 h-8 w-full justify-center text-xs font-medium"
              >
                <SparklesIcon data-icon="inline-start" aria-hidden="true" />
                Generate Artifact
              </Button>
            </div>

            {artifactBanner && (
              <div
                role="status"
                className={cn(
                  'mt-2 flex flex-col gap-2 rounded-md border px-2.5 py-2 text-xs leading-snug',
                  artifactBanner.kind === 'ok'
                    ? 'border-primary/30 bg-primary/10 text-foreground'
                    : 'border-destructive/40 bg-destructive/10 text-destructive',
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="line-clamp-2 min-w-0 [overflow-wrap:anywhere]">
                    {artifactBanner.text}
                  </span>
                  <button
                    type="button"
                    onClick={onDismissArtifactBanner}
                    className="shrink-0 text-muted-foreground hover:text-foreground"
                    aria-label="Dismiss artifact message"
                  >
                    <XIcon className="size-3.5" aria-hidden="true" />
                  </button>
                </div>
                {artifactBanner.artifact && (
                  <div className="flex items-center gap-1.5">
                    <Button
                      type="button"
                      variant="outline"
                      size="xs"
                      onClick={() =>
                        onDownloadArtifact(
                          artifactBanner.artifact!.uuid,
                          artifactBanner.artifact!.format,
                        )
                      }
                      className="h-7 px-2 text-xs font-medium"
                    >
                      <DownloadIcon data-icon="inline-start" aria-hidden="true" />
                      Download .{artifactBanner.artifact.format.toUpperCase()}
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      size="xs"
                      onClick={() =>
                        onPreviewArtifact(artifactBanner.artifact!.uuid)
                      }
                      className="h-7 px-2 text-xs font-medium"
                    >
                      <EyeIcon data-icon="inline-start" aria-hidden="true" />
                      Preview
                    </Button>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="flex min-w-0 flex-1 flex-col gap-2.5 overflow-x-hidden overflow-y-auto p-3">
            {activeArtifactJobs.length > 0 && (
              <div
                data-testid="kc-artifacts-processing-queue"
                className="flex min-w-0 flex-col gap-1.5 rounded-lg border border-primary/30 bg-primary/5 p-2.5"
              >
                <div className="flex items-center justify-between text-xs font-medium text-primary">
                  <span className="flex items-center gap-1.5">
                    <Spinner className="size-3.5" />
                    Building artifacts
                  </span>
                  <span className="text-[11px] text-foreground/70">
                    Background
                  </span>
                </div>
                <div className="flex min-w-0 flex-col gap-1.5">
                  {activeArtifactJobs.map((job) => {
                    const title =
                      typeof job.payload?.title === 'string' && job.payload.title
                        ? job.payload.title
                        : 'Project Artifact'
                    const jobFormat =
                      typeof job.payload?.format === 'string' && job.payload.format
                        ? job.payload.format
                        : typeof job.payload?.preferred_format === 'string' &&
                            job.payload.preferred_format
                          ? job.payload.preferred_format
                          : null
                    const isCancelling =
                      cancellingJobId === job.job_id || job.cancel_requested
                    return (
                      <div
                        key={job.job_id}
                        className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-border bg-card px-2.5 py-2 text-xs"
                      >
                        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                          <span
                            title={title}
                            className="truncate font-medium text-foreground"
                          >
                            {title}
                          </span>
                          <span className="text-[11px] text-foreground/70">
                            <span className="capitalize">
                              {isCancelling
                                ? 'Cancelling...'
                                : (job.stage || job.status).replace(/_/g, ' ')}
                            </span>
                            {jobFormat && (
                              <span className="uppercase"> · .{jobFormat}</span>
                            )}
                          </span>
                        </div>
                        <Button
                          type="button"
                          variant="ghost"
                          size="xs"
                          disabled={isCancelling}
                          onClick={() => onCancelBackgroundJob(job.job_id)}
                          className="h-7 shrink-0 px-2 text-xs font-medium text-destructive hover:bg-destructive/10 hover:text-destructive"
                        >
                          Cancel
                        </Button>
                      </div>
                    )
                  })}
                </div>
              </div>
            )}

            {projectArtifacts.length === 0 && activeArtifactJobs.length === 0 ? (
              <Empty className="border border-dashed border-border bg-card/30 py-8">
                <EmptyHeader>
                  <EmptyMedia variant="icon">
                    <LayersIcon aria-hidden="true" />
                  </EmptyMedia>
                  <EmptyTitle className="text-sm">No artifacts yet</EmptyTitle>
                  <EmptyDescription className="text-xs">
                    Ask the agent in chat to create a document, or click
                    &ldquo;Generate Artifact&rdquo; above.
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : projectArtifacts.length === 0 ? null : (
              <div className="flex min-w-0 flex-col gap-2.5">
                {projectArtifacts.map((art) => {
                  const isPromoting = promotingArtifactId === art.artifact_uuid
                  const preferredFmt = (
                    art.preferred_format ||
                    art.format ||
                    'md'
                  ).toUpperCase()
                  return (
                    <div
                      key={art.artifact_uuid}
                      className="flex min-w-0 flex-col gap-2.5 rounded-lg border border-border bg-card p-3 transition-colors hover:border-primary/50"
                    >
                      <div className="flex min-w-0 items-start justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => onPreviewArtifact(art.artifact_uuid)}
                          className="flex min-w-0 flex-1 flex-col gap-1 text-left"
                        >
                          <span
                            title={art.title}
                            className="line-clamp-2 text-[13.5px] font-semibold leading-snug text-foreground hover:text-primary [overflow-wrap:anywhere]"
                          >
                            {art.title}
                          </span>
                          <div className="flex flex-wrap items-center gap-1.5 text-xs text-foreground/75 tabular-nums">
                            <Badge
                              variant="secondary"
                              className="border border-border/80 px-1.5 py-0.5 text-[11px] font-medium uppercase text-foreground/90"
                            >
                              .{preferredFmt}
                            </Badge>
                            <span>v{art.current_version}</span>
                          </div>
                        </button>
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon-xs"
                          onClick={() => onRequestDeleteArtifact(art)}
                          aria-label={`Delete ${art.title}`}
                          title="Delete artifact"
                          className="shrink-0 text-muted-foreground hover:text-destructive"
                        >
                          <Trash2Icon aria-hidden="true" />
                        </Button>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 border-t border-border/70 pt-2.5">
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          onClick={() => onPreviewArtifact(art.artifact_uuid)}
                          className="h-7 px-2.5 text-xs font-medium"
                        >
                          <EyeIcon data-icon="inline-start" aria-hidden="true" />
                          Preview
                        </Button>

                        {/* Install / Download Dropdown (TXT / MD / PDF / DOCX) */}
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button
                              type="button"
                              variant="outline"
                              size="xs"
                              className="h-7 px-2.5 text-xs font-medium"
                              disabled={
                                exportingArtifactKey !== null &&
                                exportingArtifactKey.startsWith(art.artifact_uuid)
                              }
                            >
                              <DownloadIcon
                                data-icon="inline-start"
                                aria-hidden="true"
                              />
                              Install
                              <ChevronDownIcon
                                data-icon="inline-end"
                                aria-hidden="true"
                              />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent
                            data-workspace-theme={theme}
                            align="start"
                            className="w-48 font-sans"
                          >
                            <DropdownMenuLabel className="text-xs text-foreground/75">
                              Download Format
                            </DropdownMenuLabel>
                            <DropdownMenuGroup>
                              <DropdownMenuItem
                                onClick={() =>
                                  onDownloadArtifact(art.artifact_uuid, 'txt')
                                }
                              >
                                Plain Text (.txt)
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                onClick={() =>
                                  onDownloadArtifact(art.artifact_uuid, 'md')
                                }
                              >
                                Markdown (.md)
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                onClick={() =>
                                  onDownloadArtifact(art.artifact_uuid, 'pdf')
                                }
                              >
                                PDF Document (.pdf)
                              </DropdownMenuItem>
                              <DropdownMenuItem
                                onClick={() =>
                                  onDownloadArtifact(art.artifact_uuid, 'docx')
                                }
                              >
                                Word Document (.docx)
                              </DropdownMenuItem>
                            </DropdownMenuGroup>
                          </DropdownMenuContent>
                        </DropdownMenu>

                        {/* Add to Knowledge Base button */}
                        <Button
                          type="button"
                          variant="secondary"
                          size="xs"
                          disabled={isPromoting}
                          onClick={() => onPromoteArtifactToKb(art)}
                          className="h-7 px-2.5 text-xs font-medium"
                          title="Index this artifact into the project Knowledge Base"
                        >
                          {isPromoting ? (
                            <Spinner className="size-3" />
                          ) : (
                            <DatabaseIcon
                              data-icon="inline-start"
                              aria-hidden="true"
                            />
                          )}
                          Add to KB
                        </Button>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>

          <div className="shrink-0 border-t border-border bg-card/70 px-3.5 py-2.5 text-xs text-foreground/80">
            <div className="flex items-center justify-between tabular-nums">
              <span>Project Artifacts</span>
              <span className="font-medium text-foreground">
                {projectArtifacts.length} saved
              </span>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
