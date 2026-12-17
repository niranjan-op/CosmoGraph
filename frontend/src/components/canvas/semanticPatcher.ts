import {
  buildOrthogonalFallbackPath,
  computeElkCompoundLayout,
  computeNodeDimensions,
  kindEyebrowText,
  pickLongestSegmentMidpoint,
  type RectBox,
} from './elkLayout.ts'
import type {
  CanvasCustomData,
  CanvasDigest,
  CanvasUserDelta,
  ExcalidrawLikeElement,
  SemanticBoardPatch,
  SemanticEdge,
  SemanticFrame,
  SemanticNode,
  SemanticNodeKind,
} from './types.ts'

// Excalidraw fontFamily 6 = Nunito (clean geometric sans, crisp architectural readability)
const ARCH_FONT_FAMILY = 6

/**
 * Excalidraw dark mode applies CSS `filter: invert(93%) hue-rotate(180deg)` to the canvas.
 * Therefore:
 *  - In light mode, `#fafafa` renders directly as clean light paper.
 *  - In dark mode, `#ffffff` is inverted by Excalidraw into `#121212` obsidian dark.
 */
export function getDefaultCanvasBackground(theme: 'light' | 'dark'): string {
  return theme === 'dark' ? '#ffffff' : '#fafafa'
}

/**
 * Single finalized canonical palette (authored in Excalidraw's canonical light coordinate space).
 * Every hue and luminance is verified for WCAG AA/AAA contrast both unfiltered (light mode)
 * and under Excalidraw's `invert(93%) hue-rotate(180deg)` dark-mode filter — preventing
 * double-inversion artifacts and keeping saved boards consistent across mode switches.
 */
export const CANVAS_TEXT_COLOR = '#0f172a'

export const CANVAS_FRAME_STYLE = {
  stroke: '#94a3b8',
  background: '#f1f5f9',
  title: '#334155',
} as const

export const CANVAS_EDGE_STYLE = {
  stroke: '#475569',
  label: '#1e293b',
} as const

export const CANONICAL_KIND_STYLES: Record<
  SemanticNodeKind,
  { stroke: string; background: string; badge: string }
> = {
  process: { stroke: '#0284c7', background: '#e8f4fd', badge: '#0369a1' },
  actor: { stroke: '#4f46e5', background: '#eef2ff', badge: '#4338ca' },
  store: { stroke: '#0d9488', background: '#e6faf7', badge: '#0f766e' },
  decision: { stroke: '#7c3aed', background: '#f3eeff', badge: '#6d28d9' },
  module: { stroke: '#0369a1', background: '#f1f5f9', badge: '#0369a1' },
  external: { stroke: '#475569', background: '#f4f4f5', badge: '#475569' },
  runtime: { stroke: '#2563eb', background: '#eaf2ff', badge: '#1d4ed8' },
  note: { stroke: '#64748b', background: '#f8fafc', badge: '#475569' },
}

function getKindColors(
  kind: SemanticNodeKind,
): { stroke: string; background: string; text: string; badge: string } {
  const entry = CANONICAL_KIND_STYLES[kind] ?? CANONICAL_KIND_STYLES.process
  return {
    ...entry,
    text: CANVAS_TEXT_COLOR,
  }
}

/**
 * Re-apply the canonical finalized palette to agent-generated elements when loading
 * existing scenes (self-healing legacy boards that stored double-inverted dark-mode colors)
 * while leaving all user-drawn elements completely untouched.
 */
