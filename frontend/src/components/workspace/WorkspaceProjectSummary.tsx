import React from 'react'
import {
  AlertCircleIcon,
  FileTextIcon,
  RefreshCwIcon,
  SparklesIcon,
} from 'lucide-react'
import { AgentMarkdown } from '@/components/chat/AgentMarkdown'
import { Button } from '@/components/ui/button'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { Skeleton } from '@/components/ui/skeleton'
import { Spinner } from '@/components/ui/spinner'
import type { ProjectSummaryStatus } from '@/lib/api'
import { cn } from '@/lib/utils'
import { formatRelativeChatTime } from './workspaceHelpers'

export interface WorkspaceProjectSummaryProps {
  projectName: string
  projectDescription?: string
  summaryMd: string | null | undefined
  summaryUpdatedAt: string | null | undefined
  summaryStatus: ProjectSummaryStatus
  summaryError: string | null | undefined
  summarySourceCount: number
  totalSourcesCount: number
  canRefresh: boolean
  refreshingRequest: boolean
  onRefreshSummary: () => void
  onUploadSources?: () => void
}

export function WorkspaceProjectSummary({
  projectName,
  projectDescription,
  summaryMd,
  summaryUpdatedAt,
  summaryStatus,
  summaryError,
  summarySourceCount,
  totalSourcesCount,
  canRefresh,
  refreshingRequest,
  onRefreshSummary,
  onUploadSources,
}: WorkspaceProjectSummaryProps): React.ReactElement {
  const isUpdating =
    refreshingRequest ||
    summaryStatus === 'queued' ||
    summaryStatus === 'generating'
  const hasSummary = Boolean(summaryMd && summaryMd.trim().length > 0)
  const updatedLabel = formatRelativeChatTime(summaryUpdatedAt || '')
  const hasContext =
    totalSourcesCount > 0 || Boolean(projectDescription && projectDescription.trim())

  return (
    <section
      aria-label="Project summary"
      data-testid="kc-project-summary-pane"
      className="flex h-full min-h-0 w-full flex-col bg-sidebar text-sidebar-foreground"
    >
      {/* Editorial Header */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/80 px-4 py-3">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="truncate text-[13px] font-semibold tracking-tight text-foreground">
            Project brief
          </h2>
          {isUpdating && (
            <span
              data-testid="kc-summary-updating-indicator"
              className="inline-flex items-center gap-1.5 text-[11px] font-medium text-primary"
            >
              <Spinner className="size-3" />
              <span>Updating</span>
            </span>
          )}
        </div>

        {canRefresh && hasContext && (
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            disabled={isUpdating}
            onClick={onRefreshSummary}
            aria-label="Refresh project brief"
            title={
              isUpdating
                ? 'Refreshing project brief in background…'
                : 'Refresh project brief'
            }
            data-testid="kc-refresh-summary-btn"
            className="shrink-0 text-muted-foreground hover:text-foreground"
          >
            <RefreshCwIcon
              className={cn(isUpdating && 'animate-spin')}
              aria-hidden="true"
            />
          </Button>
        )}
      </div>

      {/* Scrollable Summary Body */}
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-x-hidden overflow-y-auto px-4 py-4">
        {summaryStatus === 'failed' && summaryError && (
          <div
            role="status"
            className="flex items-start gap-2 rounded-md border border-destructive/35 bg-destructive/10 px-3 py-2.5 text-xs leading-relaxed text-destructive"
          >
            <AlertCircleIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            <div className="flex min-w-0 flex-1 flex-col gap-1.5">
              <span className="[overflow-wrap:anywhere]">{summaryError}</span>
              {canRefresh && (
                <div>
                  <Button
                    type="button"
                    variant="outline"
                    size="xs"
                    onClick={onRefreshSummary}
                    disabled={isUpdating}
                    className="h-6 border-destructive/40 px-2 text-xs text-destructive hover:bg-destructive/15"
                  >
                    Retry
                  </Button>
                </div>
              )}
            </div>
          </div>
        )}

        {hasSummary ? (
          <article
            data-testid="kc-project-summary-content"
            className={cn(
              'min-w-0 text-[13.5px] leading-[1.65] text-foreground/90',
              '[&_h3]:mt-5 [&_h3]:mb-2 [&_h3]:text-[12.5px] [&_h3]:font-semibold [&_h3]:tracking-tight [&_h3]:text-foreground',
              '[&_p]:mb-3 [&_p:last-child]:mb-0',
              '[&_ul]:my-2 [&_ul]:flex [&_ul]:flex-col [&_ul]:gap-1.5 [&_ul]:pl-4',
              '[&_li]:text-[13px] [&_li]:leading-[1.55] [&_li]:text-foreground/85',
              '[&_strong]:font-semibold [&_strong]:text-foreground',
            )}
          >
            <AgentMarkdown content={summaryMd!.trim()} />
          </article>
        ) : isUpdating ? (
          <div
            data-testid="kc-project-summary-skeleton"
            className="flex flex-col gap-3 py-2"
          >
            <p className="text-xs leading-relaxed text-muted-foreground">
              Synthesizing a grounded brief for {projectName} in the background.
              It will be saved automatically for future visits.
            </p>
            <div className="flex flex-col gap-2">
              <Skeleton className="h-3.5 w-full rounded" />
              <Skeleton className="h-3.5 w-11/12 rounded" />
              <Skeleton className="h-3.5 w-4/5 rounded" />
            </div>
            <Skeleton className="mt-2 h-3.5 w-2/5 rounded" />
            <div className="flex flex-col gap-2">
              <Skeleton className="h-3 w-full rounded" />
              <Skeleton className="h-3 w-5/6 rounded" />
              <Skeleton className="h-3 w-3/4 rounded" />
            </div>
          </div>
        ) : hasContext ? (
          <Empty
            data-testid="kc-project-summary-unbuilt"
            className="my-auto border border-dashed border-border/80 bg-card/30 px-4 py-8"
          >
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <SparklesIcon aria-hidden="true" />
              </EmptyMedia>
              <EmptyTitle className="text-sm">Brief not generated yet</EmptyTitle>
              <EmptyDescription className="text-xs leading-relaxed">
                Generate a persistent briefing from your {totalSourcesCount}{' '}
                {totalSourcesCount === 1 ? 'source' : 'sources'}. Once saved, it
                loads instantly whenever you open this project.
              </EmptyDescription>
            </EmptyHeader>
            {canRefresh && (
              <EmptyContent>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={onRefreshSummary}
                  disabled={isUpdating}
                  data-testid="kc-generate-summary-btn"
                >
                  <SparklesIcon data-icon="inline-start" aria-hidden="true" />
                  Generate brief
                </Button>
              </EmptyContent>
            )}
          </Empty>
        ) : (
          <Empty
            data-testid="kc-project-summary-empty"
            className="my-auto border border-dashed border-border/80 bg-card/30 px-4 py-8"
          >
            <EmptyHeader>
              <EmptyMedia variant="icon">
                <FileTextIcon aria-hidden="true" />
              </EmptyMedia>
              <EmptyTitle className="text-sm">No project brief yet</EmptyTitle>
              <EmptyDescription className="text-xs leading-relaxed">
                Upload documents in the Sources panel and CosmoGraph will build
                and save a grounded briefing automatically in the background.
              </EmptyDescription>
            </EmptyHeader>
            {onUploadSources && (
              <EmptyContent>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={onUploadSources}
                >
                  Upload sources
                </Button>
              </EmptyContent>
            )}
          </Empty>
        )}
      </div>

      {/* Quiet Metadata Footer */}
      {(hasSummary || updatedLabel) && (
        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-border/80 px-4 py-2.5 text-[11px] text-muted-foreground tabular-nums">
          <span className="truncate">
            {updatedLabel ? `Updated ${updatedLabel}` : 'Saved brief'}
          </span>
          {summarySourceCount > 0 && (
            <span className="shrink-0 font-mono">
              {summarySourceCount}{' '}
              {summarySourceCount === 1 ? 'source' : 'sources'}
            </span>
          )}
        </div>
      )}
    </section>
  )
}
