import ELK from 'elkjs/lib/elk.bundled.js'
import type { ElkExtendedEdge, ElkNode } from 'elkjs'
import type { SemanticEdge, SemanticFrame, SemanticNode, SemanticNodeKind } from './types.ts'

export interface RectBox {
  x: number
  y: number
  width: number
  height: number
}

export interface RoutedEdgePoints {
  points: Array<[number, number]>
}

export interface ComputedElkLayout {
  nodes: Map<string, RectBox>
  frames: Map<string, RectBox>
  edges: Map<string, RoutedEdgePoints>
}

interface ElkEdgeWithContainer extends ElkExtendedEdge {
  container?: string
}

let elkInstance: InstanceType<typeof ELK> | null = null

function getElkInstance(): InstanceType<typeof ELK> {
  if (!elkInstance) {
    elkInstance = new ELK()
  }
  return elkInstance
}

export function wrapTextLabel(label: string, maxCharsPerLine = 22): string {
  const words = label.trim().split(/\s+/)
  if (words.length <= 1 || label.length <= maxCharsPerLine) return label.trim()
  const lines: string[] = []
  let current = ''
  for (const w of words) {
    const candidate = current ? `${current} ${w}` : w
    if (candidate.length > maxCharsPerLine && current) {
      lines.push(current)
      current = w
    } else {
      current = candidate
    }
  }
  if (current) lines.push(current)
  return lines.slice(0, 4).join('\n')
}

export function computeNodeDimensions(node: SemanticNode): {
  width: number
  height: number
  wrapped: string
  hasEyebrow: boolean
} {
  const wrapped = wrapTextLabel(node.label, node.kind === 'decision' ? 18 : 22)
  const lines = wrapped.split('\n')
  const longestLine = Math.max(...lines.map((l) => l.length), 6)
  const hasEyebrow =
    node.kind === 'store' ||
    node.kind === 'external' ||
    node.kind === 'module' ||
    node.kind === 'runtime'

  if (node.kind === 'decision') {
    const width = Math.min(248, Math.max(196, longestLine * 9.5 + 56))
    const height = Math.min(136, Math.max(108, lines.length * 22 + 54))
    return { width: Math.round(width), height: Math.round(height), wrapped, hasEyebrow: false }
  }
  if (node.kind === 'actor') {
    const width = Math.min(228, Math.max(172, longestLine * 8.5 + 48))
    const height = Math.min(92, Math.max(70, lines.length * 20 + 34))
    return { width: Math.round(width), height: Math.round(height), wrapped, hasEyebrow: false }
  }
  const width = Math.min(256, Math.max(188, longestLine * 8.4 + 44))
  const height = Math.min(116, Math.max(76, lines.length * 20 + (hasEyebrow ? 44 : 32)))
  return { width: Math.round(width), height: Math.round(height), wrapped, hasEyebrow }
}

export function buildOrthogonalFallbackPath(src: RectBox, dst: RectBox): Array<[number, number]> {
  const srcCx = src.x + src.width / 2
  const srcCy = src.y + src.height / 2
  const dstCx = dst.x + dst.width / 2
  const dstCy = dst.y + dst.height / 2
  const dx = dstCx - srcCx
  const dy = dstCy - srcCy

  if (Math.abs(dx) >= Math.abs(dy)) {
    // Horizontal primary direction
    const goRight = dx >= 0
    const sx = goRight ? src.x + src.width : src.x
    const sy = srcCy
    const ex = goRight ? dst.x : dst.x + dst.width
    const ey = dstCy
    const midX = sx + (ex - sx) / 2
    if (Math.abs(sy - ey) < 4) {
      return [
        [sx, sy],
        [ex, ey],
      ]
    }
    return [
      [sx, sy],
      [midX, sy],
      [midX, ey],
      [ex, ey],
    ]
  }
  // Vertical primary direction
  const goDown = dy >= 0
  const sx = srcCx
  const sy = goDown ? src.y + src.height : src.y
  const ex = dstCx
  const ey = goDown ? dst.y : dst.y + dst.height
  const midY = sy + (ey - sy) / 2
  if (Math.abs(sx - ex) < 4) {
    return [
      [sx, sy],
      [ex, ey],
    ]
  }
  return [
    [sx, sy],
    [sx, midY],
    [ex, midY],
    [ex, ey],
  ]
}

