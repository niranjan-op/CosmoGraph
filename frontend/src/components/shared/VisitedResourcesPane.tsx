import React, { useMemo, useState } from 'react'
import {
  AlertTriangleIcon,
  ExternalLinkIcon,
  FileTextIcon,
  GitBranchIcon,
  GlobeIcon,
  SearchCheckIcon,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import { cn } from '@/lib/utils'
import type { VisitedResourceItem } from '@/lib/workspaceStore'

export interface VisitedResourcesPaneProps {
  resources: VisitedResourceItem[]
  onInspectDocument?: (resource: VisitedResourceItem) => void
  emptyDescription?: string
  className?: string
}

type ResourceKindFilter = 'all' | 'web' | 'document' | 'graph'

function formatDomainFromUrl(rawUrl: string | null | undefined): string {
  if (!rawUrl) return ''
  try {
    return new URL(rawUrl).hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}

function resolveStatusBadge(item: VisitedResourceItem): {
  label: string
  toneClass: string
} {
  if (item.status === 'blocked') {
    const code = item.http_status ? ` · ${item.http_status}` : ''
    return {
      label: `Blocked${code}`,
      toneClass: 'border-destructive/40 bg-destructive/10 text-destructive',
    }
  }
  if (item.cited || item.status === 'cited') {
    return {
      label: 'Cited',
      toneClass:
        'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
    }
  }
  if (item.status === 'fetched') {
    return {
      label: 'Read',
      toneClass:
        'border-cyan-500/35 bg-cyan-500/10 text-cyan-800 dark:text-cyan-300',
    }
  }
  if (item.status === 'prompt') {
    return {
      label: 'Prompt link',
      toneClass: 'border-border bg-muted/60 text-foreground/80',
    }
  }
  if (item.kind === 'web' && item.status === 'found') {
    return {
      label: 'Search result',
      toneClass: 'border-border bg-muted/60 text-foreground/80',
    }
  }
  return {
    label: 'Examined',
    toneClass: 'border-border bg-muted/60 text-foreground/80',
  }
}

export function VisitedResourcesPane({
  resources,
  onInspectDocument,
  emptyDescription = 'Web pages, document passages, and graph entities checked by the agent appear here.',
  className,
}: VisitedResourcesPaneProps): React.ReactElement {
  const [filter, setFilter] = useState<ResourceKindFilter>('all')

  const counts = useMemo(() => {
    let web = 0
    let document = 0
    let graph = 0
    for (const item of resources) {
      if (item.kind === 'web') web += 1
      else if (item.kind === 'document') document += 1
      else if (item.kind === 'graph') graph += 1
    }
    return { all: resources.length, web, document, graph }
  }, [resources])

  const effectiveFilter: ResourceKindFilter =
    filter !== 'all' && counts[filter] === 0 ? 'all' : filter

  const filteredResources = useMemo(() => {
    if (effectiveFilter === 'all') return resources
    return resources.filter((item) => item.kind === effectiveFilter)
  }, [effectiveFilter, resources])

  const filterTabs: Array<{ key: ResourceKindFilter; label: string; count: number }> = [
    { key: 'all', label: 'All', count: counts.all },
    { key: 'web', label: 'Web', count: counts.web },
    { key: 'document', label: 'Docs', count: counts.document },
    { key: 'graph', label: 'Graph', count: counts.graph },
  ]

  return (
    <div
      data-testid="kc-visited-resources-pane"
      className={cn('flex min-h-0 flex-1 flex-col', className)}
    >
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-border/80 bg-muted/25 px-3.5 py-2">
        <div
          role="group"
          aria-label="Filter referred resources"
          className="flex flex-wrap items-center gap-1.5"
        >
          {filterTabs.map((tab) => {
            if (tab.key !== 'all' && tab.count === 0) return null
            const active = effectiveFilter === tab.key
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => setFilter(tab.key)}
                aria-pressed={active}
                data-testid={`kc-visited-filter-${tab.key}`}
                className={cn(
                  'inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[13px] font-medium transition-colors',
                  active
                    ? 'bg-background text-foreground shadow-2xs ring-1 ring-border/80'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <span>{tab.label}</span>
                <span className="text-xs opacity-75 tabular-nums">
                  {tab.count}
                </span>
              </button>
            )
          })}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-3 py-3">
        {filteredResources.length === 0 ? (
          <div className="flex h-full min-h-[16rem] items-center justify-center px-2">
            <Empty className="border-0 p-4">
              <EmptyHeader>
                <EmptyMedia variant="icon">
                  <SearchCheckIcon />
                </EmptyMedia>
                <EmptyTitle className="text-sm font-medium text-foreground">
                  No referred resources yet
                </EmptyTitle>
                <EmptyDescription className="text-[13px] leading-relaxed text-muted-foreground">
                  {emptyDescription}
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          </div>
        ) : (
          <div className="flex flex-col gap-2">
            {filteredResources.map((item) => {
              const badge = resolveStatusBadge(item)
              const domain = formatDomainFromUrl(item.url)
              const subtitle =
                item.kind === 'web'
                  ? domain || item.url || 'Web source'
                  : item.subtitle || item.page_label || (item.kind === 'graph' ? 'Graph entity' : 'Document passage')
              const KindIcon =
                item.status === 'blocked'
                  ? AlertTriangleIcon
                  : item.kind === 'web'
                    ? GlobeIcon
                    : item.kind === 'graph'
                      ? GitBranchIcon
                      : FileTextIcon
              const canInspectDoc =
                item.kind === 'document' && Boolean(item.doc_uuid) && Boolean(onInspectDocument)

              return (
                <article
                  key={`${item.kind}:${item.id}`}
                  data-testid="kc-visited-resource-card"
                  className={cn(
                    'flex flex-col gap-2 rounded-lg border bg-card px-3 py-2.5 transition-colors',
                    item.status === 'blocked'
                      ? 'border-destructive/35 bg-destructive/5'
                      : 'border-border hover:border-primary/40',
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex min-w-0 items-start gap-2">
                      <KindIcon
                        aria-hidden="true"
                        className={cn(
                          'mt-0.5 size-4 shrink-0',
                          item.status === 'blocked'
                            ? 'text-destructive'
                            : item.kind === 'web'
                              ? 'text-cyan-600 dark:text-cyan-400'
                              : item.kind === 'graph'
                                ? 'text-violet-600 dark:text-violet-400'
                                : 'text-primary',
                        )}
                      />
                      <div className="flex min-w-0 flex-col gap-0.5">
                        {item.kind === 'web' && item.url ? (
                          <a
                            href={item.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            title={item.url}
                            className="line-clamp-2 inline-flex items-start gap-1 text-sm font-medium leading-snug text-foreground underline-offset-2 hover:text-primary hover:underline [overflow-wrap:anywhere]"
                          >
                            <span>{item.title || item.url}</span>
                            <ExternalLinkIcon className="mt-1 size-3 shrink-0 opacity-70" />
                          </a>
                        ) : canInspectDoc ? (
                          <button
                            type="button"
                            onClick={() => onInspectDocument?.(item)}
                            className="line-clamp-2 text-left text-sm font-medium leading-snug text-foreground underline-offset-2 hover:text-primary hover:underline [overflow-wrap:anywhere]"
                          >
                            {item.title}
                          </button>
                        ) : (
                          <span className="line-clamp-2 text-sm font-medium leading-snug text-foreground [overflow-wrap:anywhere]">
                            {item.title}
                          </span>
                        )}
                        <span className="truncate text-[12.5px] leading-snug text-muted-foreground">
                          {subtitle}
                        </span>
                      </div>
                    </div>

                    <Badge
                      variant="outline"
                      className={cn('h-auto shrink-0 px-2 py-0.5 text-xs font-medium', badge.toneClass)}
                    >
                      {badge.label}
                    </Badge>
                  </div>

                  {(item.error || item.excerpt) && (
                    <p
                      className={cn(
                        'line-clamp-3 text-[13px] leading-relaxed [overflow-wrap:anywhere]',
                        item.status === 'blocked'
                          ? 'text-destructive/90'
                          : 'text-foreground/75',
                      )}
                    >
                      {item.status === 'blocked' ? item.error || item.excerpt : item.excerpt}
                    </p>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </div>

      <div className="shrink-0 border-t border-border bg-card/70 px-3.5 py-2.5 text-[13px] text-foreground/80">
        <div className="flex items-center justify-between tabular-nums">
          <span>Referred in thread</span>
          <span className="font-medium text-foreground">
            {resources.length} resource{resources.length === 1 ? '' : 's'}
          </span>
        </div>
      </div>
    </div>
  )
}
