/// <reference types="node" />
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  applySemanticPatchToElements,
  buildCanvasDigest,
  markUserMovedElements,
} from './semanticPatcher.ts'
import type { ExcalidrawLikeElement, SemanticBoardPatch } from './types.ts'

describe('semanticPatcher (ELK compound orthogonal renderer)', () => {
  it('encloses compound frame members, routes orthogonal edges, and preserves userMoved + user-drawn elements', async () => {
    const userSketch: ExcalidrawLikeElement = {
      id: 'user-rect-1',
      type: 'rectangle',
      x: 500,
      y: 420,
      width: 140,
      height: 80,
      customData: null,
    }
    const userFreehand: ExcalidrawLikeElement = {
      id: 'user-draw-1',
      type: 'freedraw',
      x: 50,
      y: 400,
      width: 90,
      height: 50,
    }

    const patch1: SemanticBoardPatch = {
      board_uuid: 'b1',
      direction: 'LR',
      upsert_frames: [
        { id: 'f1', label: '1. Entry' },
        { id: 'f2', label: '2. Persistence' },
      ],
      upsert_nodes: [
        { id: 'u1', label: 'Rider', kind: 'actor', group_id: 'f1' },
        { id: 'p1', label: 'Request Ride', kind: 'process', group_id: 'f1' },
        { id: 's1', label: 'Trips Store', kind: 'store', group_id: 'f2' },
      ],
      upsert_edges: [
        { id: 'e1', source: 'u1', target: 'p1', label: 'submits' },
        { id: 'e2', source: 'p1', target: 's1', label: 'writes' },
        { id: 'e_back', source: 's1', target: 'u1', label: 'notifies', style: 'dashed' },
      ],
      remove_ids: [],
    }

    const els1 = await applySemanticPatchToElements([userSketch, userFreehand], patch1, 'light')
    const rider1 = els1.find((e) => e.customData?.semanticId === 'u1' && e.type === 'ellipse')
    const req1 = els1.find((e) => e.customData?.semanticId === 'p1' && e.type === 'rectangle')
    const store1 = els1.find((e) => e.customData?.semanticId === 's1' && e.type === 'rectangle')
    const frame1 = els1.find((e) => e.customData?.semanticId === 'f1' && e.type === 'rectangle')
    const frame2 = els1.find((e) => e.customData?.semanticId === 'f2' && e.type === 'rectangle')
    const backArrow = els1.find((e) => e.customData?.semanticId === 'e_back' && e.type === 'arrow')

    assert.ok(rider1 && req1 && store1 && frame1 && frame2 && backArrow)
    // Compound frame encloses its children
    assert.ok(rider1.x >= frame1.x && rider1.y >= frame1.y)
    assert.ok(req1.x + req1.width <= frame1.x + frame1.width + 2)
    // Frames do not overlap
    const framesOverlap =
      frame1.x < frame2.x + frame2.width &&
      frame1.x + frame1.width > frame2.x &&
      frame1.y < frame2.y + frame2.height &&
      frame1.y + frame1.height > frame2.y
    assert.equal(framesOverlap, false, 'ELK compound frames must not overlap')
    // Orthogonal feedback arrow has crisp multi-point routing (not a raw 2-point diagonal)
    assert.ok((backArrow.points?.length ?? 0) >= 3, 'Feedback back-edge should have multi-point orthogonal bends')
    assert.equal(backArrow.roundness, null, 'Orthogonal arrows use crisp 90-degree corners')
    // Decorative store tag exists and is tagged as `decor`
    assert.ok(els1.some((e) => e.customData?.semanticId === 's1' && e.customData?.kind === 'decor'))
    assert.ok(els1.some((e) => e.id === 'user-rect-1'), 'user shape preserved')
    assert.ok(els1.some((e) => e.id === 'user-draw-1'), 'user freehand preserved')

    // Simulate user dragging Rider node manually
    const dragged = els1.map((e) => (e.id === rider1.id ? { ...e, x: 999, y: 777 } : e))
    const marked = markUserMovedElements(els1, dragged)
    const movedRider = marked.find((e) => e.id === rider1.id)
    assert.equal(movedRider?.customData?.userMoved, true)

    // Subsequent agent patch adds a 4th node but MUST NOT reset Rider's manually dragged position
    const patch2: SemanticBoardPatch = {
      board_uuid: 'b1',
      direction: 'LR',
      upsert_frames: [],
      upsert_nodes: [{ id: 'd1', label: 'Driver Match?', kind: 'decision' }],
      upsert_edges: [{ id: 'e3', source: 'p1', target: 'd1', label: 'routes' }],
      remove_ids: [],
      semantic_index: {
        direction: 'LR',
        frames: [{ id: 'f1', label: '1. Entry' }],
        nodes: [
          { id: 'u1', label: 'Rider', kind: 'actor', group_id: 'f1' },
          { id: 'p1', label: 'Request Ride', kind: 'process', group_id: 'f1' },
          { id: 'd1', label: 'Driver Match?', kind: 'decision' },
        ],
        edges: [
          { id: 'e1', source: 'u1', target: 'p1', label: 'submits' },
          { id: 'e3', source: 'p1', target: 'd1', label: 'routes' },
        ],
      },
    }
    const els2 = await applySemanticPatchToElements(marked, patch2, 'dark')
    const rider2 = els2.find((e) => e.id === rider1.id)
    assert.equal(rider2?.x, 999)
    assert.equal(rider2?.y, 777)
    assert.ok(els2.some((e) => e.customData?.semanticId === 'd1' && e.type === 'diamond'))
  })

  it('builds CanvasDigest ignoring decor tags and detecting user deltas + freehand sketches', async () => {
    const patch: SemanticBoardPatch = {
      board_uuid: 'b1',
      direction: 'TB',
      upsert_frames: [{ id: 'f_core', label: 'Core Flow' }],
      upsert_nodes: [
        { id: 'a1', label: 'Home Screen', kind: 'process', group_id: 'f_core' },
        { id: 'db1', label: 'Plant Catalog', kind: 'store', group_id: 'f_core' },
      ],
      upsert_edges: [{ id: 'e1', source: 'a1', target: 'db1', label: 'reads' }],
      remove_ids: [],
    }
    const base = await applySemanticPatchToElements([], patch, 'light')
    const digest1 = buildCanvasDigest(base, 'b1', null, 'TB')
    assert.equal(digest1.has_unlabeled_freehand, false)
    assert.equal(digest1.nodes.length, 2, 'decor elements must NOT inflate digest node count')
    assert.equal(digest1.frames[0]?.label, 'Core Flow')
    assert.equal(digest1.nodes[0]?.group_id, 'f_core', 'digest must preserve node group_id across board saves')

    const withUserDrawing: ExcalidrawLikeElement[] = [
      ...base,
      { id: 'u-box', type: 'rectangle', x: 300, y: 120, width: 120, height: 60 },
      {
        id: 'u-box-txt',
        type: 'text',
        x: 310,
        y: 135,
        width: 100,
        height: 20,
        containerId: 'u-box',
        text: 'Checkout Modal',
      },
      // Standalone unbound text dropped inside an unlabeled user box (common Excalidraw UX)
      { id: 'u-free-box', type: 'rectangle', x: 500, y: 120, width: 140, height: 60 },
      {
        id: 'u-free-txt',
        type: 'text',
        x: 520,
        y: 140,
        width: 90,
        height: 20,
        containerId: null,
        text: 'Redis Cache',
      },
      { id: 'u-pen', type: 'freedraw', x: 10, y: 10, width: 40, height: 40 },
    ]
    const digest2 = buildCanvasDigest(withUserDrawing, 'b1', digest1, 'TB')
    assert.equal(digest2.has_unlabeled_freehand, true)
    assert.deepEqual(digest2.user_delta.added, ['Checkout Modal', 'Redis Cache'])
    // Ensure unbound text inside user shape was absorbed rather than producing "Sketch (rectangle)"
    assert.equal(digest2.nodes.some((n) => n.label.startsWith('Sketch')), false)
  })
})
