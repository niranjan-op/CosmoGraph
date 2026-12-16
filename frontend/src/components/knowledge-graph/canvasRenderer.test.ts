/// <reference types="node" />
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import type { ProjectGraphNodeRecord, ProjectGraphRecord } from '../../lib/api.ts';
import {
  DEFAULT_PITCH_3D,
  DEFAULT_YAW_3D,
  FOV_3D,
  MAX_PITCH_3D,
  MAX_ZOOM,
  MIN_ZOOM,
  NEAR_CLAMP_3D,
  VIEWPORT_MARGIN,
  computeAmbientOffset,
  computeFitCamera,
  computeLabelPlacements,
  depthBucketForPersp,
  pickNodeAt,
  projectPoint2D,
  projectPoint3D,
  renderGraphFrame,
  unprojectDelta3D,
} from './canvasRenderer.ts';
import type { ProjectedNode } from './canvasRenderer.ts';
import { buildKnowledgeGraph } from './graphModel.ts';
import {
  SpriteCache,
  blendHex,
  buildColorMaps,
  getGraphThemePalette,
  resolveNodeColor,
} from './spriteCache.ts';
import type { CameraState, GraphNode } from './types.ts';

function makeNodeRecord(
  id: string,
  overrides: Partial<ProjectGraphNodeRecord> = {},
): ProjectGraphNodeRecord {
  return {
    node_uuid: id,
    type: 'Concept',
    role: null,
    layer: null,
    name: `Entity ${id}`,
    summary: null,
    text: null,
    aliases: [],
    status: null,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    source_docs: [],
    evidence: [],
    ...overrides,
  };
}

function makeGraphNode(id: string, overrides: Partial<GraphNode> = {}): GraphNode {
  return {
    id,
    name: `Node ${id}`,
    type: 'Concept',
    role: null,
    layer: null,
    summary: null,
    text: null,
    aliases: [],
    status: null,
    createdAt: null,
    updatedAt: null,
    sourceDocs: [],
    evidence: [],
    primarySourceDocId: null,
    primarySourceDocName: 'Project Memory',
    x: 0,
    y: 0,
    z: 0,
    vx: 0,
    vy: 0,
    vz: 0,
    degree: 1,
    cluster: 0,
    tier: 2,
    community: 0,
    radius: 7,
    pinned: false,
    neighbors: new Set<string>(),
    ...overrides,
  };
}

function boxesIntersect(
  b1: [number, number, number, number],
  b2: [number, number, number, number],
): boolean {
  return !(b1[2] < b2[0] || b1[0] > b2[2] || b1[3] < b2[1] || b1[1] > b2[3]);
}

