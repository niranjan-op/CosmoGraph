import React from 'react'
import { Link } from 'react-router'
import { DatabaseIcon, MessageSquareIcon, NetworkIcon, PenToolIcon } from 'lucide-react'
import { cn } from '@/lib/utils'

export type WorkspaceViewMode = 'workspace' | 'canvas' | 'graph' | 'knowledge-base'

export interface WorkspaceModeNavProps {
  projectId: string
  activeView: WorkspaceViewMode
  sourcesCount?: number
  graphNodesCount?: number | null
  onSelectWorkspaceView?: (view: 'workspace' | 'graph') => void
  className?: string
}

export function WorkspaceModeNav({
  projectId,
  activeView,
  sourcesCount,
  graphNodesCount,
  onSelectWorkspaceView,
  className,
}: WorkspaceModeNavProps): React.ReactElement {
  const itemBase =
    'inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring'
  const itemActive =
    'bg-background text-foreground shadow-2xs ring-1 ring-border/70'
  const itemIdle =
    'text-muted-foreground hover:text-foreground'

  const workspaceHref = `/projects/${projectId}`
  const canvasHref = `/projects/${projectId}/canvas`
  const graphHref = `/projects/${projectId}?view=graph`
  const kbHref = `/projects/${projectId}/knowledge-base`

  return (
    <nav
      aria-label="Workspace views"
      data-testid="kc-workspace-mode-nav"
      className={cn(
        'inline-flex shrink-0 items-center gap-0.5 rounded-lg border border-border/80 bg-muted/60 p-0.5',
        className,
      )}
    >
      {onSelectWorkspaceView ? (
        <button
          type="button"
          onClick={() => onSelectWorkspaceView('workspace')}
          aria-current={activeView === 'workspace' ? 'page' : undefined}
          data-testid="kc-nav-workspace"
          className={cn(
            itemBase,
            activeView === 'workspace' ? itemActive : itemIdle,
          )}
        >
          <MessageSquareIcon className="size-3.5 shrink-0" aria-hidden="true" />
          <span className="hidden sm:inline">Workspace</span>
        </button>
      ) : (
        <Link
          to={workspaceHref}
          aria-current={activeView === 'workspace' ? 'page' : undefined}
          data-testid="kc-nav-workspace"
          className={cn(
            itemBase,
            activeView === 'workspace' ? itemActive : itemIdle,
          )}
        >
          <MessageSquareIcon className="size-3.5 shrink-0" aria-hidden="true" />
          <span className="hidden sm:inline">Workspace</span>
        </Link>
      )}

      <Link
        to={canvasHref}
        aria-current={activeView === 'canvas' ? 'page' : undefined}
        data-testid="kc-nav-canvas"
        className={cn(
          itemBase,
          activeView === 'canvas' ? itemActive : itemIdle,
        )}
      >
        <PenToolIcon className="size-3.5 shrink-0" aria-hidden="true" />
        <span className="hidden sm:inline">Canvas</span>
      </Link>

      {onSelectWorkspaceView ? (
        <button
          type="button"
          onClick={() => onSelectWorkspaceView('graph')}
          aria-current={activeView === 'graph' ? 'page' : undefined}
          data-testid="kc-nav-graph"
          className={cn(
            itemBase,
            activeView === 'graph' ? itemActive : itemIdle,
          )}
        >
          <NetworkIcon className="size-3.5 shrink-0" aria-hidden="true" />
          <span className="hidden sm:inline">Graph</span>
          {typeof graphNodesCount === 'number' && graphNodesCount > 0 && (
            <span className="hidden font-mono text-[11px] text-muted-foreground tabular-nums xl:inline">
              {graphNodesCount}
            </span>
          )}
        </button>
      ) : (
        <Link
          to={graphHref}
          aria-current={activeView === 'graph' ? 'page' : undefined}
          data-testid="kc-nav-graph"
          className={cn(
            itemBase,
            activeView === 'graph' ? itemActive : itemIdle,
          )}
        >
          <NetworkIcon className="size-3.5 shrink-0" aria-hidden="true" />
          <span className="hidden sm:inline">Graph</span>
          {typeof graphNodesCount === 'number' && graphNodesCount > 0 && (
            <span className="hidden font-mono text-[11px] text-muted-foreground tabular-nums xl:inline">
              {graphNodesCount}
            </span>
          )}
        </Link>
      )}

      <Link
        to={kbHref}
        aria-current={activeView === 'knowledge-base' ? 'page' : undefined}
        data-testid="kc-nav-knowledge-base"
        className={cn(
          itemBase,
          activeView === 'knowledge-base' ? itemActive : itemIdle,
        )}
      >
        <DatabaseIcon className="size-3.5 shrink-0" aria-hidden="true" />
        <span className="hidden sm:inline">Knowledge Base</span>
        {typeof sourcesCount === 'number' && sourcesCount > 0 && (
          <span className="hidden font-mono text-[11px] text-muted-foreground tabular-nums xl:inline">
            {sourcesCount}
          </span>
        )}
      </Link>
    </nav>
  )
}