export function normalizeAgentElementStyles(
  elements: readonly ExcalidrawLikeElement[],
): ExcalidrawLikeElement[] {
  const shapeKindById = new Map<string, SemanticNodeKind>()
  for (const el of elements) {
    const cd = readAgentCustomData(el)
    if (!cd) continue
    if (cd.kind !== 'label' && cd.kind !== 'decor' && cd.kind !== 'frame' && cd.kind !== 'edge') {
      shapeKindById.set(cd.semanticId, cd.kind)
    }
  }

  return elements.map((el) => {
    const cd = readAgentCustomData(el)
    if (!cd) return el

    if (cd.kind === 'frame') {
      if (el.type === 'text') {
        return { ...el, strokeColor: CANVAS_FRAME_STYLE.title, backgroundColor: 'transparent' }
      }
      return {
        ...el,
        strokeColor: CANVAS_FRAME_STYLE.stroke,
        backgroundColor: CANVAS_FRAME_STYLE.background,
        opacity: 60,
      }
    }

    if (cd.kind === 'edge') {
      return { ...el, strokeColor: CANVAS_EDGE_STYLE.stroke }
    }

    if (cd.kind === 'label') {
      const isEdgeLabel = Boolean(el.containerId && String(el.containerId).startsWith('kc-edge-'))
      return {
        ...el,
        strokeColor: isEdgeLabel ? CANVAS_EDGE_STYLE.label : CANVAS_TEXT_COLOR,
      }
    }

    if (cd.kind === 'decor') {
      const parentKind = shapeKindById.get(cd.semanticId) ?? 'process'
      const colors = getKindColors(parentKind)
      return {
        ...el,
        strokeColor: el.type === 'line' ? colors.stroke : colors.badge,
      }
    }

    const colors = getKindColors(cd.kind)
    return {
      ...el,
      strokeColor: colors.stroke,
      backgroundColor: colors.background,
    }
  })
}

function deterministicSeed(str: string): number {
  let h = 2166136261
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return Math.abs(h) % 2_000_000_000
}

function excalidrawShapeTypeForKind(kind: SemanticNodeKind): {
  type: 'rectangle' | 'diamond' | 'ellipse'
  roundness: { type: number; value?: number } | null
} {
  if (kind === 'decision') {
    return { type: 'diamond', roundness: null }
  }
  if (kind === 'actor') {
    return { type: 'ellipse', roundness: null }
  }
  return { type: 'rectangle', roundness: { type: 3 } }
}

function readAgentCustomData(el: ExcalidrawLikeElement): CanvasCustomData | null {
  const raw = el.customData
  if (!raw || typeof raw !== 'object') return null
  const cd = raw as Record<string, unknown>
  if (cd.source !== 'agent' || typeof cd.semanticId !== 'string') return null
  return {
    semanticId: cd.semanticId,
    kind: (cd.kind as CanvasCustomData['kind']) || 'process',
    source: 'agent',
    userMoved: Boolean(cd.userMoved),
    groupId: typeof cd.groupId === 'string' ? cd.groupId : null,
    graphNodeUuid: typeof cd.graphNodeUuid === 'string' ? cd.graphNodeUuid : null,
    description: typeof cd.description === 'string' ? cd.description : undefined,
  }
}

function createBoundTextElement(
  containerId: string,
  semanticId: string,
  wrappedText: string,
  x: number,
  y: number,
  containerWidth: number,
  containerHeight: number,
  color: string,
  hasEyebrow: boolean,
): ExcalidrawLikeElement {
  const lineCount = wrappedText.split('\n').length
  const fontSize = 15
  const textHeight = Math.max(20, lineCount * 20)
  const textWidth = Math.max(48, containerWidth - 24)
  const verticalShift = hasEyebrow ? 7 : 0

  return {
    id: `kc-txt-${semanticId}`,
    type: 'text',
    x: x + 12,
    y: y + Math.max(8, (containerHeight - textHeight) / 2 + verticalShift),
    width: textWidth,
    height: textHeight,
    angle: 0,
    strokeColor: color,
    backgroundColor: 'transparent',
    fillStyle: 'solid',
    strokeWidth: 1,
    strokeStyle: 'solid',
    roughness: 0,
    opacity: 100,
    groupIds: [],
    frameId: null,
    roundness: null,
    seed: deterministicSeed(`txt-${semanticId}`),
    version: 1,
    versionNonce: deterministicSeed(`ver-txt-${semanticId}-${wrappedText}`),
    isDeleted: false,
    boundElements: null,
    updated: Date.now(),
    text: wrappedText,
    fontSize,
    fontFamily: ARCH_FONT_FAMILY,
    textAlign: 'center',
    verticalAlign: 'middle',
    containerId,
    originalText: wrappedText,
    autoResize: true,
    lineHeight: 1.25,
    customData: {
      semanticId,
      kind: 'label',
      source: 'agent',
    } satisfies CanvasCustomData,
  }
}

