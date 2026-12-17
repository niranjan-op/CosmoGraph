import * as React from 'react'
import { useMemo } from 'react'
import {
  ArrowDownLeftIcon,
  ArrowLeftIcon,
  ArrowUpRightIcon,
  BookOpenIcon,
  CrosshairIcon,
  FileTextIcon,
  FocusIcon,
  XIcon,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { TIER_NAMES } from './types.ts'
import type { BuiltKnowledgeGraph, GraphEdge, GraphNode } from './types.ts'

export interface NodeInspectorDrawerProps {
  node: GraphNode | null
  graph: BuiltKnowledgeGraph
  localGraphActive: boolean
  onClose: () => void
  onSelectNode: (nodeId: string) => void
  onToggleLocalGraph: () => void
  onCenterNode: (node: GraphNode) => void
  onInspectDocument?: (docUuid: string) => void
  variant?: 'overlay' | 'inline'
  backLabel?: string
}

interface RelationshipRow {
  edge: GraphEdge
  neighbor: GraphNode
}

function formatEdgeType(rawType: string): string {
  return rawType.replace(/_/g, ' ').trim() || 'RELATED'
}

function formatLayerLabel(rawLayer: string): string {
  const lower = rawLayer.trim().toLowerCase()
  if (lower === 'why') return 'Why'
  if (lower === 'what') return 'What'
  return rawLayer.charAt(0).toUpperCase() + rawLayer.slice(1)
}

export function NodeInspectorDrawer({
  node,
  graph,
  localGraphActive,
  onClose,
  onSelectNode,
  onToggleLocalGraph,
  onCenterNode,
  onInspectDocument,
  variant = 'overlay',
  backLabel = 'All entities',
}: NodeInspectorDrawerProps): React.ReactElement | null {
  const { outgoing, incoming } = useMemo(() => {
    if (!node) {
      return { outgoing: [] as RelationshipRow[], incoming: [] as RelationshipRow[] }
    }

    const outRows: RelationshipRow[] = []
    const inRows: RelationshipRow[] = []

    for (const edge of graph.directedEdges) {
      if (edge.src === node.id) {
        const neighbor = graph.nodeMap.get(edge.dst)
        if (neighbor) {
          outRows.push({ edge, neighbor })
        }
      } else if (edge.dst === node.id) {
        const neighbor = graph.nodeMap.get(edge.src)
        if (neighbor) {
          inRows.push({ edge, neighbor })
        }
      }
    }

    outRows.sort((a, b) => a.neighbor.name.localeCompare(b.neighbor.name))
    inRows.sort((a, b) => a.neighbor.name.localeCompare(b.neighbor.name))

    return { outgoing: outRows, incoming: inRows }
  }, [node, graph])

  if (!node) return null

  const trimmedSummary = node.summary?.trim() ?? ''
  const trimmedText = node.text?.trim() ?? ''
  const showFullText = trimmedText.length > 0 && trimmedText !== trimmedSummary
  const tierLabel = TIER_NAMES[node.tier]

  const isInline = variant === 'inline'

  return (
    <aside
      aria-label={`Entity inspector: ${node.name}`}
      className={cn(
        'flex flex-col text-card-foreground',
        isInline
          ? 'min-h-0 flex-1 bg-card/60'
          : 'absolute inset-y-0 right-0 z-20 w-80 max-w-full border-l border-border bg-card/95 shadow-xl backdrop-blur-md animate-in duration-200 slide-in-from-right-4 motion-reduce:animate-none sm:w-96',
      )}
    >
      {/* Header */}
      <div
        className={cn(
          'shrink-0 border-b border-border/80',
          isInline ? 'px-3 py-2.5' : 'px-4 py-3',
        )}
      >
        {isInline && (
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <Button
              type="button"
              variant="ghost"
              size="xs"
              onClick={onClose}
              className="h-6 px-1.5 text-xs text-muted-foreground hover:text-foreground"
            >
              <ArrowLeftIcon data-icon="inline-start" aria-hidden="true" />
              <span>{backLabel}</span>
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={onClose}
              aria-label="Close entity inspector"
              title="Close inspector (Esc)"
            >
              <XIcon aria-hidden="true" />
            </Button>
          </div>
        )}
        <div className="flex items-start justify-between gap-2">
          <h3 className="text-sm font-semibold leading-snug break-words text-foreground">
            {node.name}
          </h3>
          {!isInline && (
            <Button
              type="button"
              variant="ghost"
              size="icon-xs"
              onClick={onClose}
              aria-label="Close entity inspector"
              title="Close inspector (Esc)"
            >
              <XIcon className="size-3.5" aria-hidden="true" />
            </Button>
          )}
        </div>

        {/* Metadata Badges */}
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <Badge variant="secondary" className="text-[11px]">
            {node.type}
          </Badge>
          {node.layer && (
            <Badge
              variant="outline"
              className="border-aurora-violet/35 bg-aurora-violet/10 text-[11px] text-foreground"
            >
              {formatLayerLabel(node.layer)}
            </Badge>
          )}
          {node.status && (
            <Badge variant="outline" className="text-[11px] capitalize">
              {node.status}
            </Badge>
          )}
          <Badge
            variant="outline"
            className="border-aurora-cyan/35 bg-aurora-cyan/10 text-[11px] text-foreground"
          >
            {tierLabel}
          </Badge>
        </div>

        {/* Quick Actions */}
        <div className="mt-3 flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-pressed={localGraphActive}
            onClick={onToggleLocalGraph}
            className={cn(
              'flex-1',
              localGraphActive &&
                'border-aurora-cyan/45 bg-aurora-cyan/15 text-foreground hover:bg-aurora-cyan/20',
            )}
          >
            <FocusIcon data-icon="inline-start" aria-hidden="true" />
            <span>Focus 2-hop</span>
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => onCenterNode(node)}
            className="flex-1"
          >
            <CrosshairIcon data-icon="inline-start" aria-hidden="true" />
            <span>Center camera</span>
          </Button>
        </div>
      </div>

      {/* Scrollable Inspector Body */}
      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-3.5 text-xs">
        {/* Aliases */}
        {node.aliases.length > 0 && (
          <section aria-label="Aliases" className="space-y-1.5">
            <h4 className="text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
              Aliases
            </h4>
            <div className="flex flex-wrap gap-1">
              {node.aliases.map((alias) => (
                <span
                  key={alias}
                  className="inline-flex items-center rounded-md border border-border/70 bg-muted/45 px-2 py-0.5 text-[11px] text-foreground/90"
                >
                  {alias}
                </span>
              ))}
            </div>
          </section>
        )}

        {/* Summary & Full Text */}
        {(trimmedSummary.length > 0 || showFullText) && (
          <section aria-label="Description" className="space-y-2">
            {trimmedSummary.length > 0 && (
              <div className="space-y-1">
                <h4 className="text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Summary
                </h4>
                <p className="leading-relaxed text-foreground/90">{trimmedSummary}</p>
              </div>
            )}
            {showFullText && (
              <div className="space-y-1">
                <h4 className="text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Details
                </h4>
                <p className="leading-relaxed whitespace-pre-wrap text-muted-foreground">
                  {trimmedText}
                </p>
              </div>
            )}
          </section>
        )}

        {/* Connected Relationships */}
        {(outgoing.length > 0 || incoming.length > 0) && (
          <section aria-label="Connected relationships" className="space-y-3">
            {outgoing.length > 0 && (
              <div className="space-y-1.5">
                <h4 className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  <ArrowUpRightIcon className="size-3 text-aurora-cyan" aria-hidden="true" />
                  <span>Outgoing</span>
                  <span className="font-mono text-[10px] tabular-nums">
                    ({outgoing.length})
                  </span>
                </h4>
                <ul className="space-y-1">
                  {outgoing.map(({ edge, neighbor }) => (
                    <li key={edge.id}>
                      <button
                        type="button"
                        onClick={() => onSelectNode(neighbor.id)}
                        className="group flex w-full items-center justify-between gap-2 rounded-lg border border-border/60 bg-muted/30 px-2.5 py-1.5 text-left transition-colors hover:border-aurora-cyan/40 hover:bg-muted/65 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        <span className="min-w-0 flex-1 truncate font-medium text-foreground group-hover:text-aurora-cyan">
                          {neighbor.name}
                        </span>
                        <span className="shrink-0 rounded border border-border/70 bg-background/80 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground uppercase">
                          {formatEdgeType(edge.type)}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {incoming.length > 0 && (
              <div className="space-y-1.5">
                <h4 className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
                  <ArrowDownLeftIcon className="size-3 text-aurora-violet" aria-hidden="true" />
                  <span>Incoming</span>
                  <span className="font-mono text-[10px] tabular-nums">
                    ({incoming.length})
                  </span>
                </h4>
                <ul className="space-y-1">
                  {incoming.map(({ edge, neighbor }) => (
                    <li key={edge.id}>
                      <button
                        type="button"
                        onClick={() => onSelectNode(neighbor.id)}
                        className="group flex w-full items-center justify-between gap-2 rounded-lg border border-border/60 bg-muted/30 px-2.5 py-1.5 text-left transition-colors hover:border-aurora-violet/40 hover:bg-muted/65 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        <span className="min-w-0 flex-1 truncate font-medium text-foreground group-hover:text-aurora-cyan">
                          {neighbor.name}
                        </span>
                        <span className="shrink-0 rounded border border-border/70 bg-background/80 px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground uppercase">
                          {formatEdgeType(edge.type)}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        )}

        {/* Grounded Evidence */}
        {node.evidence.length > 0 && (
          <section aria-label="Grounded evidence" className="space-y-2">
            <h4 className="flex items-center gap-1.5 text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
              <FileTextIcon className="size-3" aria-hidden="true" />
              <span>Grounded Evidence</span>
              <span className="font-mono text-[10px] tabular-nums">
                ({node.evidence.length})
              </span>
            </h4>
            <ul className="space-y-2">
              {node.evidence.map((ev, idx) => (
                <li
                  key={`${ev.ref || ev.kind}-${idx}`}
                  className="space-y-1.5 rounded-lg border border-border/70 bg-muted/25 p-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <Badge
                      variant="outline"
                      className="max-w-full truncate text-[10px] font-medium"
                      title={ev.filename ?? ev.kind}
                    >
                      {ev.filename || ev.kind || 'Evidence'}
                    </Badge>
                    {ev.doc_uuid && onInspectDocument && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="xs"
                        onClick={() => onInspectDocument(ev.doc_uuid!)}
                        className="h-5 px-1.5 text-[11px] text-aurora-cyan hover:text-foreground"
                      >
                        <BookOpenIcon data-icon="inline-start" aria-hidden="true" />
                        <span>View Passages</span>
                      </Button>
                    )}
                  </div>
                  {ev.excerpt && (
                    <p className="leading-relaxed text-muted-foreground">
                      {ev.excerpt}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        {trimmedSummary.length === 0 &&
          !showFullText &&
          outgoing.length === 0 &&
          incoming.length === 0 &&
          node.evidence.length === 0 && (
            <p className="rounded-lg border border-dashed border-border/70 p-3 text-center text-muted-foreground">
              No additional summary, relationships, or passage excerpts recorded for this entity yet.
            </p>
          )}
      </div>
    </aside>
  )
}