function simplifyCollinearPoints(pts: Array<[number, number]>): Array<[number, number]> {
  if (pts.length <= 2) return pts
  const deduped: Array<[number, number]> = [pts[0]]
  for (let i = 1; i < pts.length; i++) {
    const prev = deduped[deduped.length - 1]
    const curr = pts[i]
    if (Math.hypot(curr[0] - prev[0], curr[1] - prev[1]) > 1) {
      deduped.push(curr)
    }
  }
  if (deduped.length <= 2) return deduped
  const result: Array<[number, number]> = [deduped[0]]
  for (let i = 1; i < deduped.length - 1; i++) {
    const a = result[result.length - 1]
    const b = deduped[i]
    const c = deduped[i + 1]
    const sameX = Math.abs(a[0] - b[0]) < 1 && Math.abs(b[0] - c[0]) < 1
    const sameY = Math.abs(a[1] - b[1]) < 1 && Math.abs(b[1] - c[1]) < 1
    if (!sameX && !sameY) {
      result.push(b)
    }
  }
  result.push(deduped[deduped.length - 1])
  return result
}

export async function computeElkCompoundLayout(
  frames: readonly SemanticFrame[],
  nodes: readonly SemanticNode[],
  edges: readonly SemanticEdge[],
  direction: 'LR' | 'TB',
): Promise<ComputedElkLayout> {
  const nodeBoxes = new Map<string, RectBox>()
  const frameBoxes = new Map<string, RectBox>()
  const edgeRoutes = new Map<string, RoutedEdgePoints>()

  if (nodes.length === 0) {
    return { nodes: nodeBoxes, frames: frameBoxes, edges: edgeRoutes }
  }

  const elkDir = direction === 'LR' ? 'RIGHT' : 'DOWN'
  const frameIds = new Set(frames.map((f) => f.id))
  const nodeIdSet = new Set(nodes.map((n) => n.id))

  // Build compound ELK children: frames contain their member nodes; ungrouped nodes live on root
  const membersByFrame = new Map<string, SemanticNode[]>()
  const ungroupedNodes: SemanticNode[] = []
  for (const n of nodes) {
    if (n.group_id && frameIds.has(n.group_id)) {
      const list = membersByFrame.get(n.group_id) ?? []
      list.push(n)
      membersByFrame.set(n.group_id, list)
    } else {
      ungroupedNodes.push(n)
    }
  }

  const makeElkNode = (node: SemanticNode): ElkNode => {
    const dim = computeNodeDimensions(node)
    return {
      id: node.id,
      width: dim.width,
      height: dim.height,
    }
  }

  const rootChildren: ElkNode[] = []
  const activeFrameIds = new Set<string>()
  for (const frame of frames) {
    const members = membersByFrame.get(frame.id) ?? []
    if (members.length === 0) continue
    activeFrameIds.add(frame.id)
    rootChildren.push({
      id: `frame:${frame.id}`,
      layoutOptions: {
        'elk.algorithm': 'layered',
        // In widescreen LR mode, stack nodes cleanly inside each side-by-side stage column for balanced 16:9 framing
        'elk.direction': direction === 'LR' && members.length >= 2 ? 'DOWN' : elkDir,
        'elk.edgeRouting': 'ORTHOGONAL',
        'elk.padding': '[top=48,left=28,bottom=28,right=28]',
        'elk.spacing.nodeNode': '36',
        'elk.layered.spacing.nodeNodeBetweenLayers': '52',
        'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
      },
      children: members.map(makeElkNode),
    })
  }
  for (const node of ungroupedNodes) {
    rootChildren.push(makeElkNode(node))
  }

  const elkEdges: ElkExtendedEdge[] = []
  for (const edge of edges) {
    if (!nodeIdSet.has(edge.source) || !nodeIdSet.has(edge.target) || edge.source === edge.target) {
      continue
    }
    const labelText = (edge.label || '').trim()
    elkEdges.push({
      id: edge.id,
      sources: [edge.source],
      targets: [edge.target],
      labels: labelText
        ? [{ text: labelText, width: Math.min(130, Math.max(48, labelText.length * 7 + 16)), height: 18 }]
        : undefined,
    })
  }

  const graph: ElkNode = {
    id: 'root',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': elkDir,
      'elk.hierarchyHandling': 'INCLUDE_CHILDREN',
      'elk.edgeRouting': 'ORTHOGONAL',
      'elk.layered.cycleBreaking.strategy': 'MODEL_ORDER',
      'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
      'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
      'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
      'elk.layered.mergeEdges': 'false',
      'elk.spacing.nodeNode': '48',
      'elk.layered.spacing.nodeNodeBetweenLayers': '76',
      'elk.spacing.edgeNode': '28',
      'elk.layered.spacing.edgeNodeBetweenLayers': '36',
      'elk.spacing.componentComponent': '56',
      'elk.padding': '[top=48,left=48,bottom=48,right=48]',
    },
    children: rootChildren,
    edges: elkEdges,
  }

  try {
    const laidOut = await getElkInstance().layout(graph)
    const containerOffsets = new Map<string, { x: number; y: number }>()
    containerOffsets.set('root', { x: 0, y: 0 })

    const collectBoxes = (parent: ElkNode, offsetX: number, offsetY: number) => {
      for (const child of parent.children || []) {
        const absX = offsetX + (child.x ?? 0)
        const absY = offsetY + (child.y ?? 0)
        const w = child.width ?? 188
        const h = child.height ?? 78
        if (child.id.startsWith('frame:')) {
          const fid = child.id.slice('frame:'.length)
          frameBoxes.set(fid, { x: absX, y: absY, width: w, height: h })
          containerOffsets.set(child.id, { x: absX, y: absY })
          collectBoxes(child, absX, absY)
        } else {
          nodeBoxes.set(child.id, { x: absX, y: absY, width: w, height: h })
        }
      }
    }
    collectBoxes(laidOut, 0, 0)

    const collectEdges = (parent: ElkNode, defaultContainerId: string) => {
      for (const rawEdge of (parent.edges || []) as ElkEdgeWithContainer[]) {
        const containerId = rawEdge.container || defaultContainerId
        const offset = containerOffsets.get(containerId) || { x: 0, y: 0 }
        const sec = rawEdge.sections?.[0]
        if (sec && sec.startPoint && sec.endPoint) {
          const pts: Array<[number, number]> = [
            [sec.startPoint.x + offset.x, sec.startPoint.y + offset.y],
          ]
          for (const bp of sec.bendPoints || []) {
            pts.push([bp.x + offset.x, bp.y + offset.y])
          }
          pts.push([sec.endPoint.x + offset.x, sec.endPoint.y + offset.y])
          edgeRoutes.set(rawEdge.id, { points: simplifyCollinearPoints(pts) })
        }
      }
      for (const child of parent.children || []) {
        if (child.id.startsWith('frame:')) {
          collectEdges(child, child.id)
        }
      }
    }
    collectEdges(laidOut, 'root')

    // Ensure every active frame box exists even if ELK pruned empty metadata
    for (const fid of activeFrameIds) {
      if (!frameBoxes.has(fid)) {
        const members = (membersByFrame.get(fid) ?? [])
          .map((m) => nodeBoxes.get(m.id))
          .filter((b): b is RectBox => Boolean(b))
        if (members.length > 0) {
          const minX = Math.min(...members.map((m) => m.x)) - 28
          const minY = Math.min(...members.map((m) => m.y)) - 48
          const maxX = Math.max(...members.map((m) => m.x + m.width)) + 28
          const maxY = Math.max(...members.map((m) => m.y + m.height)) + 28
          frameBoxes.set(fid, { x: minX, y: minY, width: maxX - minX, height: maxY - minY })
        }
      }
    }
  } catch {
    // Graceful deterministic grid fallback if ELK fails on a degenerate graph
    const cols = direction === 'LR' ? Math.max(2, Math.ceil(Math.sqrt(nodes.length))) : 2
    nodes.forEach((node, idx) => {
      const dim = computeNodeDimensions(node)
      const col = idx % cols
      const row = Math.floor(idx / cols)
      nodeBoxes.set(node.id, {
        x: 60 + col * 290,
        y: 60 + row * 170,
        width: dim.width,
        height: dim.height,
      })
    })
    for (const edge of edges) {
      const src = nodeBoxes.get(edge.source)
      const dst = nodeBoxes.get(edge.target)
      if (src && dst) {
        edgeRoutes.set(edge.id, { points: buildOrthogonalFallbackPath(src, dst) })
      }
    }
  }

  return { nodes: nodeBoxes, frames: frameBoxes, edges: edgeRoutes }
}

export function pickLongestSegmentMidpoint(
  absPoints: ReadonlyArray<[number, number]>,
): { x: number; y: number } {
  if (absPoints.length === 0) return { x: 0, y: 0 }
  if (absPoints.length === 1) return { x: absPoints[0][0], y: absPoints[0][1] }

  let bestLen = -1
  let bestMid = {
    x: (absPoints[0][0] + absPoints[absPoints.length - 1][0]) / 2,
    y: (absPoints[0][1] + absPoints[absPoints.length - 1][1]) / 2,
  }
  for (let i = 0; i < absPoints.length - 1; i++) {
    const [x1, y1] = absPoints[i]
    const [x2, y2] = absPoints[i + 1]
    const segLen = Math.hypot(x2 - x1, y2 - y1)
    if (segLen > bestLen) {
      bestLen = segLen
      bestMid = { x: (x1 + x2) / 2, y: (y1 + y2) / 2 }
    }
  }
  return bestMid
}

export function kindEyebrowText(kind: SemanticNodeKind): string | null {
  if (kind === 'store') return 'STORE'
  if (kind === 'external') return 'EXTERNAL'
  if (kind === 'module') return 'MODULE'
  if (kind === 'runtime') return 'RUNTIME'
  return null
}