function createNodeDecorElements(
  node: SemanticNode,
  box: RectBox,
  colors: { stroke: string; badge: string },
): ExcalidrawLikeElement[] {
  const decor: ExcalidrawLikeElement[] = []
  const eyebrow = kindEyebrowText(node.kind)
  if (!eyebrow) return decor

  // Subtle architectural kind micro-label inside top-left of card
  decor.push({
    id: `kc-decor-tag-${node.id}`,
    type: 'text',
    x: box.x + 10,
    y: box.y + 6,
    width: Math.max(64, box.width - 20),
    height: 14,
    angle: 0,
    strokeColor: colors.badge,
    backgroundColor: 'transparent',
    fillStyle: 'solid',
    strokeWidth: 1,
    strokeStyle: 'solid',
    roughness: 0,
    opacity: 75,
    groupIds: [],
    frameId: null,
    roundness: null,
    seed: deterministicSeed(`decor-tag-${node.id}`),
    version: 1,
    versionNonce: deterministicSeed(`ver-decor-tag-${node.id}-${eyebrow}`),
    isDeleted: false,
    boundElements: null,
    containerId: null,
    text: eyebrow,
    fontSize: 10,
    fontFamily: ARCH_FONT_FAMILY,
    textAlign: 'left',
    verticalAlign: 'top',
    originalText: eyebrow,
    autoResize: true,
    lineHeight: 1.1,
    updated: Date.now(),
    customData: {
      semanticId: node.id,
      kind: 'decor',
      source: 'agent',
    } satisfies CanvasCustomData,
  })

  // Crisp top divider line for `store` cards (database/storage cue)
  if (node.kind === 'store') {
    decor.push({
      id: `kc-decor-line-${node.id}`,
      type: 'line',
      x: box.x + 2,
      y: box.y + 22,
      width: Math.max(20, box.width - 4),
      height: 0,
      angle: 0,
      strokeColor: colors.stroke,
      backgroundColor: 'transparent',
      fillStyle: 'solid',
      strokeWidth: 1,
      strokeStyle: 'solid',
      roughness: 0,
      opacity: 45,
      groupIds: [],
      frameId: null,
      roundness: null,
      points: [
        [0, 0],
        [Math.max(20, box.width - 4), 0],
      ],
      seed: deterministicSeed(`decor-line-${node.id}`),
      version: 1,
      versionNonce: deterministicSeed(`ver-decor-line-${node.id}-${box.width}`),
      isDeleted: false,
      boundElements: null,
      updated: Date.now(),
      customData: {
        semanticId: node.id,
        kind: 'decor',
        source: 'agent',
      } satisfies CanvasCustomData,
    })
  }

  return decor
}