describe('spriteCache theme palette & color resolution', () => {
  it('returns exact dark and light palettes and blends hex colors cleanly', () => {
    const dark = getGraphThemePalette('dark');
    const light = getGraphThemePalette('light');

    assert.equal(dark.isDark, true);
    assert.equal(dark.canvasBg, '#070614');
    assert.equal(dark.shadowCoreHex, '#06080e');
    assert.equal(dark.clusterPalette.length, 8);
    assert.equal(dark.clusterPalette[0], '#38BDF8');

    assert.equal(light.isDark, false);
    assert.equal(light.canvasBg, '#f8f9fc');
    assert.equal(light.shadowCoreHex, '#1a2233');
    assert.equal(light.clusterPalette.length, 8);
    assert.equal(light.clusterPalette[0], '#0284C7');

    assert.equal(blendHex('#000000', '#ffffff', 0), '#000000');
    assert.equal(blendHex('#000000', '#ffffff', 1), '#ffffff');
    assert.equal(blendHex('#000000', '#ffffff', -0.5), '#000000');
    assert.equal(blendHex('#000000', '#ffffff', 2.5), '#ffffff');
    assert.equal(blendHex('#102030', '#304050', 0.5), '#203040');
  });

  it('resolves node colors for hierarchy, type, source, and topics modes', () => {
    const record: ProjectGraphRecord = {
      nodes: [
        makeNodeRecord('hub', {
          type: 'Decision',
          source_docs: [{ doc_uuid: 'doc-1', filename: 'arch.md' }],
        }),
        makeNodeRecord('b1', {
          type: 'Module',
          source_docs: [{ doc_uuid: 'doc-2', filename: 'design.md' }],
        }),
        makeNodeRecord('l1', { type: 'Module', source_docs: [] }),
        makeNodeRecord('l2', { type: 'Decision', source_docs: [{ doc_uuid: 'doc-1', filename: 'arch.md' }] }),
        makeNodeRecord('l3', { type: 'Requirement', source_docs: [] }),
        makeNodeRecord('l4', { type: 'Requirement', source_docs: [] }),
        makeNodeRecord('orphan', { type: 'Question', source_docs: [] }),
      ],
      edges: [
        { edge_uuid: 'e1', src_node: 'hub', dst_node: 'b1', type: 'USES', kind: null, scope: null, aspects: [], status: null },
        { edge_uuid: 'e2', src_node: 'hub', dst_node: 'l2', type: 'USES', kind: null, scope: null, aspects: [], status: null },
        { edge_uuid: 'e3', src_node: 'hub', dst_node: 'l3', type: 'USES', kind: null, scope: null, aspects: [], status: null },
        { edge_uuid: 'e4', src_node: 'hub', dst_node: 'l4', type: 'USES', kind: null, scope: null, aspects: [], status: null },
        { edge_uuid: 'e5', src_node: 'b1', dst_node: 'l1', type: 'USES', kind: null, scope: null, aspects: [], status: null },
      ],
    };

    const graph = buildKnowledgeGraph(record);
    const palette = getGraphThemePalette('dark');
    const colorMaps = buildColorMaps(graph);

    const hub = graph.nodeMap.get('hub')!;
    const bridge = graph.nodeMap.get('b1')!;
    const leaf = graph.nodeMap.get('l1')!;
    const orphan = graph.nodeMap.get('orphan')!;

    assert.equal(resolveNodeColor(hub, 'hierarchy', palette, colorMaps), palette.clusterPalette[2]);
    assert.equal(resolveNodeColor(bridge, 'hierarchy', palette, colorMaps), palette.clusterPalette[1]);
    assert.equal(resolveNodeColor(leaf, 'hierarchy', palette, colorMaps), palette.clusterPalette[3]);
    assert.equal(resolveNodeColor(orphan, 'hierarchy', palette, colorMaps), palette.textFaint);

    assert.equal(
      resolveNodeColor(hub, 'type', palette, colorMaps),
      palette.clusterPalette[colorMaps.entityTypeIndex.get('Decision')! % palette.clusterPalette.length],
    );
    assert.equal(colorMaps.hasNamedSourceDocs, true);
    assert.equal(resolveNodeColor(hub, 'source', palette, colorMaps), palette.clusterPalette[0]);
    assert.equal(resolveNodeColor(leaf, 'source', palette, colorMaps), palette.textFaint);
    assert.equal(resolveNodeColor(orphan, 'topics', palette, colorMaps), palette.textFaint);
    assert.equal(
      resolveNodeColor(hub, 'topics', palette, colorMaps),
      palette.clusterPalette[hub.community % palette.clusterPalette.length],
    );

    // When no nodes have source docs, 'source' mode falls back to clusterPalette[0]
    const noDocsGraph = buildKnowledgeGraph({ nodes: [makeNodeRecord('solo')], edges: [] });
    const noDocsMaps = buildColorMaps(noDocsGraph);
    assert.equal(noDocsMaps.hasNamedSourceDocs, false);
    assert.equal(
      resolveNodeColor(noDocsGraph.nodes[0], 'source', palette, noDocsMaps),
      palette.clusterPalette[0],
    );

    // SpriteCache returns null safely in Node headless environment (no document)
    const cache = new SpriteCache();
    assert.equal(cache.getNodeSprite(10, '#38BDF8', true, 3, palette, 2), null);
    assert.equal(cache.getHaloSprite(10, '#38BDF8', 2), null);
    cache.clear();
  });
});

