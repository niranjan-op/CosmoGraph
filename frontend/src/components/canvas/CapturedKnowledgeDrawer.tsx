import React, { useCallback, useEffect, useState } from 'react'
import { GitBranchIcon, RefreshCwIcon, Trash2Icon } from 'lucide-react'
import { GraphLoader } from '../shared/GraphLoader'
import { Badge } from '../ui/badge'
import { Button } from '../ui/button'
import {
  Card,
  CardAction,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '../ui/card'
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '../ui/empty'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '../ui/select'
import { Separator } from '../ui/separator'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '../ui/sheet'
import {
  deleteGraphNodeApi,
  fetchProjectGraphApi,
  getEffectiveIdToken,
  updateGraphNodeApi,
  type ProjectGraphNodeRecord,
} from '@/lib/api'
import { useAuth } from '@/lib/auth'

export interface CapturedKnowledgeDrawerProps {
  open: boolean
  onClose: () => void
  projectUuid: string
  canEdit: boolean
  theme: 'light' | 'dark'
  onGraphCountChange?: (count: number) => void
}

const STATUS_OPTIONS = ['agreed', 'open', 'deferred', 'rejected', 'resolved'] as const

export function CapturedKnowledgeDrawer({
  open,
  onClose,
  projectUuid,
  canEdit,
  theme,
  onGraphCountChange,
}: CapturedKnowledgeDrawerProps): React.ReactElement {
  const { user } = useAuth()
  const [nodes, setNodes] = useState<ProjectGraphNodeRecord[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busyNodeId, setBusyNodeId] = useState<string | null>(null)

  const loadGraph = useCallback(async () => {
    if (!projectUuid) return
    setLoading(true)
    setError(null)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      const data = await fetchProjectGraphApi(token, projectUuid)
      setNodes(data.nodes || [])
      onGraphCountChange?.(data.total_nodes ?? (data.nodes || []).length)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load captured knowledge')
    } finally {
      setLoading(false)
    }
  }, [onGraphCountChange, projectUuid, user])

  useEffect(() => {
    if (open) {
      void loadGraph()
    }
  }, [open, loadGraph])

  const whyNodes = nodes.filter((n) => n.layer === 'Why')
  const whatNodes = nodes.filter((n) => n.layer !== 'Why')

  const handleStatusChange = async (nodeUuid: string, nextStatus: string): Promise<void> => {
    setBusyNodeId(nodeUuid)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      await updateGraphNodeApi(token, projectUuid, nodeUuid, { status: nextStatus })
      setNodes((prev) =>
        prev.map((n) => (n.node_uuid === nodeUuid ? { ...n, status: nextStatus } : n)),
      )
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update node')
    } finally {
      setBusyNodeId(null)
    }
  }

  const handleDeleteNode = async (nodeUuid: string): Promise<void> => {
    setBusyNodeId(nodeUuid)
    try {
      const token = getEffectiveIdToken(user?.idToken)
      await deleteGraphNodeApi(token, projectUuid, nodeUuid)
      setNodes((prev) => {
        const next = prev.filter((n) => n.node_uuid !== nodeUuid)
        onGraphCountChange?.(next.length)
        return next
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete node')
    } finally {
      setBusyNodeId(null)
    }
  }

  const renderGroup = (title: string, items: ProjectGraphNodeRecord[]): React.ReactElement => (
    <section className="flex flex-col gap-2.5">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold tracking-wider text-muted-foreground uppercase">
          {title}
        </h3>
        <Badge variant="secondary" className="font-mono tabular-nums">
          {items.length}
        </Badge>
      </div>
      {items.length === 0 ? (
        <Empty className="border border-dashed border-border py-6">
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <GitBranchIcon />
            </EmptyMedia>
            <EmptyTitle className="text-sm">None captured yet</EmptyTitle>
            <EmptyDescription className="text-xs">
              Agreed requirements, decisions, and architecture nodes appear here automatically.
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <div className="flex flex-col gap-2">
          {items.map((node) => (
            <Card key={node.node_uuid} size="sm">
              <CardHeader>
                <CardTitle className="flex flex-wrap items-center gap-1.5">
                  <Badge variant="outline">{node.type}</Badge>
                  <span>{node.name}</span>
                </CardTitle>
                {canEdit && (
                  <CardAction>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-xs"
                      disabled={busyNodeId === node.node_uuid}
                      onClick={() => void handleDeleteNode(node.node_uuid)}
                      aria-label={`Delete ${node.name}`}
                    >
                      <Trash2Icon />
                    </Button>
                  </CardAction>
                )}
                {node.summary && (
                  <CardDescription className="text-xs leading-relaxed">
                    {node.summary}
                  </CardDescription>
                )}
              </CardHeader>

              <CardFooter className="justify-between gap-2">
                <span className="text-[11px] text-muted-foreground">
                  {node.evidence?.length
                    ? `${node.evidence.length} provenance link(s)`
                    : 'Captured'}
                </span>
                {canEdit ? (
                  <Select
                    value={node.status || 'agreed'}
                    disabled={busyNodeId === node.node_uuid}
                    onValueChange={(val) => void handleStatusChange(node.node_uuid, val)}
                  >
                    <SelectTrigger
                      size="sm"
                      aria-label={`Status for ${node.name}`}
                      className="w-28 text-xs"
                    >
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent data-workspace-theme={theme}>
                      <SelectGroup>
                        {STATUS_OPTIONS.map((st) => (
                          <SelectItem key={st} value={st}>
                            {st}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                ) : (
                  <Badge variant="secondary">{node.status || 'agreed'}</Badge>
                )}
              </CardFooter>
            </Card>
          ))}
        </div>
      )}
    </section>
  )

  return (
    <Sheet open={open} onOpenChange={(nextOpen) => (!nextOpen ? onClose() : undefined)}>
      <SheetContent
        side="right"
        data-workspace-theme={theme}
        className="w-full sm:max-w-md"
      >
        <SheetHeader className="border-b border-border/80 pr-10">
          <div className="flex items-center justify-between gap-2">
            <SheetTitle className="flex items-center gap-2">
              <GitBranchIcon className="size-4 text-primary" aria-hidden="true" />
              <span>Captured Knowledge</span>
            </SheetTitle>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={() => void loadGraph()}
              disabled={loading}
              aria-label="Refresh captured knowledge"
            >
              <RefreshCwIcon />
            </Button>
          </div>
          <SheetDescription>
            Automatically recorded into your project&apos;s Knowledge Graph and Vault.
          </SheetDescription>
        </SheetHeader>

        <div className="relative flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-4 pb-4">
          {loading && nodes.length > 0 && (
            <GraphLoader
              variant="bar"
              label="Refreshing captured knowledge"
              className="sticky top-0 z-10 -mx-4"
            />
          )}
          {error && (
            <div
              role="alert"
              className="rounded-lg border border-destructive/40 bg-destructive/10 p-3 text-xs text-destructive"
            >
              {error}
            </div>
          )}
          {loading && nodes.length === 0 ? (
            <div className="flex flex-1 items-center justify-center py-12">
              <GraphLoader
                variant="stage"
                size="sm"
                label="Reading captured knowledge…"
                sublabel="Syncing Why & What graph nodes"
              />
            </div>
          ) : (
            <>
              {renderGroup('Why Layer — Decisions & Requirements', whyNodes)}
              <Separator />
              {renderGroup('What Layer — Modules & Infrastructure', whatNodes)}
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}