export async function applySemanticPatchToElements(
  existingElements: readonly ExcalidrawLikeElement[],
  patch: SemanticBoardPatch,
  _theme: 'light' | 'dark' = 'light',
): Promise<ExcalidrawLikeElement[]> {
  void _theme
  const live = existingElements.filter((el) => !el.isDeleted)
  const removeSet = new Set(patch.remove_ids || [])

  // Preserve all user-drawn elements untouched; index existing agent elements by semanticId
  const userElements: ExcalidrawLikeElement[] = []
  const agentShapesById = new Map<string, ExcalidrawLikeElement>()
  const agentTextsById = new Map<string, ExcalidrawLikeElement>()
  const agentFramesById = new Map<string, ExcalidrawLikeElement>()
  const agentEdgesById = new Map<string, ExcalidrawLikeElement>()

  for (const el of live) {
    const cd = readAgentCustomData(el)
    if (!cd) {
      userElements.push(el)
      continue
    }
    if (removeSet.has(cd.semanticId)) continue
    if (cd.kind === 'decor') {
      // Regenerated cleanly with its parent node
      continue
    }
    if (cd.kind === 'label') {
      agentTextsById.set(cd.semanticId, el)
    } else if (cd.kind === 'edge') {
      agentEdgesById.set(cd.semanticId, el)
    } else if (cd.kind === 'frame') {
      agentFramesById.set(cd.semanticId, el)
    } else {
      agentShapesById.set(cd.semanticId, el)
    }
  }

  // Merge semantic index if provided, otherwise synthesize from existing agent shapes + patch
  const targetNodesMap = new Map<string, SemanticNode>()
  const targetFramesMap = new Map<string, SemanticFrame>()
  const targetEdgesMap = new Map<string, SemanticEdge>()

  if (patch.semantic_index) {
    for (const f of patch.semantic_index.frames || []) targetFramesMap.set(f.id, f)
    for (const n of patch.semantic_index.nodes || []) targetNodesMap.set(n.id, n)
    for (const e of patch.semantic_index.edges || []) targetEdgesMap.set(e.id, e)
  } else {
    for (const [sid, el] of agentShapesById.entries()) {
      const txtEl = agentTextsById.get(sid)
      const cd = readAgentCustomData(el)
      targetNodesMap.set(sid, {
        id: sid,
        label: String(txtEl?.originalText || txtEl?.text || sid).replace(/\n+/g, ' '),
        kind: (cd?.kind as SemanticNodeKind) || 'process',
        group_id: cd?.groupId ?? null,
        description: cd?.description,
        graph_node_uuid: cd?.graphNodeUuid ?? null,
      })
    }
    for (const f of patch.upsert_frames || []) targetFramesMap.set(f.id, f)
    for (const n of patch.upsert_nodes || []) targetNodesMap.set(n.id, n)
    for (const e of patch.upsert_edges || []) targetEdgesMap.set(e.id, e)
  }

  const targetFrames = Array.from(targetFramesMap.values())
  const targetNodes = Array.from(targetNodesMap.values())
  const targetEdges = Array.from(targetEdgesMap.values())

  // Compute compound orthogonal layout with ELK.js (default to widescreen LR)
  const elkLayout = await computeElkCompoundLayout(
    targetFrames,
    targetNodes,
    targetEdges,
    patch.direction === 'TB' ? 'TB' : 'LR',
  )

  // Materialize shapes, preserving exact x/y/width/height for userMoved nodes
  const nextShapes = new Map<string, ExcalidrawLikeElement>()
  const movedNodeIds = new Set<string>()
  const nextTexts: ExcalidrawLikeElement[] = []
  const nextDecors: ExcalidrawLikeElement[] = []

  const userElementSemanticIds = new Set<string>()
  for (const uEl of userElements) {
    if (uEl.type !== 'freedraw' && uEl.type !== 'arrow' && uEl.type !== 'line' && !(uEl.type === 'text' && uEl.containerId)) {
      userElementSemanticIds.add(`user-${uEl.id.slice(0, 10)}`)
    }
  }

  for (const node of targetNodes) {
    // Do not render a duplicate agent clone on top of a shape the user drew directly on Excalidraw
    if (userElementSemanticIds.has(node.id)) {
      continue
    }
    const existing = agentShapesById.get(node.id)
    const existingCd = existing ? readAgentCustomData(existing) : null
    const userMoved = Boolean(existingCd?.userMoved)
    if (userMoved) movedNodeIds.add(node.id)

    const dim = computeNodeDimensions(node)
    const elkBox = elkLayout.nodes.get(node.id) ?? { x: 60, y: 60, width: dim.width, height: dim.height }
    const x = userMoved && existing ? existing.x : elkBox.x
    const y = userMoved && existing ? existing.y : elkBox.y
    const width = userMoved && existing ? existing.width : elkBox.width
    const height = userMoved && existing ? existing.height : elkBox.height

    const shapeSpec = excalidrawShapeTypeForKind(node.kind)
    const colors = getKindColors(node.kind)
    const shapeId = existing?.id || `kc-node-${node.id}`
    const textEl = createBoundTextElement(
      shapeId,
      node.id,
      dim.wrapped,
      x,
      y,
      width,
      height,
      colors.text,
      dim.hasEyebrow,
    )

    const boundElements: Array<{ id: string; type: 'text' | 'arrow' }> = [
      { id: textEl.id, type: 'text' },
    ]
    for (const edge of targetEdges) {
      if (edge.source === node.id || edge.target === node.id) {
        const arrowEl = agentEdgesById.get(edge.id)
        boundElements.push({ id: arrowEl?.id || `kc-edge-${edge.id}`, type: 'arrow' })
      }
    }

    const shapeEl: ExcalidrawLikeElement = {
      ...(existing || {}),
      id: shapeId,
      type: shapeSpec.type,
      x,
      y,
      width,
      height,
      angle: existing?.angle ?? 0,
      strokeColor: colors.stroke,
      backgroundColor: colors.background,
      fillStyle: 'solid',
      strokeWidth: 1.75,
      strokeStyle: node.kind === 'external' ? 'dashed' : 'solid',
      roughness: 0,
      opacity: 100,
      groupIds: existing?.groupIds ?? [],
      frameId: null,
      roundness: shapeSpec.roundness,
      seed: existing?.seed ?? deterministicSeed(node.id),
      version: (existing?.version ?? 0) + 1,
      versionNonce: deterministicSeed(`ver-${node.id}-${node.label}-${Math.round(x)}-${Math.round(y)}`),
      isDeleted: false,
      boundElements,
      updated: Date.now(),
      customData: {
        semanticId: node.id,
        kind: node.kind,
        source: 'agent',
        userMoved,
        groupId: node.group_id ?? existingCd?.groupId ?? null,
        graphNodeUuid: node.graph_node_uuid ?? existingCd?.graphNodeUuid ?? null,
        description: node.description,
      } satisfies CanvasCustomData,
    }
    nextShapes.set(node.id, shapeEl)
    nextTexts.push(textEl)
    nextDecors.push(...createNodeDecorElements(node, { x, y, width, height }, colors))
  }

  // Build crisp architectural swimlane frames from ELK compound parent boxes
  const frameElements: ExcalidrawLikeElement[] = []
  const frameStroke = CANVAS_FRAME_STYLE.stroke
  const frameBg = CANVAS_FRAME_STYLE.background
  const frameTitleColor = CANVAS_FRAME_STYLE.title

  for (const frame of targetFrames) {
    const members = targetNodes
      .filter((n) => n.group_id === frame.id)
      .map((n) => nextShapes.get(n.id))
      .filter((el): el is ExcalidrawLikeElement => Boolean(el))
    if (members.length === 0) continue

    const hasMovedMember = targetNodes.some(
      (n) => n.group_id === frame.id && movedNodeIds.has(n.id),
    )
    const elkFrame = elkLayout.frames.get(frame.id)
    let box: RectBox
    if (elkFrame && !hasMovedMember) {
      box = elkFrame
    } else {
      const minX = Math.min(...members.map((m) => m.x)) - 28
      const minY = Math.min(...members.map((m) => m.y)) - 48
      const maxX = Math.max(...members.map((m) => m.x + m.width)) + 28
      const maxY = Math.max(...members.map((m) => m.y + m.height)) + 28
      box = {
        x: minX,
        y: minY,
        width: Math.max(220, maxX - minX),
        height: Math.max(130, maxY - minY),
      }
    }

    const existingFrame = agentFramesById.get(frame.id)
    const frameElId = existingFrame?.id || `kc-frame-${frame.id}`

    frameElements.push({
      id: frameElId,
      type: 'rectangle',
      x: box.x,
      y: box.y,
      width: box.width,
      height: box.height,
      angle: 0,
      strokeColor: frameStroke,
      backgroundColor: frameBg,
      fillStyle: 'solid',
      strokeWidth: 1,
      strokeStyle: 'dashed',
      roughness: 0,
      opacity: 60,
      groupIds: [],
      frameId: null,
      roundness: { type: 3 },
      seed: existingFrame?.seed ?? deterministicSeed(`frame-${frame.id}`),
      version: (existingFrame?.version ?? 0) + 1,
      versionNonce: deterministicSeed(`ver-frame-${frame.id}-${Math.round(box.x)}-${Math.round(box.y)}`),
      isDeleted: false,
      boundElements: null,
      updated: Date.now(),
      customData: {
        semanticId: frame.id,
        kind: 'frame',
        source: 'agent',
      } satisfies CanvasCustomData,
    })

    frameElements.push({
      id: `kc-frame-lbl-${frame.id}`,
      type: 'text',
      x: box.x + 14,
      y: box.y + 12,
      width: Math.max(140, box.width - 28),
      height: 20,
      angle: 0,
      strokeColor: frameTitleColor,
      backgroundColor: 'transparent',
      fillStyle: 'solid',
      strokeWidth: 1,
      strokeStyle: 'solid',
      roughness: 0,
      opacity: 100,
      groupIds: [],
      frameId: null,
      roundness: null,
      seed: deterministicSeed(`frame-lbl-${frame.id}`),
      version: 1,
      versionNonce: deterministicSeed(`ver-frame-lbl-${frame.id}-${frame.label}`),
      isDeleted: false,
      boundElements: null,
      updated: Date.now(),
      text: frame.label,
      fontSize: 13,
      fontFamily: ARCH_FONT_FAMILY,
      textAlign: 'left',
      verticalAlign: 'top',
      containerId: null,
      originalText: frame.label,
      autoResize: true,
      lineHeight: 1.2,
      customData: {
        semanticId: frame.id,
        kind: 'frame',
        source: 'agent',
      } satisfies CanvasCustomData,
    })
  }

  // Materialize crisp 90-degree orthogonal arrows using ELK routed bendPoints
  const edgeStroke = CANVAS_EDGE_STYLE.stroke
  const edgeLabelColor = CANVAS_EDGE_STYLE.label
  const edgeElements: ExcalidrawLikeElement[] = []

  for (const edge of targetEdges) {
    const srcEl = nextShapes.get(edge.source)
    const dstEl = nextShapes.get(edge.target)
    if (!srcEl || !dstEl) continue

    const touchedMoved = movedNodeIds.has(edge.source) || movedNodeIds.has(edge.target)
    const routed = !touchedMoved ? elkLayout.edges.get(edge.id)?.points : undefined
    const absPoints: Array<[number, number]> =
      routed && routed.length >= 2
        ? routed
        : buildOrthogonalFallbackPath(
            { x: srcEl.x, y: srcEl.y, width: srcEl.width, height: srcEl.height },
            { x: dstEl.x, y: dstEl.y, width: dstEl.width, height: dstEl.height },
          )

    const [startX, startY] = absPoints[0]
    const relPoints = absPoints.map(([px, py]) => [px - startX, py - startY])
    const xs = relPoints.map((p) => p[0])
    const ys = relPoints.map((p) => p[1])
    const bboxWidth = Math.max(1, Math.max(...xs) - Math.min(...xs))
    const bboxHeight = Math.max(1, Math.max(...ys) - Math.min(...ys))

    const existingArrow = agentEdgesById.get(edge.id)
    const arrowId = existingArrow?.id || `kc-edge-${edge.id}`
    const labelTxt = (edge.label || '').trim()
    const edgeLabelElId = `kc-edge-lbl-${edge.id}`

    edgeElements.push({
      id: arrowId,
      type: 'arrow',
      x: startX,
      y: startY,
      width: bboxWidth,
      height: bboxHeight,
      angle: 0,
      strokeColor: edgeStroke,
      backgroundColor: 'transparent',
      fillStyle: 'solid',
      strokeWidth: 1.75,
      strokeStyle: edge.style === 'dashed' ? 'dashed' : 'solid',
      roughness: 0,
      opacity: 92,
      groupIds: [],
      frameId: null,
      roundness: null,
      seed: existingArrow?.seed ?? deterministicSeed(`edge-${edge.id}`),
      version: (existingArrow?.version ?? 0) + 1,
      versionNonce: deterministicSeed(
        `ver-edge-${edge.id}-${Math.round(startX)}-${Math.round(startY)}-${relPoints.length}`,
      ),
      isDeleted: false,
      points: relPoints,
      startBinding: { elementId: srcEl.id, focus: 0, gap: 4 },
      endBinding: { elementId: dstEl.id, focus: 0, gap: 4 },
      startArrowhead: null,
      endArrowhead: 'arrow',
      boundElements: labelTxt ? [{ id: edgeLabelElId, type: 'text' }] : null,
      updated: Date.now(),
      customData: {
        semanticId: edge.id,
        kind: 'edge',
        source: 'agent',
      } satisfies CanvasCustomData,
    })

    if (labelTxt) {
      const mid = pickLongestSegmentMidpoint(absPoints)
      const lblWidth = Math.min(140, Math.max(64, labelTxt.length * 7 + 16))
      edgeElements.push({
        id: edgeLabelElId,
        type: 'text',
        x: mid.x - lblWidth / 2,
        y: mid.y - 11,
        width: lblWidth,
        height: 18,
        angle: 0,
        strokeColor: edgeLabelColor,
        backgroundColor: 'transparent',
        fillStyle: 'solid',
        strokeWidth: 1,
        strokeStyle: 'solid',
        roughness: 0,
        opacity: 100,
        groupIds: [],
        frameId: null,
        roundness: null,
        seed: deterministicSeed(`edge-lbl-${edge.id}`),
        version: 1,
        versionNonce: deterministicSeed(`ver-edge-lbl-${edge.id}-${labelTxt}`),
        isDeleted: false,
        boundElements: null,
        containerId: arrowId,
        text: labelTxt,
        fontSize: 12,
        fontFamily: ARCH_FONT_FAMILY,
        textAlign: 'center',
        verticalAlign: 'middle',
        originalText: labelTxt,
        autoResize: true,
        lineHeight: 1.2,
        updated: Date.now(),
        customData: {
          semanticId: edge.id,
          kind: 'label',
          source: 'agent',
        } satisfies CanvasCustomData,
      })
    }
  }

  return [
    ...frameElements,
    ...Array.from(nextShapes.values()),
    ...nextDecors,
    ...nextTexts,
    ...edgeElements,
    ...userElements,
  ]
}

