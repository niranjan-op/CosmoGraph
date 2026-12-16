/// <reference types="node" />
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import type { ProjectGraphNodeRecord, ProjectGraphRecord } from '../../lib/api.ts';
import { buildKnowledgeGraph } from './graphModel.ts';
import {
  ALPHA_MIN,
  KnowledgeGraphPhysics,
  MAX_VELOCITY,
} from './physicsEngine.ts';
import { DEFAULT_FORCE_CONFIG } from './types.ts';

function makeNode(
  id: string,
  overrides: Partial<ProjectGraphNodeRecord> = {},
): ProjectGraphNodeRecord {
  return {
    node_uuid: id,
    type: 'Concept',
    role: null,
    layer: null,
    name: `Node ${id}`,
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

function makeEdge(id: string, src: string, dst: string) {
  return {
    edge_uuid: id,
    src_node: src,
    dst_node: dst,
    type: 'RELATES_TO',
    kind: null,
    scope: null,
    aspects: [],
    status: null,
  };
}

/**
 * Builds a deterministic 60-node graph containing all 4 hierarchy tiers:
 * 4 Hubs (tier 0), 12 Bridges (tier 1), 34 Leaves (tier 2), 10 Orphans (tier 3).
 */
function buildSixtyNodeGraph() {
  const nodes: ProjectGraphNodeRecord[] = [];
  const edges = [];
  let edgeId = 0;

  for (let i = 0; i < 4; i++) {
    nodes.push(makeNode(`hub-${i}`));
  }
  for (let i = 0; i < 4; i++) {
    for (let j = i + 1; j < 4; j++) {
      edges.push(makeEdge(`e-${edgeId++}`, `hub-${i}`, `hub-${j}`));
    }
  }

  for (let i = 0; i < 12; i++) {
    const id = `bridge-${i}`;
    nodes.push(makeNode(id));
    edges.push(makeEdge(`e-${edgeId++}`, `hub-${i % 4}`, id));
  }

  for (let i = 0; i < 34; i++) {
    const id = `leaf-${i}`;
    nodes.push(makeNode(id));
    const parent = i < 24 ? `bridge-${i % 12}` : `hub-${i % 4}`;
    edges.push(makeEdge(`e-${edgeId++}`, parent, id));
  }

  for (let i = 0; i < 10; i++) {
    nodes.push(makeNode(`orphan-${i}`));
  }

  const record: ProjectGraphRecord = { nodes, edges };
  return buildKnowledgeGraph(record);
}

function stdDev(values: number[]): number {
  if (values.length === 0) return 0;
  const mean = values.reduce((sum, v) => sum + v, 0) / values.length;
  const variance =
    values.reduce((sum, v) => sum + (v - mean) * (v - mean), 0) / values.length;
  return Math.sqrt(variance);
}

function mean(values: number[]): number {
  return values.reduce((sum, v) => sum + v, 0) / values.length;
}

describe('KnowledgeGraphPhysics', () => {
  it('converges a 60-node 2D simulation with finite coordinates, non-collapsed spread, and unmutated links', () => {
    const graph = buildSixtyNodeGraph();
    assert.equal(graph.nodes.length, 60);

    const physics = new KnowledgeGraphPhysics();
    assert.equal(physics.isMode3D(), false);
    assert.deepEqual(physics.getConfig(), DEFAULT_FORCE_CONFIG);

    physics.setGraph(graph.nodes, graph.physicsLinks);
    const warmupTicks = physics.warmup(25, 500);
    assert.ok(warmupTicks >= 1 && warmupTicks <= 25);
    assert.equal(physics.getAlpha(), 0.78);

    // Caller's physicsLinks must never be mutated from string IDs into object refs
    for (const link of graph.physicsLinks) {
      assert.equal(typeof link.source, 'string');
      assert.equal(typeof link.target, 'string');
    }

    let steps = 0;
    while (physics.tick() > 0 && steps < 600) {
      steps++;
    }
    assert.equal(physics.getAlpha(), 0);
    assert.equal(physics.tick(), 0);

    for (const node of graph.nodes) {
      assert.ok(Number.isFinite(node.x) && Number.isFinite(node.y) && Number.isFinite(node.z));
      assert.ok(Number.isFinite(node.vx) && Number.isFinite(node.vy) && Number.isFinite(node.vz));
      assert.ok(Math.hypot(node.vx, node.vy) <= MAX_VELOCITY + 1e-6);
    }

    const stdX = stdDev(graph.nodes.map((n) => n.x));
    const stdY = stdDev(graph.nodes.map((n) => n.y));
    assert.ok(stdX > 20, `expected stdX > 20, got ${stdX}`);
    assert.ok(stdY > 20, `expected stdY > 20, got ${stdY}`);
  });

  it('separates Hub, Leaf, and Orphan tiers vertically in 3D with hierarchyTiers and preserves z in 2D', () => {
    const graph = buildSixtyNodeGraph();
    const physics = new KnowledgeGraphPhysics(
      { ...DEFAULT_FORCE_CONFIG, hierarchyTiers: true },
      true,
    );
    assert.equal(physics.isMode3D(), true);

    physics.setGraph(graph.nodes, graph.physicsLinks);
    physics.warmup(25, 500);

    for (let i = 0; i < 220; i++) {
      physics.tick();
    }

    const hubs = graph.nodes.filter((n) => n.tier === 0);
    const leaves = graph.nodes.filter((n) => n.tier === 2);
    const orphans = graph.nodes.filter((n) => n.tier === 3);

    assert.ok(hubs.length > 0 && leaves.length > 0 && orphans.length > 0);

    const meanHubY = mean(hubs.map((n) => n.y));
    const meanLeafY = mean(leaves.map((n) => n.y));
    const meanOrphanY = mean(orphans.map((n) => n.y));

    assert.ok(
      meanHubY < meanLeafY,
      `expected meanHubY (${meanHubY}) < meanLeafY (${meanLeafY})`,
    );
    assert.ok(
      meanLeafY < meanOrphanY,
      `expected meanLeafY (${meanLeafY}) < meanOrphanY (${meanOrphanY})`,
    );

    // Toggling back to 2D preserves z coordinates across ticks
    const savedZ = new Map(graph.nodes.map((n) => [n.id, n.z]));
    physics.setMode3D(false);
    assert.equal(physics.isMode3D(), false);
    assert.ok(physics.getAlpha() >= 0.55);

    for (let i = 0; i < 15; i++) {
      physics.tick();
    }
    for (const node of graph.nodes) {
      assert.equal(node.z, savedZ.get(node.id));
    }

    physics.setMode3D(true);
    assert.equal(physics.isMode3D(), true);
    assert.ok(physics.getAlpha() >= 0.55);
  });

  it('rebloom() raises alpha to >= 0.85 and injects outward radial velocity', () => {
    const graph = buildKnowledgeGraph({
      nodes: [makeNode('a'), makeNode('b'), makeNode('c'), makeNode('origin')],
      edges: [makeEdge('e1', 'a', 'b')],
    });

    const nodeA = graph.nodeMap.get('a')!;
    const nodeB = graph.nodeMap.get('b')!;
    const nodeC = graph.nodeMap.get('c')!;
    const originNode = graph.nodeMap.get('origin')!;

    nodeA.x = 100;
    nodeA.y = 0;
    nodeA.vx = 0;
    nodeA.vy = 0;

    nodeB.x = 0;
    nodeB.y = -80;
    nodeB.vx = 0;
    nodeB.vy = 0;

    nodeC.x = 60;
    nodeC.y = 80;
    nodeC.vx = 0;
    nodeC.vy = 0;

    originNode.x = 0;
    originNode.y = 0;
    originNode.vx = 0;
    originNode.vy = 0;

    const physics = new KnowledgeGraphPhysics();
    physics.setGraph(graph.nodes, graph.physicsLinks);
    physics.pinNode('c', 60, 80);
    physics.reheat(0.05);

    physics.rebloom();

    assert.ok(physics.getAlpha() >= 0.85);
    assert.ok(Math.abs(nodeA.vx - 6.0) < 1e-6);
    assert.ok(Math.abs(nodeA.vy) < 1e-6);
    assert.ok(Math.abs(nodeB.vx) < 1e-6);
    assert.ok(Math.abs(nodeB.vy - -6.0) < 1e-6);

    // Pinned node stays unaffected
    assert.equal(nodeC.vx, 0);
    assert.equal(nodeC.vy, 0);

    // Origin node gets outward golden-angle kick of magnitude 6.0
    const originSpeed = Math.hypot(originNode.vx, originNode.vy);
    assert.ok(Math.abs(originSpeed - 6.0) < 1e-5);
  });

  it('pinNode() freezes position across ticks until unpinNode()', () => {
    const graph = buildKnowledgeGraph({
      nodes: [makeNode('a'), makeNode('b')],
      edges: [makeEdge('e1', 'a', 'b')],
    });
    const nodeA = graph.nodeMap.get('a')!;
    const nodeB = graph.nodeMap.get('b')!;
    nodeB.x = 50;
    nodeB.y = 50;

    const physics = new KnowledgeGraphPhysics();
    physics.setGraph(graph.nodes, graph.physicsLinks);
    physics.pinNode('a', 120, -45);

    assert.equal(nodeA.pinned, true);
    assert.equal(nodeA.fx, 120);
    assert.equal(nodeA.fy, -45);
    assert.equal(nodeA.x, 120);
    assert.equal(nodeA.y, -45);

    physics.reheat(0.8);
    for (let i = 0; i < 30; i++) {
      physics.tick();
      assert.equal(nodeA.x, 120);
      assert.equal(nodeA.y, -45);
      assert.equal(nodeA.vx, 0);
      assert.equal(nodeA.vy, 0);
    }

    physics.unpinNode('a');
    assert.equal(nodeA.pinned, false);
    assert.equal(nodeA.fx, null);
    assert.equal(nodeA.fy, null);
    assert.equal(nodeA.fz, null);

    physics.reheat(0.9);
    for (let i = 0; i < 20; i++) {
      physics.tick();
    }
    assert.ok(
      Math.hypot(nodeA.x - 120, nodeA.y - -45) > 1,
      'expected unpinned node to move under forces',
    );
  });

  it('handles 0-node and 1-node graphs safely and updates config live', () => {
    const physics = new KnowledgeGraphPhysics();

    // 0-node graph
    physics.setGraph([], []);
    assert.equal(physics.warmup(10, 50), 10);
    physics.rebloom();
    physics.setMode3D(true);
    physics.updateConfig({ repelStrength: 340, linkDistance: 140 }, true);
    assert.deepEqual(physics.getConfig(), {
      ...DEFAULT_FORCE_CONFIG,
      repelStrength: 340,
      linkDistance: 140,
    });
    assert.ok(physics.tick() >= 0);

    // 1-node graph
    const soloGraph = buildKnowledgeGraph({
      nodes: [makeNode('solo')],
      edges: [],
    });
    const solo = soloGraph.nodes[0];
    physics.setGraph(soloGraph.nodes, soloGraph.physicsLinks);
    physics.warmup(10, 50);
    physics.rebloom();
    for (let i = 0; i < 20; i++) {
      physics.tick();
    }
    assert.ok(
      Number.isFinite(solo.x) &&
        Number.isFinite(solo.y) &&
        Number.isFinite(solo.z) &&
        Number.isFinite(solo.vx) &&
        Number.isFinite(solo.vy) &&
        Number.isFinite(solo.vz),
    );

    // Sub-ALPHA_MIN stops immediately
    physics.reheat(ALPHA_MIN);
    assert.equal(physics.tick(), 0);
    assert.equal(physics.getAlpha(), 0);
  });
});