describe('canvasRenderer pure projection & geometry', () => {
  it('exports required renderer constants', () => {
    assert.equal(FOV_3D, 720);
    assert.equal(NEAR_CLAMP_3D, 140);
    assert.equal(DEFAULT_YAW_3D, 0);
    assert.equal(DEFAULT_PITCH_3D, 1.32);
    assert.equal(MAX_PITCH_3D, 1.48);
    assert.equal(MIN_ZOOM, 0.25);
    assert.equal(MAX_ZOOM, 3.5);
    assert.equal(VIEWPORT_MARGIN, 90);
  });

  it('projects 3D points with default tilt and clamps near-plane z = -10000 safely', () => {
    const camera: CameraState = {
      panX: 15,
      panY: -20,
      zoom: 1.25,
      yaw: DEFAULT_YAW_3D,
      pitch: DEFAULT_PITCH_3D,
    };
    const cx = 400;
    const cy = 300;

    // Origin projects strictly to viewport center + pan
    const origin = projectPoint3D(0, 0, 0, camera, cx, cy);
    assert.equal(origin.sx, cx + camera.panX);
    assert.equal(origin.sy, cy + camera.panY);
    assert.equal(origin.zCam, 0);
    assert.equal(origin.persp, 1);

    // Point along world (x=100, y=50, z=80) under default yaw=0, pitch=1.32
    const p = projectPoint3D(100, 50, 80, camera, cx, cy);
    const cosP = Math.cos(DEFAULT_PITCH_3D);
    const sinP = Math.sin(DEFAULT_PITCH_3D);
    const expectedY2 = 50 * cosP - 80 * sinP;
    const expectedZ2 = 50 * sinP + 80 * cosP;
    const expectedPersp = FOV_3D / Math.max(NEAR_CLAMP_3D, FOV_3D + expectedZ2);
    assert.ok(Math.abs(p.zCam - expectedZ2) < 1e-9);
    assert.ok(Math.abs(p.persp - expectedPersp) < 1e-9);
    assert.ok(Math.abs(p.sx - (cx + camera.panX + 100 * camera.zoom * expectedPersp)) < 1e-9);
    assert.ok(Math.abs(p.sy - (cy + camera.panY + expectedY2 * camera.zoom * expectedPersp)) < 1e-9);

    // Extreme behind-near-plane point (z = -10000 at pitch = 0) stays finite and clamped
    const flatCam: CameraState = { panX: 0, panY: 0, zoom: 1, yaw: 0, pitch: 0 };
    const extreme = projectPoint3D(50, -30, -10000, flatCam, cx, cy);
    assert.ok(Number.isFinite(extreme.sx));
    assert.ok(Number.isFinite(extreme.sy));
    assert.ok(Number.isFinite(extreme.zCam));
    assert.ok(Number.isFinite(extreme.persp));
    assert.equal(extreme.persp, FOV_3D / NEAR_CLAMP_3D);

    // Extreme point under default tilted pitch too
    const extremeTilted = projectPoint3D(20, -10000, -10000, camera, cx, cy);
    assert.ok(Number.isFinite(extremeTilted.sx));
    assert.ok(Number.isFinite(extremeTilted.sy));
    assert.equal(extremeTilted.persp, FOV_3D / NEAR_CLAMP_3D);

    // 2D projection sanity check
    const p2d = projectPoint2D(40, -25, camera, cx, cy);
    assert.equal(p2d.sx, cx + camera.panX + 40 * camera.zoom);
    assert.equal(p2d.sy, cy + camera.panY - 25 * camera.zoom);
    assert.equal(p2d.zCam, 0);
    assert.equal(p2d.persp, 1);
  });

  it('unprojectDelta3D round-trips screen deltas with < 1e-4 error across arbitrary cameras', () => {
    const testCases: Array<{
      cam: CameraState;
      point: [number, number, number];
      delta: [number, number];
    }> = [
      {
        cam: { panX: 0, panY: 0, zoom: 1, yaw: DEFAULT_YAW_3D, pitch: DEFAULT_PITCH_3D },
        point: [65, -40, 120],
        delta: [42.5, -18.25],
      },
      {
        cam: { panX: -85, panY: 60, zoom: 1.8, yaw: 0.92, pitch: -0.64 },
        point: [-130, 75, -55],
        delta: [-31.7, 54.3],
      },
      {
        cam: { panX: 120, panY: -45, zoom: 0.45, yaw: -2.15, pitch: 1.44 },
        point: [210, 15, 95],
        delta: [88, 63],
      },
    ];

    const cx = 500;
    const cy = 350;

    for (const { cam, point, delta } of testCases) {
      const [x, y, z] = point;
      const [dsx, dsy] = delta;

      const before = projectPoint3D(x, y, z, cam, cx, cy);
      const { dx, dy, dz } = unprojectDelta3D(dsx, dsy, before.zCam, cam);
      const after = projectPoint3D(x + dx, y + dy, z + dz, cam, cx, cy);

      assert.ok(
        Math.abs(after.sx - (before.sx + dsx)) < 1e-4,
        `sx error ${Math.abs(after.sx - (before.sx + dsx))}`,
      );
      assert.ok(
        Math.abs(after.sy - (before.sy + dsy)) < 1e-4,
        `sy error ${Math.abs(after.sy - (before.sy + dsy))}`,
      );
      assert.ok(
        Math.abs(after.zCam - before.zCam) < 1e-4,
        `zCam drift ${Math.abs(after.zCam - before.zCam)}`,
      );
    }
  });

  it('quantizes depth buckets in 0..5 and computes bounded deterministic ambient offsets', () => {
    for (const persp of [0.2, 0.55, 0.75, 0.95, 1.0, 1.25, 3.0]) {
      const b = depthBucketForPersp(persp);
      assert.ok(Number.isInteger(b) && b >= 0 && b <= 5, `bucket out of range: ${b}`);
    }
    assert.ok(depthBucketForPersp(0.55) < depthBucketForPersp(1.25));

    const off2dA = computeAmbientOffset('node-alpha', 12.3, false);
    const off2dB = computeAmbientOffset('node-alpha', 12.3, false);
    assert.deepEqual(off2dA, off2dB);
    assert.equal(off2dA.dz, 0);
    assert.ok(Math.abs(off2dA.dx) <= 2.0 + 1e-9);
    assert.ok(Math.abs(off2dA.dy) <= 2.0 + 1e-9);

    const off3d = computeAmbientOffset('node-beta', 7.5, true);
    assert.ok(Math.abs(off3d.dx) <= 2.0 + 1e-9);
    assert.ok(Math.abs(off3d.dy) <= 2.0 + 1e-9);
    assert.ok(Math.abs(off3d.dz) <= 2.0 + 1e-9);
  });

  it('pickNodeAt chooses frontmost (lowest zCam) overlapping 3D sphere and handles misses', () => {
    const backNode = makeGraphNode('back', { name: 'Back Sphere' });
    const frontNode = makeGraphNode('front', { name: 'Front Sphere' });
    const midNode = makeGraphNode('mid', { name: 'Mid Sphere' });

    const projected: ProjectedNode[] = [
      {
        node: backNode,
        sx: 250,
        sy: 180,
        zCam: 180,
        persp: 0.8,
        screenRadius: 12,
        depthBucket: 1,
      },
      {
        node: midNode,
        sx: 250,
        sy: 180,
        zCam: 20,
        persp: 0.97,
        screenRadius: 12,
        depthBucket: 3,
      },
      {
        node: frontNode,
        sx: 250,
        sy: 180,
        zCam: -95,
        persp: 1.15,
        screenRadius: 12,
        depthBucket: 5,
      },
    ];

    // Exact center hit must choose lowest zCam (frontNode) regardless of array order
    const picked = pickNodeAt(projected, 250, 180);
    assert.equal(picked?.id, 'front');

    // Hit within hitRadius = max(11, screenRadius + 6) = 18
    assert.equal(pickNodeAt(projected, 267, 180)?.id, 'front');

    // Miss outside hit radius
    assert.equal(pickNodeAt(projected, 290, 180), null);

    // Same zCam tie-break picks closer center (smaller distSq)
    const tieA = makeGraphNode('tie-a');
    const tieB = makeGraphNode('tie-b');
    const tieProjected: ProjectedNode[] = [
      { node: tieA, sx: 100, sy: 100, zCam: 0, persp: 1, screenRadius: 10, depthBucket: 5 },
      { node: tieB, sx: 108, sy: 100, zCam: 0, persp: 1, screenRadius: 10, depthBucket: 5 },
    ];
    assert.equal(pickNodeAt(tieProjected, 106, 100)?.id, 'tie-b');
  });

  it('computeLabelPlacements guarantees zero overlapping label boxes on 40 densely clustered nodes and preserves full hovered label', () => {
    const hoveredLongName = 'PostgreSQL Hybrid Vector & BM25 Retrieval Pipeline';
    const otherLongName = 'Extremely Long Secondary Entity Name That Must Truncate';

    const projected: ProjectedNode[] = [];
    for (let i = 0; i < 40; i++) {
      const isHovered = i === 27;
      const node = makeGraphNode(`n-${String(i).padStart(2, '0')}`, {
        name: isHovered ? hoveredLongName : i % 3 === 0 ? otherLongName : `Cluster Entity ${i}`,
        degree: (i * 7) % 15,
        tier: i % 4 === 0 ? 0 : i % 3 === 0 ? 1 : 2,
      });

      // Pack 40 nodes tightly inside a 140x120 region around (400, 300)
      const angle = i * 2.3999632297;
      const r = 6 * Math.sqrt(i + 1);
      projected.push({
        node,
        sx: 400 + Math.cos(angle) * r,
        sy: 300 + Math.sin(angle) * r,
        zCam: (i - 20) * 5,
        persp: 1,
        screenRadius: 8,
        depthBucket: 4,
      });
    }

    const placements = computeLabelPlacements(projected, {
      hoveredId: 'n-27',
      selectedId: 'n-03',
      filterMatchIds: new Set(['n-05']),
      focusNeighborIds: new Set(['n-01', 'n-02']),
      zoom: 1.0,
      width: 800,
      height: 600,
    });

    assert.ok(placements.length >= 1, 'expected at least one placed label');

    // Hovered node must be placed with its FULL untruncated name
    const hoveredPlacement = placements.find((p) => p.node.id === 'n-27');
    assert.ok(hoveredPlacement, 'expected hovered node label to always be placed');
    assert.equal(hoveredPlacement.text, hoveredLongName);
    assert.equal(hoveredPlacement.priority, true);

    // Every non-hovered label must be <= 22 chars (truncating long names with ellipsis)
    for (const p of placements) {
      if (p.node.id !== 'n-27') {
        assert.ok(
          p.text.length <= 22,
          `expected non-hovered label "${p.text}" to be <= 22 chars`,
        );
        if (p.node.name.length > 22) {
          assert.ok(p.text.endsWith('…'), `expected truncated label "${p.text}" to end with ellipsis`);
        }
      }
    }

    // Strict pairwise non-overlap across ALL placed bounding boxes
    for (let i = 0; i < placements.length; i++) {
      for (let j = i + 1; j < placements.length; j++) {
        assert.equal(
          boxesIntersect(placements[i].box, placements[j].box),
          false,
          `overlapping labels: "${placements[i].text}" (${placements[i].box.join(',')}) vs "${placements[j].text}" (${placements[j].box.join(',')})`,
        );
      }
    }
  });

  it('computeFitCamera returns finite values and clamped zoom for 0, 1, overlapping, and 50 spread nodes', () => {
    for (const mode3d of [false, true]) {
      // 0 nodes
      const fit0 = computeFitCamera([], 900, 600, mode3d);
      assert.ok(Number.isFinite(fit0.panX) && Number.isFinite(fit0.panY));
      assert.ok(Number.isFinite(fit0.zoom) && fit0.zoom >= MIN_ZOOM && fit0.zoom <= MAX_ZOOM);

      // 1 node
      const fit1 = computeFitCamera(
        [makeGraphNode('solo', { x: 180, y: -90, z: 45 })],
        900,
        600,
        mode3d,
      );
      assert.ok(Number.isFinite(fit1.panX) && Number.isFinite(fit1.panY));
      assert.ok(Number.isFinite(fit1.zoom) && fit1.zoom >= MIN_ZOOM && fit1.zoom <= MAX_ZOOM);

      // All-overlapping nodes at same point
      const overlapNodes = Array.from({ length: 8 }, (_, i) =>
        makeGraphNode(`ov-${i}`, { x: 50, y: 50, z: 50 }),
      );
      const fitOv = computeFitCamera(overlapNodes, 900, 600, mode3d);
      assert.ok(Number.isFinite(fitOv.panX) && Number.isFinite(fitOv.panY));
      assert.ok(Number.isFinite(fitOv.zoom) && fitOv.zoom >= MIN_ZOOM && fitOv.zoom <= MAX_ZOOM);

      // 50 spread nodes
      const spreadNodes = Array.from({ length: 50 }, (_, i) =>
        makeGraphNode(`sp-${i}`, {
          x: Math.cos(i * 0.7) * (100 + i * 25),
          y: Math.sin(i * 0.7) * (80 + i * 22),
          z: ((i % 10) - 5) * 60,
          radius: 8,
        }),
      );
      const fit50 = computeFitCamera(spreadNodes, 900, 600, mode3d);
      assert.ok(Number.isFinite(fit50.panX) && Number.isFinite(fit50.panY));
      assert.ok(Number.isFinite(fit50.zoom) && fit50.zoom >= MIN_ZOOM && fit50.zoom <= MAX_ZOOM);
      assert.ok(Number.isFinite(fit50.yaw) && Number.isFinite(fit50.pitch));
    }
  });

  it('renderGraphFrame renders 2D and 3D frames cleanly and returns valid ProjectedNode descriptors', () => {
    const graph = buildKnowledgeGraph({
      nodes: [
        makeNodeRecord('a', { name: 'Alpha Service', type: 'Module' }),
        makeNodeRecord('b', { name: 'Beta Store', type: 'DataStore' }),
        makeNodeRecord('c', { name: 'Gamma Decision', type: 'Decision' }),
      ],
      edges: [
        { edge_uuid: 'e1', src_node: 'a', dst_node: 'b', type: 'READS_FROM', kind: null, scope: null, aspects: [], status: null },
        { edge_uuid: 'e2', src_node: 'c', dst_node: 'a', type: 'JUSTIFIES', kind: null, scope: null, aspects: [], status: null },
      ],
    });
    const palette = getGraphThemePalette('dark');
    const colorMaps = buildColorMaps(graph);
    const spriteCache = new SpriteCache();

    let drawOps = 0;
    const mockCtx = {
      save() {},
      restore() {},
      setTransform() {},
      fillRect() { drawOps++; },
      beginPath() {},
      closePath() {},
      moveTo() {},
      lineTo() {},
      quadraticCurveTo() {},
      arc() {},
      fill() { drawOps++; },
      stroke() { drawOps++; },
      fillText() { drawOps++; },
      strokeText() { drawOps++; },
      drawImage() { drawOps++; },
      measureText(text: string) {
        return { width: text.length * 6.5 };
      },
      fillStyle: '',
      strokeStyle: '',
      lineWidth: 1,
      lineCap: 'butt',
      lineJoin: 'miter',
      globalAlpha: 1,
      font: '',
      textAlign: 'left',
      textBaseline: 'alphabetic',
    } as unknown as CanvasRenderingContext2D;

    const popInTimes = new Map<string, number>([['a', 10.0]]);
    for (const mode3d of [false, true]) {
      const projected = renderGraphFrame(mockCtx, {
        width: 900,
        height: 600,
        dpr: 2,
        nodes: graph.nodes,
        directedEdges: graph.directedEdges,
        camera: { panX: 0, panY: 0, zoom: 1, yaw: DEFAULT_YAW_3D, pitch: DEFAULT_PITCH_3D },
        mode3d,
        colorMode: 'hierarchy',
        colorMaps,
        palette,
        spriteCache,
        hoveredId: 'a',
        selectedId: 'b',
        filterMatchIds: new Set(['c']),
        timeSec: 10.2,
        ambientMotion: true,
        popInTimes,
      });

      assert.equal(projected.length, 3);
      for (const p of projected) {
        assert.ok(Number.isFinite(p.sx) && Number.isFinite(p.sy));
        assert.ok(Number.isFinite(p.zCam) && Number.isFinite(p.persp));
        assert.ok(p.screenRadius >= 2.5);
        assert.ok(p.depthBucket >= 0 && p.depthBucket <= 5);
      }
    }
    assert.ok(drawOps > 0);
  });
});