export function markUserMovedElements(
  prevElements: readonly ExcalidrawLikeElement[],
  nextElements: readonly ExcalidrawLikeElement[],
): ExcalidrawLikeElement[] {
  const prevMap = new Map<string, ExcalidrawLikeElement>()
  for (const el of prevElements) {
    prevMap.set(el.id, el)
  }

  return nextElements.map((el) => {
    const cd = readAgentCustomData(el)
    if (
      !cd ||
      cd.kind === 'label' ||
      cd.kind === 'edge' ||
      cd.kind === 'frame' ||
      cd.kind === 'decor'
    ) {
      return el
    }
    if (cd.userMoved) return el
    const prev = prevMap.get(el.id)
    if (!prev) return el
    const moved = Math.abs(el.x - prev.x) > 2 || Math.abs(el.y - prev.y) > 2
    if (!moved) return el
    return {
      ...el,
      customData: {
        ...cd,
        userMoved: true,
      } satisfies CanvasCustomData,
    }
  })
}

export function buildCanvasDigest(
  elements: readonly ExcalidrawLikeElement[],
  boardUuid: string | null,
  previousDigest: CanvasDigest | null,
  direction: 'LR' | 'TB' = 'LR',
): CanvasDigest {
  const live = elements.filter((el) => !el.isDeleted)
  const textByContainer = new Map<string, string>()
  const frameLabelsById = new Map<string, string>()
  const standaloneUserTexts: ExcalidrawLikeElement[] = []
  for (const el of live) {
    if (el.type === 'text' && el.containerId && el.text) {
      textByContainer.set(el.containerId, String(el.text).replace(/\n+/g, ' ').trim())
    }
    const cd = readAgentCustomData(el)
    if (cd?.kind === 'frame' && el.type === 'text' && el.text) {
      frameLabelsById.set(cd.semanticId, String(el.text).trim())
    }
    if (!cd && el.type === 'text' && !el.containerId && el.text && String(el.text).trim()) {
      standaloneUserTexts.push(el)
    }
  }

  // Pair standalone user text labels dropped inside an unlabeled user-drawn shape (rectangle/ellipse/diamond)
  const absorbedTextIds = new Set<string>()
  const inferredUserShapeLabel = new Map<string, string>()
  for (const el of live) {
    const cd = readAgentCustomData(el)
    if (cd || !['rectangle', 'ellipse', 'diamond'].includes(el.type) || textByContainer.has(el.id)) {
      continue
    }
    const inside = standaloneUserTexts.filter((txt) => {
      if (absorbedTextIds.has(txt.id)) return false
      const cx = txt.x + (txt.width || 0) / 2
      const cy = txt.y + (txt.height || 0) / 2
      return cx >= el.x - 8 && cx <= el.x + el.width + 8 && cy >= el.y - 8 && cy <= el.y + el.height + 8
    })
    if (inside.length > 0) {
      for (const t of inside) absorbedTextIds.add(t.id)
      inferredUserShapeLabel.set(
        el.id,
        inside.map((t) => String(t.text || '').replace(/\n+/g, ' ').trim()).join(' '),
      )
    }
  }

  const nodes: SemanticNode[] = []
  const elementIdToSemanticId = new Map<string, string>()
  const frames: SemanticFrame[] = []
  let hasUnlabeledFreehand = false

  for (const el of live) {
    if (el.type === 'freedraw') {
      hasUnlabeledFreehand = true
      continue
    }
    if (absorbedTextIds.has(el.id)) {
      continue
    }
    const cd = readAgentCustomData(el)
    if (cd?.kind === 'decor') {
      continue
    }
    if (cd?.kind === 'frame' && el.type === 'rectangle') {
      frames.push({ id: cd.semanticId, label: frameLabelsById.get(cd.semanticId) || cd.semanticId })
      continue
    }
    if (cd?.kind === 'frame' && el.type === 'text') {
      continue
    }
    if (cd?.kind === 'label' || cd?.kind === 'edge' || el.type === 'arrow' || el.type === 'line') {
      continue
    }
    if (el.type === 'text' && el.containerId) {
      continue
    }

    const label =
      textByContainer.get(el.id) ||
      inferredUserShapeLabel.get(el.id) ||
      (el.type === 'text' ? String(el.text || '').trim() : '') ||
      ''
    if (!label && !cd) {
      hasUnlabeledFreehand = true
    }

    const semanticId = cd?.semanticId || `user-${el.id.slice(0, 10)}`
    elementIdToSemanticId.set(el.id, semanticId)
    const inferredKind: SemanticNodeKind =
      cd?.kind && cd.kind !== 'frame'
        ? (cd.kind as SemanticNodeKind)
        : el.type === 'diamond'
          ? 'decision'
          : el.type === 'ellipse'
            ? 'actor'
            : el.type === 'text'
              ? 'note'
              : 'process'

    nodes.push({
      id: semanticId,
      label: label || `Sketch (${el.type})`,
      kind: inferredKind,
      group_id: cd?.groupId ?? null,
      description: cd?.description,
      graph_node_uuid: cd?.graphNodeUuid ?? null,
    })
  }

  const edges: SemanticEdge[] = []
  for (const el of live) {
    if (el.type !== 'arrow') continue
    const srcId = el.startBinding?.elementId
      ? elementIdToSemanticId.get(el.startBinding.elementId)
      : undefined
    const dstId = el.endBinding?.elementId
      ? elementIdToSemanticId.get(el.endBinding.elementId)
      : undefined
    if (!srcId || !dstId || srcId === dstId) continue
    const cd = readAgentCustomData(el)
    edges.push({
      id: cd?.semanticId || `user-edge-${el.id.slice(0, 10)}`,
      source: srcId,
      target: dstId,
      label: textByContainer.get(el.id) || '',
      style: el.strokeStyle === 'dashed' ? 'dashed' : 'solid',
    })
  }

  const delta: CanvasUserDelta = {
    added: [],
    renamed: [],
    deleted: [],
    moved_count: live.filter((el) => readAgentCustomData(el)?.userMoved).length,
  }
  if (previousDigest) {
    const prevById = new Map(previousDigest.nodes.map((n) => [n.id, n.label]))
    const currById = new Map(nodes.map((n) => [n.id, n.label]))
    for (const [id, lbl] of currById.entries()) {
      if (!prevById.has(id)) delta.added.push(lbl)
      else if (prevById.get(id) !== lbl) delta.renamed.push(`${prevById.get(id)} -> ${lbl}`)
    }
    for (const [id, lbl] of prevById.entries()) {
      if (!currById.has(id)) delta.deleted.push(lbl)
    }

    // Track user-drawn or user-deleted arrows between nodes too
    const edgeDesc = (e: SemanticEdge, labelMap: Map<string, string>) => {
      const s = labelMap.get(e.source) || e.source
      const t = labelMap.get(e.target) || e.target
      return e.label ? `Arrow: ${s} --(${e.label})--> ${t}` : `Arrow: ${s} -> ${t}`
    }
    const prevEdgeKeys = new Map(
      previousDigest.edges.map((e) => [`${e.source}->${e.target}:${e.label || ''}`, edgeDesc(e, prevById)]),
    )
    const currEdgeKeys = new Map(
      edges.map((e) => [`${e.source}->${e.target}:${e.label || ''}`, edgeDesc(e, currById)]),
    )
    for (const [k, desc] of currEdgeKeys.entries()) {
      if (!prevEdgeKeys.has(k)) delta.added.push(desc)
    }
    for (const [k, desc] of prevEdgeKeys.entries()) {
      if (!currEdgeKeys.has(k)) delta.deleted.push(desc)
    }
  }

  return {
    board_uuid: boardUuid,
    nodes,
    edges,
    frames,
    direction,
    has_unlabeled_freehand: hasUnlabeledFreehand,
    user_delta: delta,
  }
}
